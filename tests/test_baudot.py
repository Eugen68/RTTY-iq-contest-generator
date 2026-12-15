"""Teste pentru codarea ITA2: text -> coduri -> text, cu și fără USOS."""
import numpy as np
import pytest

import generate_rtty_contest as g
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
    codes = g.text_to_codes(text, usos=usos)
    assert codes[0] == LTRS_SHIFT
    assert decode_codes(codes, usos) == text


@pytest.mark.parametrize("usos", [True, False])
def test_roundtrip_random(usos):
    rng = np.random.default_rng(0)
    alphabet = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?- ")
    for _ in range(300):
        text = "".join(rng.choice(alphabet, size=int(rng.integers(1, 40))))
        assert decode_codes(g.text_to_codes(text, usos=usos), usos) == text


def test_usos_shift_rules():
    sp, five, d = g.LETTERS[" "], g.FIGURES["5"], g.LETTERS["D"]
    # cu USOS, după spațiu receptorul revine singur la LTRS: emițătorul NU mai trimite LTRS...
    assert g.text_to_codes("5 D", usos=True) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, d]
    assert g.text_to_codes("5 D", usos=False) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, LTRS_SHIFT, d]
    # ...dar trebuie să retrimită FIGS pentru cifrele de după spațiu
    assert g.text_to_codes("5 5", usos=True) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, FIGS_SHIFT, five]
    assert g.text_to_codes("5 5", usos=False) == [LTRS_SHIFT, FIGS_SHIFT, five, sp, five]


def test_usos_default_read_at_call_time(monkeypatch):
    text = "599 001 DE YO3ABC"
    monkeypatch.setattr(g, "USOS_TX", False)
    assert g.text_to_codes(text) == g.text_to_codes(text, usos=False)
    monkeypatch.setattr(g, "USOS_TX", True)
    assert g.text_to_codes(text) == g.text_to_codes(text, usos=True)


def test_character_framing():
    levels, durs = g.build_rtty_levels([0b00001], lead_bits=2.0, tail_bits=1.0)
    # preambul mark, start (space), 5 biți LSB primul, stop 1.5, coadă mark
    assert list(levels) == [1, 0, 1, 0, 0, 0, 0, 1, 1]
    assert list(durs) == [2.0, 1, 1, 1, 1, 1, 1, g.STOP_BITS, 1.0]
