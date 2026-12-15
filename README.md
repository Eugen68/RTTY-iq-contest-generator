# RTTY IQ Contest Generator

Generates a synthetic **RTTY contest as a complex IQ recording** (stereo 16-bit WAV, I = left, Q = right)
together with an exact **ground truth** (JSON + human-readable TXT) — every transmission, its frequency,
timing, SNR and the exact text sent. Intended for developing and benchmarking multi-channel RTTY
decoders / skimmers.

## Features

- **Realistic contest structure** — stations hold a frequency (RUN) and work S&P callers:
  `CQ → call → exchange → exchange → TU QRZ?`, unanswered CQs, direct callers after `TU`,
  per-station serial numbers and per-station message "macros".
- **Real callsigns** picked at random from a Super Check Partial file (`MASTER.SCP`, ~50,000 calls);
  falls back to synthetic callsigns when the file is missing.
- **Busy band** — configurable average/peak number of simultaneous RUN stations, with minimum
  centre and tone spacing (including drift and caller offset).
- **Controlled SNR** per station (dB in 2500 Hz, before fading), recorded for each transmission.
- **Propagation**: slow QSB, **selective fading** (independent on mark and space), frequency drift.
- **Interference**: AWGN, atmospheric crashes (QRN) and real Morse CW signals (logged in the ground truth).
- **Proper RTTY signal**: 45.45 Bd, 170 Hz shift, 1.5 stop bits, phase-continuous FSK with
  smoothed mark/space transitions, USOS, ITA2 (US) figures.
- **Reproducible**: the seed is stored in the JSON and in the file names.
- **Low memory**: signals are synthesised only while they are on air (~200 MB RAM for 60 min).

## Quick start

```bash
pip install -r requirements.txt
python generate_rtty_contest.py --minutes 60 --seed 1 -o out
```

Output (in `out/`):

| File | Content |
|------|---------|
| `rtty_contest_100st_60min_6400hz_seed1_iq.wav` | IQ recording, 6400 S/s, stereo int16 (≈ 88 MB / hour) |
| `..._ground_truth.json` | Full ground truth (see below) |
| `..._ground_truth.txt` | QSO log, chronological list of transmissions, CW interference |

Generated files are not committed (see `.gitignore`) — they can be regenerated exactly from the seed.
Ready-made recordings are best published as **GitHub Release** assets.

## Command line

```
--minutes N           duration in minutes (default 60)
--stations N          number of unique stations (default 100)
--max-concurrent N    max simultaneous RUN stations (default 20)
--avg-concurrent X    target average of simultaneous RUN stations (default 14)
--sample-rate HZ      IQ sample rate (default 6400)
--seed N              seed for reproducibility (default: random, printed and saved)
--scp FILE            callsign file (default MASTER.SCP, also searched next to the script); 'none' = synthetic
--snr-min / --snr-max station SNR range in dB / 2500 Hz (default -3 .. 22)
--no-qrn --no-cw --no-fading --no-drift   switch individual impairments off
--no-usos             transmitter resends FIGS after a space (decoder must have USOS off)
-o, --out-dir DIR     output directory
```

Arguments are validated before anything is generated. A standard WAV file is limited to 4 GiB,
i.e. about 46 hours at 6400 S/s (the limit is printed for other sample rates).

All other parameters (shift, baud rate, timing of overs, spacing rules, fading depth, CW rate, ...)
are constants at the top of `generate_rtty_contest.py`.

## Decoder settings

| Parameter | Value |
|-----------|-------|
| Baud rate | 45.45 Bd |
| Shift | 170 Hz |
| Polarity | **mark = higher frequency** (normal, in the IQ baseband) |
| Stop bits | 1.5 |
| USOS | **on** by default (the transmitter does not resend LTRS after a space); `--no-usos` turns it off |
| Framing | each transmission is `LTRS` + `CR LF` + text + space; the ground truth `text` excludes the framing |

## Ground truth (JSON)

- `seed`, `sample_rate_hz`, `duration_sec`, `config` (all generation parameters)
- `callsign_source` — callsign file name, SCP release and SHA-256 (the seed reproduces a file only
  with the same `MASTER.SCP`), `generator` — numpy version
- `stats` — stations heard, RUN sessions, QSOs, transmissions, average/peak concurrency, clipping
- `stations_summary[]` — callsign, base SNR, RUN sessions, QSOs as runner / caller, first/last heard
- `run_sessions[]` — callsign, start/end, centre frequency, drift, SNR
- `qsos[]` — runner, caller, start/end, frequency, exchanges sent by both sides
  (serial numbers increase in time for every station)
- `transmissions[]` — **one entry per over**: callsign, role (`run_cq`, `caller_call`, `run_exch`,
  `caller_exch`, `run_tu`), start/end (s, ms resolution), centre/mark/space frequency, drift, SNR, text
- `cw_qrm_events[]` — start/end, frequency, WPM, SNR, text

Frequencies are offsets in Hz from the centre of the IQ band (−fs/2 … +fs/2).
`amplitude` values are before `output_gain`: the level in the WAV is `amplitude × output_gain`
on a −1 … 1 scale (× 32767 for int16).

## Verification

`tools/verify_decode.py` is a simple decoder, independent of the generator (mark/space matched
filters + UART + ITA2/USOS), that decodes transmissions straight from the WAV and compares them
with the ground truth (exact matches and character error rate):

```bash
python tools/verify_decode.py out/*_iq.wav out/*_ground_truth.json --min-snr 10 --count 300
python tools/verify_decode.py out/*_iq.wav out/*_ground_truth.json --isolated -v
```

Reference results (300 random transmissions):

| Conditions | Exact | CER |
|------------|-------|-----|
| Clean (no QRN/CW/fading, SNR 15–22 dB), isolated signals — 10 min, seed 7 | 100 % | 0.00 % |
| Clean, all signals (close neighbours) — 10 min, seed 7 | 87 % | 4.6 % |
| Default conditions, SNR > 10 dB — 10 min, seed 7 | 98.7 % | 0.3 % |
| Default conditions, SNR > 10 dB — 60 min, seed 1 | 91 % | 3.1 % |
| Default conditions, all signals (−3 … 22 dB) — 10 min, seed 7 | 60 % | 21 % |

Results vary from file to file (fading, neighbours). A good skimmer should beat the default-condition
rows; the first row confirms the encoding is correct.

`tools/check_ground_truth.py` checks the scheduling rules of a ground truth file (no station on air
twice at once, serial numbers increasing in time, no overlap on a RUN frequency, minimum tone spacing,
everything inside the file and the band, exchange text matches the QSO log):

```bash
python tools/check_ground_truth.py out/*_ground_truth.json
```

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite (≈ 20 s) covers ITA2 encoding round-trips with and without USOS, the scheduling rules,
exact decoding of isolated signals from the WAV, reproducibility of a seed, argument validation and
SNR calibration. It runs on every push via GitHub Actions (Python 3.12 and the latest 3.x).

## Callsign list

`MASTER.SCP` is the Super Check Partial database (<https://www.supercheckpartial.com>).
Replace it with a newer release at any time; lines starting with `#` or `!!` are ignored.
