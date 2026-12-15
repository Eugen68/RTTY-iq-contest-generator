"""Codarea Baudot / ITA2 (varianta US) și cadrul caracterelor RTTY."""
import numpy as np

LETTERS = {
    'A': 0b00011, 'B': 0b11001, 'C': 0b01110, 'D': 0b01001, 'E': 0b00001,
    'F': 0b01101, 'G': 0b11010, 'H': 0b10100, 'I': 0b00110, 'J': 0b01011,
    'K': 0b01111, 'L': 0b10010, 'M': 0b11100, 'N': 0b01100, 'O': 0b11000,
    'P': 0b10110, 'Q': 0b10111, 'R': 0b01010, 'S': 0b00101, 'T': 0b10000,
    'U': 0b00111, 'V': 0b11110, 'W': 0b10011, 'X': 0b11101, 'Y': 0b10101,
    'Z': 0b10001, '\r': 0b01000, '\n': 0b00010, ' ': 0b00100
}

FIGURES = {
    '-': 0b00011, '?': 0b11001, ':': 0b01110, '$': 0b01001, '3': 0b00001,
    '!': 0b01101, '&': 0b11010, '#': 0b10100, '8': 0b00110, '\'': 0b01011,
    '(': 0b01111, ')': 0b10010, '.': 0b11100, ',': 0b01100, '9': 0b11000,
    '0': 0b10110, '1': 0b10111, '4': 0b01010, '\a': 0b00101, '5': 0b10000,
    '7': 0b00111, ';': 0b11110, '2': 0b10011, '/': 0b11101, '6': 0b10101,
    '"': 0b10001, '\r': 0b01000, '\n': 0b00010, ' ': 0b00100
}

LTRS_SHIFT = 0b11111
FIGS_SHIFT = 0b11011

ENCODABLE = set(LETTERS) | set(FIGURES)


def text_to_codes(text, usos):
    """
    Text -> lista de coduri ITA2 de 5 biți, cu LTRS/FIGS inserate unde trebuie.
    Lista începe mereu cu LTRS. Cu usos=True, după spațiu se presupune LTRS (fără LTRS explicit).
    Caracterele care nu pot fi codate sunt ignorate.
    """
    codes = [LTRS_SHIFT]
    mode = 'LTRS'
    for ch in text.upper():
        if ch in (' ', '\r', '\n'):
            codes.append(LETTERS[ch])
            if ch == ' ' and usos:
                mode = 'LTRS'
            continue
        if ch in LETTERS:
            need, code = 'LTRS', LETTERS[ch]
        elif ch in FIGURES:
            need, code = 'FIGS', FIGURES[ch]
        else:
            continue
        if mode != need:
            codes.append(LTRS_SHIFT if need == 'LTRS' else FIGS_SHIFT)
            mode = need
        codes.append(code)
    return codes


def build_rtty_levels(codes, lead_bits, tail_bits, stop_bits):
    """Nivele (1 = mark, 0 = space) și durate (în biți) pentru un șir de caractere."""
    levels, durs = [1.0], [lead_bits]
    for c in codes:
        levels.append(0.0); durs.append(1.0)                       # start
        for i in range(5):
            levels.append(float((c >> i) & 1)); durs.append(1.0)  # date, LSB primul
        levels.append(1.0); durs.append(stop_bits)                 # stop
    levels.append(1.0); durs.append(tail_bits)
    return np.array(levels), np.array(durs)
