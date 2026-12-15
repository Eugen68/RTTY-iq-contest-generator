#!/usr/bin/env python3
"""
Decodor RTTY simplu și independent de generator, pentru verificarea fișierelor IQ produse.

Pentru fiecare emisie din ground truth: filtre potrivite pe Mark și pe Space (integrare pe un bit),
detecție de bit de start, eșantionare la mijlocul bitului, decodare ITA2 cu USOS.
Compară textul decodat cu cel din ground truth și raportează potrivirile exacte și CER.

Exemplu:
    python tools/verify_decode.py out/rtty_contest_..._iq.wav out/rtty_contest_..._ground_truth.json \
        --min-snr 10 --count 200 --isolated
"""
import argparse
import json
import wave

import numpy as np

LTRS = {0b00011: 'A', 0b11001: 'B', 0b01110: 'C', 0b01001: 'D', 0b00001: 'E', 0b01101: 'F', 0b11010: 'G',
        0b10100: 'H', 0b00110: 'I', 0b01011: 'J', 0b01111: 'K', 0b10010: 'L', 0b11100: 'M', 0b01100: 'N',
        0b11000: 'O', 0b10110: 'P', 0b10111: 'Q', 0b01010: 'R', 0b00101: 'S', 0b10000: 'T', 0b00111: 'U',
        0b11110: 'V', 0b10011: 'W', 0b11101: 'X', 0b10101: 'Y', 0b10001: 'Z',
        0b00100: ' ', 0b01000: '\r', 0b00010: '\n'}
FIGS = {0b00011: '-', 0b11001: '?', 0b01110: ':', 0b01001: '$', 0b00001: '3', 0b01101: '!', 0b11010: '&',
        0b10100: '#', 0b00110: '8', 0b01011: "'", 0b01111: '(', 0b10010: ')', 0b11100: '.', 0b01100: ',',
        0b11000: '9', 0b10110: '0', 0b10111: '1', 0b01010: '4', 0b10000: '5', 0b00111: '7', 0b11110: ';',
        0b10011: '2', 0b11101: '/', 0b10101: '6', 0b10001: '"',
        0b00100: ' ', 0b01000: '\r', 0b00010: '\n'}
LTRS_SHIFT, FIGS_SHIFT = 0b11111, 0b11011


def load_iq(path):
    with wave.open(path) as w:
        if w.getnchannels() != 2 or w.getsampwidth() != 2:
            raise ValueError("se asteapta WAV stereo 16 bit (I = stanga, Q = dreapta)")
        fs = w.getframerate()
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2) / 32767.0
    return fs, raw[:, 0] + 1j * raw[:, 1]


def decode_tx(iq, fs, tx, baud, stop_bits, usos=True):
    pad = int(0.05 * fs)
    s0 = max(0, int(tx["start_sec"] * fs) - pad)
    s1 = min(len(iq), int(tx["end_sec"] * fs) + pad)
    x = iq[s0:s1]
    t = np.arange(len(x)) / fs
    spb = fs / baud
    k = np.ones(int(spb)) / int(spb)
    # Frecvențele de la începutul emisiei + drift liniar
    drift = tx.get("drift_hz", 0.0) * np.clip((np.arange(len(x)) - (int(tx["start_sec"] * fs) - s0)) /
                                             max(1, (tx["end_sec"] - tx["start_sec"]) * fs), 0, 1)
    ph_m = 2 * np.pi * np.cumsum(tx["mark_freq_hz"] + drift) / fs
    ph_s = 2 * np.pi * np.cumsum(tx["space_freq_hz"] + drift) / fs
    em = np.abs(np.convolve(x * np.exp(-1j * ph_m), k, "same"))
    es = np.abs(np.convolve(x * np.exp(-1j * ph_s), k, "same"))
    d = em - es  # > 0 = mark

    out, mode = [], "L"
    guard = max(2, int(spb / 7))  # mark stabil înainte de front (filtrează pocniturile de zgomot)
    i = max(guard, int(tx["start_sec"] * fs) - s0 + int(0.02 * fs))  # de la începutul emisiei, după rampa de 10 ms
    char_len = (6 + stop_bits) * spb
    while i < len(d) - int(char_len):
        # front mark -> space după un mark stabil = posibil bit de start
        if d[i] < 0 and np.all(d[i - guard:i] > 0):
            c = i + spb / 2
            if d[int(c)] < 0:
                bits = [1 if d[int(c + (b + 1) * spb)] > 0 else 0 for b in range(5)]
                code = sum(b << n for n, b in enumerate(bits))
                if code == LTRS_SHIFT:
                    mode = "L"
                elif code == FIGS_SHIFT:
                    mode = "F"
                else:
                    ch = (LTRS if mode == "L" else FIGS).get(code, "")
                    out.append(ch)
                    if ch == " " and usos:
                        mode = "L"
                i = int(c + 5.5 * spb)  # sărim până în bitul de stop
                continue
        i += 1
    return " ".join("".join(out).split())


def cer(ref, hyp):
    """Character error rate (distanța Levenshtein / lungimea referinței)."""
    prev = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        cur = [i]
        for j, hc in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / max(1, len(ref))


def isolated(tx, all_tx, min_dist_hz):
    tones = (tx["mark_freq_hz"], tx["space_freq_hz"])
    for o in all_tx:
        if o is tx or o["end_sec"] <= tx["start_sec"] or o["start_sec"] >= tx["end_sec"]:
            continue
        if min(abs(a - b) for a in tones for b in (o["mark_freq_hz"], o["space_freq_hz"])) < min_dist_hz:
            return False
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("wav")
    p.add_argument("ground_truth")
    p.add_argument("--min-snr", type=float, default=-100.0, help="doar emisiile cu SNR peste aceasta valoare")
    p.add_argument("--count", type=int, default=200, help="cate emisii sa fie testate (esantion aleator)")
    p.add_argument("--isolated", action="store_true", help="doar emisiile fara vecini apropiati in frecventa")
    p.add_argument("--isolation-hz", type=float, default=120.0, help="distanta minima intre tonuri pentru --isolated")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("-v", "--verbose", action="store_true", help="afiseaza toate diferentele")
    args = p.parse_args()

    gt = json.load(open(args.ground_truth, encoding="utf-8"))
    cfg = gt["config"]
    fs, iq = load_iq(args.wav)
    if fs != gt["sample_rate_hz"]:
        raise SystemExit(f"rata de esantionare WAV ({fs}) difera de cea din ground truth ({gt['sample_rate_hz']})")

    txs = [t for t in gt["transmissions"] if t["snr_db"] > args.min_snr]
    if args.isolated:
        txs = [t for t in txs if isolated(t, gt["transmissions"], args.isolation_hz)]
    rng = np.random.default_rng(args.seed)
    sel = [txs[j] for j in rng.choice(len(txs), size=min(args.count, len(txs)), replace=False)]

    exact, cers, shown = 0, [], 0
    for tx in sel:
        got = decode_tx(iq, fs, tx, cfg["baud_rate"], cfg["stop_bits"], cfg["usos_tx"])
        e = cer(tx["text"], got)
        cers.append(e)
        if got == tx["text"]:
            exact += 1
        elif args.verbose or shown < 10:
            shown += 1
            print(f"  TX {tx['tx_id']:>5}  SNR {tx['snr_db']:+5.1f}  CER {e:5.1%}  "
                  f"asteptat: {tx['text']!r}  decodat: {got!r}")

    filt = f"SNR > {args.min_snr:g} dB" + (", izolate" if args.isolated else "")
    print(f"Testate: {len(sel)} ({filt}) | potriviri exacte: {exact}/{len(sel)} "
          f"({exact / max(1, len(sel)):.1%}) | CER mediu: {np.mean(cers) if cers else 0:.2%}")


if __name__ == "__main__":
    main()
