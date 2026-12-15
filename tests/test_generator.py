"""Teste de capăt la capăt: rulează generatorul, verifică regulile ground truth-ului și decodează din WAV."""
import glob
import hashlib
import json
import os
import subprocess
import sys

import numpy as np
import pytest

from rtty_contest import Config, generate
from rtty_contest.callsigns import CallsignPool, synthetic_callsigns
from rtty_contest.dsp import snr_to_amplitude
from check_ground_truth import check
import verify_decode as vd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "generate_rtty_contest.py")


def run_generator(out_dir, *args):
    return subprocess.run([sys.executable, SCRIPT, "-o", str(out_dir), *args],
                          capture_output=True, text=True, timeout=600)


def load_outputs(out_dir):
    gt = json.load(open(glob.glob(os.path.join(out_dir, "*_ground_truth.json"))[0], encoding="utf-8"))
    wav = glob.glob(os.path.join(out_dir, "*_iq.wav"))[0]
    return gt, wav


@pytest.fixture(scope="module")
def default_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("default")
    r = run_generator(out, "--minutes", "5", "--seed", "11")
    assert r.returncode == 0, r.stderr
    return out


@pytest.fixture(scope="module")
def clean_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("clean")
    r = run_generator(out, "--minutes", "3", "--seed", "5", "--no-qrn", "--no-cw", "--no-fading",
                      "--snr-min", "18", "--snr-max", "22")
    assert r.returncode == 0, r.stderr
    return out


def test_invariants(default_run):
    gt, _ = load_outputs(default_run)
    bad, min_spacing = check(gt)
    assert not bad, bad
    assert min_spacing >= gt["config"]["min_tone_spacing_hz"]
    assert gt["stats"]["qsos"] > 50
    assert gt["stats"]["total_unique_stations_heard"] > 0


def test_ground_truth_metadata(default_run):
    gt, wav = load_outputs(default_run)
    src = gt["callsign_source"]
    assert src["file"] == "MASTER.SCP" and len(src["sha256"]) == 64 and src["release"]
    assert gt["wav_filename"] == os.path.basename(wav)
    # WAV: stereo int16, dimensiunea corespunde duratei
    fs, iq = vd.load_iq(wav)
    assert fs == gt["sample_rate_hz"]
    assert len(iq) == gt["duration_sec"] * fs


def test_serials_increase_per_station(default_run):
    gt, _ = load_outputs(default_run)
    last = {}
    for q in gt["qsos"]:  # sortate cronologic
        for side, key in (("runner", "runner_sent"), ("caller", "caller_sent")):
            nr = int(q[key].split()[1])
            assert nr > last.get(q[side], -1), (q[side], q["qso_id"])
            last[q[side]] = nr


def test_isolated_signals_decode_exactly(clean_run):
    gt, wav = load_outputs(clean_run)
    fs, iq = vd.load_iq(wav)
    cfg = gt["config"]
    txs = [t for t in gt["transmissions"] if vd.isolated(t, gt["transmissions"], 120.0)][:60]
    assert len(txs) >= 20
    for t in txs:
        assert vd.decode_tx(iq, fs, t, cfg["baud_rate"], cfg["stop_bits"], cfg["usos_tx"]) == t["text"], t["tx_id"]


def test_no_usos_decodes(tmp_path):
    r = run_generator(tmp_path, "--minutes", "2", "--seed", "3", "--no-qrn", "--no-cw", "--no-fading",
                      "--snr-min", "20", "--snr-max", "22", "--no-usos")
    assert r.returncode == 0, r.stderr
    gt, wav = load_outputs(tmp_path)
    assert gt["config"]["usos_tx"] is False
    fs, iq = vd.load_iq(wav)
    txs = [t for t in gt["transmissions"] if vd.isolated(t, gt["transmissions"], 120.0)][:20]
    assert txs
    for t in txs:
        assert vd.decode_tx(iq, fs, t, 45.45, 1.5, usos=False) == t["text"]


def test_same_seed_same_files(tmp_path):
    hashes = []
    for name in ("a", "b"):
        out = tmp_path / name
        assert run_generator(out, "--minutes", "1", "--seed", "42").returncode == 0
        hashes.append({os.path.basename(f): hashlib.sha256(open(f, "rb").read()).hexdigest()
                       for f in glob.glob(str(out / "*"))})
    assert hashes[0] == hashes[1]


@pytest.mark.parametrize("args, message", [
    (["--minutes", "0"], "--minutes"),
    (["--stations", "1"], "--stations"),
    (["--sample-rate", "400"], "--sample-rate"),
    (["--snr-min", "20", "--snr-max", "5"], "--snr-min"),
    (["--avg-concurrent", "30", "--max-concurrent", "20"], "--avg-concurrent"),
    (["--seed", "-1"], "--seed"),
    (["--minutes", "3000"], "4 GiB"),
])
def test_invalid_arguments(tmp_path, args, message):
    r = run_generator(tmp_path, *args)
    assert r.returncode == 2
    assert message in r.stderr


def test_too_many_synthetic_stations(tmp_path):
    # înainte: buclă infinită; acum: mesaj clar
    r = run_generator(tmp_path, "--minutes", "1", "--scp", "none", "--stations", "5000")
    assert r.returncode != 0
    assert "indicative disponibile" in (r.stderr + r.stdout)


def test_synthetic_pool_exhausted_for_cw_does_not_hang():
    rng = np.random.default_rng(1)
    pool = CallsignPool.from_config(Config(callsign_file=None))
    assert pool.is_synthetic and pool.calls == synthetic_callsigns()
    calls = pool.pick(len(pool.calls) - 3, rng)
    extra = pool.pick(20, rng, exclude=calls, allow_repeat=True)
    assert len(extra) == 20 and not set(extra) & set(calls)
    with pytest.raises(ValueError):
        pool.pick(20, rng, exclude=calls)


def test_snr_calibration():
    # puterea purtătoarei / puterea zgomotului în 2500 Hz == SNR cerut
    for cfg in (Config(), Config(sample_rate=12000, noise_level=0.05)):
        for snr in (-3.0, 0.0, 10.0, 22.0):
            a = snr_to_amplitude(cfg, snr)
            noise_ref = 2 * cfg.noise_level ** 2 * cfg.snr_ref_bw_hz / cfg.sample_rate
            assert 10 * np.log10(a ** 2 / noise_ref) == pytest.approx(snr)


def test_python_api(tmp_path):
    cfg = Config(duration_min=1, seed=3, stations=30, cw_qrm=False)
    res = generate(cfg, out_dir=str(tmp_path), log=None)
    assert os.path.isfile(res.wav) and os.path.isfile(res.json) and os.path.isfile(res.txt)
    assert res.ground_truth["seed"] == 3
    with pytest.raises(ValueError):
        generate(Config(duration_min=0), out_dir=str(tmp_path), log=None)


def test_config_validation():
    assert Config().validate() == []
    errors = Config(duration_min=0, sample_rate=400, snr_db_range=(5, 1)).validate()
    assert len(errors) == 3


def test_warns_when_the_band_cannot_hold_the_requested_runs():
    from rtty_contest.generator import capacity_warnings
    from rtty_contest.planner import Planner
    cfg = Config(duration_min=10, max_concurrent=30, avg_concurrent=25, seed=3)
    contest = Planner(cfg, np.random.default_rng(3), CallsignPool.from_config(cfg)).build()
    w = capacity_warnings(cfg, contest)
    assert len(w) == 1 and "--sample-rate" in w[0]
    ok = Config(duration_min=10, seed=3)
    assert capacity_warnings(ok, Planner(ok, np.random.default_rng(3), CallsignPool.from_config(ok)).build()) == []
