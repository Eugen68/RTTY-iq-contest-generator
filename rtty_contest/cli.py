"""Interfața de linie de comandă."""
import argparse

from .config import DX_PATTERNS, Config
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
    g = p.add_argument_group("DX in split (pile-up UP)")
    g.add_argument("--dx-split", action="store_true",
                   help="o statie DX lucreaza split tot concursul: emite pe frecventa ei si asculta UP, "
                        "apelantii cheama imprastiati deasupra ei (DX-ul si zona UP trebuie sa incapa in banda IQ)")
    g.add_argument("--dx-call", default=None, help="indicativul DX-ului (implicit: cea mai puternica statie)")
    g.add_argument("--dx-up", default=f"{d.dx_up_khz[0]:g}-{d.dx_up_khz[1]:g}", metavar="MIN-MAX",
                   help="zona in care asculta DX-ul, kHz deasupra lui (implicit %(default)s)")
    g.add_argument("--dx-pattern", choices=list(DX_PATTERNS), default=d.dx_pattern,
                   help="cum se muta frecventa ascultata de la un QSO la altul (implicit %(default)s; "
                        "'mixed' schimba tiparul la fiecare 5 minute)")
    g.add_argument("--dx-step", type=float, default=d.dx_step_hz,
                   help="pasul in Hz pentru step_up / step_down / zigzag (implicit %(default)s)")
    g.add_argument("--dx-offset", type=float, default=None,
                   help="frecventa DX-ului in Hz fata de centrul benzii (implicit: zona UP centrata in banda)")
    p.add_argument("-o", "--out-dir", default=".", help="directorul de iesire")
    return p


def parse_range(text):
    """ "1-4" -> (1.0, 4.0); "2" -> (2.0, 2.0); altceva -> (0, 0), respins de validare."""
    try:
        parts = [float(x) for x in str(text).replace(" ", "").split("-")]
    except ValueError:
        return (0.0, 0.0)
    if len(parts) == 1:
        return (parts[0], parts[0])
    return (parts[0], parts[1]) if len(parts) == 2 else (0.0, 0.0)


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
    if args.dx_split:
        cfg.dx_split = True
        cfg.dx_call = args.dx_call.upper() if args.dx_call else None
        cfg.dx_up_khz = parse_range(args.dx_up)
        cfg.dx_pattern = args.dx_pattern
        cfg.dx_step_hz = args.dx_step
        cfg.dx_offset_hz = args.dx_offset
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
