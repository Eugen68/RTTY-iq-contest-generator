"""Telegrafie (Morse) pentru interferențele CW."""
import numpy as np

MORSE = {
    'A': '.-', 'B': '-...', 'C': '-.-.', 'D': '-..', 'E': '.', 'F': '..-.', 'G': '--.',
    'H': '....', 'I': '..', 'J': '.---', 'K': '-.-', 'L': '.-..', 'M': '--', 'N': '-.',
    'O': '---', 'P': '.--.', 'Q': '--.-', 'R': '.-.', 'S': '...', 'T': '-', 'U': '..-',
    'V': '...-', 'W': '.--', 'X': '-..-', 'Y': '-.--', 'Z': '--..',
    '0': '-----', '1': '.----', '2': '..---', '3': '...--', '4': '....-',
    '5': '.....', '6': '-....', '7': '--...', '8': '---..', '9': '----.',
    '?': '..--..', '/': '-..-.'
}


def build_morse_levels(text):
    """Nivele (1 = purtătoare) și durate în unități Morse (punct = 1, linie = 3, pauze 1/3/7)."""
    levels, durs = [0.0], [1.0]
    for wi, word in enumerate(text.upper().split()):
        if wi:
            levels.append(0.0); durs.append(7.0)
        first_char = True
        for ch in word:
            if ch not in MORSE:
                continue
            if not first_char:
                levels.append(0.0); durs.append(3.0)
            first_char = False
            for ei, el in enumerate(MORSE[ch]):
                if ei:
                    levels.append(0.0); durs.append(1.0)
                levels.append(1.0); durs.append(1.0 if el == '.' else 3.0)
    levels.append(0.0); durs.append(1.0)
    return np.array(levels), np.array(durs)
