"""Ground truth: JSON complet și raport TXT ușor de citit."""
import collections
import json

import numpy as np

from .planner import TX_FRAMING
from .version import __version__


def tx_concurrency(overs, duration_sec, res=0.1):
    n = int(duration_sec / res) + 1
    d = np.zeros(n + 1, dtype=int)
    for ov in overs:
        d[int(ov["start_sec"] / res)] += 1
        d[int(ov["end_sec"] / res)] -= 1
    return np.cumsum(d)[:n]


def mmss(t):
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}"


def r3(x):
    return round(float(x), 3)


def build_ground_truth(cfg, seed, contest, pool, wav_name, clipped):
    stations, runs, run_map = contest.stations, contest.runs, contest.run_map
    qsos, overs, cw_events = contest.qsos, contest.overs, contest.cw_events
    txc = tx_concurrency(overs, cfg.duration_sec)

    heard = [s for s in stations.values() if s["tx_count"] > 0]
    stations_summary = []
    for st in sorted(stations.values(), key=lambda s: s["station_id"]):
        st_tx = [o for o in overs if o["callsign"] == st["callsign"]]
        stations_summary.append({
            "station_id": st["station_id"],
            "callsign": st["callsign"],
            "base_snr_db": st["base_snr_db"],
            "run_ids": st["run_ids"],
            "qsos_as_runner": st["qsos_run"],
            "qsos_as_caller": st["qsos_call"],
            "tx_count": st["tx_count"],
            "first_heard_sec": r3(st_tx[0]["start_sec"]) if st_tx else None,
            "last_heard_sec": r3(st_tx[-1]["end_sec"]) if st_tx else None,
            "qsb_depth": round(st["fading"]["qsb_depth"], 3),
            "selective_fading_depth": round(st["fading"]["sel_depth"], 3),
        })
        if cfg.exchange == "cqzone":
            stations_summary[-1]["cq_zone"] = st["zone"]

    transmissions = [{
        "tx_id": o["tx_id"],
        "callsign": o["callsign"],
        "role": o["role"],
        "run_id": o["run_id"],
        "qso_id": o["qso_id"],
        "pileup_id": o["pileup_id"],
        "start_sec": r3(o["start_sec"]),
        "end_sec": r3(o["end_sec"]),
        "center_freq_hz": round(o["center_freq_hz"], 2),
        "mark_freq_hz": round(o["center_freq_hz"] + cfg.shift_hz / 2, 2),
        "space_freq_hz": round(o["center_freq_hz"] - cfg.shift_hz / 2, 2),
        "mark_rf_khz": rf_khz(cfg, o["center_freq_hz"] + cfg.shift_hz / 2),
        "drift_hz": round(o["drift_hz"], 3),
        "snr_db": round(o["snr_db"], 1),
        "amplitude": round(o["amplitude"], 5),
        "text": o["text"],
    } for o in overs]

    return {
        "seed": seed,
        "sample_rate_hz": cfg.sample_rate,
        "duration_min": cfg.duration_min,
        "duration_sec": cfg.duration_sec,
        "wav_filename": wav_name,
        "rf_center_hz": cfg.center_freq_hz,
        "start_utc": cfg.start_utc,
        "callsign_source": pool.source_info(),
        "generator": {"version": __version__, "numpy": np.__version__},
        "config": {
            "baud_rate": cfg.baud_rate, "shift_hz": cfg.shift_hz, "stop_bits": cfg.stop_bits,
            "usos_tx": cfg.usos, "shaping_fraction": cfg.shaping_fraction,
            "mark_is_higher_freq": True, "tx_framing": TX_FRAMING,
            "rf_note": "frecventele *_hz sunt in banda de baza (fata de centru); RF = rf_center_hz + frecventa; "
                       "mark_rf_khz = Mark-ul pe RF, ca afisajul statiei in RTTY-L",
            "noise_level": cfg.noise_level, "snr_ref_bw_hz": cfg.snr_ref_bw_hz,
            "snr_db_range": cfg.snr_db_range, "snr_note": "SNR mediu fara fading, raportat la snr_ref_bw_hz",
            "qrn_intensity": cfg.qrn_intensity, "drift": cfg.drift,
            "qsb": cfg.qsb, "selective_fading": cfg.selective_fading, "cw_qrm": cfg.cw_qrm,
            "max_concurrent_runs": cfg.max_concurrent, "target_avg_concurrent_runs": cfg.avg_concurrent,
            "min_center_spacing_hz": cfg.min_center_spacing_hz, "min_tone_spacing_hz": cfg.min_tone_spacing_hz,
            "max_caller_offset_hz": cfg.max_caller_offset_hz, "output_gain": cfg.output_gain,
            "exchange": cfg.exchange,
            "amplitude_note": "campurile 'amplitude' sunt inainte de output_gain; in WAV: amplitude * output_gain "
                              "(pe scara -1..1, apoi x32767 la int16)",
        },
        "stats": {
            "total_unique_stations_requested": cfg.stations,
            "total_unique_stations_heard": len(heard),
            "stations_not_heard": sorted(s["callsign"] for s in stations.values() if s["tx_count"] == 0),
            "run_sessions": len(runs),
            "qsos": len(qsos),
            "transmissions": len(overs),
            "cw_events": len(cw_events),
            "peak_concurrent_runs": int(run_map.max()),
            "avg_concurrent_runs": round(float(run_map.mean()), 2),
            "peak_simultaneous_carriers": int(txc.max()),
            "avg_simultaneous_carriers": round(float(txc.mean()), 2),
            "qso_events": dict(sorted(collections.Counter(e for q in qsos for e in q["events"]).items())),
            "clipped_samples": clipped,
            "clipped_fraction": clipped / (2 * cfg.total_samples),
        },
        "parameters": cfg.to_dict(),
        "stations_summary": stations_summary,
        "run_sessions": [dict({k: (r3(v) if isinstance(v, float) else v) for k, v in r.items()
                               if not k.startswith("_")},
                              mark_rf_khz=rf_khz(cfg, r["center_freq_hz"] + cfg.shift_hz / 2))
                         for r in runs],
        "dx_split": contest.dx,
        "qsos": [dict({k: (r3(v) if isinstance(v, float) else v) for k, v in q.items()},
                      mark_rf_khz=rf_khz(cfg, q["freq_hz"] + cfg.shift_hz / 2)) for q in qsos],
        "transmissions": transmissions,
        "cw_qrm_events": [{
            "start_sec": r3(e["start_sec"]), "end_sec": r3(e["end_sec"]),
            "freq_hz": e["freq_hz"], "rf_khz": rf_khz(cfg, e["freq_hz"]), "wpm": e["wpm"], "snr_db": e["snr_db"], "text": e["text"],
        } for e in cw_events],
    }


def rf_khz(cfg, baseband_hz):
    """Frecvența RF (kHz, la 1 Hz) a unei frecvențe din banda de bază."""
    return round((cfg.center_freq_hz + float(baseband_hz)) / 1000.0, 3)


def write_json(path, gt):
    with open(path, "w", encoding="utf-8") as jf:
        json.dump(gt, jf, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o))


def write_txt(path, cfg, gt, contest):
    st_ = gt["stats"]
    with open(path, "w", encoding="utf-8") as tf:
        tf.write(f"RAPORT SIMULARE CONCURS RTTY ({cfg.duration_min} MIN | {cfg.sample_rate} Hz | SEED {gt['seed']})\n")
        tf.write(f"Statii auzite: {st_['total_unique_stations_heard']}/{cfg.stations} | "
                 f"Sesiuni RUN: {st_['run_sessions']} | "
                 f"QSO-uri: {st_['qsos']} | Emisii: {st_['transmissions']} | CW QRM: {st_['cw_events']}\n")
        tf.write(f"RUN simultan: medie {st_['avg_concurrent_runs']}, varf {st_['peak_concurrent_runs']} | "
                 f"Purtatoare simultane: medie {st_['avg_simultaneous_carriers']}, "
                 f"varf {st_['peak_simultaneous_carriers']} | "
                 f"Esantioane limitate (clip): {st_['clipped_fraction'] * 100:.4f}%\n")
        tf.write(f"Centru RF: {cfg.center_freq_hz / 1000:.3f} kHz (in fisier: chunk 'auxi' si nume) | "
                 f"MARK kHz = Mark-ul pe RF, ca afisajul statiei in RTTY-L | start {cfg.start_utc} UTC\n")
        tf.write(f"Decodor: {cfg.baud_rate} Bd, shift {cfg.shift_hz:.0f} Hz, mark = frecventa mai mare, "
                 f"USOS {'ON' if cfg.usos else 'OFF'} | Schimb: {cfg.exchange}\n")
        if st_["qso_events"]:
            tf.write("Situatii: " + ", ".join(f"{k} {v}" for k, v in st_["qso_events"].items()) + "\n")

        tf.write("\n" + "=" * 100 + "\nLOG QSO\n" + "-" * 100 + "\n")
        tf.write(f"{'QSO#':<5} | {'START':<8} | {'FRECV':>8} | {'MARK kHz':>10} | {'RUN':<9} | {'TRIMIS':<8} | {'CORESP.':<9} | "
                 f"{'TRIMIS':<8} | SITUATII\n")
        for q in contest.qsos:   # timpi nerotunjiți (afișați cu o zecimală)
            extra = ", ".join(q["events"])
            if q["pileup_callers"]:
                extra += " (" + " ".join(q["pileup_callers"]) + ")"
            tf.write(f"{q['qso_id']:<5} | {mmss(q['start_sec']):<8} | {q['freq_hz']:+8.1f} | "
                     f"{rf_khz(cfg, q['freq_hz'] + cfg.shift_hz / 2):10.3f} | {q['runner']:<9} | "
                     f"{q['runner_sent']:<8} | {q['caller']:<9} | {q['caller_sent']:<8} | {extra}\n")

        dx = gt.get("dx_split")
        if dx:
            tf.write("\n" + "=" * 100 + f"\nDX IN SPLIT: {dx['callsign']} pe MARK {dx['mark_rf_khz']:.3f} kHz, "
                     f"asculta UP {dx['up_khz'][0]:g}-{dx['up_khz'][1]:g} kHz "
                     f"(MARK {dx['up_mark_rf_khz'][0]:.3f}-{dx['up_mark_rf_khz'][1]:.3f}), tipar {dx['pattern']}, "
                     f"{dx['qsos']} QSO-uri\n" + "-" * 100 + "\n")
            tf.write(f"{'QSO#':<5} | {'START':<8} | {'TIPAR':<9} | {'ASCULTA':>8} | {'MARK kHz':>10} | {'LUCRAT':<9} | "
                     f"APELANTI (MARK kHz)\n")
            for q in contest.qsos:
                sp = q.get("split")
                if not sp:
                    continue
                others = " ".join(f"{c['callsign']}@{c['mark_rf_khz']:.3f}" for c in sp["callers"] if not c["worked"])
                tf.write(f"{q['qso_id']:<5} | {mmss(q['start_sec']):<8} | {sp['pattern']:<9} | "
                         f"+{sp['listen_offset_hz'] / 1000:7.3f} | {sp['listen_mark_rf_khz']:10.3f} | "
                         f"{q['caller']:<9} | {others}\n")

        tf.write("\n" + "=" * 120 + "\nEMISII (CRONOLOGIC)\n" + "-" * 120 + "\n")
        tf.write(f"{'TX#':<5} | {'INTERVAL':<17} | {'INDICATIV':<9} | {'ROL':<17} | {'CENTRU':>8} | {'MARK kHz':>10} | {'SNR':>5} | TEXT\n")
        for o in gt["transmissions"]:
            t_str = f"{mmss(o['start_sec'])} - {mmss(o['end_sec'])}"
            tf.write(f"{o['tx_id']:<5} | {t_str:<17} | {o['callsign']:<9} | {o['role']:<17} | "
                     f"{o['center_freq_hz']:+8.1f} | {o['mark_rf_khz']:10.3f} | {o['snr_db']:+5.1f} | {o['text']}\n")

        if gt["cw_qrm_events"]:
            tf.write("\n" + "=" * 100 + "\nINTERFERENTE CW\n" + "-" * 100 + "\n")
            for e in sorted(gt["cw_qrm_events"], key=lambda e: e["start_sec"]):
                tf.write(f"{mmss(e['start_sec'])} - {mmss(e['end_sec'])} | {e['freq_hz']:+8.1f} Hz ({e['rf_khz']:.3f} kHz) | "
                         f"{e['wpm']:4.1f} WPM | SNR {e['snr_db']:+5.1f} | {e['text']}\n")
