import hashlib
import json
import os
import struct
import numpy as np
from scipy.signal import butter, lfilter

# ==============================================================================
# --- CONFIGURARE CONCURS RTTY ---
# ==============================================================================
SAMPLE_RATE = 6400          # Lățimea de bandă a streamului IQ (-3200 Hz la +3200 Hz)
DURATION_MIN = 60           # Durata totală în MINUTE
TOTAL_UNIQUE_STATIONS = 100 # Numărul total de stații unice din concurs
MAX_CONCURRENT = 20         # Numărul MAXIM de stații care „țin” o frecvență (RUN) simultan
TARGET_AVG_CONCURRENT = 14  # Ocuparea medie țintă (stații RUN active în medie)
MIN_CENTER_SPACING = 85.0   # Distanța minimă între centrele stațiilor active simultan (Hz)
MIN_TONE_SPACING = 30.0     # Distanța minimă între oricare două tonuri Mark/Space active simultan (Hz)
SEED = None                 # None = aleator; valoarea folosită se salvează în JSON (reproductibil)

# Indicative reale, alese aleator dintr-un fișier Super Check Partial (MASTER.SCP).
# Dacă fișierul lipsește, se folosesc indicative sintetice (PREFIXES + SUFFIXES).
CALLSIGN_FILE = "MASTER.SCP"    # căutat în directorul curent, apoi lângă script
ALLOW_PORTABLE_CALLS = True # Include și indicative cu "/" (ex. GM0FRT/P, I/DL3NC)

# Parametri semnal RTTY
BAUD_RATE = 45.45
SHIFT_HZ = 170.0
STOP_BITS = 1.5             # Standard: 1.5 biți de stop
USOS_TX = True              # Unshift-On-Space: după spațiu se presupune LTRS (decodorul trebuie să aibă USOS activ)
SHAPING_FRACTION = 0.5      # Netezire tranziții mark/space (fracțiune din durata unui bit; 0 = comutare bruscă)

# Structura concursului (QSO-uri reale: CQ -> apel -> raport -> raport -> TU)
RUN_DURATION_SEC = (180, 900)   # Cât timp ține o stație o frecvență (min, max)
MAX_RUNS_PER_STATION = 2
P_NO_ANSWER = 0.35              # Probabilitatea ca un CQ să rămână fără răspuns
P_DIRECT_CALLER = 0.55          # Probabilitatea ca după "TU QRZ?" să răspundă direct o altă stație
MAX_CALLER_OFFSET_HZ = 10.0     # Cât de departe de frecvența RUN cheamă stațiile S&P
TURNAROUND_SEC = (0.4, 1.8)     # Pauza între emisii (comutare RX/TX + reacție operator)
CQ_LISTEN_SEC = (1.5, 4.0)      # Cât ascultă RUN-ul după un CQ fără răspuns
QSO_EST_SEC = 40.0              # Fereastră estimată pentru un QSO (folosită la alegerea corespondentului)

# Condiții de bandă și propagare
NOISE_LEVEL = 0.02          # Zgomot alb de fond (AWGN), deviația standard pe componentă
SNR_REF_BW_HZ = 2500.0      # Lățimea de bandă de referință pentru SNR
SNR_DB_RANGE = (-3.0, 22.0) # SNR mediu al stațiilor (fără fading), raportat la SNR_REF_BW_HZ
SNR_SESSION_JITTER_DB = 3.0 # Variație a SNR-ului de la o sesiune/QSO la alta
QRN_INTENSITY = 0.40        # Intensitatea descărcărilor atmosferice (0.0 - 1.0)
ENABLE_DRIFT = True         # Derivare lentă de frecvență pe unele stații RUN
DRIFT_PROB = 0.25
MAX_DRIFT_HZ = 12.0
ENABLE_QSB = True                # Fading lent (QSB), comun pe Mark și Space
ENABLE_SELECTIVE_FADING = True   # Fading independent pe Mark și Space
SELECTIVE_FADING_DEPTH = 0.6
ENABLE_CW_QRM = True        # Interferențe de telegrafie (Morse real) în bandă
CW_EVENTS_PER_MIN = 0.35
CW_SNR_DB_RANGE = (5.0, 25.0)
OUTPUT_GAIN = 0.70          # Factor de scalare înainte de conversia la int16

# ==============================================================================
# --- TABELE BAUDOT (ITA2) / MORSE ---
# ==============================================================================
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

MORSE = {
    'A': '.-', 'B': '-...', 'C': '-.-.', 'D': '-..', 'E': '.', 'F': '..-.', 'G': '--.',
    'H': '....', 'I': '..', 'J': '.---', 'K': '-.-', 'L': '.-..', 'M': '--', 'N': '-.',
    'O': '---', 'P': '.--.', 'Q': '--.-', 'R': '.-.', 'S': '...', 'T': '-', 'U': '..-',
    'V': '...-', 'W': '.--', 'X': '-..-', 'Y': '-.--', 'Z': '--..',
    '0': '-----', '1': '.----', '2': '..---', '3': '...--', '4': '....-',
    '5': '.....', '6': '-....', '7': '--...', '8': '---..', '9': '----.',
    '?': '..--..', '/': '-..-.'
}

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

# Stiluri de mesaje (fiecare stație își alege un stil fix, ca macro-urile reale)
# {R} = stația RUN, {C} = corespondentul, {NR} = numărul de serie al celui care transmite
STYLES = {
    "cq":        ["CQ TEST {R} {R} CQ", "CQ CQ TEST DE {R} {R} K", "CQ TEST DE {R} {R} {R} K", "TEST {R} {R} TEST"],
    "call":      ["{C} {C}", "{C} {C} {C}", "DE {C} {C} K"],
    "exch_run":  ["{C} 599 {NR} {NR}", "{C} 599 {NR} {NR} K", "{C} TU 599 {NR} {NR} {R}"],
    "exch_call": ["TU 599 {NR} {NR} {C}", "{R} 599 {NR} {NR}", "599 {NR} {NR} TU", "TU 599 {NR} {NR}"],
    "tu":        ["TU {R} QRZ?", "TU {C} {R} TEST", "QSL TU {R}", "TU {R} CQ"],
}

CW_TEXTS = ["CQ CQ DE {X} {X} K", "{X} 5NN TU", "TEST {X}", "QRL?", "CQ TEST {X} {X}", "R TU 73 {X}"]

TX_FRAMING = "LTRS + '\\r\\n' + text + ' '"   # cum e încadrat fiecare text la emisie


# ==============================================================================
# --- UTILITARE ---
# ==============================================================================
def snr_to_amplitude(snr_db):
    """Amplitudinea unei purtătoare complexe cu SNR dat (în SNR_REF_BW_HZ) față de AWGN."""
    noise_power_ref = 2.0 * NOISE_LEVEL ** 2 * (SNR_REF_BW_HZ / SAMPLE_RATE)
    return float(np.sqrt(10.0 ** (snr_db / 10.0) * noise_power_ref))


def load_scp_callsigns(path):
    """
    Citește un fișier MASTER.SCP: o linie = un indicativ; liniile '#' și '!!' sunt ignorate.
    Întoarce (lista sortată de indicative, informații despre fișier: release, sha256).
    """
    if not path or not os.path.isfile(path):
        return [], None
    with open(path, "rb") as f:
        raw = f.read()
    allowed = set(LETTERS) | set(FIGURES)
    calls, release = set(), None
    for line in raw.decode("ascii", errors="ignore").splitlines():
        c = line.strip().upper()
        if c.startswith("# RELEASE"):
            release = line.strip()[len("# Release"):].strip()
        if not c or c.startswith("#") or c.startswith("!"):
            continue
        if not ALLOW_PORTABLE_CALLS and "/" in c:
            continue
        if all(ch.isalnum() or ch == "/" for ch in c) and set(c) <= allowed:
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


SCP_CALLS = None   # lista de indicative din CALLSIGN_FILE (încărcată în main sau la primul apel)
SCP_INFO = None


def callsign_pool():
    global SCP_CALLS, SCP_INFO
    if SCP_CALLS is None:
        SCP_CALLS, SCP_INFO = load_scp_callsigns(CALLSIGN_FILE)
    return SCP_CALLS if SCP_CALLS else synthetic_callsigns()


def generate_unique_callsigns(count, rng, exclude=(), allow_repeat=False):
    """
    Alege `count` indicative unice din MASTER.SCP (dacă există) sau din combinațiile sintetice.
    Dacă nu sunt destule: cu allow_repeat=True se repetă, altfel ValueError (fără bucle infinite).
    """
    exclude = set(exclude)
    pool = [c for c in callsign_pool() if c not in exclude]
    if not pool:
        raise ValueError("nu mai exista niciun indicativ disponibil")
    if len(pool) < count and not allow_repeat:
        source = CALLSIGN_FILE if SCP_CALLS else "indicativele sintetice"
        raise ValueError(f"{source}: doar {len(pool)} indicative disponibile, sunt necesare {count}")
    idx = rng.choice(len(pool), size=count, replace=len(pool) < count)
    return sorted(pool[i] for i in idx) if len(pool) >= count else [pool[i] for i in idx]


def is_busy(st, a, b):
    return any(s < b and e > a for s, e in st["busy"])


def interval_dist(a, b):
    return max(0.0, b[0] - a[1], a[0] - b[1])


def levels_to_samples(levels, durs, samples_per_unit, n):
    bounds = np.cumsum(durs) * samples_per_unit
    idx = np.searchsorted(bounds, np.arange(n), side="right")
    return levels[np.minimum(idx, len(levels) - 1)]


def smooth_edge(x, length):
    """Netezire cu fereastră Hann, cu extindere pe margini (fără căderi false la capete)."""
    length = int(length) | 1
    if length < 3:
        return x
    w = np.hanning(length + 2)[1:-1]
    w /= w.sum()
    xp = np.pad(x, length // 2, mode="edge")
    return np.convolve(xp, w, mode="valid")


def ramp_envelope(n, ramp_samples):
    env = np.ones(n, dtype=np.float64)
    r = min(ramp_samples, n // 2)
    if r > 0:
        ramp = 0.5 * (1 - np.cos(np.linspace(0, np.pi, r)))
        env[:r] = ramp
        env[-r:] = ramp[::-1]
    return env


# ==============================================================================
# --- CODARE BAUDOT ---
# ==============================================================================
def text_to_codes(text, usos=None):
    """
    Text -> lista de coduri ITA2 de 5 biți, cu LTRS/FIGS inserate unde trebuie.
    usos=None folosește valoarea curentă a USOS_TX (citită la apel, nu la încărcarea modulului).
    """
    if usos is None:
        usos = USOS_TX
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


def build_rtty_levels(codes, lead_bits, tail_bits):
    """Nivele (1 = mark, 0 = space) și durate (în biți) pentru un șir de caractere."""
    levels, durs = [1.0], [lead_bits]
    for c in codes:
        levels.append(0.0); durs.append(1.0)                       # start
        for i in range(5):
            levels.append(float((c >> i) & 1)); durs.append(1.0)  # date, LSB primul
        levels.append(1.0); durs.append(STOP_BITS)                 # stop
    levels.append(1.0); durs.append(tail_bits)
    return np.array(levels), np.array(durs)


def build_morse_levels(text):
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


# ==============================================================================
# --- STAȚII, FADING ---
# ==============================================================================
def make_fading(rng):
    def osc(n, lo, hi):
        return [(float(rng.uniform(lo, hi)), float(rng.uniform(0, 2 * np.pi))) for _ in range(n)]
    return {
        "qsb_depth": float(rng.uniform(0.05, 0.45)) if ENABLE_QSB else 0.0,
        "qsb": osc(2, 0.02, 0.25),
        "sel_depth": float(rng.uniform(0.2, 1.0) * SELECTIVE_FADING_DEPTH) if ENABLE_SELECTIVE_FADING else 0.0,
        "sel_mark": osc(2, 0.15, 1.2),
        "sel_space": osc(2, 0.15, 1.2),
    }


def osc_eval(osc, t):
    v = np.zeros_like(t)
    for rate, ph in osc:
        v += 0.5 * (1.0 + np.sin(2 * np.pi * rate * t + ph))
    return v / len(osc)


def tone_gains(fad, t_abs):
    """Câștig pe Mark și pe Space în funcție de timpul absolut (fading continuu pe toată durata)."""
    common = 1.0 - fad["qsb_depth"] * osc_eval(fad["qsb"], t_abs)
    gm = common * (1.0 - fad["sel_depth"] * osc_eval(fad["sel_mark"], t_abs))
    gs = common * (1.0 - fad["sel_depth"] * osc_eval(fad["sel_space"], t_abs))
    return gm, gs


def make_station(idx, call, rng):
    return {
        "station_id": idx + 1,
        "callsign": call,
        "base_snr_db": round(float(rng.uniform(*SNR_DB_RANGE)), 1),
        "serial": int(rng.integers(1, 40)),
        "styles": {k: int(rng.integers(len(v))) for k, v in STYLES.items()},
        "fading": make_fading(rng),
        "busy": [],
        "run_ids": [],
        "qsos_run": 0,
        "qsos_call": 0,
        "tx_count": 0,
    }


def fmt_msg(st, kind, **kw):
    return STYLES[kind][st["styles"][kind]].format(**kw)


# ==============================================================================
# --- PLANIFICARE: SESIUNI RUN, QSO-uri, EMISII ---
# ==============================================================================
def freq_ok(f, drift, others, margin):
    h = SHIFT_HZ / 2.0
    lo = f + min(0.0, drift) - MAX_CALLER_OFFSET_HZ
    hi = f + max(0.0, drift) + MAX_CALLER_OFFSET_HZ
    if lo - h < -margin or hi + h > margin:
        return False
    for o in others:
        olo, ohi = o["_range"]
        if interval_dist((lo, hi), (olo, ohi)) < MIN_CENTER_SPACING:
            return False
        for s1 in (-h, h):
            for s2 in (-h, h):
                if interval_dist((lo + s1, hi + s1), (olo + s2, ohi + s2)) < MIN_TONE_SPACING:
                    return False
    return True


def run_freq_at(run, t):
    return run["center_freq_hz"] + run["_drift_rate"] * (t - run["start_sec"])


NR_PLACEHOLDER = "{NR}"   # înlocuit cu numărul de serie real după ordonarea cronologică a QSO-urilor


def render_over(ov, text):
    """(Re)generează biții unei emisii pentru textul dat; păstrează începutul și preambulul."""
    codes = text_to_codes("\r\n" + text + " ")
    levels, durs = build_rtty_levels(codes, ov["_lead_bits"], 0.1 * BAUD_RATE)
    n = int(np.ceil(durs.sum() * SAMPLE_RATE / BAUD_RATE))
    ov.update({
        "text": text,
        "end_sample": ov["start_sample"] + n,
        "end_sec": (ov["start_sample"] + n) / SAMPLE_RATE,
        "drift_hz": float(ov["_drift_rate"] * n / SAMPLE_RATE),
        "_levels": levels,
        "_durs": durs,
    })
    return ov


def make_over(st, role, t_start, text, center, drift_rate, snr_db, rng, run_id, qso_id=None):
    """
    Creează o emisie. Dacă textul conține NR_PLACEHOLDER, durata e calculată cu un număr provizoriu
    de 3 cifre ("000"), iar textul final se generează după atribuirea cronologică a numerelor de serie.
    """
    s0 = int(round(t_start * SAMPLE_RATE))
    ov = {
        "kind": "rtty",
        "callsign": st["callsign"],
        "role": role,
        "run_id": run_id,
        "qso_id": qso_id,
        "start_sample": s0,
        "start_sec": s0 / SAMPLE_RATE,
        "center_freq_hz": float(center),
        "snr_db": float(snr_db),
        "amplitude": snr_to_amplitude(snr_db),
        "_lead_bits": rng.uniform(0.15, 0.5) * BAUD_RATE,
        "_drift_rate": drift_rate,
        "_station": st,
    }
    if NR_PLACEHOLDER in text:
        ov["_nr_template"] = text
    return render_over(ov, text.replace(NR_PLACEHOLDER, "000"))


def place_runs(stations, calls, duration_sec, rng):
    margin = SAMPLE_RATE / 2.0 - 220.0
    spread_std = margin / 2.1
    run_map = np.zeros(duration_sec, dtype=int)
    runs = []
    target = TARGET_AVG_CONCURRENT * duration_sec
    attempts = 0
    while run_map.sum() < target and attempts < 6000:
        attempts += 1
        call = calls[rng.integers(len(calls))]
        st = stations[call]
        if len(st["run_ids"]) >= MAX_RUNS_PER_STATION:
            continue
        rdur = int(min(rng.integers(RUN_DURATION_SEC[0], RUN_DURATION_SEC[1] + 1), duration_sec - 6))
        start = int(rng.integers(1, duration_sec - rdur - 2))
        end = start + rdur
        if run_map[start:end].max() >= MAX_CONCURRENT or is_busy(st, start - 10, end + 10):
            continue
        drift = float(rng.uniform(-MAX_DRIFT_HZ, MAX_DRIFT_HZ)) if (ENABLE_DRIFT and rng.random() < DRIFT_PROB) else 0.0
        others = [r for r in runs if r["start_sec"] < end and r["end_sec"] > start]
        freq = None
        for a in range(200):
            cand = rng.normal(0, spread_std) if a < 140 else rng.uniform(-margin, margin)
            if freq_ok(cand, drift, others, margin):
                freq = round(float(cand), 2)
                break
        if freq is None:
            continue
        run = {
            "run_id": len(runs) + 1,
            "callsign": call,
            "start_sec": start,
            "end_sec": end,
            "center_freq_hz": freq,
            "drift_total_hz": round(drift, 2),
            "snr_db": round(st["base_snr_db"] + float(rng.normal(0, SNR_SESSION_JITTER_DB)), 1),
            "_drift_rate": drift / rdur,
            "_range": (freq + min(0.0, drift) - MAX_CALLER_OFFSET_HZ, freq + max(0.0, drift) + MAX_CALLER_OFFSET_HZ),
        }
        runs.append(run)
        run_map[start:end] += 1
        st["busy"].append((start, end))
        st["run_ids"].append(run["run_id"])
    return runs, run_map


def try_qso(run, stations, calls, t, rng):
    R = run["callsign"]
    rst = stations[R]
    t_call = t + rng.uniform(*TURNAROUND_SEC)
    cands = [c for c in calls if c != R and not is_busy(stations[c], t_call - 1, t_call + QSO_EST_SEC)]
    if not cands:
        return None
    # Favorizăm stațiile care au apărut mai rar, ca toate stațiile să fie auzite
    w = np.array([1.0 / (1 + stations[c]["qsos_call"] + stations[c]["qsos_run"]) ** 1.5 for c in cands])
    C = cands[rng.choice(len(cands), p=w / w.sum())]
    cst = stations[C]
    offset = float(rng.uniform(-MAX_CALLER_OFFSET_HZ, MAX_CALLER_OFFSET_HZ))
    c_snr = round(cst["base_snr_db"] + float(rng.normal(0, SNR_SESSION_JITTER_DB)), 1)
    # Numerele de serie se atribuie mai târziu, în ordine cronologică (vezi assign_serials)
    seq = [
        ("caller_call", cst, fmt_msg(cst, "call", R=R, C=C)),
        ("run_exch",    rst, fmt_msg(rst, "exch_run", R=R, C=C, NR=NR_PLACEHOLDER)),
        ("caller_exch", cst, fmt_msg(cst, "exch_call", R=R, C=C, NR=NR_PLACEHOLDER)),
        ("run_tu",      rst, fmt_msg(rst, "tu", R=R, C=C)),
    ]
    overs = []
    tt = t_call
    for role, st, text in seq:
        if st is rst:
            ov = make_over(st, role, tt, text, run_freq_at(run, tt), run["_drift_rate"], run["snr_db"], rng, run["run_id"])
        else:
            ov = make_over(st, role, tt, text, run_freq_at(run, tt) + offset, 0.0, c_snr, rng, run["run_id"])
        overs.append(ov)
        tt = ov["end_sec"] + rng.uniform(*TURNAROUND_SEC)
    q_start, q_end = overs[0]["start_sec"], overs[-1]["end_sec"]
    if q_end > run["end_sec"] or is_busy(cst, q_start - 1, q_end + 1):
        return None
    qso = {
        "runner": R, "caller": C,
        "start_sec": q_start, "end_sec": q_end,
        "freq_hz": round(run_freq_at(run, q_start), 2),
        "caller_offset_hz": round(offset, 2),
    }
    return C, overs, qso


def fill_run(run, stations, calls, rng, all_overs, qsos):
    R = run["callsign"]
    rst = stations[R]
    t = run["start_sec"] + rng.uniform(0, 2)
    next_is_cq = True
    last_end = t
    while t + QSO_EST_SEC < run["end_sec"]:
        if next_is_cq:
            ov = make_over(rst, "run_cq", t, fmt_msg(rst, "cq", R=R), run_freq_at(run, t),
                           run["_drift_rate"], run["snr_db"], rng, run["run_id"])
            all_overs.append(ov)
            t = last_end = ov["end_sec"]
            if rng.random() < P_NO_ANSWER:
                t += rng.uniform(*CQ_LISTEN_SEC)
                continue
        res = try_qso(run, stations, calls, t, rng)
        if res is None:
            t += rng.uniform(*CQ_LISTEN_SEC)
            next_is_cq = True
            continue
        C, overs, qso = res
        cst = stations[C]
        qso["qso_id"] = len(qsos) + 1
        qso["run_id"] = run["run_id"]
        for ov in overs:
            ov["qso_id"] = qso["qso_id"]
        all_overs.extend(overs)
        qsos.append(qso)
        cst["busy"].append((qso["start_sec"], qso["end_sec"]))
        cst["qsos_call"] += 1
        rst["qsos_run"] += 1
        t = last_end = qso["end_sec"]
        next_is_cq = rng.random() >= P_DIRECT_CALLER
    run["actual_end_sec"] = round(last_end, 3)


def schedule_cw(duration_sec, rng, exclude):
    events = []
    if not ENABLE_CW_QRM:
        return events
    count = rng.poisson(CW_EVENTS_PER_MIN * DURATION_MIN)
    # Indicative diferite de cele din concurs; dacă nu ajung (indicative sintetice), se repetă
    fake_calls = generate_unique_callsigns(max(count, 1), rng, exclude=exclude, allow_repeat=True)
    for i in range(count):
        wpm = float(rng.uniform(16, 32))
        unit = 1.2 / wpm
        text = " ".join([CW_TEXTS[rng.integers(len(CW_TEXTS))].format(X=fake_calls[i])] * int(rng.integers(1, 4)))
        levels, durs = build_morse_levels(text)
        n = int(np.ceil(durs.sum() * unit * SAMPLE_RATE))
        if n / SAMPLE_RATE > duration_sec - 4:
            continue
        s0 = int(rng.integers(SAMPLE_RATE, duration_sec * SAMPLE_RATE - n - SAMPLE_RATE))
        snr = float(rng.uniform(*CW_SNR_DB_RANGE))
        events.append({
            "kind": "cw",
            "start_sample": s0, "end_sample": s0 + n,
            "start_sec": s0 / SAMPLE_RATE, "end_sec": (s0 + n) / SAMPLE_RATE,
            "freq_hz": round(float(rng.uniform(-SAMPLE_RATE * 0.42, SAMPLE_RATE * 0.42)), 2),
            "wpm": round(wpm, 1),
            "snr_db": round(snr, 1),
            "amplitude": snr_to_amplitude(snr),
            "text": text,
            "_levels": levels, "_durs": durs, "_unit": unit,
        })
    return events


def assign_serials(stations, qsos, overs):
    """
    Atribuie numerele de serie în ordinea cronologică a QSO-urilor fiecărei stații (crescătoare în timp)
    și generează textul final al emisiilor cu raport. `qsos` trebuie să fie deja sortat după start_sec.
    """
    sent = {}
    for q in qsos:
        for side, key in (("runner", "runner_sent"), ("caller", "caller_sent")):
            st = stations[q[side]]
            q[key] = f"599 {st['serial']:03d}"
            sent[(q["qso_id"], side)] = f"{st['serial']:03d}"
            st["serial"] += 1
    side_of = {"run_exch": "runner", "caller_exch": "caller"}
    for ov in overs:
        tmpl = ov.pop("_nr_template", None)
        if tmpl is not None:
            render_over(ov, tmpl.replace(NR_PLACEHOLDER, sent[(ov["qso_id"], side_of[ov["role"]])]))


def build_contest(duration_sec, rng):
    calls = generate_unique_callsigns(TOTAL_UNIQUE_STATIONS, rng)
    stations = {c: make_station(i, c, rng) for i, c in enumerate(calls)}
    runs, run_map = place_runs(stations, calls, duration_sec, rng)
    overs, qsos = [], []
    for run in sorted(runs, key=lambda r: r["start_sec"]):
        fill_run(run, stations, calls, rng, overs, qsos)
    # Renumerotare cronologică a QSO-urilor
    qsos.sort(key=lambda q: q["start_sec"])
    remap = {q["qso_id"]: i + 1 for i, q in enumerate(qsos)}
    for q in qsos:
        q["qso_id"] = remap[q["qso_id"]]
    for ov in overs:
        if ov["qso_id"] is not None:
            ov["qso_id"] = remap[ov["qso_id"]]
    assign_serials(stations, qsos, overs)
    overs.sort(key=lambda o: o["start_sample"])
    for i, ov in enumerate(overs):
        ov["tx_id"] = i + 1
        ov["_station"]["tx_count"] += 1
    cw = schedule_cw(duration_sec, rng, exclude=set(calls))
    return stations, runs, run_map, qsos, overs, cw


# ==============================================================================
# --- SINTEZĂ SEMNALE ---
# ==============================================================================
def synth_rtty(ov, rng):
    n = ov["end_sample"] - ov["start_sample"]
    spb = SAMPLE_RATE / BAUD_RATE
    lvl = levels_to_samples(ov["_levels"], ov["_durs"], spb, n)
    if SHAPING_FRACTION > 0:
        lvl = smooth_edge(lvl, spb * SHAPING_FRACTION)
    idx = np.arange(n)
    center = ov["center_freq_hz"] + ov["drift_hz"] * idx / max(n - 1, 1)
    inst_freq = center - SHIFT_HZ / 2.0 + lvl * SHIFT_HZ          # mark = frecvența mai mare
    phase = rng.uniform(0, 2 * np.pi) + 2 * np.pi * np.cumsum(inst_freq) / SAMPLE_RATE
    t_abs = (ov["start_sample"] + idx) / SAMPLE_RATE
    gm, gs = tone_gains(ov["_station"]["fading"], t_abs)
    amp = ov["amplitude"] * (lvl * gm + (1.0 - lvl) * gs) * ramp_envelope(n, int(SAMPLE_RATE * 0.01))
    return (amp * np.exp(1j * phase)).astype(np.complex64)


def synth_cw(ev, rng):
    n = ev["end_sample"] - ev["start_sample"]
    key = levels_to_samples(ev["_levels"], ev["_durs"], ev["_unit"] * SAMPLE_RATE, n)
    key = smooth_edge(key, SAMPLE_RATE * 0.005)        # fronturi de ~5 ms, fără click-uri
    t = np.arange(n) / SAMPLE_RATE
    phase = rng.uniform(0, 2 * np.pi) + 2 * np.pi * ev["freq_hz"] * t
    return (ev["amplitude"] * key * np.exp(1j * phase)).astype(np.complex64)


def generate_chunk_noise_and_qrn(chunk_samples, rng):
    iq = (rng.normal(0, NOISE_LEVEL, chunk_samples) +
          1j * rng.normal(0, NOISE_LEVEL, chunk_samples)).astype(np.complex64)

    if QRN_INTENSITY > 0:
        num_crashes = int(rng.integers(40, 110) * chunk_samples / (60 * SAMPLE_RATE))
        qrn = np.zeros(chunk_samples, dtype=np.complex64)
        for _ in range(num_crashes):
            b_len = int(rng.integers(int(SAMPLE_RATE * 0.005), int(SAMPLE_RATE * 0.035)))
            s_idx = int(rng.integers(0, chunk_samples - b_len))
            env = np.exp(-5.0 * np.linspace(0, 1, b_len)) * rng.uniform(0.25, 1.0) * QRN_INTENSITY
            qrn[s_idx:s_idx + b_len] += (rng.normal(0, 1, b_len) + 1j * rng.normal(0, 1, b_len)) * env
        b, a = butter(2, 0.85)
        iq += (lfilter(b, a, np.real(qrn)) + 1j * lfilter(b, a, np.imag(qrn))).astype(np.complex64)

    return iq


def write_wav_header(f, sample_rate, total_samples):
    num_channels = 2
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * (bits_per_sample // 8)
    block_align = num_channels * (bits_per_sample // 8)
    data_size = total_samples * block_align
    riff_size = 36 + data_size

    f.write(b'RIFF')
    f.write(struct.pack('<I', riff_size))
    f.write(b'WAVE')
    f.write(b'fmt ')
    f.write(struct.pack('<IHHIIHH', 16, 1, num_channels, sample_rate, byte_rate, block_align, bits_per_sample))
    f.write(b'data')
    f.write(struct.pack('<I', data_size))


def mix_and_write(wav_filename, signals, total_samples, rng):
    """Mixare pe blocuri de 1 minut; semnalele se generează doar când apar și se eliberează după."""
    chunk_samples = 60 * SAMPLE_RATE
    signals = sorted(signals, key=lambda s: s["start_sample"])
    ptr, active = 0, []
    clipped = 0
    n_chunks = int(np.ceil(total_samples / chunk_samples))

    with open(wav_filename, "wb") as f:
        write_wav_header(f, SAMPLE_RATE, total_samples)
        for ci in range(n_chunks):
            c0 = ci * chunk_samples
            c1 = min(c0 + chunk_samples, total_samples)
            iq = generate_chunk_noise_and_qrn(c1 - c0, rng)

            while ptr < len(signals) and signals[ptr]["start_sample"] < c1:
                s = signals[ptr]
                s["_iq"] = synth_rtty(s, rng) if s["kind"] == "rtty" else synth_cw(s, rng)
                active.append(s)
                ptr += 1

            for s in active:
                a = max(c0, s["start_sample"])
                b = min(c1, s["end_sample"])
                if b > a:
                    iq[a - c0:b - c0] += s["_iq"][a - s["start_sample"]:b - s["start_sample"]]

            still = []
            for s in active:
                if s["end_sample"] > c1:
                    still.append(s)
                else:
                    s.pop("_iq", None)
            active = still

            I = np.real(iq) * OUTPUT_GAIN
            Q = np.imag(iq) * OUTPUT_GAIN
            clipped += int(np.sum(np.abs(I) > 0.99) + np.sum(np.abs(Q) > 0.99))
            iq_stereo = np.vstack((np.clip(I, -0.99, 0.99), np.clip(Q, -0.99, 0.99))).T
            f.write(np.round(iq_stereo * 32767).astype(np.int16).tobytes())

            if (ci + 1) % 10 == 0 or ci == n_chunks - 1:
                print(f"      Progres: {ci + 1}/{n_chunks} minute scrise...")
    return clipped


# ==============================================================================
# --- RAPOARTE ---
# ==============================================================================
def tx_concurrency(overs, duration_sec, res=0.1):
    n = int(duration_sec / res) + 1
    d = np.zeros(n + 1, dtype=int)
    for ov in overs:
        d[int(ov["start_sec"] / res)] += 1
        d[int(ov["end_sec"] / res)] -= 1
    return np.cumsum(d)[:n]


def mmss(t):
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}"


def r3(x):
    return round(float(x), 3)


def parse_args():
    """Parametrii din linia de comandă suprascriu constantele de configurare de la începutul fișierului."""
    import argparse
    p = argparse.ArgumentParser(description="Generator fisier IQ (WAV stereo I/Q) cu un concurs RTTY simulat + ground truth.")
    p.add_argument("--minutes", type=int, default=DURATION_MIN, help="durata in minute")
    p.add_argument("--stations", type=int, default=TOTAL_UNIQUE_STATIONS, help="numarul de statii unice")
    p.add_argument("--max-concurrent", type=int, default=MAX_CONCURRENT, help="max. statii RUN simultan")
    p.add_argument("--avg-concurrent", type=float, default=TARGET_AVG_CONCURRENT, help="ocupare medie tinta (statii RUN)")
    p.add_argument("--sample-rate", type=int, default=SAMPLE_RATE, help="rata de esantionare IQ (Hz)")
    p.add_argument("--seed", type=int, default=SEED, help="seed pentru reproductibilitate (implicit: aleator)")
    p.add_argument("--scp", default=CALLSIGN_FILE,
                   help="fisier MASTER.SCP cu indicative (cautat si langa script); 'none' = indicative sintetice")
    p.add_argument("--snr-min", type=float, default=SNR_DB_RANGE[0], help="SNR minim (dB in 2500 Hz)")
    p.add_argument("--snr-max", type=float, default=SNR_DB_RANGE[1], help="SNR maxim (dB in 2500 Hz)")
    p.add_argument("--no-qrn", action="store_true", help="fara descarcari atmosferice")
    p.add_argument("--no-cw", action="store_true", help="fara interferente CW")
    p.add_argument("--no-fading", action="store_true", help="fara QSB si fading selectiv")
    p.add_argument("--no-drift", action="store_true", help="fara drift de frecventa")
    p.add_argument("--no-usos", action="store_true",
                   help="emitatorul retrimite FIGS dupa spatiu (decodorul trebuie sa aiba USOS dezactivat)")
    p.add_argument("-o", "--out-dir", default=".", help="directorul de iesire")
    args = p.parse_args()
    for err in validate_args(args):
        p.error(err)
    return args


MIN_SAMPLE_RATE = 1000    # sub această valoare nu mai încap stațiile (shift 170 Hz + margini)
WAV_MAX_BYTES = 2 ** 32 - 1


def max_minutes_for_wav(sample_rate):
    """Durata maximă (minute) care încape într-un WAV standard (dimensiuni pe 32 de biți)."""
    return (WAV_MAX_BYTES - 36) // (sample_rate * 4 * 60)


def validate_args(args):
    """Verifică parametrii înainte de orice calcul; întoarce lista de erori (mesaje clare)."""
    errors = []
    if args.minutes < 1:
        errors.append("--minutes trebuie sa fie cel putin 1")
    if args.stations < 2:
        errors.append("--stations trebuie sa fie cel putin 2")
    if args.max_concurrent < 1:
        errors.append("--max-concurrent trebuie sa fie cel putin 1")
    if not 0 < args.avg_concurrent <= args.max_concurrent:
        errors.append(f"--avg-concurrent trebuie sa fie intre 0 si --max-concurrent ({args.max_concurrent})")
    if args.sample_rate < MIN_SAMPLE_RATE:
        errors.append(f"--sample-rate trebuie sa fie cel putin {MIN_SAMPLE_RATE} Hz")
    if args.snr_min > args.snr_max:
        errors.append("--snr-min nu poate fi mai mare decat --snr-max")
    if args.seed is not None and args.seed < 0:
        errors.append("--seed trebuie sa fie un numar pozitiv")
    if args.sample_rate >= MIN_SAMPLE_RATE and args.minutes > max_minutes_for_wav(args.sample_rate):
        errors.append(f"un WAV standard e limitat la 4 GiB: la {args.sample_rate} Hz durata maxima este "
                      f"{max_minutes_for_wav(args.sample_rate)} minute")
    return errors


def apply_args(args):
    global DURATION_MIN, TOTAL_UNIQUE_STATIONS, MAX_CONCURRENT, TARGET_AVG_CONCURRENT, SAMPLE_RATE, SEED
    global CALLSIGN_FILE, SNR_DB_RANGE, QRN_INTENSITY, ENABLE_CW_QRM, ENABLE_QSB, ENABLE_SELECTIVE_FADING, ENABLE_DRIFT
    global USOS_TX
    DURATION_MIN = args.minutes
    TOTAL_UNIQUE_STATIONS = args.stations
    MAX_CONCURRENT = args.max_concurrent
    TARGET_AVG_CONCURRENT = args.avg_concurrent
    SAMPLE_RATE = args.sample_rate
    SEED = args.seed
    SNR_DB_RANGE = (args.snr_min, args.snr_max)
    if args.no_qrn:
        QRN_INTENSITY = 0.0
    if args.no_cw:
        ENABLE_CW_QRM = False
    if args.no_fading:
        ENABLE_QSB = False
        ENABLE_SELECTIVE_FADING = False
    if args.scp.lower() == "none":
        CALLSIGN_FILE = None
    elif not os.path.isfile(args.scp):
        near_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), args.scp)
        CALLSIGN_FILE = near_script if os.path.isfile(near_script) else args.scp
    else:
        CALLSIGN_FILE = args.scp
    if args.no_drift:
        ENABLE_DRIFT = False
    if args.no_usos:
        USOS_TX = False


def main():
    args = parse_args()
    apply_args(args)
    seed = SEED if SEED is not None else int(np.random.SeedSequence().entropy % (2 ** 32))
    rng = np.random.default_rng(seed)

    duration_sec = DURATION_MIN * 60
    total_samples = duration_sec * SAMPLE_RATE
    os.makedirs(args.out_dir, exist_ok=True)
    base = f"rtty_contest_{TOTAL_UNIQUE_STATIONS}st_{DURATION_MIN}min_{SAMPLE_RATE}hz_seed{seed}"
    wav_filename = os.path.join(args.out_dir, f"{base}_iq.wav")
    json_filename = os.path.join(args.out_dir, f"{base}_ground_truth.json")
    txt_filename = os.path.join(args.out_dir, f"{base}_ground_truth.txt")

    global SCP_CALLS, SCP_INFO
    SCP_CALLS, SCP_INFO = load_scp_callsigns(CALLSIGN_FILE)
    if SCP_CALLS:
        rel = f", release {SCP_INFO['release']}" if SCP_INFO["release"] else ""
        print(f"      Indicative: {len(SCP_CALLS)} din {CALLSIGN_FILE}{rel}")
    elif CALLSIGN_FILE is None:
        print(f"      Indicative: sintetice (--scp none, {len(synthetic_callsigns())} combinatii posibile)")
    else:
        print(f"      Indicative: sintetice ({CALLSIGN_FILE} nu a fost gasit)")
    print(f"[1/4] Planificare concurs ({TOTAL_UNIQUE_STATIONS} statii, max {MAX_CONCURRENT} RUN simultan, "
          f"{DURATION_MIN} min, seed {seed})...")
    try:
        stations, runs, run_map, qsos, overs, cw_events = build_contest(duration_sec, rng)
    except ValueError as e:
        raise SystemExit(f"EROARE: {e}")
    txc = tx_concurrency(overs, duration_sec)
    print(f"      {len(runs)} sesiuni RUN, {len(qsos)} QSO-uri, {len(overs)} emisii, {len(cw_events)} evenimente CW")

    print(f"[2/4] Generare + mixare semnale si scriere pe disc ({wav_filename})...")
    clipped = mix_and_write(wav_filename, overs + cw_events, total_samples, rng)

    print("[3/4] Salvare Ground Truth JSON...")
    heard = [s for s in stations.values() if s["tx_count"] > 0]
    stations_summary = []
    for st in sorted(stations.values(), key=lambda s: s["station_id"]):
        st_tx = [o for o in overs if o["callsign"] == st["callsign"]]
        stations_summary.append({
            "station_id": st["station_id"],
            "callsign": st["callsign"],
            "base_snr_db": st["base_snr_db"],
            "run_ids": st["run_ids"],
            "qsos_as_runner": st["qsos_run"],
            "qsos_as_caller": st["qsos_call"],
            "tx_count": st["tx_count"],
            "first_heard_sec": r3(st_tx[0]["start_sec"]) if st_tx else None,
            "last_heard_sec": r3(st_tx[-1]["end_sec"]) if st_tx else None,
            "qsb_depth": round(st["fading"]["qsb_depth"], 3),
            "selective_fading_depth": round(st["fading"]["sel_depth"], 3),
        })

    transmissions = [{
        "tx_id": o["tx_id"],
        "callsign": o["callsign"],
        "role": o["role"],
        "run_id": o["run_id"],
        "qso_id": o["qso_id"],
        "start_sec": r3(o["start_sec"]),
        "end_sec": r3(o["end_sec"]),
        "center_freq_hz": round(o["center_freq_hz"], 2),
        "mark_freq_hz": round(o["center_freq_hz"] + SHIFT_HZ / 2, 2),
        "space_freq_hz": round(o["center_freq_hz"] - SHIFT_HZ / 2, 2),
        "drift_hz": round(o["drift_hz"], 3),
        "snr_db": round(o["snr_db"], 1),
        "amplitude": round(o["amplitude"], 5),
        "text": o["text"],
    } for o in overs]

    metadata = {
        "seed": seed,
        "sample_rate_hz": SAMPLE_RATE,
        "duration_min": DURATION_MIN,
        "duration_sec": duration_sec,
        "wav_filename": os.path.basename(wav_filename),
        "callsign_source": SCP_INFO if SCP_CALLS else {"file": None, "synthetic": True},
        "generator": {"numpy": np.__version__},
        "config": {
            "baud_rate": BAUD_RATE, "shift_hz": SHIFT_HZ, "stop_bits": STOP_BITS,
            "usos_tx": USOS_TX, "shaping_fraction": SHAPING_FRACTION,
            "mark_is_higher_freq": True, "tx_framing": TX_FRAMING,
            "noise_level": NOISE_LEVEL, "snr_ref_bw_hz": SNR_REF_BW_HZ,
            "snr_db_range": SNR_DB_RANGE, "snr_note": "SNR mediu fara fading, raportat la snr_ref_bw_hz",
            "qrn_intensity": QRN_INTENSITY, "drift": ENABLE_DRIFT,
            "qsb": ENABLE_QSB, "selective_fading": ENABLE_SELECTIVE_FADING, "cw_qrm": ENABLE_CW_QRM,
            "max_concurrent_runs": MAX_CONCURRENT, "target_avg_concurrent_runs": TARGET_AVG_CONCURRENT,
            "min_center_spacing_hz": MIN_CENTER_SPACING, "min_tone_spacing_hz": MIN_TONE_SPACING,
            "max_caller_offset_hz": MAX_CALLER_OFFSET_HZ, "output_gain": OUTPUT_GAIN,
            "amplitude_note": "campurile 'amplitude' sunt inainte de output_gain; in WAV: amplitude * output_gain "
                              "(pe scara -1..1, apoi x32767 la int16)",
        },
        "stats": {
            "total_unique_stations_requested": TOTAL_UNIQUE_STATIONS,
            "total_unique_stations_heard": len(heard),
            "stations_not_heard": sorted(s["callsign"] for s in stations.values() if s["tx_count"] == 0),
            "run_sessions": len(runs),
            "qsos": len(qsos),
            "transmissions": len(overs),
            "cw_events": len(cw_events),
            "peak_concurrent_runs": int(run_map.max()),
            "avg_concurrent_runs": round(float(run_map.mean()), 2),
            "peak_simultaneous_carriers": int(txc.max()),
            "avg_simultaneous_carriers": round(float(txc.mean()), 2),
            "clipped_samples": clipped,
            "clipped_fraction": clipped / (2 * total_samples),
        },
        "stations_summary": stations_summary,
        "run_sessions": [{k: (r3(v) if isinstance(v, float) else v) for k, v in r.items() if not k.startswith("_")}
                         for r in runs],
        "qsos": [{k: (r3(v) if isinstance(v, float) else v) for k, v in q.items()} for q in qsos],
        "transmissions": transmissions,
        "cw_qrm_events": [{
            "start_sec": r3(e["start_sec"]), "end_sec": r3(e["end_sec"]),
            "freq_hz": e["freq_hz"], "wpm": e["wpm"], "snr_db": e["snr_db"], "text": e["text"],
        } for e in cw_events],
    }
    with open(json_filename, "w", encoding="utf-8") as jf:
        json.dump(metadata, jf, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o))

    print("[4/4] Salvare raport TXT...")
    st_ = metadata["stats"]
    with open(txt_filename, "w", encoding="utf-8") as tf:
        tf.write(f"RAPORT SIMULARE CONCURS RTTY ({DURATION_MIN} MIN | {SAMPLE_RATE} Hz | SEED {seed})\n")
        tf.write(f"Statii auzite: {st_['total_unique_stations_heard']}/{TOTAL_UNIQUE_STATIONS} | Sesiuni RUN: {len(runs)} | "
                 f"QSO-uri: {len(qsos)} | Emisii: {len(overs)} | CW QRM: {len(cw_events)}\n")
        tf.write(f"RUN simultan: medie {st_['avg_concurrent_runs']}, varf {st_['peak_concurrent_runs']} | "
                 f"Purtatoare simultane: medie {st_['avg_simultaneous_carriers']}, varf {st_['peak_simultaneous_carriers']} | "
                 f"Esantioane limitate (clip): {st_['clipped_fraction'] * 100:.4f}%\n")
        tf.write(f"Decodor: {BAUD_RATE} Bd, shift {SHIFT_HZ:.0f} Hz, mark = frecventa mai mare, USOS {'ON' if USOS_TX else 'OFF'}\n")

        tf.write("\n" + "=" * 100 + "\nLOG QSO\n" + "-" * 100 + "\n")
        tf.write(f"{'QSO#':<5} | {'START':<8} | {'FRECV':>8} | {'RUN':<9} | {'TRIMIS':<8} | {'CORESP.':<9} | {'TRIMIS':<8}\n")
        for q in qsos:
            tf.write(f"{q['qso_id']:<5} | {mmss(q['start_sec']):<8} | {q['freq_hz']:+8.1f} | {q['runner']:<9} | "
                     f"{q['runner_sent']:<8} | {q['caller']:<9} | {q['caller_sent']:<8}\n")

        tf.write("\n" + "=" * 120 + "\nEMISII (CRONOLOGIC)\n" + "-" * 120 + "\n")
        tf.write(f"{'TX#':<5} | {'INTERVAL':<17} | {'INDICATIV':<9} | {'ROL':<11} | {'CENTRU':>8} | {'SNR':>5} | TEXT\n")
        for o in transmissions:
            t_str = f"{mmss(o['start_sec'])} - {mmss(o['end_sec'])}"
            tf.write(f"{o['tx_id']:<5} | {t_str:<17} | {o['callsign']:<9} | {o['role']:<11} | "
                     f"{o['center_freq_hz']:+8.1f} | {o['snr_db']:+5.1f} | {o['text']}\n")

        if cw_events:
            tf.write("\n" + "=" * 100 + "\nINTERFERENTE CW\n" + "-" * 100 + "\n")
            for e in sorted(metadata["cw_qrm_events"], key=lambda e: e["start_sec"]):
                tf.write(f"{mmss(e['start_sec'])} - {mmss(e['end_sec'])} | {e['freq_hz']:+8.1f} Hz | "
                         f"{e['wpm']:4.1f} WPM | SNR {e['snr_db']:+5.1f} | {e['text']}\n")

    print("\nGATA! Fisierele de concurs au fost generate:")
    print(f"  - IQ WAV: {wav_filename} ({os.path.getsize(wav_filename) / (1024 * 1024):.1f} MB)")
    print(f"  - JSON:   {json_filename}")
    print(f"  - TXT:    {txt_filename}")


if __name__ == "__main__":
    main()
