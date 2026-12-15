"""Utilitare de semnal: nivel din SNR, eșantionarea nivelelor, netezire, rampe, fading."""
import numpy as np


def snr_to_amplitude(cfg, snr_db):
    """Amplitudinea unei purtătoare complexe cu SNR dat (în cfg.snr_ref_bw_hz) față de AWGN."""
    noise_power_ref = 2.0 * cfg.noise_level ** 2 * (cfg.snr_ref_bw_hz / cfg.sample_rate)
    return float(np.sqrt(10.0 ** (snr_db / 10.0) * noise_power_ref))


def levels_to_samples(levels, durs, samples_per_unit, n):
    bounds = np.cumsum(durs) * samples_per_unit
    idx = np.searchsorted(bounds, np.arange(n), side="right")
    return levels[np.minimum(idx, len(levels) - 1)]


def smooth_edge(x, length):
    """Netezire cu fereastră Hann, cu extindere pe margini (fără căderi false la capete)."""
    length = int(length) | 1
    if length < 3:
        return x
    w = np.hanning(length + 2)[1:-1]
    w /= w.sum()
    xp = np.pad(x, length // 2, mode="edge")
    return np.convolve(xp, w, mode="valid")


def ramp_envelope(n, ramp_samples):
    env = np.ones(n, dtype=np.float64)
    r = min(ramp_samples, n // 2)
    if r > 0:
        ramp = 0.5 * (1 - np.cos(np.linspace(0, np.pi, r)))
        env[:r] = ramp
        env[-r:] = ramp[::-1]
    return env


def make_fading(cfg, rng):
    """Parametrii de fading ai unei stații: QSB lent comun + fading selectiv pe Mark și pe Space."""
    def osc(n, lo, hi):
        return [(float(rng.uniform(lo, hi)), float(rng.uniform(0, 2 * np.pi))) for _ in range(n)]
    return {
        "qsb_depth": float(rng.uniform(0.05, 0.45)) if cfg.qsb else 0.0,
        "qsb": osc(2, 0.02, 0.25),
        "sel_depth": float(rng.uniform(0.2, 1.0) * cfg.selective_fading_depth) if cfg.selective_fading else 0.0,
        "sel_mark": osc(2, 0.15, 1.2),
        "sel_space": osc(2, 0.15, 1.2),
    }


def osc_eval(osc, t):
    v = np.zeros_like(t)
    for rate, ph in osc:
        v += 0.5 * (1.0 + np.sin(2 * np.pi * rate * t + ph))
    return v / len(osc)


def tone_gains(fad, t_abs):
    """Câștig pe Mark și pe Space în funcție de timpul absolut (fading continuu pe toată durata)."""
    common = 1.0 - fad["qsb_depth"] * osc_eval(fad["qsb"], t_abs)
    gm = common * (1.0 - fad["sel_depth"] * osc_eval(fad["sel_mark"], t_abs))
    gs = common * (1.0 - fad["sel_depth"] * osc_eval(fad["sel_space"], t_abs))
    return gm, gs
