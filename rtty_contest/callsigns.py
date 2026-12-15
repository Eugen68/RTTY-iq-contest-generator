"""Sursa de indicative: un fișier Super Check Partial (MASTER.SCP) sau combinații sintetice."""
import hashlib
import os

from .ita2 import ENCODABLE

PREFIXES = [
    "YO2", "YO3", "YO4", "YO5", "YO6", "YO7", "YO8", "YO9",
    "DL1", "DL2", "DF3", "DK4", "K1", "K3", "W1", "W2", "N4", "AA5",
    "G0", "M0", "I2", "IK4", "F5", "F6", "SP2", "SP9", "SQ5",
    "HA5", "HG1", "LZ1", "LZ2", "UR5", "UT7", "JA1", "JH2",
    "VE3", "VA2", "EA4", "EB5", "SM5", "OH2", "OK1", "OM3", "9A2", "S57", "YU1"
]
SUFFIXES = [
    "A", "K", "M", "P", "W", "Z", "AB", "DX", "XY", "QR", "TT", "RX",
    "ABC", "XYZ", "TEST", "RTTY", "PRO", "NET", "HAM", "SDR", "CON", "WIN"
]

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resolve_callsign_file(path):
    """Caută fișierul în directorul curent, apoi în rădăcina proiectului. None rămâne None."""
    if not path:
        return None
    if os.path.isfile(path):
        return path
    near_project = os.path.join(PROJECT_ROOT, path)
    return near_project if os.path.isfile(near_project) else path


def load_scp(path, allow_portable=True):
    """
    Citește un fișier MASTER.SCP: o linie = un indicativ; liniile '#' și '!!' sunt ignorate.
    Întoarce (lista sortată de indicative, informații despre fișier: release, sha256) sau ([], None).
    """
    if not path or not os.path.isfile(path):
        return [], None
    with open(path, "rb") as f:
        raw = f.read()
    calls, release = set(), None
    for line in raw.decode("ascii", errors="ignore").splitlines():
        c = line.strip().upper()
        if c.startswith("# RELEASE"):
            release = line.strip()[len("# Release"):].strip()
        if not c or c.startswith("#") or c.startswith("!"):
            continue
        if not allow_portable and "/" in c:
            continue
        if all(ch.isalnum() or ch == "/" for ch in c) and set(c) <= ENCODABLE:
            calls.add(c)
    info = {
        "file": os.path.basename(path),
        "release": release,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "callsigns_loaded": len(calls),
    }
    return sorted(calls), info


def synthetic_callsigns():
    """Toate combinațiile sintetice posibile (PREFIXES x SUFFIXES), sortate."""
    return sorted({p + s for p in PREFIXES for s in SUFFIXES})


class CallsignPool:
    """Lista de indicative din care se aleg stațiile și indicativele pentru CW."""

    def __init__(self, calls, info=None):
        self.calls = list(calls)
        self.info = info          # None = sintetice

    @classmethod
    def from_config(cls, cfg):
        path = resolve_callsign_file(cfg.callsign_file)
        calls, info = load_scp(path, cfg.allow_portable_calls)
        if calls:
            return cls(calls, info)
        pool = cls(synthetic_callsigns())
        pool.missing_file = path   # fișierul cerut nu a fost găsit (sau None = cerut explicit)
        return pool

    @property
    def is_synthetic(self):
        return self.info is None

    def describe(self):
        if not self.is_synthetic:
            rel = f", release {self.info['release']}" if self.info["release"] else ""
            return f"{len(self.calls)} din {self.info['file']}{rel}"
        missing = getattr(self, "missing_file", None)
        if missing is None:
            return f"sintetice (--scp none, {len(self.calls)} combinatii posibile)"
        return f"sintetice ({missing} nu a fost gasit)"

    def source_info(self):
        return self.info if not self.is_synthetic else {"file": None, "synthetic": True}

    def filtered(self, keep):
        """Un nou CallsignPool doar cu indicativele pentru care keep(call) e adevărat."""
        pool = CallsignPool([c for c in self.calls if keep(c)], self.info)
        if hasattr(self, "missing_file"):
            pool.missing_file = self.missing_file
        return pool

    def pick(self, count, rng, exclude=(), allow_repeat=False):
        """
        Alege `count` indicative unice (sortate). Dacă nu sunt destule: cu allow_repeat=True se repetă,
        altfel ValueError (fără bucle infinite).
        """
        exclude = set(exclude)
        pool = [c for c in self.calls if c not in exclude]
        if not pool:
            raise ValueError("nu mai exista niciun indicativ disponibil")
        if len(pool) < count and not allow_repeat:
            source = "indicativele sintetice" if self.is_synthetic else self.info["file"]
            raise ValueError(f"{source}: doar {len(pool)} indicative disponibile, sunt necesare {count}")
        idx = rng.choice(len(pool), size=count, replace=len(pool) < count)
        return sorted(pool[i] for i in idx) if len(pool) >= count else [pool[i] for i in idx]
