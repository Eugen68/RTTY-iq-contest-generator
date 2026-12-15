#!/usr/bin/env python3
"""
Generator fișier IQ (WAV stereo I/Q) cu un concurs RTTY simulat + ground truth.

Toată logica este în pachetul `rtty_contest/`; parametrii sunt în `rtty_contest/config.py` (clasa Config).
Exemple:
    python generate_rtty_contest.py --minutes 60 --seed 1 -o out
    python -m rtty_contest --help

Din Python:
    from rtty_contest import Config, generate
    result = generate(Config(duration_min=10, seed=1), out_dir="out")
"""
from rtty_contest.cli import main

if __name__ == "__main__":
    main()
