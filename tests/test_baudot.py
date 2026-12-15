"""Teste pentru codarea ITA2: text -> coduri -> text, cu și fără USOS."""
import numpy as np
import pytest

from rtty_contest import ita2
from rtty_contest.config import Config
from verify_decode import FIGS, FIGS_SHIFT, LTRS, LTRS_SHIFT


def decode_codes(codes, usos):
    out, mode = [], "L"
    for c in codes:
        if c == LTRS_SHIFT:
            mode = "L"
        elif c == FIGS_SHIFT:
            mode = "F"
        else:
            ch = (LTRS if mode == "L" else FIGS)[c]
            out.append(ch)
            if ch == " " and usos:
                mode = "L"
    return "".join(out)


TEXTS = [
    "CQ TEST DE YO3ABC YO3ABC K",
    "4X1AB 599 001 001",
    "TU 599 123 123 DL1ABC",
    "I/DL3NC GM0FRT/P QRZ?",
    "9A2AA S57M 599 1001 1001",
    "\r\nTU YO9FLD QRZ? ",
]


@pytest.mark.parametrize("usos", [True, False])
@pytest.mark.parametrize("text", TEXTS)
def test_roundtrip(text, usos):
    codes = ita2.text_to_codes(text, usos)
    assert codes[0] == LTRS_SHIFT
    assert decode_codes(codes, usos) == text


@pytest.mark.parametrize("usos", [True, False])
def test_roundtrip_random(usos):
    rng = np.random.default_rng(0)
    alphabet = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?- ")
    for _ in range(300):
        text = "".join(rng.choice(alphabet, size=int(rng.integers(1, 40))))
        assert decode_codes(ita2.text_to_codes(text, usos), usos) == text


def test_usos_shift_rules():
    sp, five, d = ita2.LETTERS[" "], ita2.FIGURES["5"], ita2.LETTERS["D"]
    # cu USOS, după spațiu receptorul revine singur la LTRS: emițătorul NU mai trimite LTRS...
    assert ita2.text_to_codes("5 D", True) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, d]
    assert ita2.text_to_codes("5 D", False) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, LTRS_SHIFT, d]
    # ...dar trebuie să retrimită FIGS pentru cifrele de după spațiu
    assert ita2.text_to_codes("5 5", True) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, FIGS_SHIFT, five]
    assert ita2.text_to_codes("5 5", False) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, five]



def test_character_framing():
    stop = Config().stop_bits
    levels, durs = ita2.build_rtty_levels([0b00001], lead_bits=2.0, tail_bits=1.0, stop_bits=stop)
    # preambul mark, start (space), 5 biți LSB primul, stop 1.5, coadă mark
    assert list(levels) == [1, 0, 1, 0, 0, 0, 0, 1, 1]
    assert list(durs) == [2.0, 1, 1, 1, 1, 1, 1, stop, 1.0]
