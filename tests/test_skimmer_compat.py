"""Compatibilitatea cu RttyDecoder Skimmer: antetul WAV ("auxi"), frecventele RF si scorul din jurnal."""
import io
import os
import re
import struct
import wave
from datetime import datetime, timedelta

import pytest

from rtty_contest import Config, generate
import score_skimmer as ss


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("skim")
    cfg = Config(duration_min=2, seed=5, center_freq_hz=7_085_000, start_utc="2026-11-28T12:30:00").simple()
    return generate(cfg, out_dir=str(out), log=None)


def test_auxi_chunk_like_hdsdr(run):
    with open(run.wav, "rb") as f:
        head = f.read(120)
    assert head[36:40] == b"auxi" and struct.unpack("<I", head[40:44])[0] == 68
    start = struct.unpack("<8H", head[44:60])
    stop = struct.unpack("<8H", head[60:76])
    assert start == (2026, 11, 6, 28, 12, 30, 0, 0)          # sambata = 6 (SYSTEMTIME: duminica = 0)
    assert stop[4:6] == (12, 32)
    center, rate = struct.unpack("<2I", head[76:84])
    assert (center, rate) == (7_085_000, 6400)
    assert head[112:116] == b"data"
    riff = struct.unpack("<I", head[4:8])[0]
    assert riff + 8 == os.path.getsize(run.wav)
    with wave.open(run.wav) as w:                               # cititoarele obisnuite sar peste "auxi"
        assert (w.getnchannels(), w.getframerate(), w.getnframes()) == (2, 6400, 2 * 60 * 6400)


def test_center_in_file_name_matches_skimmer_regex(run):
    # aceeasi expresie ca WavIqReader.CenterFromName din RttyDecoder
    name = os.path.splitext(os.path.basename(run.wav))[0]
    assert _center_from_name(name) == 7_085_000


def _center_from_name(name):
    """Ca WavIqReader.CenterFromName: "_7085000Hz" sau "_7025kHz" (HDSDR); sub 10 kHz nu e o frecventa RF."""
    m = re.search(r"_(\d{1,10})(k?)Hz(?:_|$)", name, re.IGNORECASE)
    if not m:
        return None
    hz = int(m.group(1)) * (1000 if m.group(2) else 1)
    return hz if hz >= 10_000 else None


@pytest.mark.parametrize("name, hz", [
    ("HDSDR_20260214_000000Z_14085kHz_RF", 14_085_000),
    ("HDSDR_20260214_000000Z_7025kHz_RF", 7_025_000),
    ("HDSDR_20260214_000000Z_3580kHz_RF", 3_580_000),
    ("HDSDR_20260214_000000Z_1838kHz_RF", 1_838_000),
    ("rtty_contest_10st_1min_6400sps_7085000Hz_seed1_iq", 7_085_000),
    ("ton_440Hz", None),
    ("rec_6400sps", None),
])
def test_center_from_name_low_bands(name, hz):
    assert _center_from_name(name) == hz


def test_rf_frequencies_in_ground_truth(run):
    gt = run.ground_truth
    assert gt["rf_center_hz"] == 7_085_000
    for o in gt["transmissions"]:
        assert o["mark_rf_khz"] == pytest.approx((7_085_000 + o["mark_freq_hz"]) / 1000, abs=0.002)
    for r in gt["run_sessions"]:
        assert r["mark_rf_khz"] == pytest.approx((7_085_000 + r["center_freq_hz"] + 85) / 1000, abs=0.002)
    with open(run.txt, encoding="utf-8") as f:
        assert "Centru RF: 7085.000 kHz" in f.read()


def test_config_rejects_bad_center_and_time():
    assert any("center" in e for e in Config(center_freq_hz=0).validate())
    assert any("start-utc" in e for e in Config(start_utc="ieri").validate())


# ---------------------------------------------------------------- jurnalul skimmer-ului
T0 = datetime(2026, 12, 15, 10, 0, 0)


def jline(t, kind, details):
    """Un rand ca SkimmerJournal.Write: ora UTC, timp IQ mm:ss.d, eveniment, detalii."""
    m, s = int(t // 60), t % 60
    return f"{T0:%H:%M:%S}  {m:02d}:{int(s):02d}.{int(round((s % 1) * 10)) % 10}  {kind:<10} {details}"


def station(sid, mark_hz, db, call):
    """Coloanele unei statii ca SkimmerJournal.StationColumns ({1,10:F2} kHz, {2,4:+0;-0} dB, {3,-10})."""
    return f"#{sid:<5} {mark_hz / 1000:10.2f} {db:+4d} dB  {call:<10} "


def fake_journal(gt, wrong=(), center=None):
    center = center if center is not None else gt["rf_center_hz"]
    lines = ["# Jurnal RttyDecoder Skimmer, pornit 2026-12-15 10:00:00 UTC", "#",
             jline(0, "START", f"x.wav, centrul {center / 1000:.2f} kHz")]
    runs = ss.run_table(ss.Truth(gt))
    for i, r in enumerate(runs, 1):
        if not r["searchable"]:
            continue
        mark = center + r["mark_bb"]
        t = r["first"] + 1.0
        lines.append(jline(t, "GASITA", station(i, mark, 12, "")))
        lines.append(jline(t + 2, "CONFIRMATA", station(i, mark, 12, "")))
        lines.append(jline(r["own"][0]["end_sec"] + 4, "INDICATIV", station(i, mark, 12, r["call"])))
    for k, (t, mark, call) in enumerate(wrong, 900):
        lines.append(jline(t, "INDICATIV", station(k, mark, 5, call)))
    return lines


def test_parse_journal_columns():
    lines = [jline(65.3, "INDICATIV", station(12, 14_084_280, 15, "W5KXX") + "era W5KX"),
             jline(66.0, "GASITA", station(13, 14_086_000, -3, "")),
             jline(3725.0, "INDICATIV", station(7, 14_090_000, 8, "SX112MGF/P")),
             jline(70.0, "STARE", "3 statii (0 in pauza, 1 in verificare)")]
    j = ss.parse_journal(lines)
    e = j.events
    assert (e[0].t, e[0].kind, e[0].sid, e[0].mark_hz, e[0].db, e[0].call) == (65.3, "INDICATIV", 12, 14_084_280, 15, "W5KXX")
    assert e[0].rest == "era W5KX"
    assert e[1].call == "" and e[1].db == -3
    assert e[2].t == 3725.0 and e[2].call == "SX112MGF/P"
    assert e[3].kind == "STARE" and e[3].sid == 0


def test_perfect_skimmer_scores_all_runs(run):
    gt = run.ground_truth
    res = ss.score(gt, ss.parse_journal(fake_journal(gt)))
    srch = [r for r in res["runs"] if r["searchable"]]
    assert srch and all(r["hit"] for r in srch)
    assert all(label == "run" for _, label, _, _ in res["rows"])
    assert not res["false_pairs"]
    out = io.StringIO()
    ss.report(res, verbose=True, out=out)
    assert f"Indicativ corect:  {len(srch)}/{len(srch)} (100%)" in out.getvalue()


def test_wrong_calls_are_classified(run):
    gt = run.ground_truth
    center = gt["rf_center_hz"]
    other = gt["transmissions"][0]
    far_mark = center + other["mark_freq_hz"] + 1500 if other["mark_freq_hz"] < 0 else center + other["mark_freq_hz"] - 1500
    wrong = [(30.0, center + 100.0, "ZZ9ZZZ"),                                # nu exista in fisier
             (other["end_sec"] + 2, far_mark, other["callsign"])]             # statie reala, alta frecventa
    res = ss.score(gt, ss.parse_journal(fake_journal(gt, wrong)))
    labels = {e.call: label for e, label, _, _ in res["rows"] if e.sid >= 900}
    assert labels == {"ZZ9ZZZ": "inexistent", other["callsign"]: "alt loc"}


def test_mark_rounding_and_caller_on_run_frequency(run):
    gt = run.ground_truth
    q = next(q for q in gt["qsos"])
    tx = next(o for o in gt["transmissions"] if o["qso_id"] == q["qso_id"] and o["role"] == "caller_call")
    mark = gt["rf_center_hz"] + q["freq_hz"] + 85
    res = ss.score(gt, ss.parse_journal(fake_journal(gt, [(tx["end_sec"] + 3, round(mark, -1), q["caller"])])))
    label = next(label for e, label, _, _ in res["rows"] if e.sid >= 900)
    assert label == "apelant"


def test_cli_requires_center_for_old_files(tmp_path, run):
    import json
    gt = dict(run.ground_truth)
    gt.pop("rf_center_hz")
    p = tmp_path / "gt.json"
    p.write_text(json.dumps(gt))
    j = tmp_path / "j.txt"
    j.write_text("\n".join(l for l in fake_journal(run.ground_truth) if "START" not in l))
    with pytest.raises(SystemExit):
        ss.main([str(p), str(j)])
    ss.main([str(p), str(j), "--center-khz", "7085"])


def test_center_with_decimal_comma():
    # START e scris cu cultura Windows (ro-RO): "centrul 14085,00 kHz"
    j = ss.parse_journal([jline(0, "START", "x.wav, centrul 14085,00 kHz")])
    assert j.center_hz == 14_085_000


def test_truncated_call_is_not_counted_as_nonexistent(run):
    gt = run.ground_truth
    r = next(r for r in ss.run_table(ss.Truth(gt)) if r["searchable"] and len(r["call"]) > 4)
    o = r["own"][0]
    mark = gt["rf_center_hz"] + r["mark_bb"]
    res = ss.score(gt, ss.parse_journal(fake_journal(gt, [(o["end_sec"] + 3, mark, r["call"][:4])])))
    label = next(label for e, label, _, _ in res["rows"] if e.sid >= 900)
    assert label == "trunchiat"


def test_ghost_pairs_and_dropped_stations(run):
    gt = run.ground_truth
    r = next(r for r in ss.run_table(ss.Truth(gt)) if r["searchable"] and len(r["own"]) > 3)
    mark = gt["rf_center_hz"] + r["mark_bb"]
    lines = fake_journal(gt)
    sid = next(i for i, x in enumerate(ss.run_table(ss.Truth(gt)), 1) if x["run_id"] == r["run_id"])
    t_ghost = r["own"][1]["start_sec"] + 1
    lines += [jline(t_ghost, "CONFIRMATA", station(800, mark + 900, 9, "")),        # niciun semnal acolo
              jline(t_ghost + 5, "SCOASA", station(800, mark + 900, 9, "") + "nevazuta 3 s; 0 car."),
              jline(r["own"][2]["start_sec"] - 1, "SCOASA", station(sid, mark, 9, r["call"]) + "pereche comuna cu #800")]
    res = ss.score(gt, ss.parse_journal(lines))
    g = [g for g in res["ghosts"] if g["ev"].sid == 800]
    assert len(g) == 1 and g[0]["life"] == pytest.approx(5.0) and not g[0]["calls"]
    assert [(e.sid, call) for e, call, _ in res["dropped"]] == [(sid, r["call"])]


def test_final_lines_with_decimal_comma():
    # randurile FINAL scriu Mark-ul cu cultura Windows: "14082,25"
    line = "11:58:25  10:00.0  FINAL      #18      14082,25   +7 dB  PU1YFD     in pauza, 1039 car. | TU"
    e = ss.parse_journal([line]).events[0]
    assert (e.kind, e.sid, e.mark_hz, e.call) == ("FINAL", 18, 14_082_250, "PU1YFD")


# ---------------------------------------------------------------- IQ prin cablu virtual (simulatorul FTDX10)
SIM_LOG = """# Ftdx10Sim jurnal
# wav  x.wav
# rate 6400  centru 14085000  durata 600.000
2026-12-15T10:00:05.500Z  12:00:05.500  RIG    pos 0.000  FA 14085000 RTTY-L
2026-12-15T10:00:05.500Z  12:00:05.500  PLAY   pos 0.000
2026-12-15T10:00:35.500Z  12:00:35.500  QSY    pos 30.000  FA 14086000 RTTY-L
"""


def test_sim_position_follows_play_pause_seek():
    sim = ss.parse_sim_log((SIM_LOG + "2026-12-15T10:01:00.000Z  12:01:00.000  PAUSE  pos 54.500\n"
                            "2026-12-15T10:01:10.000Z  12:01:10.000  SEEK   pos 300.000\n"
                            "2026-12-15T10:01:20.000Z  12:01:20.000  PLAY   pos 300.000\n").splitlines())
    at = lambda h, m, s: ss.sim_position(sim, datetime(2026, 12, 15, h, m, s))
    assert at(10, 0, 5) is None
    assert at(10, 0, 15) == pytest.approx(9.5)
    assert at(10, 1, 5) == pytest.approx(54.5)      # in pauza
    assert at(10, 1, 15) == pytest.approx(300.0)    # mutat, tot in pauza
    assert at(10, 1, 30) == pytest.approx(310.0)


def test_cable_journal_is_aligned_with_sim_log(run):
    """Skimmer-ul pornit la 10:00:00.4, redarea la 10:00:05.5: timpul IQ = pozitia + 5.1 s."""
    gt = run.ground_truth
    start, lead = datetime(2026, 12, 15, 10, 0, 0, 400000), 5.1
    out = []
    for line in fake_journal(gt):
        m = re.match(r"^\d\d:\d\d:\d\d  (\d+):(\d\d)\.(\d)(.*)$", line)
        if not m:
            out.append(line)
            continue
        pos = int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 10
        t = pos + lead
        wall = start + timedelta(seconds=t)
        out.append(f"{wall:%H:%M:%S}  {int(t // 60):02d}:{int(t % 60):02d}.{int(round((t % 1) * 10)) % 10}{m.group(4)}")
    j = ss.align_to_sim(ss.parse_journal(out), ss.parse_sim_log(SIM_LOG.splitlines()))
    res = ss.score(gt, j)
    srch = [r for r in res["runs"] if r["searchable"]]
    assert srch and all(r["hit"] for r in srch)
    assert all(label == "run" for _, label, _, _ in res["rows"])
    # fara --sim-log, acelasi jurnal ar fi decalat cu 5.1 s
    first = next(e for e in j.events if e.kind == "GASITA")
    assert abs(first.t - (ss.run_table(ss.Truth(gt))[0]["first"] + 1.0)) < 1.2
