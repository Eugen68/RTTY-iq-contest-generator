"""Sinteza semnalelor (RTTY, CW, zgomot, QRN) și scrierea fișierului IQ WAV."""
import struct
from datetime import datetime, timedelta

import numpy as np
from scipy.signal import butter, lfilter

from .dsp import levels_to_samples, ramp_envelope, smooth_edge, tone_gains


def synth_rtty(cfg, ov, rng):
    n = ov["end_sample"] - ov["start_sample"]
    spb = cfg.samples_per_bit
    lvl = levels_to_samples(ov["_levels"], ov["_durs"], spb, n)
    if cfg.shaping_fraction > 0:
        lvl = smooth_edge(lvl, spb * cfg.shaping_fraction)
    idx = np.arange(n)
    center = ov["center_freq_hz"] + ov["drift_hz"] * idx / max(n - 1, 1)
    inst_freq = center - cfg.shift_hz / 2.0 + lvl * cfg.shift_hz          # mark = frecvența mai mare
    phase = rng.uniform(0, 2 * np.pi) + 2 * np.pi * np.cumsum(inst_freq) / cfg.sample_rate
    t_abs = (ov["start_sample"] + idx) / cfg.sample_rate
    gm, gs = tone_gains(ov["_station"]["fading"], t_abs)
    amp = ov["amplitude"] * (lvl * gm + (1.0 - lvl) * gs) * ramp_envelope(n, int(cfg.sample_rate * 0.01))
    return (amp * np.exp(1j * phase)).astype(np.complex64)


def synth_cw(cfg, ev, rng):
    n = ev["end_sample"] - ev["start_sample"]
    key = levels_to_samples(ev["_levels"], ev["_durs"], ev["_unit"] * cfg.sample_rate, n)
    key = smooth_edge(key, cfg.sample_rate * 0.005)        # fronturi de ~5 ms, fără click-uri
    t = np.arange(n) / cfg.sample_rate
    phase = rng.uniform(0, 2 * np.pi) + 2 * np.pi * ev["freq_hz"] * t
    return (ev["amplitude"] * key * np.exp(1j * phase)).astype(np.complex64)


def noise_and_qrn(cfg, chunk_samples, rng):
    iq = (rng.normal(0, cfg.noise_level, chunk_samples) +
          1j * rng.normal(0, cfg.noise_level, chunk_samples)).astype(np.complex64)

    if cfg.qrn_intensity > 0:
        fs = cfg.sample_rate
        num_crashes = int(rng.integers(40, 110) * chunk_samples / (60 * fs))
        qrn = np.zeros(chunk_samples, dtype=np.complex64)
        for _ in range(num_crashes):
            b_len = int(rng.integers(int(fs * 0.005), int(fs * 0.035)))
            s_idx = int(rng.integers(0, chunk_samples - b_len))
            env = np.exp(-5.0 * np.linspace(0, 1, b_len)) * rng.uniform(0.25, 1.0) * cfg.qrn_intensity
            qrn[s_idx:s_idx + b_len] += (rng.normal(0, 1, b_len) + 1j * rng.normal(0, 1, b_len)) * env
        b, a = butter(2, 0.85)
        iq += (lfilter(b, a, np.real(qrn)) + 1j * lfilter(b, a, np.imag(qrn))).astype(np.complex64)

    return iq


def _systemtime(t):
    """SYSTEMTIME din Windows: an, lună, ziua săptămânii (0 = duminică), zi, oră, minut, secundă, ms."""
    return struct.pack('<8H', t.year, t.month, (t.weekday() + 1) % 7, t.day, t.hour, t.minute, t.second,
                       t.microsecond // 1000)


def auxi_chunk(sample_rate, center_hz, start, stop):
    """
    Chunk-ul "auxi" al înregistrărilor IQ (SpectraVue / HDSDR / SDRuno / RttyDecoder Skimmer): ora de start și
    de stop, apoi frecvența centrală, rata, IF, lățimea de bandă, offset IQ și 4 câmpuri nefolosite (68 de octeți).
    """
    body = (_systemtime(start) + _systemtime(stop)
            + struct.pack('<5I', int(center_hz), sample_rate, 0, sample_rate, 0) + bytes(16))
    return b'auxi' + struct.pack('<I', len(body)) + body


def write_wav_header(f, sample_rate, total_samples, center_hz=0, start=None, stop=None):
    num_channels = 2
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * (bits_per_sample // 8)
    block_align = num_channels * (bits_per_sample // 8)
    data_size = total_samples * block_align
    if start is None:
        start = datetime(2000, 1, 1)
    auxi = auxi_chunk(sample_rate, center_hz, start, stop or start)
    riff_size = 36 + len(auxi) + data_size

    f.write(b'RIFF')
    f.write(struct.pack('<I', riff_size))
    f.write(b'WAVE')
    f.write(b'fmt ')
    f.write(struct.pack('<IHHIIHH', 16, 1, num_channels, sample_rate, byte_rate, block_align, bits_per_sample))
    f.write(auxi)
    f.write(b'data')
    f.write(struct.pack('<I', data_size))


def mix_and_write(cfg, wav_filename, signals, rng, log=print):
    """
    Mixare pe blocuri de 1 minut; semnalele se generează doar când apar și se eliberează după.
    Întoarce numărul de eșantioane limitate (clip).
    """
    total_samples = cfg.total_samples
    chunk_samples = 60 * cfg.sample_rate
    signals = sorted(signals, key=lambda s: s["start_sample"])
    ptr, active = 0, []
    clipped = 0
    n_chunks = int(np.ceil(total_samples / chunk_samples))

    with open(wav_filename, "wb") as f:
        start = datetime.fromisoformat(cfg.start_utc)
        write_wav_header(f, cfg.sample_rate, total_samples, cfg.center_freq_hz,
                         start, start + timedelta(seconds=cfg.duration_sec))
        for ci in range(n_chunks):
            c0 = ci * chunk_samples
            c1 = min(c0 + chunk_samples, total_samples)
            iq = noise_and_qrn(cfg, c1 - c0, rng)

            while ptr < len(signals) and signals[ptr]["start_sample"] < c1:
                s = signals[ptr]
                s["_iq"] = synth_rtty(cfg, s, rng) if s["kind"] == "rtty" else synth_cw(cfg, s, rng)
                active.append(s)
                ptr += 1

            for s in active:
                a = max(c0, s["start_sample"])
                b = min(c1, s["end_sample"])
                if b > a:
                    iq[a - c0:b - c0] += s["_iq"][a - s["start_sample"]:b - s["start_sample"]]

            still = []
            for s in active:
                if s["end_sample"] > c1:
                    still.append(s)
                else:
                    s.pop("_iq", None)
            active = still

            I = np.real(iq) * cfg.output_gain
            Q = np.imag(iq) * cfg.output_gain
            clipped += int(np.sum(np.abs(I) > 0.99) + np.sum(np.abs(Q) > 0.99))
            iq_stereo = np.vstack((np.clip(I, -0.99, 0.99), np.clip(Q, -0.99, 0.99))).T
            f.write(np.round(iq_stereo * 32767).astype(np.int16).tobytes())

            if (ci + 1) % 10 == 0 or ci == n_chunks - 1:
                log(f"      Progres: {ci + 1}/{n_chunks} minute scrise...")
    return clipped
