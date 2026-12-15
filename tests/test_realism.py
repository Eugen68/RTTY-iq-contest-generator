"""Teste pentru pile-up-uri, repetări, corecturi de indicativ și schimbul cu zona CQ."""
import collections

import numpy as np
import pytest

from check_ground_truth import check
from rtty_contest import Config, generate
from rtty_contest.cqzones import cq_zone
from rtty_contest.planner import miscopy_call, partial_call


@pytest.fixture(scope="module")
def busy_run(tmp_path_factory):
    """Concurs scurt cu probabilități mari, ca toate situațiile să apară de multe ori."""
    cfg = Config(duration_min=6, seed=21, p_pileup=0.5, p_off_freq_caller=0.3, p_call_agn=0.3,
                 p_wrong_call=0.25, p_nr_agn=0.3, cw_qrm=False)
    return generate(cfg, out_dir=str(tmp_path_factory.mktemp("busy")), log=None).ground_truth


@pytest.fixture(scope="module")
def zone_run(tmp_path_factory):
    cfg = Config(duration_min=4, seed=8, exchange="cqzone")
    return generate(cfg, out_dir=str(tmp_path_factory.mktemp("zone")), log=None).ground_truth


def test_all_events_occur_and_rules_hold(busy_run):
    bad, _ = check(busy_run)
    assert not bad, bad
    events = busy_run["stats"]["qso_events"]
    for ev in ("pileup", "off_frequency", "call_agn", "wrong_call", "nr_agn"):
        assert events.get(ev, 0) >= 3, events


def test_qso_message_sequences(busy_run):
    by_qso = collections.defaultdict(list)
    for t in busy_run["transmissions"]:
        by_qso[t["qso_id"]].append(t)
    for q in busy_run["qsos"]:
        roles = [t["role"] for t in by_qso[q["qso_id"]] if t["role"] != "pileup_call"]
        expected = ["caller_call"]
        if "call_agn" in q["events"]:
            expected += ["run_agn", "caller_repeat"]
        if "wrong_call" in q["events"]:
            expected += ["run_exch", "caller_correction"]
        expected += ["run_exch"]
        if "nr_agn" in q["events"]:
            expected += ["caller_agn", "run_nr_repeat"]
        expected += ["caller_exch", "run_tu"]
        assert roles == expected, (q["qso_id"], roles)


def test_wrong_call_is_corrected(busy_run):
    by_qso = collections.defaultdict(list)
    for t in busy_run["transmissions"]:
        by_qso[t["qso_id"]].append(t)
    for q in busy_run["qsos"]:
        if "wrong_call" not in q["events"]:
            continue
        exch = [t["text"] for t in by_qso[q["qso_id"]] if t["role"] == "run_exch"]
        assert len(exch) == 2
        assert q["caller"] not in exch[0].split() and q["caller"] in exch[1].split()


def test_off_frequency_offsets(busy_run):
    cfg = busy_run["parameters"]
    for q in busy_run["qsos"]:
        off = abs(q["caller_offset_hz"])
        if "off_frequency" in q["events"]:
            assert cfg["max_caller_offset_hz"] - 0.01 <= off <= cfg["pileup_offset_hz"] + 0.01
        elif "pileup" not in q["events"]:
            assert off <= cfg["max_caller_offset_hz"] + 0.01


def test_simple_mode_has_no_events(tmp_path):
    gt = generate(Config(duration_min=2, seed=4).simple(), out_dir=str(tmp_path), log=None).ground_truth
    assert gt["stats"]["qso_events"] == {}
    assert {t["role"] for t in gt["transmissions"]} <= {"run_cq", "caller_call", "run_exch", "caller_exch", "run_tu"}


def test_cqzone_exchange(zone_run):
    bad, _ = check(zone_run)
    assert not bad, bad
    zones = {s["callsign"]: s["cq_zone"] for s in zone_run["stations_summary"]}
    assert all(z is not None for z in zones.values())
    for q in zone_run["qsos"]:
        assert q["runner_sent"] == f"599 {zones[q['runner']]:02d}"
        assert q["caller_sent"] == f"599 {zones[q['caller']]:02d}"


@pytest.mark.parametrize("call, zone", [
    ("W1AW", 5), ("K3LR", 5), ("N6TV", 3), ("AA5B", 4), ("KH6XX", 31), ("KL7RA", 1), ("KP4AA", 8),
    ("VE3EJ", 4), ("VA3XX", 4), ("VE7CC", 3), ("VO1AA", 5), ("YO3ABC", 20), ("DL1ABC", 14), ("G4BJM", 14),
    ("2E0AOZ", 14), ("UA3AB", 16), ("RA2FA", 15), ("IK2AA", 15), ("EA8AA", 33), ("EA6AA", 14), ("CT3AA", 33),
    ("JA1ABC", 25), ("VK6AA", 29), ("VK2AA", 30), ("ZL1AA", 32), ("PY2AA", 11), ("LU1AA", 13), ("ZS6AA", 38),
    ("4X1AA", 20), ("OH2AA", 15), ("OX3AA", 40), ("S57M", 15), ("UR5AA", 16), ("A61AA", 21), ("HL1AA", 25),
    ("UA9AB", None), ("I/DL3NC", None), ("BG7QGB", None), ("VK9XX", None),
])
def test_cq_zone(call, zone):
    assert cq_zone(call) == zone


def test_partial_and_miscopied_calls():
    assert partial_call("YO3ABC") == "YO3"
    assert partial_call("2E0AOZ") == "2E0"
    assert partial_call("W1AW") == "W1"
    assert partial_call("9A2AA") == "9A2"
    assert partial_call("4X1AB") == "4X1"
    rng = np.random.default_rng(0)
    for call in ("YO3ABC", "W1AW", "9A2AA", "GM0FRT/P", "S57M"):
        for _ in range(50):
            wrong = miscopy_call(call, rng)
            diff = [(a, b) for a, b in zip(call, wrong) if a != b]
            assert len(wrong) == len(call) and len(diff) == 1
            a, b = diff[0]
            assert a.isdigit() == b.isdigit() and a != "/"


def test_new_parameters_are_validated():
    errors = Config(exchange="dx", p_pileup=1.5, pileup_size=(1, 3), p_nr_agn=-0.1).validate()
    assert len(errors) == 4
