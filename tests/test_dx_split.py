"""Teste pentru scenariul DX în split: DX-ul emite pe frecvența lui și ascultă UP după un tipar."""
import collections
import itertools
import json
import os

import numpy as np
import pytest

from check_ground_truth import check
from rtty_contest import Config, generate
from rtty_contest.callsigns import CallsignPool
from rtty_contest.cli import build_parser, config_from_args, parse_range
from rtty_contest.planner import Planner
from rtty_contest.report import build_ground_truth
from verify_decode import decode_tx, load_iq


def dx_config(**kw):
    base = dict(duration_min=8, seed=5, sample_rate=48000, dx_split=True, callsign_file=None,
                cw_qrm=False, stations=80)
    base.update(kw)
    return Config(**base)


def plan(cfg):
    """Doar planificarea + ground truth-ul (fără WAV), ca testele să fie rapide."""
    rng = np.random.default_rng(cfg.seed)
    pool = CallsignPool.from_config(cfg)
    contest = Planner(cfg, rng, pool).build()
    return build_ground_truth(cfg, cfg.seed, contest, pool, "x.wav", 0)


def dx_qsos(gt):
    return [q for q in gt["qsos"] if "split" in q]


@pytest.mark.parametrize("pattern", ["fixed", "step_up", "step_down", "zigzag", "random", "mixed"])
def test_rules_hold_and_worked_caller_is_where_dx_listens(pattern):
    cfg = dx_config(dx_pattern=pattern)
    gt = plan(cfg)
    bad, _ = check(gt)
    assert not bad, bad
    dx = gt["dx_split"]
    qs = dx_qsos(gt)
    assert dx["qsos"] == len(qs) >= 12
    lo, hi = cfg.dx_up_khz[0] * 1000, cfg.dx_up_khz[1] * 1000
    by_qso = collections.defaultdict(list)
    for t in gt["transmissions"]:
        by_qso[t["qso_id"]].append(t)
    for q in qs:
        sp = q["split"]
        assert q["runner"] == dx["callsign"] and "dx_split" in q["events"]
        assert lo - 1e-6 <= sp["listen_offset_hz"] <= hi + 1e-6
        assert abs(q["caller_offset_hz"] - sp["listen_offset_hz"]) <= cfg.dx_listen_bw_hz
        worked = [c for c in sp["callers"] if c["worked"]]
        assert [c["callsign"] for c in worked] == [q["caller"]]
        assert sorted(c["callsign"] for c in sp["callers"] if not c["worked"]) == sorted(q["pileup_callers"])
        assert sp["pattern"] in ("fixed", "step_up", "step_down", "zigzag", "random")
        # DX-ul emite pe frecvența lui, apelantul lucrat pe frecvența lui (UP)
        for t in by_qso[q["qso_id"]]:
            if t["role"].startswith("run_"):
                assert t["center_freq_hz"] == pytest.approx(dx["freq_hz"], abs=0.01)
            elif t["callsign"] == q["caller"]:
                assert t["center_freq_hz"] == pytest.approx(dx["freq_hz"] + q["caller_offset_hz"], abs=0.01)
        roles = [t["role"] for t in by_qso[q["qso_id"]] if t["role"] != "pileup_call"]
        assert roles == ["caller_call", "run_exch", "caller_exch", "run_tu"], roles


def listens(gt):
    return [q["split"]["listen_offset_hz"] for q in dx_qsos(gt)]


def test_fixed_pattern_never_moves():
    gt = plan(dx_config(dx_pattern="fixed"))
    assert len(set(listens(gt))) == 1
    up = dx_qsos(gt)[0]["split"]["listen_offset_hz"]
    cq = [t["text"] for t in gt["transmissions"] if t["role"] == "run_cq" and t["callsign"] == gt["dx_split"]["callsign"]]
    assert cq and all(f"UP {max(1, round(up / 1000))}" in c for c in cq), cq


@pytest.mark.parametrize("pattern,sign", [("step_up", 1), ("step_down", -1)])
def test_step_patterns_move_one_way_and_wrap(pattern, sign):
    cfg = dx_config(dx_pattern=pattern, duration_min=15)
    ls = listens(plan(cfg))
    steps = np.diff(ls) * sign
    moved = steps[np.abs(steps) > 1e-6]
    forward = moved[moved > 0]
    assert len(forward) >= 5 and np.allclose(forward, cfg.dx_step_hz)
    # un pas „înapoi” e doar întoarcerea la capătul zonei
    assert np.all(np.abs(moved[moved < 0]) > cfg.dx_step_hz)


def test_zigzag_turns_at_the_edges():
    cfg = dx_config(dx_pattern="zigzag", duration_min=20, dx_up_khz=(1.0, 2.5))
    ls = listens(plan(cfg))
    d = [x for x in np.diff(ls) if abs(x) > 1e-6]
    turns = sum(1 for a, b in zip(d, d[1:]) if a * b < 0)
    assert turns >= 2
    assert all(abs(x) <= cfg.dx_step_hz + 1e-6 for x in d)


def test_mixed_changes_pattern():
    gt = plan(dx_config(dx_pattern="mixed", duration_min=20, dx_mixed_sec=180))
    seq = [k for k, _ in itertools.groupby(q["split"]["pattern"] for q in dx_qsos(gt))]
    assert len(seq) >= 4
    assert len(set(seq[:5])) == len(seq[:5])       # nu repetă un tipar până nu le-a folosit pe toate


def test_callers_are_spread_over_the_up_window_and_keep_calling():
    cfg = dx_config(dx_pattern="random", duration_min=15)
    gt = plan(cfg)
    offsets = collections.defaultdict(set)
    for q in dx_qsos(gt):
        for c in q["split"]["callers"]:
            offsets[c["callsign"]].add(c["offset_hz"])
    # fiecare apelant are frecvența lui, aceeași cât timp cheamă
    assert all(len(o) == 1 for o in offsets.values())
    allo = sorted(o for s in offsets.values() for o in s)
    span = cfg.dx_up_khz[1] * 1000 - cfg.dx_up_khz[0] * 1000
    assert allo[-1] - allo[0] > 0.7 * span
    calls = collections.Counter(c["callsign"] for q in dx_qsos(gt) for c in q["split"]["callers"])
    assert max(calls.values()) >= 3            # cei nelucrați cheamă din nou
    assert np.mean([len(q["split"]["callers"]) for q in dx_qsos(gt)]) >= 3


def test_other_runs_stay_out_of_the_dx_window():
    cfg = dx_config(dx_pattern="random")
    gt = plan(cfg)
    a, b = cfg.dx_span_hz()
    dx_run = gt["dx_split"]["run_id"]
    for t in gt["transmissions"]:
        if t["run_id"] != dx_run:
            assert not (a < t["center_freq_hz"] < b), t


def test_dx_call_is_used():
    gt = plan(dx_config(dx_call="3Y0K"))
    assert gt["dx_split"]["callsign"] == "3Y0K"
    assert any(s["callsign"] == "3Y0K" for s in gt["stations_summary"])


def test_validation():
    assert any("nu incap" in e for e in Config(dx_split=True, sample_rate=3200).validate())
    assert not Config(dx_split=True, sample_rate=6400).validate()     # UP 1-4 incape si in 6400
    assert any("nu incap" in e for e in Config(dx_split=True, sample_rate=6400, dx_up_khz=(1, 6)).validate())
    assert any("--dx-pattern" in e for e in dx_config(dx_pattern="spiral").validate())
    assert any("--dx-up" in e for e in dx_config(dx_up_khz=(4.0, 1.0)).validate())
    assert any("--dx-call" in e for e in dx_config(dx_call="yo9va").validate())
    assert not Config(sample_rate=6400).validate()      # fără --dx-split nimic nu se schimbă


def test_cli_options():
    args = build_parser().parse_args(["--dx-split", "--dx-call", "yo9va", "--dx-up", "2-5",
                                      "--dx-pattern", "zigzag", "--dx-step", "500", "--sample-rate", "48000"])
    cfg = config_from_args(args)
    assert (cfg.dx_split, cfg.dx_call, cfg.dx_up_khz, cfg.dx_pattern, cfg.dx_step_hz) == \
        (True, "YO9VA", (2.0, 5.0), "zigzag", 500.0)
    assert not cfg.validate()
    assert parse_range("2") == (2.0, 2.0) and parse_range("x") == (0.0, 0.0)
    assert not config_from_args(build_parser().parse_args([])).dx_split


def test_end_to_end_wav_report_and_decode(tmp_path):
    cfg = dx_config(duration_min=2, dx_pattern="step_up", stations=40)
    res = generate(cfg, out_dir=str(tmp_path), log=None)
    assert os.path.basename(res.wav).endswith("_14085000Hz_seed5_dxsplit_iq.wav")
    gt = json.load(open(res.json, encoding="utf-8"))
    assert gt["dx_split"]["callsign"] and dx_qsos(gt)
    txt = open(res.txt, encoding="utf-8").read()
    assert "DX IN SPLIT" in txt
    # DX-ul nu lucrează aceeași stație de două ori
    worked = [q["caller"] for q in dx_qsos(gt)]
    assert len(worked) == len(set(worked))
    # mesajele 599 ale apelanților lucrați (cu semnal bun) se decodează exact din WAV, pe frecvența lor
    rate, iq = load_iq(res.wav)
    c = gt["config"]
    exch = [t for t in gt["transmissions"] if t["role"] == "caller_exch" and t["snr_db"] >= 8 and t["qso_id"] in
            {q["qso_id"] for q in dx_qsos(gt)}]
    assert exch
    for t in exch:
        assert decode_tx(iq, rate, t, c["baud_rate"], c["stop_bits"], c["usos_tx"]) == t["text"], t["tx_id"]
