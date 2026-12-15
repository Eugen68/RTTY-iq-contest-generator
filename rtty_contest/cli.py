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
    p.add_argument("--sample-rate", type=int, default=d.sample_rate, help="rata de esantionare IQ (Hz)")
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
        callsign_file=None if str(args.scp).lower() == "none" else args.scp,
        snr_db_range=(args.snr_min, args.snr_max),
    )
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
