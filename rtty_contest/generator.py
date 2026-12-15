"""Punctul de intrare programatic: generate(cfg, out_dir) produce WAV-ul IQ și ground truth-ul."""
import os
from dataclasses import dataclass

import numpy as np

from .callsigns import CallsignPool
from .planner import Planner
from .report import build_ground_truth, write_json, write_txt
from .synth import mix_and_write


@dataclass
class Result:
    wav: str
    json: str
    txt: str
    ground_truth: dict


def generate(cfg, out_dir=".", log=print):
    """
    Generează un concurs după `cfg` (Config) în `out_dir`. Ridică ValueError pentru parametri invalizi
    sau dacă nu ajung indicativele. `log=None` dezactivează mesajele.
    """
    log = log or (lambda *a, **k: None)
    errors = cfg.validate()
    if errors:
        raise ValueError("; ".join(errors))

    seed = cfg.seed if cfg.seed is not None else int(np.random.SeedSequence().entropy % (2 ** 32))
    rng = np.random.default_rng(seed)

    os.makedirs(out_dir, exist_ok=True)
    # centrul RF în nume ("_14085000Hz") e citit de RttyDecoder Skimmer / HDSDR; rata e "sps", nu "hz", ca
    # să nu fie confundată cu centrul
    base = (f"rtty_contest_{cfg.stations}st_{cfg.duration_min}min_{cfg.sample_rate}sps_"
            f"{cfg.center_freq_hz}Hz_seed{seed}")
    wav = os.path.join(out_dir, f"{base}_iq.wav")
    json_path = os.path.join(out_dir, f"{base}_ground_truth.json")
    txt = os.path.join(out_dir, f"{base}_ground_truth.txt")

    pool = CallsignPool.from_config(cfg)
    log(f"      Indicative: {pool.describe()}")
    log(f"[1/4] Planificare concurs ({cfg.stations} statii, max {cfg.max_concurrent} RUN simultan, "
        f"{cfg.duration_min} min, seed {seed})...")
    contest = Planner(cfg, rng, pool).build()
    log(f"      {len(contest.runs)} sesiuni RUN, {len(contest.qsos)} QSO-uri, {len(contest.overs)} emisii, "
        f"{len(contest.cw_events)} evenimente CW")

    log(f"[2/4] Generare + mixare semnale si scriere pe disc ({wav})...")
    clipped = mix_and_write(cfg, wav, contest.overs + contest.cw_events, rng, log=log)

    log("[3/4] Salvare Ground Truth JSON...")
    gt = build_ground_truth(cfg, seed, contest, pool, os.path.basename(wav), clipped)
    write_json(json_path, gt)

    log("[4/4] Salvare raport TXT...")
    write_txt(txt, cfg, gt, contest)

    log("\nGATA! Fisierele de concurs au fost generate:")
    log(f"  - IQ WAV: {wav} ({os.path.getsize(wav) / (1024 * 1024):.1f} MB)")
    log(f"  - JSON:   {json_path}")
    log(f"  - TXT:    {txt}")
    return Result(wav, json_path, txt, gt)
