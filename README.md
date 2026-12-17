# RTTY IQ Contest Generator

Generates a synthetic **RTTY contest as a complex IQ recording** (stereo 16-bit WAV, I = left, Q = right)
together with an exact **ground truth** (JSON + human-readable TXT) — every transmission, its frequency,
timing, SNR and the exact text sent. Intended for developing and benchmarking multi-channel RTTY
decoders / skimmers.

## Features

- **Realistic contest structure** — stations hold a frequency (RUN) and work S&P callers:
  `CQ → call → exchange → exchange → TU QRZ?`, unanswered CQs, direct callers after `TU`,
  per-station serial numbers and per-station message "macros".
- **What makes real contests hard**: **pile-ups** (2–3 stations calling at once, slightly off
  frequency and staggered), **off-frequency callers**, **repeats** (`AGN?` / partial call `YO3?`,
  `NR?` and the exchange repeated) and **miscopied callsigns** that the caller corrects.
- **Two exchange formats**: serial number (`599 012 012`, like CQ WPX RTTY) or CQ zone
  (`599 14 14`, like CQ WW RTTY).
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

On **Windows**, download the ZIP from the
[latest release](https://github.com/Eugen68/RTTY-iq-contest-generator/releases/latest), extract it and
double-click `run_generator.bat`. It needs Python 3.9+ from
[python.org](https://www.python.org/downloads/) (tick *Add python.exe to PATH*). On the first run it creates
a local `.venv` and installs numpy and scipy there; then it asks for the duration, number of stations,
exchange and seed, writes the files to `out\` and opens that folder. Arguments given on the command line
are passed straight to the generator (`run_generator.bat --minutes 10 --seed 1 --simple -o out`). In PowerShell,
write `.\run_generator.bat ...`: PowerShell does not run programs from the current folder without `.\`.

From Python:

```python
from rtty_contest import Config, generate

result = generate(Config(duration_min=10, seed=1, exchange="cqzone", p_pileup=0.4), out_dir="out")
print(result.wav, result.ground_truth["stats"])
```

Output (in `out/`):

| File | Content |
|------|---------|
| `rtty_contest_100st_60min_6400sps_14085000Hz_seed1_iq.wav` | IQ recording, 6400 S/s, stereo int16 (≈ 88 MB / hour), RF centre 14 085 kHz |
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
--sample-rate HZ      IQ sample rate (default 6400; RttyDecoder Skimmer needs a multiple of 3200)
--center-khz KHZ      RF frequency at the centre of the IQ band (default 14085, inside the 20 m RTTY segment)
--start-utc TIME      start time written in the WAV header (default 2026-02-14T00:00:00)
--seed N              seed for reproducibility (default: random, printed and saved)
--scp FILE            callsign file (default MASTER.SCP, also searched in the project folder); 'none' = synthetic
--snr-min / --snr-max station SNR range in dB / 2500 Hz (default -3 .. 22)
--no-qrn --no-cw --no-fading --no-drift   switch individual impairments off
--no-usos             transmitter resends FIGS after a space (decoder must have USOS off)
--exchange MODE       'serial' (599 + serial number, default) or 'cqzone' (599 + CQ zone)
--no-pileups          one caller at a time
--no-repeats          no AGN? / NR? / callsign corrections
--simple              plain QSOs as in version 0.2 (no pile-ups, repeats or off-frequency callers);
                      for the same seed the output is identical to version 0.2
--dx-split            add a DX station working split for the whole contest (see "DX in split" below)
--dx-call CALL        the DX callsign (default: the strongest station)
--dx-up MIN-MAX       where the DX listens, kHz above its own frequency (default 1-4)
--dx-pattern P        how the listening frequency moves: fixed, step_up, step_down, zigzag, random
                      (default) or mixed (a different pattern every 5 minutes)
--dx-step HZ          step for step_up / step_down / zigzag (default 300)
--dx-offset HZ        DX frequency from the IQ centre (default: the UP window centred in the band)
-o, --out-dir DIR     output directory
```

`python -m rtty_contest` accepts the same options.

Arguments are validated before anything is generated. A standard WAV file is limited to 4 GiB,
i.e. about 46 hours at 6400 S/s (the limit is printed for other sample rates).

All parameters (shift, baud rate, timing of overs, spacing rules, fading depth, probabilities of
pile-ups and repeats, CW rate, ...) are fields of the `Config` class in `rtty_contest/config.py`,
with their defaults and a short description; the JSON stores all of them under `parameters`.

## QSO structure

Every QSO follows this sequence; the optional steps (in brackets) happen with the probabilities
set in `Config`:

| Step | Role in the ground truth | Example |
|------|--------------------------|---------|
| CQ (or the previous `TU QRZ?`) | `run_cq` | `CQ TEST YO3ABC YO3ABC CQ` |
| Call — in a pile-up several stations call, one is answered | `caller_call`, `pileup_call` | `DL1XYZ DL1XYZ` |
| [Runner did not copy the call] | `run_agn`, `caller_repeat` | `DL1?` → `DL1XYZ DL1XYZ` |
| [Runner miscopied the call] | `run_exch`, `caller_correction` | `DL1XYS 599 012 012` → `DL1XYZ DL1XYZ` |
| Runner's exchange | `run_exch` | `DL1XYZ 599 012 012` |
| [Caller did not copy the number] | `caller_agn`, `run_nr_repeat` | `NR?` → `012 012` |
| Caller's exchange | `caller_exch` | `TU 599 034 034` |
| End of QSO | `run_tu` | `TU YO3ABC QRZ?` |

The default probabilities give, per hour, roughly 420 pile-ups, 110 off-frequency callers, 120 `AGN?`,
100 `NR?` and 60 corrected callsigns among ~1,600 QSOs.

## DX in split

`--dx-split` adds one DX station that works split from start to end, like a rare DX in a pile-up.
It is meant for testing a skimmer's pile-up mode: find where the DX is listening from the callers'
`599` and follow it.

- The DX transmits on its own frequency: `CQ 3Y0K 3Y0K UP 1-4`, `DL1XYZ 599 012`, `TU UP 1-4`.
- The callers wait in a pile spread over the UP window, each on its own frequency, and call again
  after every QSO until they are worked or give up (after 6 calls). A worked station does not call again.
- The DX works a caller within ±120 Hz of where it listens; that caller answers `TU 599 034 034`
  from **its** frequency. If nobody is there, a station that found the listening frequency calls there.
- The listening frequency follows `--dx-pattern`: `fixed` (the CQ says `UP 2`), `step_up` /
  `step_down` (one `--dx-step` per QSO, back to the other end of the window), `zigzag`, `random`,
  or `mixed`. After a QSO the DX sometimes listens on the same frequency once more.
- Other RUN stations stay out of the DX window. The DX and the window must fit in the IQ band:
  UP 1-4 fits in 6400 S/s; a wider window needs a higher `--sample-rate`.
- The file names end in `_dxsplit`.

```
python generate_rtty_contest.py --minutes 30 --sample-rate 48000 --dx-split --dx-call 3Y0K --dx-pattern step_up
```

The ground truth has a `dx_split` block (callsign, frequency, Mark on RF, UP window, pattern) and every
QSO of the DX has a `split` entry: `listen_offset_hz` / `listen_rf_khz` / `listen_mark_rf_khz` (where
the DX listened), `pattern` (the one in use) and `callers[]` (callsign, offset, Mark on RF, `worked`).
The TXT report lists them in a `DX IN SPLIT` table.

With `--exchange cqzone` only callsigns whose CQ zone is unambiguous are used
(`rtty_contest/cqzones.py`, about 93 % of `MASTER.SCP`; e.g. UA9/UA0, China and calls with `/`
are skipped rather than given a guessed zone). Zones in the USA and Canada follow the call district.

## Code layout

| Module | Content |
|--------|---------|
| `rtty_contest/config.py` | `Config`: all parameters, validation |
| `rtty_contest/planner.py` | RUN sessions, QSO sequences, pile-ups, serial numbers / zones, CW events |
| `rtty_contest/synth.py` | RTTY / CW / noise / QRN synthesis, WAV writer |
| `rtty_contest/ita2.py`, `morse.py` | Baudot ITA2 and Morse encoding |
| `rtty_contest/callsigns.py`, `cqzones.py` | callsign source (`MASTER.SCP` or synthetic), CQ zones |
| `rtty_contest/report.py` | ground truth JSON and TXT |
| `tools/score_skimmer.py` | scores an RttyDecoder Skimmer journal against the ground truth |
| `rtty_contest/generator.py`, `cli.py` | `generate(cfg, out_dir)` and the command line |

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

- `seed`, `sample_rate_hz`, `duration_sec`, `config` (main signal settings for a decoder),
  `parameters` (every `Config` field)
- `callsign_source` — callsign file name, SCP release and SHA-256 (the seed reproduces a file only
  with the same `MASTER.SCP`), `generator` — generator and numpy versions
- `stats` — stations heard, RUN sessions, QSOs, transmissions, average/peak concurrency, clipping,
  `qso_events` (number of pile-ups, repeats, corrections, off-frequency callers)
- `stations_summary[]` — callsign, base SNR, RUN sessions, QSOs as runner / caller, first/last heard
  (and `cq_zone` with `--exchange cqzone`)
- `rf_center_hz`, `start_utc` — RF centre and start time (also in the WAV `auxi` chunk)
- `run_sessions[]` — callsign, start/end, centre frequency, `mark_rf_khz`, drift, SNR
- `qsos[]` — runner, caller, start/end, frequency, caller offset, exchanges sent by both sides
  (serial numbers increase in time for every station), `events` (`pileup`, `off_frequency`,
  `call_agn`, `wrong_call`, `nr_agn`, `dx_split`) and `pileup_callers` (the stations that were not
  answered); QSOs of the DX in split also have `split` (see "DX in split")
- `dx_split` — the DX in split, or `null` without `--dx-split`
- `transmissions[]` — **one entry per over**: callsign, role (see the table above), QSO and pile-up id,
  start/end (s, ms resolution), centre/mark/space frequency, `mark_rf_khz` (the Mark on RF, as a radio
  shows it in RTTY-L), drift, SNR, text
- `cw_qrm_events[]` — start/end, frequency, WPM, SNR, text

Frequencies `*_hz` are offsets in Hz from the centre of the IQ band (−fs/2 … +fs/2); on RF they are
`rf_center_hz` + offset. The TXT report shows the RF Mark in kHz next to every QSO and transmission.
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

Reference results (300 random transmissions, 10 min, seed 7, default realism settings):

| Conditions | Exact | CER |
|------------|-------|-----|
| Clean (no QRN/CW/fading, SNR 15–22 dB), isolated signals | 100 % | 0.00 % |
| Clean, all signals (close neighbours, pile-ups) | 87 % | 9.9 % |
| Default conditions, SNR > 10 dB | 90 % | 5.0 % |
| Default conditions, all signals (−3 … 22 dB) | 58 % | 21 % |

Results vary from file to file (fading, neighbours, pile-ups). A good skimmer should beat the
default-condition rows; the first row confirms the encoding is correct. Pile-up calls overlap on the
same frequency on purpose, so a single-channel decoder cannot copy all of them.

`tools/check_ground_truth.py` checks the scheduling rules of a ground truth file (no station on air
twice at once, serial numbers increasing in time / constant CQ zone, no overlap on a RUN frequency
except the calls of one pile-up, one answered caller per pile-up, minimum tone spacing, everything
inside the file and the band, exchange text matches the QSO log):

```bash
python tools/check_ground_truth.py out/*_ground_truth.json
```

## RttyDecoder Skimmer

The WAV carries the RF centre the way HDSDR / SDRuno recordings do (an `auxi` chunk, and
`_14085000Hz` in the file name), so [RttyDecoder](https://github.com/Eugen68/RttyDecoder)'s skimmer
places the stations on their real frequencies: **Source > WAV IQ file**, then **START**. The default
centre keeps every station inside the 20 m RTTY segment, so *RTTY segments only* can stay on.
The skimmer does not search the outer 3 % of the IQ band at each end or within 12 Hz of the centre;
the score below leaves those stations out.

With the station journal on, the skimmer writes `Documents\RttyDecoder\Jurnal\Skimmer_*.txt`.
`tools/score_skimmer.py` compares it with the ground truth:

```bash
python tools/score_skimmer.py out/*_ground_truth.json Skimmer_20261215_101500Z.txt -v
```

- **RUN sessions** identified with the right callsign (overall and per SNR range), only detected,
  or missed, and the time from the first CQ to the callsign;
- **reported callsigns**: the RUN station of that frequency, a caller on it, a real station heard
  elsewhere / at another time, or a callsign that is not in the file at all (a decoding error);
- the **Mark error** in Hz (a systematic offset points to a swapped spectrum or a reported Space);
- **pairs** confirmed as RTTY where no RTTY signal was on the air, and pairs rejected (CW).

`-v` lists every wrong callsign and every missed RUN session with what the journal said there.

## FTDX10 simulator (Windows)

[`simulator/`](simulator/README.md) holds a Windows program that plays the IQ WAV as a live radio:
- IQ on a virtual audio cable for the skimmer;
- receiver audio (SSB on the VFO, Mark at 2125 Hz in RTTY-L) on a second cable;
- an FTDX10 CAT port on a virtual COM pair.

RttyDecoder then runs exactly as with the radio and the RSP1A: rig, skimmer, click-to-QSY and
decoder. Releases attach it as a single exe (`Ftdx10Sim-<version>-win-x64.zip`). Use
`score_skimmer.py --sim-log` to score a journal recorded from the cable.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite (≈ 30 s, 97 tests) covers ITA2 encoding round-trips with and without USOS, the scheduling
rules, exact decoding of isolated signals from the WAV, reproducibility of a seed, argument validation,
SNR calibration, the QSO sequences with pile-ups / repeats / corrections, the CQ zone table and the
Python API. It runs on every push via GitHub Actions (Python 3.12 and the latest 3.x).

## Callsign list

`MASTER.SCP` is the Super Check Partial database (<https://www.supercheckpartial.com>).
Replace it with a newer release at any time; lines starting with `#` or `!!` are ignored.
