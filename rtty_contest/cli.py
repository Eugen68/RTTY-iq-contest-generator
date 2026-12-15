"""Interfața de linie de comandă."""
import argparse

from .config import Config
from .generator import generate


def build_parser():
    d = Config()
    p = argparse.ArgumentParser(
        prog="generate_rtty_contest.py",
        description="Generator fisier IQ (WAV stereo I/Q) cu un concurs RTTY simulat + ground truth.")
    p.add_argument("--minutes", type=int, default=d.duration_min, help="durata in minute")
    p.add_argument("--stations", type=int, default=d.stations, help="numarul de statii unice")
    p.add_argument("--max-concurrent", type=int, default=d.max_concurrent, help="max. statii RUN simultan")
    p.add_argument("--avg-concurrent", type=float, default=d.avg_concurrent, help="ocupare medie tinta (statii RUN)")
    p.add_argument("--sample-rate", type=int, default=d.sample_rate, help="rata de esantionare IQ (Hz); RttyDecoder Skimmer cere un multiplu de 3200 "
                        "(6400, 48000, 96000...)")
    p.add_argument("--center-khz", type=float, default=d.center_freq_hz / 1000,
                   help="frecventa RF din centrul benzii IQ, in kHz (scrisa in WAV, chunk 'auxi', si in nume); "
                        "implicit %(default)s, in segmentul RTTY de 20 m")
    p.add_argument("--start-utc", default=d.start_utc, help="ora de start din antetul WAV (implicit %(default)s)")
    p.add_argument("--seed", type=int, default=d.seed, help="seed pentru reproductibilitate (implicit: aleator)")
    p.add_argument("--scp", default=d.callsign_file,
                   help="fisier MASTER.SCP cu indicative (cautat si in radacina proiectului); "
                        "'none' = indicative sintetice")
    p.add_argument("--snr-min", type=float, default=d.snr_db_range[0], help="SNR minim (dB in 2500 Hz)")
    p.add_argument("--snr-max", type=float, default=d.snr_db_range[1], help="SNR maxim (dB in 2500 Hz)")
    p.add_argument("--no-qrn", action="store_true", help="fara descarcari atmosferice")
    p.add_argument("--no-cw", action="store_true", help="fara interferente CW")
    p.add_argument("--no-fading", action="store_true", help="fara QSB si fading selectiv")
    p.add_argument("--no-drift", action="store_true", help="fara drift de frecventa")
    p.add_argument("--no-usos", action="store_true",
                   help="emitatorul retrimite FIGS dupa spatiu (decodorul trebuie sa aiba USOS dezactivat)")
    p.add_argument("--exchange", choices=["serial", "cqzone"], default=d.exchange,
                   help="schimbul de concurs: 'serial' = 599 + numar (CQ WPX RTTY), "
                        "'cqzone' = 599 + zona CQ (CQ WW RTTY)")
    p.add_argument("--no-pileups", action="store_true", help="fara pile-up (cate un singur apelant)")
    p.add_argument("--no-repeats", action="store_true",
                   help="fara repetari: AGN?, NR?, indicativ copiat gresit si corectat")
    p.add_argument("--simple", action="store_true",
                   help="QSO-uri simple, ca in versiunea 0.2 (fara pile-up, repetari, apeluri off-frequency)")
    p.add_argument("-o", "--out-dir", default=".", help="directorul de iesire")
    return p


def config_from_args(args):
    cfg = Config(
        duration_min=args.minutes,
        stations=args.stations,
        max_concurrent=args.max_concurrent,
        avg_concurrent=args.avg_concurrent,
        sample_rate=args.sample_rate,
        seed=args.seed,
        center_freq_hz=int(round(args.center_khz * 1000)),
        start_utc=args.start_utc,
        callsign_file=None if str(args.scp).lower() == "none" else args.scp,
        snr_db_range=(args.snr_min, args.snr_max),
        exchange=args.exchange,
    )
    if args.simple:
        cfg.simple()
    if args.no_pileups:
        cfg.p_pileup = 0.0
    if args.no_repeats:
        cfg.p_call_agn = cfg.p_wrong_call = cfg.p_nr_agn = 0.0
    if args.no_qrn:
        cfg.qrn_intensity = 0.0
    if args.no_cw:
        cfg.cw_qrm = False
    if args.no_fading:
        cfg.qsb = False
        cfg.selective_fading = False
    if args.no_drift:
        cfg.drift = False
    if args.no_usos:
        cfg.usos = False
    return cfg


def main(argv=None):
    p = build_parser()
    args = p.parse_args(argv)
    cfg = config_from_args(args)
    for err in cfg.validate():
        p.error(err)
    try:
        generate(cfg, args.out_dir)
    except ValueError as e:
        raise SystemExit(f"EROARE: {e}")


if __name__ == "__main__":
    main()
