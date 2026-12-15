# FTDX10 Simulator

A Windows program that plays an IQ WAV from the generator as a live receiver, so that
[RttyDecoder](https://github.com/Eugen68/RttyDecoder) can be tested end to end without a radio:

- **IQ out** on one virtual audio cable: the file, resampled to the cable's rate. I is on the left
  channel and Q on the right, as an RSP1A on the FTDX10's RF output would deliver it. The skimmer reads
  it with the *Cablu virtual / placa de sunet (IQ stereo)* source.
- **Receiver audio** on a second cable: SSB on VFO-A, demodulated from the IQ (150–3050 Hz, AGC),
  like the radio's USB AF OUT. In RTTY-L the displayed frequency is the Mark: Mark comes out at
  2125 Hz and Space at 2295 Hz, as on the radio. A QSY from the program moves the audio at once.
  The audio is silent while transmitting.
- **CAT** on a virtual COM port, answering like an FTDX10:
  - Commands: `FA`, `FB`, `MD0`, `TX`, `AI`, `ST`, `FT`, `IF`, `OI`, `ID` (0761), `PS`, `VS` and
    `SM0` (driven by the signal at the VFO).
  - With `AI1` it reports every change, including the ones made with the simulator's own controls
    (mouse wheel on the VFO, mode, TX).
  - Anything else gets `?;`.
- **A play log** `Sim_<wav>_<UTC>.txt` next to the WAV. It records the UTC time of each play, pause,
  seek and QSY, so `tools/score_skimmer.py --sim-log` can score a skimmer journal recorded from the cable.

The program is a single exe and does not need .NET installed. It is attached to each release as
`Ftdx10Sim-<version>-win-x64.zip`.

## What you need

| | |
|---|---|
| 2 virtual audio cables | **VB-Audio VB-Cable A+B** (or *Virtual Audio Cable* with 2 lines). One carries IQ, the other carries receiver audio. |
| 1 virtual COM pair | **VSPE** (Virtual Serial Ports Emulator, *Pair* device) or com0com, e.g. `COM10 <-> COM11`. |

In Windows *Sound settings*, set **both sides** of each cable (*Playback* `CABLE-A Input` and
*Recording* `CABLE-A Output`, and the same for B) to the **same rate**, 48000 Hz, under
*Properties > Advanced*. The skimmer needs a rate that is a multiple of 3200 (48000 is one).
The simulator converts the file's 6400 S/s itself.

## Setup

**Ftdx10Sim**

1. Click **Deschide WAV...** and choose the generator's `*_iq.wav`. The RF centre is read from the
   file (`auxi` chunk or `_14085000Hz` in the name).
2. Set **IQ (pentru skimmer)** to `CABLE-A Input` and **Receptor (audio RX)** to `CABLE-B Input`.
3. Set **Port CAT** to `COM10` at 38400 Bd, then click **Conecteaza**.
4. Click **▶ Porneste**. Pause, stop, the position slider and *Repeta* (loop) work as in a player.

**RttyDecoder**

- *Statia* (rig): **Direct pe portul serial (CAT Yaesu)**, `COM11`, 38400 Bd.
  - PTT by CAT (`TX1;`) mutes the receiver audio.
  - PTT on RTS/DTR is seen by the simulator only when **PTT pe RTS/DTR** is ticked. Leave it off if
    the program keys FSK on that port.
- *Skimmer > SDR*:
  - Source: **Cablu virtual / placa de sunet (IQ stereo)**, input `CABLE-A Output`.
  - **Centru fara statie (kHz)**: the file's centre, e.g. `14085`.
  - **Receptorul dupa VFO** stays off: a cable cannot be retuned.
- Main decoder audio input: `CABLE-B Output`.

Click on a station in the skimmer. The program sends `FA...;`, the simulator's VFO moves, and the
decoder hears that station on `CABLE-B`.

## Scoring a run from the cable

A WAV opened directly in the skimmer is journalled with the file position. From the cable, the
skimmer only knows the time since it was started, so give the score the simulator's log too:

```bash
python tools/score_skimmer.py out/rtty_contest_..._ground_truth.json Skimmer_20261215_102601Z.txt --sim-log out/Sim_rtty_contest_..._20261215_102605Z.txt -v
```

Every journal line is placed in the file by its real time. Pauses and seeks are taken into account.
Lines written before **▶ Porneste** are dropped.

## Controls

- **VFO-A**:
  - Mouse wheel: 10 Hz; with Shift: 100 Hz; with Ctrl: 1 kHz.
  - Double-click: type a new frequency.
  - The line under the S-meter warns when the VFO is outside the IQ band.
- **TX** indicator: click to toggle transmit, like MOX.
- **Castig (dB)** and **I/Q inversat** act on the IQ output only.
- **Zgomot in jur** (on by default) fills the part of the cable band outside the file with white noise at
  the file's own noise level, measured when the file is loaded, as an SDR would. Without it the skimmer sees
  silence around a 12.8 kHz file on a 48 kHz cable, scales its display to that silence, and the file's
  ordinary noise looks like a saturated block.
- **Ton Mark (Hz)**: 2125 by default. Use 1275 or 1615 if the decoder expects those.
- **Trafic CAT**: every command with its reply.
  - *Ascunde citirile* hides the polling (`FA;`, `SM0;` ...), so only changes and errors remain.
- **Audio gaps**: the outputs keep 200 ms in reserve and their threads run as MMCSS *Pro Audio*, with Windows
  background throttling turned off for the simulator. If an output thread still stalls past its reserve (silence
  goes out on the cable), or a read fails, the status line says so with the time and a count, and the play log gets
  a `GLITCH` line.
- Settings are kept in `%APPDATA%\YO9VA\Ftdx10Sim\settings.json`.

## Build

```bash
dotnet test simulator/tests/Ftdx10Sim.Tests
```

```bash
dotnet publish simulator/src/Ftdx10Sim -c Release -r win-x64 -o publish
```

The core (`Ftdx10Sim.Core`) has no Windows code and its tests run on Linux. They cover:
- the CAT protocol: the HamRig connect sequence, AI, malformed commands;
- the IQ resampler: images below −80 dB, also next to the band edge;
- the noise fill: same level as the file's noise, nothing added inside the file's band;
- the receiver: RTTY-L/U, USB/LSB, CW pitch, sideband rejection, QSY, mute on TX, S-meter;
- the player clock: pause, seek, end and loop;
- WAV `auxi` parsing and the play log.

The app (`Ftdx10Sim`, WPF, NAudio WASAPI shared and System.IO.Ports) builds on any OS with
`EnableWindowsTargeting` but runs on Windows only. CI tests the core and publishes the exe on
`windows-latest`.
