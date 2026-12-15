"""
Zona CQ a unui indicativ (pentru schimbul de tip CQ WW RTTY: "599 14 14").

Tabel compact, după prefix, pentru entitățile cu o singură zonă (sau ușor de separat după cifră).
Pentru indicativele ambigue (ex. UA9/UA0, China, VK9, insule cu prefix special) sau cu "/" funcția
întoarce None, iar generatorul nu le folosește în modul "cqzone" -- mai bine excluse decât greșite.
Zonele pentru SUA și Canada urmează districtul (cifra), o aproximare uzuală.
"""
import re

_US = re.compile(r"^(?:[KNW][A-Z]?|A[A-L])(\d)")
_US_SPECIAL = [
    (re.compile(r"^(?:[KNW]H|AH)[67]"), 31),     # Hawaii
    (re.compile(r"^(?:[KNW]H|AH)[02]"), 27),     # Guam, Mariane
    (re.compile(r"^(?:[KNW]L|AL)7"), 1),         # Alaska
    (re.compile(r"^(?:[KNW]P)[2-4]"), 8),        # Puerto Rico, Insulele Virgine
    (re.compile(r"^(?:[KNW][HLP]|A[HLP])\d"), None),   # alte posesiuni: ambigue
]
_US_DISTRICT = {"1": 5, "2": 5, "3": 5, "4": 5, "8": 4, "9": 4, "0": 4, "5": 4, "6": 3, "7": 3}

_CANADA = re.compile(r"^(VE|VA|VO|VY)(\d)")
_CANADA_ZONE = {
    ("VE", "1"): 5, ("VE", "9"): 5, ("VE", "2"): 2, ("VE", "3"): 4, ("VE", "4"): 4, ("VE", "5"): 4,
    ("VE", "6"): 4, ("VE", "7"): 3, ("VE", "8"): 1, ("VO", "1"): 5, ("VO", "2"): 2,
    ("VY", "1"): 1, ("VY", "2"): 5,
}

# (expresie regulată pe începutul indicativului, zona); prima potrivire câștigă; None = ambiguu
_TABLE = [
    # excluse (ambigue sau entități speciale)
    (r"^JD1", None), (r"^(VK|AX)[90]", None), (r"^(PY|PP|PQ|PR|PS|PT|PU|PV|PW|PX)0", None),
    (r"^CE0", None), (r"^HK0", None), (r"^YV0", None), (r"^XF4", None), (r"^(VU|AT)[47]", None),
    (r"^(R[A-Z]?|U[A-I])[089]", None), (r"^ZL[5-9]", None),
    # Europa de vest -- zona 14
    (r"^(G|M|2)[A-Z]?\d", 14), (r"^D[A-R]\d", 14), (r"^O[N-T]\d", 14), (r"^P[A-I]\d", 14), (r"^LX\d", 14),
    (r"^(OU|OV|OZ|OY|5P|5Q)\d", 14), (r"^L[A-N]\d", 14), (r"^(S[A-M]|7S|8S)\d", 14), (r"^E[IJ]\d", 14),
    (r"^E[A-H][89]", 33), (r"^E[A-H]\d", 14),
    (r"^(CT|CQ|CR|CS)[39]", 33), (r"^(CT|CQ|CR|CS|CU)\d", 14),
    (r"^F\d", 14), (r"^(HB|HE)\d", 14), (r"^C3\d", 14), (r"^3A\d", 14), (r"^ZB\d", 14),
    (r"^OX\d", 40), (r"^TF\d", 40), (r"^JW\d", 40),
    # Europa centrală și de est -- zonele 15, 16
    (r"^O[F-I]\d", 15), (r"^OE\d", 15), (r"^I[A-Z]?\d", 15), (r"^T7\d", 15), (r"^HV\d", 15), (r"^9H\d", 15),
    (r"^O[KL]\d", 15), (r"^OM\d", 15), (r"^(S[N-R]|3Z|HF)\d", 15), (r"^H[AG]\d", 15), (r"^S5\d", 15),
    (r"^9A\d", 15), (r"^(YT|YU)\d", 15), (r"^E7\d", 15), (r"^4O\d", 15), (r"^Z3\d", 15), (r"^ZA\d", 15),
    (r"^LY\d", 15), (r"^YL\d", 15), (r"^ES\d", 15), (r"^(R[A-Z]?|U[A-I])2", 15),
    (r"^E[U-W]\d", 16), (r"^(U[R-Z]|E[M-O])\d", 16), (r"^ER\d", 16), (r"^(R[A-Z]?|U[A-I])[1-7]", 16),
    # Balcani, Orientul Mijlociu -- zonele 20, 21
    (r"^Y[O-R]\d", 20), (r"^LZ\d", 20), (r"^(S[V-Z]|J4)\d", 20), (r"^(T[A-C]|YM)\d", 20),
    (r"^(5B|C4|H2|P3)\d", 20), (r"^(4X|4Z)\d", 20), (r"^OD\d", 20), (r"^JY\d", 20), (r"^YK\d", 20),
    (r"^(A4|A6|A7|A9|HZ|7Z|8Z|9K|EP|EQ|4L|EK|4J|4K)\d", 21),
    # Asia
    (r"^(VU|AT|AU|AV|AW|8T|8U|8V|8W|8X|8Y)\d", 22), (r"^(BV|BX|BM|BN|BO|BP|BQ|BU|BW)\d", 24),
    (r"^(J[A-S]|7[J-N]|8[J-N])\d", 25), (r"^(HL|DS|DT|6[K-N])\d", 25), (r"^(HS|E2)\d", 26),
    (r"^(D[U-Z]|4[D-I])\d", 27), (r"^(9V|S6|9M|9W)\d", 28), (r"^(Y[B-H]|7[A-I]|8[A-I])\d", 28),
    # Oceania
    (r"^(VK|AX)[68]", 29), (r"^(VK|AX)\d", 30), (r"^(ZL|ZM)\d", 32),
    # America de Sud și Centrală
    (r"^(P[P-Y]|Z[V-Z])\d", 11), (r"^ZP\d", 11), (r"^(L[O-W]|AY|AZ)\d", 13), (r"^C[V-X]\d", 13),
    (r"^(C[A-E]|XQ|XR|3G)\d", 12), (r"^(O[A-C]|4T)\d", 10), (r"^HC\d", 10),
    (r"^(H[JK]|5[JK])\d", 9), (r"^(Y[V-Y]|4M)\d", 9), (r"^(X[A-I]|4[A-C]|6[D-J])\d", 6), (r"^(CO|CM)\d", 8),
    # Africa
    (r"^Z[R-U]\d", 38), (r"^(CN|5[C-G])\d", 33), (r"^SU\d", 34),
]
_TABLE = [(re.compile(rx), zone) for rx, zone in _TABLE]


def cq_zone(call):
    """Zona CQ (1..40) sau None dacă indicativul e ambiguu, are '/' sau prefixul nu e în tabel."""
    call = call.upper()
    if "/" in call or not any(ch.isdigit() for ch in call):
        return None
    for rx, zone in _US_SPECIAL:
        if rx.match(call):
            return zone
    m = _CANADA.match(call)
    if m:
        pfx = "VE" if m.group(1) == "VA" else m.group(1)    # VA = aceleași districte ca VE
        return _CANADA_ZONE.get((pfx, m.group(2)))
    for rx, zone in _TABLE:
        if rx.match(call):
            return zone
    m = _US.match(call)
    if m:
        return _US_DISTRICT[m.group(1)]
    return None
