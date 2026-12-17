"""Planificarea concursului: sesiuni RUN, QSO-uri, emisii, numere de serie și interferențe CW."""
from dataclasses import dataclass, field

import numpy as np

from .config import BAND_EDGE_HZ
from .cqzones import cq_zone
from .dsp import make_fading, snr_to_amplitude
from .ita2 import build_rtty_levels, text_to_codes
from .morse import build_morse_levels

# Stiluri de mesaje (fiecare stație își alege un stil fix, ca macro-urile reale)
# {R} = stația RUN, {C} = corespondentul, {NR} = numărul de serie al celui care transmite
STYLES = {
    "cq":        ["CQ TEST {R} {R} CQ", "CQ CQ TEST DE {R} {R} K", "CQ TEST DE {R} {R} {R} K", "TEST {R} {R} TEST"],
    "call":      ["{C} {C}", "{C} {C} {C}", "DE {C} {C} K"],
    "exch_run":  ["{C} 599 {NR} {NR}", "{C} 599 {NR} {NR} K", "{C} TU 599 {NR} {NR} {R}"],
    "exch_call": ["TU 599 {NR} {NR} {C}", "{R} 599 {NR} {NR}", "599 {NR} {NR} TU", "TU 599 {NR} {NR}"],
    "tu":        ["TU {R} QRZ?", "TU {C} {R} TEST", "QSL TU {R}", "TU {R} CQ"],
}

# Mesaje pentru situațiile mai rare (alese aleator la fiecare apariție)
# {P} = indicativul copiat parțial (până la prima cifră inclusiv), {C} = apelantul, {NR} = raportul
AGN_STYLES = ["AGN?", "AGN AGN", "{P}?", "{P}? AGN"]
CORRECTION_STYLES = ["{C} {C}", "DE {C} {C}", "{C} {C} {C}"]
NR_AGN_STYLES = ["NR?", "AGN NR?", "NR? NR?"]
NR_REPEAT_STYLES = ["{NR} {NR}", "599 {NR} {NR}", "NR {NR} {NR}"]

# Rolurile emisiilor care conțin raportul fiecărei părți (pentru atribuirea numerelor de serie / zonelor)
EXCHANGE_ROLES = {"run_exch": "runner", "run_nr_repeat": "runner", "caller_exch": "caller"}

# DX-ul în split: {R} = DX-ul, {C} = apelantul lucrat, {UP} = zona anunțată ("1-4" sau "2")
DX_CQ_STYLES = ["CQ {R} {R} UP {UP}", "CQ TEST {R} {R} UP {UP}", "CQ DE {R} {R} UP {UP} K"]
DX_EXCH_STYLES = ["{C} 599 {NR}", "{C} 599 {NR} {NR}", "{C} TU 599 {NR}"]
DX_TU_STYLES = ["TU UP {UP}", "TU {R} UP {UP}", "TU {R} UP", "TU UP"]
DX_BASE_PATTERNS = ("fixed", "step_up", "step_down", "zigzag", "random")

CW_TEXTS = ["CQ CQ DE {X} {X} K", "{X} 5NN TU", "TEST {X}", "QRL?", "CQ TEST {X} {X}", "R TU 73 {X}"]

TX_FRAMING = "LTRS + '\\r\\n' + text + ' '"   # cum e încadrat fiecare text la emisie
NR_PLACEHOLDER = "{NR}"   # înlocuit cu numărul de serie real după ordonarea cronologică a QSO-urilor


def is_busy(st, a, b):
    return any(s < b and e > a for s, e in st["busy"])


def interval_dist(a, b):
    return max(0.0, b[0] - a[1], a[0] - b[1])


def prefix_end(call):
    """Poziția de după prefix: după prima cifră care nu e primul caracter (YO3ABC -> 3, 2E0AOZ -> 3)."""
    for i, ch in enumerate(call):
        if i > 0 and ch.isdigit():
            return i + 1
    return min(2, len(call))


def partial_call(call):
    """Ce copiază un operator dintr-un indicativ: prefixul cu cifra districtului (YO3ABC -> YO3, 9A2AA -> 9A2)."""
    end = prefix_end(call)
    return call[:end] if end < len(call) else call[:2]


def miscopy_call(call, rng):
    """Indicativ copiat greșit: un caracter din sufix înlocuit cu altul de același tip (literă/cifră)."""
    start = prefix_end(call) if prefix_end(call) < len(call) else 0
    positions = [i for i in range(start, len(call)) if call[i].isalnum()] or \
                [i for i, ch in enumerate(call) if ch.isalnum()]
    i = positions[int(rng.integers(len(positions)))]
    pool = "0123456789" if call[i].isdigit() else "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    choices = [ch for ch in pool if ch != call[i]]
    return call[:i] + choices[int(rng.integers(len(choices)))] + call[i + 1:]


@dataclass
class Contest:
    stations: dict
    runs: list
    run_map: np.ndarray
    qsos: list
    overs: list
    cw_events: list = field(default_factory=list)
    dx: dict = None              # descrierea DX-ului în split (None dacă scenariul e oprit)


class ListenPattern:
    """Unde ascultă DX-ul (Hz deasupra frecvenței lui) de la un QSO la altul."""

    def __init__(self, cfg, rng, t0):
        self.cfg, self.rng = cfg, rng
        self.lo, self.hi = cfg.dx_up_khz[0] * 1000.0, cfg.dx_up_khz[1] * 1000.0
        self.kind = None
        self.switch_at = t0 + cfg.dx_mixed_sec
        self.used = set()
        first = cfg.dx_pattern if cfg.dx_pattern != "mixed" else DX_BASE_PATTERNS[int(rng.integers(5))]
        self.start(first)

    def start(self, kind):
        rng, lo, hi = self.rng, self.lo, self.hi
        self.kind = kind
        self.dir = 1 if rng.random() < 0.5 else -1
        if kind == "step_up":
            self.pos = lo + rng.uniform(0, 0.25) * (hi - lo)
        elif kind == "step_down":
            self.pos = hi - rng.uniform(0, 0.25) * (hi - lo)
        else:
            self.pos = float(rng.uniform(lo, hi))

    def advance(self, t):
        """Trece la frecvența pentru QSO-ul următor (după ce s-a terminat cel la momentul t)."""
        cfg, rng, lo, hi = self.cfg, self.rng, self.lo, self.hi
        if cfg.dx_pattern == "mixed" and t >= self.switch_at:
            while t >= self.switch_at:
                self.switch_at += cfg.dx_mixed_sec
            self.used.add(self.kind)
            others = [k for k in DX_BASE_PATTERNS if k not in self.used]   # întâi toate, apoi de la capăt
            if not others:
                self.used = {self.kind}
                others = [k for k in DX_BASE_PATTERNS if k != self.kind]
            self.start(others[int(rng.integers(len(others)))])
            return
        if self.kind == "fixed" or rng.random() < cfg.dx_stay_prob:
            return
        step = cfg.dx_step_hz
        if self.kind == "random":
            self.pos = float(rng.uniform(lo, hi))
        elif self.kind == "step_up":
            self.pos += step
            if self.pos > hi:
                self.pos = lo + float(rng.uniform(0, min(step, hi - lo)))
        elif self.kind == "step_down":
            self.pos -= step
            if self.pos < lo:
                self.pos = hi - float(rng.uniform(0, min(step, hi - lo)))
        else:   # zigzag
            self.pos += self.dir * step
            if self.pos > hi:
                self.pos, self.dir = max(lo, 2 * hi - self.pos), -1
            elif self.pos < lo:
                self.pos, self.dir = min(hi, 2 * lo - self.pos), 1


class Planner:
    def __init__(self, cfg, rng, pool):
        self.cfg = cfg
        self.rng = rng
        self.pool = pool
        self.pileups = 0
        self.dx_offsets = {}     # DX în split: frecvența (Hz deasupra DX-ului) de pe care cheamă fiecare stație
        self.dx_worked = set()   # stațiile lucrate deja de DX (nu mai cheamă)

    # --- stații și mesaje -------------------------------------------------------------------------
    def make_station(self, idx, call):
        rng = self.rng
        return {
            "station_id": idx + 1,
            "callsign": call,
            "base_snr_db": round(float(rng.uniform(*self.cfg.snr_db_range)), 1),
            "serial": int(rng.integers(1, 40)),
            "styles": {k: int(rng.integers(len(v))) for k, v in STYLES.items()},
            "fading": make_fading(self.cfg, rng),
            "zone": cq_zone(call),
            "busy": [],
            "run_ids": [],
            "qsos_run": 0,
            "qsos_call": 0,
            "tx_count": 0,
        }

    @staticmethod
    def fmt_msg(st, kind, **kw):
        return STYLES[kind][st["styles"][kind]].format(**kw)

    # --- emisii -----------------------------------------------------------------------------------
    def render_over(self, ov, text):
        """(Re)generează biții unei emisii pentru textul dat; păstrează începutul și preambulul."""
        cfg = self.cfg
        codes = text_to_codes("\r\n" + text + " ", cfg.usos)
        levels, durs = build_rtty_levels(codes, ov["_lead_bits"], 0.1 * cfg.baud_rate, cfg.stop_bits)
        n = int(np.ceil(durs.sum() * cfg.sample_rate / cfg.baud_rate))
        ov.update({
            "text": text,
            "end_sample": ov["start_sample"] + n,
            "end_sec": (ov["start_sample"] + n) / cfg.sample_rate,
            "drift_hz": float(ov["_drift_rate"] * n / cfg.sample_rate),
            "_levels": levels,
            "_durs": durs,
        })
        return ov

    def make_over(self, st, role, t_start, text, center, drift_rate, snr_db, run_id, qso_id=None):
        """
        Creează o emisie. Dacă textul conține NR_PLACEHOLDER, durata e calculată cu un număr provizoriu
        de 3 cifre ("000"), iar textul final se generează după atribuirea cronologică a numerelor de serie.
        """
        cfg = self.cfg
        s0 = int(round(t_start * cfg.sample_rate))
        ov = {
            "kind": "rtty",
            "callsign": st["callsign"],
            "role": role,
            "run_id": run_id,
            "qso_id": qso_id,
            "start_sample": s0,
            "start_sec": s0 / cfg.sample_rate,
            "center_freq_hz": float(center),
            "snr_db": float(snr_db),
            "amplitude": snr_to_amplitude(cfg, snr_db),
            "pileup_id": None,
            "_lead_bits": self.rng.uniform(0.15, 0.5) * cfg.baud_rate,
            "_drift_rate": drift_rate,
            "_station": st,
        }
        if NR_PLACEHOLDER in text:
            ov["_nr_template"] = text
        return self.render_over(ov, text.replace(NR_PLACEHOLDER, "000"))

    # --- sesiuni RUN ------------------------------------------------------------------------------
    def caller_offset_reserve(self):
        """Cât de departe de frecvența RUN pot apărea corespondenții (rezervat la planificarea frecvențelor)."""
        cfg = self.cfg
        if cfg.p_pileup > 0 or cfg.p_off_freq_caller > 0:
            return max(cfg.max_caller_offset_hz, cfg.pileup_offset_hz)
        return cfg.max_caller_offset_hz

    def freq_ok(self, f, drift, others, margin):
        cfg = self.cfg
        h = cfg.shift_hz / 2.0
        off = self.caller_offset_reserve()
        lo = f + min(0.0, drift) - off
        hi = f + max(0.0, drift) + off
        if lo - h < -margin or hi + h > margin:
            return False
        for o in others:
            olo, ohi = o["_range"]
            if interval_dist((lo, hi), (olo, ohi)) < cfg.min_center_spacing_hz:
                return False
            for s1 in (-h, h):
                for s2 in (-h, h):
                    if interval_dist((lo + s1, hi + s1), (olo + s2, ohi + s2)) < cfg.min_tone_spacing_hz:
                        return False
        return True

    @staticmethod
    def run_freq_at(run, t):
        return run["center_freq_hz"] + run["_drift_rate"] * (t - run["start_sec"])

    def place_runs(self, stations, calls, runs=None):
        cfg, rng = self.cfg, self.rng
        duration_sec = cfg.duration_sec
        margin = cfg.sample_rate / 2.0 - BAND_EDGE_HZ
        spread_std = margin / 2.1
        off = self.caller_offset_reserve()
        run_map = np.zeros(duration_sec, dtype=int)
        runs = list(runs or [])
        for r in runs:
            run_map[int(r["start_sec"]):int(r["end_sec"])] += 1
        target = cfg.avg_concurrent * duration_sec
        attempts = 0
        while run_map.sum() < target and attempts < 6000:
            attempts += 1
            call = calls[rng.integers(len(calls))]
            st = stations[call]
            if len(st["run_ids"]) >= cfg.max_runs_per_station:
                continue
            rdur = int(min(rng.integers(cfg.run_duration_sec[0], cfg.run_duration_sec[1] + 1), duration_sec - 6))
            start = int(rng.integers(1, duration_sec - rdur - 2))
            end = start + rdur
            if run_map[start:end].max() >= cfg.max_concurrent or is_busy(st, start - 10, end + 10):
                continue
            drift = float(rng.uniform(-cfg.max_drift_hz, cfg.max_drift_hz)) \
                if (cfg.drift and rng.random() < cfg.drift_prob) else 0.0
            others = [r for r in runs if r["start_sec"] < end and r["end_sec"] > start]
            freq = None
            for a in range(200):
                cand = rng.normal(0, spread_std) if a < 140 else rng.uniform(-margin, margin)
                if self.freq_ok(cand, drift, others, margin):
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
                "snr_db": round(st["base_snr_db"] + float(rng.normal(0, cfg.snr_jitter_db)), 1),
                "_drift_rate": drift / rdur,
                "_range": (freq + min(0.0, drift) - off, freq + max(0.0, drift) + off),
            }
            runs.append(run)
            run_map[start:end] += 1
            st["busy"].append((start, end))
            st["run_ids"].append(run["run_id"])
        return runs, run_map

    # --- QSO-uri ----------------------------------------------------------------------------------
    def pick_callers(self, stations, cands, t_call):
        """Unul sau mai mulți apelanți (pile-up), fiecare cu frecvența, SNR-ul și momentul lui."""
        cfg, rng = self.cfg, self.rng
        # Favorizăm stațiile care au apărut mai rar, ca toate stațiile să fie auzite
        w = np.array([1.0 / (1 + stations[c]["qsos_call"] + stations[c]["qsos_run"]) ** 1.5 for c in cands])
        pileup = cfg.p_pileup > 0 and len(cands) >= 2 and rng.random() < cfg.p_pileup
        if pileup:
            k = int(min(rng.integers(cfg.pileup_size[0], cfg.pileup_size[1] + 1), len(cands)))
            picked = [cands[i] for i in rng.choice(len(cands), size=k, replace=False, p=w / w.sum())]
        else:
            picked = [cands[rng.choice(len(cands), p=w / w.sum())]]
        callers = []
        for c in picked:
            st = stations[c]
            off_freq = not pileup and cfg.p_off_freq_caller > 0 and rng.random() < cfg.p_off_freq_caller
            if off_freq:    # clar în afara zonei obișnuite: între max_caller_offset_hz și pileup_offset_hz
                lo, hi = sorted((cfg.max_caller_offset_hz, cfg.pileup_offset_hz))
                offset = float(rng.uniform(lo, hi)) * (1 if rng.random() < 0.5 else -1)
            else:
                lim = cfg.pileup_offset_hz if pileup else cfg.max_caller_offset_hz
                offset = float(rng.uniform(-lim, lim))
            snr = round(st["base_snr_db"] + float(rng.normal(0, cfg.snr_jitter_db)), 1)
            delay = float(rng.uniform(0.0, 0.8)) if pileup else 0.0
            callers.append({"st": st, "offset": offset, "snr": snr, "start": t_call + delay, "off_freq": off_freq})
        if pileup:
            # RUN-ul răspunde de obicei celui mai puternic semnal, dar nu întotdeauna
            p = 10.0 ** (np.array([c["snr"] for c in callers]) / 20.0)
            winner = callers[int(rng.choice(len(callers), p=p / p.sum()))]
        else:
            winner = callers[0]
        return callers, winner, pileup

    def try_qso(self, run, stations, calls, t):
        """
        Un QSO complet pe frecvența `run`, începând după momentul t:
          apel (eventual pile-up) -> [AGN? -> repetare] -> raport RUN [indicativ greșit -> corectare -> raport]
          -> [NR? -> repetare raport] -> raport apelant -> TU.
        Întoarce (apelanți, emisii, qso) sau None dacă nu se poate (stații ocupate, depășește sesiunea).
        """
        cfg, rng = self.cfg, self.rng
        R = run["callsign"]
        rst = stations[R]
        t_call = t + rng.uniform(*cfg.turnaround_sec)
        cands = [c for c in calls if c != R and not is_busy(stations[c], t_call - 1, t_call + cfg.qso_est_sec)]
        if not cands:
            return None
        callers, win, pileup = self.pick_callers(stations, cands, t_call)
        cst = win["st"]
        C = cst["callsign"]
        events = []
        if pileup:
            events.append("pileup")
        if win["off_freq"]:
            events.append("off_frequency")

        overs = []
        for c in callers:
            ov = self.make_over(c["st"], "caller_call" if c is win else "pileup_call", c["start"],
                                self.fmt_msg(c["st"], "call", R=R, C=c["st"]["callsign"]),
                                self.run_freq_at(run, c["start"]) + c["offset"], 0.0, c["snr"], run["run_id"])
            overs.append(ov)
        tt = max(o["end_sec"] for o in overs) + rng.uniform(*cfg.turnaround_sec)

        def say(st, role, text):
            nonlocal tt
            if st is rst:
                ov = self.make_over(rst, role, tt, text, self.run_freq_at(run, tt), run["_drift_rate"],
                                    run["snr_db"], run["run_id"])
            else:
                ov = self.make_over(cst, role, tt, text, self.run_freq_at(run, tt) + win["offset"], 0.0,
                                    win["snr"], run["run_id"])
            overs.append(ov)
            tt = ov["end_sec"] + rng.uniform(*cfg.turnaround_sec)

        def pick(styles):
            return styles[int(rng.integers(len(styles)))]

        # Numerele de serie / zonele se completează mai târziu (vezi assign_exchanges)
        if cfg.p_call_agn > 0 and rng.random() < cfg.p_call_agn:
            events.append("call_agn")
            say(rst, "run_agn", pick(AGN_STYLES).format(P=partial_call(C)))
            say(cst, "caller_repeat", self.fmt_msg(cst, "call", R=R, C=C))
        if cfg.p_wrong_call > 0 and rng.random() < cfg.p_wrong_call:
            events.append("wrong_call")
            say(rst, "run_exch", self.fmt_msg(rst, "exch_run", R=R, C=miscopy_call(C, rng), NR=NR_PLACEHOLDER))
            say(cst, "caller_correction", pick(CORRECTION_STYLES).format(C=C))
        say(rst, "run_exch", self.fmt_msg(rst, "exch_run", R=R, C=C, NR=NR_PLACEHOLDER))
        if cfg.p_nr_agn > 0 and rng.random() < cfg.p_nr_agn:
            events.append("nr_agn")
            say(cst, "caller_agn", pick(NR_AGN_STYLES))
            say(rst, "run_nr_repeat", pick(NR_REPEAT_STYLES).format(NR=NR_PLACEHOLDER))
        say(cst, "caller_exch", self.fmt_msg(cst, "exch_call", R=R, C=C, NR=NR_PLACEHOLDER))
        say(rst, "run_tu", self.fmt_msg(rst, "tu", R=R, C=C))

        q_start, q_end = min(o["start_sec"] for o in overs), overs[-1]["end_sec"]
        if q_end > run["end_sec"] or is_busy(cst, q_start - 1, q_end + 1):
            return None
        for c, ov in zip(callers, overs):
            if c is not win and is_busy(c["st"], ov["start_sec"] - 1, ov["end_sec"] + 1):
                return None
        if pileup:
            self.pileups += 1
            for ov in overs[:len(callers)]:
                ov["pileup_id"] = self.pileups
        qso = {
            "runner": R, "caller": C,
            "start_sec": q_start, "end_sec": q_end,
            "freq_hz": round(self.run_freq_at(run, q_start), 2),
            "caller_offset_hz": round(win["offset"], 2),
            "events": events,
            "pileup_callers": [c["st"]["callsign"] for c in callers if c is not win],
        }
        return callers, overs, qso

    def fill_run(self, run, stations, calls, all_overs, qsos):
        cfg, rng = self.cfg, self.rng
        R = run["callsign"]
        rst = stations[R]
        t = run["start_sec"] + rng.uniform(0, 2)
        next_is_cq = True
        last_end = t
        while t + cfg.qso_est_sec < run["end_sec"]:
            if next_is_cq:
                ov = self.make_over(rst, "run_cq", t, self.fmt_msg(rst, "cq", R=R), self.run_freq_at(run, t),
                                    run["_drift_rate"], run["snr_db"], run["run_id"])
                all_overs.append(ov)
                t = last_end = ov["end_sec"]
                if rng.random() < cfg.p_no_answer:
                    t += rng.uniform(*cfg.cq_listen_sec)
                    continue
            res = self.try_qso(run, stations, calls, t)
            if res is None:
                t += rng.uniform(*cfg.cq_listen_sec)
                next_is_cq = True
                continue
            callers, overs, qso = res
            cst = stations[qso["caller"]]
            qso["qso_id"] = len(qsos) + 1
            qso["run_id"] = run["run_id"]
            for ov in overs:
                ov["qso_id"] = qso["qso_id"]
            all_overs.extend(overs)
            qsos.append(qso)
            cst["busy"].append((qso["start_sec"], qso["end_sec"]))
            for c, ov in zip(callers, overs):          # cei care au pierdut pile-up-ul: doar apelul lor
                if c["st"] is not cst:
                    c["st"]["busy"].append((ov["start_sec"], ov["end_sec"]))
            cst["qsos_call"] += 1
            rst["qsos_run"] += 1
            t = last_end = qso["end_sec"]
            next_is_cq = rng.random() >= cfg.p_direct_caller
        run["actual_end_sec"] = round(last_end, 3)

    # --- DX în split -----------------------------------------------------------------------------
    def make_dx_run(self, stations):
        """Sesiunea DX-ului: tot concursul, pe o frecvență fixă, cu zona UP rezervată deasupra."""
        cfg, rng = self.cfg, self.rng
        call = cfg.dx_call or max(stations.values(), key=lambda st: st["base_snr_db"])["callsign"]
        st = stations[call]
        if cfg.exchange == "cqzone" and st["zone"] is None:
            raise ValueError(f"zona CQ a lui {call} (--dx-call) nu e cunoscuta; folositi --exchange serial")
        start, end = 1, cfg.duration_sec - 1
        f = cfg.dx_freq_hz()
        run = {
            "run_id": 1,
            "callsign": call,
            "start_sec": start,
            "end_sec": end,
            "center_freq_hz": f,
            "drift_total_hz": 0.0,
            "snr_db": round(max(st["base_snr_db"], 12.0) + float(rng.normal(0, 1.0)), 1),
            "dx_split": True,
            "_drift_rate": 0.0,
            "_range": cfg.dx_span_hz(),
        }
        st["busy"].append((start, end))
        st["run_ids"].append(1)
        return run

    def dx_up_text(self, listen):
        lo, hi = self.cfg.dx_up_khz
        if self.cfg.dx_pattern == "fixed":
            return f"{max(1, int(round(listen / 1000.0)))}"
        return f"{lo:g}-{hi:g}" if lo != hi else f"{lo:g}"

    def dx_new_caller(self, stations, cands, pile, near=None):
        """
        O stație nouă intră în grămadă. Fiecare stație cheamă de pe frecvența ei (o păstrează și dacă
        renunță și revine); cine a fost lucrat nu mai cheamă. `near` = una care a găsit frecvența ascultată.
        """
        cfg, rng = self.cfg, self.rng
        taken = {p["st"]["callsign"] for p in pile}
        cands = [c for c in cands if c not in taken and c not in self.dx_worked
                 and (near is None or c not in self.dx_offsets)]
        lo, hi = cfg.dx_up_khz[0] * 1000.0, cfg.dx_up_khz[1] * 1000.0
        for _ in range(10):
            if not cands:
                return None
            w = np.array([1.0 / (1 + stations[c]["qsos_call"] + stations[c]["qsos_run"]) ** 1.5 for c in cands])
            call = cands.pop(int(rng.choice(len(cands), p=w / w.sum())))
            offset = self.dx_offsets.get(call)
            for _ in range(1 if offset is not None else 30):
                if offset is None or near is not None:
                    offset = near + float(rng.uniform(-0.4, 0.4)) * cfg.dx_listen_bw_hz if near is not None \
                        else float(rng.uniform(lo, hi))
                if all(abs(offset - p["offset"]) >= 60.0 for p in pile):
                    break
                offset = None
            if offset is None:
                continue
            st = stations[call]
            self.dx_offsets[call] = offset = round(offset, 2)
            entry = {"st": st, "offset": offset, "calls_left": cfg.dx_max_calls,
                     "snr": round(st["base_snr_db"] + float(rng.normal(0, cfg.snr_jitter_db)), 1)}
            pile.append(entry)
            return entry
        return None

    def try_dx_qso(self, run, stations, calls, t, pile, listen, up):
        """
        Un QSO al DX-ului în split, după momentul t: cheamă toată grămada (fiecare pe frecvența lui),
        DX-ul îl lucrează pe cel de lângă frecvența ascultată: "{C} 599 NR" pe frecvența DX,
        apelantul răspunde "TU 599 NR" de pe frecvența lui, DX-ul încheie cu "TU UP".
        """
        cfg, rng = self.cfg, self.rng
        R = run["callsign"]
        rst = stations[R]
        f = run["center_freq_hz"]
        t_call = t + rng.uniform(*cfg.turnaround_sec)
        free = [c for c in calls if c != R and not is_busy(stations[c], t_call - 1, t_call + cfg.qso_est_sec)]
        target = int(rng.integers(cfg.dx_pile_size[0], cfg.dx_pile_size[1] + 1))
        while len(pile) < target and self.dx_new_caller(stations, free, pile) is not None:
            pass
        near = [p for p in pile if abs(p["offset"] - listen) <= cfg.dx_listen_bw_hz
                and not is_busy(p["st"], t_call - 1, t_call + cfg.qso_est_sec)]
        if not near:
            p = self.dx_new_caller(stations, free, pile, near=listen)
            if p is None:
                return None
            near = [p]
        amp = 10.0 ** (np.array([p["snr"] for p in near]) / 20.0)
        win = near[int(rng.choice(len(near), p=amp / amp.sum()))]
        callers = [p for p in pile if p is win or not is_busy(p["st"], t_call - 1, t_call + 5)]
        cst = win["st"]
        C = cst["callsign"]

        overs = []
        for p in callers:
            ts = t_call + (float(rng.uniform(0.0, 0.8)) if len(callers) > 1 else 0.0)
            overs.append(self.make_over(p["st"], "caller_call" if p is win else "pileup_call", ts,
                                        self.fmt_msg(p["st"], "call", R=R, C=p["st"]["callsign"]),
                                        f + p["offset"], 0.0, p["snr"], run["run_id"]))
        tt = max(o["end_sec"] for o in overs) + rng.uniform(*cfg.turnaround_sec)

        def say(role, text, caller=False):
            nonlocal tt
            if caller:
                ov = self.make_over(cst, role, tt, text, f + win["offset"], 0.0, win["snr"], run["run_id"])
            else:
                ov = self.make_over(rst, role, tt, text, f, 0.0, run["snr_db"], run["run_id"])
            overs.append(ov)
            tt = ov["end_sec"] + rng.uniform(*cfg.turnaround_sec)

        def pick(styles):
            return styles[int(rng.integers(len(styles)))]

        say("run_exch", pick(DX_EXCH_STYLES).format(C=C, NR=NR_PLACEHOLDER))
        say("caller_exch", self.fmt_msg(cst, "exch_call", R=R, C=C, NR=NR_PLACEHOLDER), caller=True)
        say("run_tu", pick(DX_TU_STYLES).format(R=R, UP=up))

        q_start, q_end = min(o["start_sec"] for o in overs), overs[-1]["end_sec"]
        if q_end > run["end_sec"] or is_busy(cst, q_start - 1, q_end + 1):
            return None
        for p, ov in zip(callers, overs):
            if p is not win and is_busy(p["st"], ov["start_sec"] - 1, ov["end_sec"] + 1):
                return None
        events = ["dx_split"]
        if len(callers) > 1:
            events.append("pileup")
            self.pileups += 1
            for ov in overs[:len(callers)]:
                ov["pileup_id"] = self.pileups
        qso = {
            "runner": R, "caller": C,
            "start_sec": q_start, "end_sec": q_end,
            "freq_hz": round(f, 2),
            "caller_offset_hz": round(win["offset"], 2),
            "events": events,
            "pileup_callers": [p["st"]["callsign"] for p in callers if p is not win],
            "split": {
                "listen_offset_hz": round(listen, 2),
                "listen_hz": round(f + listen, 2),
                "listen_rf_khz": round((cfg.center_freq_hz + f + listen) / 1000.0, 3),
                "listen_mark_rf_khz": round((cfg.center_freq_hz + f + listen + cfg.shift_hz / 2) / 1000.0, 3),
                "callers": [{
                    "callsign": p["st"]["callsign"],
                    "worked": p is win,
                    "offset_hz": p["offset"],
                    "mark_rf_khz": round((cfg.center_freq_hz + f + p["offset"] + cfg.shift_hz / 2) / 1000.0, 3),
                } for p in callers],
            },
        }
        return [p for p in callers], overs, qso, win

    def fill_dx(self, run, stations, calls, all_overs, qsos):
        cfg, rng = self.cfg, self.rng
        R = run["callsign"]
        rst = stations[R]
        f = run["center_freq_hz"]
        t = run["start_sec"] + rng.uniform(0, 2)
        pattern = ListenPattern(cfg, rng, t)
        pile = []
        need_cq = True
        last_end = t
        while t + cfg.qso_est_sec < run["end_sec"]:
            up = self.dx_up_text(pattern.pos)
            if need_cq:
                ov = self.make_over(rst, "run_cq", t, DX_CQ_STYLES[rst["styles"]["cq"] % len(DX_CQ_STYLES)]
                                    .format(R=R, UP=up), f, 0.0, run["snr_db"], run["run_id"])
                all_overs.append(ov)
                t = last_end = ov["end_sec"]
            res = self.try_dx_qso(run, stations, calls, t, pile, pattern.pos, up)
            if res is None:
                t += rng.uniform(*cfg.cq_listen_sec)
                need_cq = True
                continue
            callers, overs, qso, win = res
            qso["split"]["pattern"] = pattern.kind
            cst = win["st"]
            qso["qso_id"] = len(qsos) + 1
            qso["run_id"] = run["run_id"]
            for ov in overs:
                ov["qso_id"] = qso["qso_id"]
            all_overs.extend(overs)
            qsos.append(qso)
            cst["busy"].append((qso["start_sec"], qso["end_sec"]))
            self.dx_worked.add(cst["callsign"])
            for p, ov in zip(callers, overs):
                if p is not win:
                    p["st"]["busy"].append((ov["start_sec"], ov["end_sec"]))
                    p["calls_left"] -= 1
            pile[:] = [p for p in pile if p is not win and p["calls_left"] > 0 and rng.random() > 0.08]
            cst["qsos_call"] += 1
            rst["qsos_run"] += 1
            t = last_end = qso["end_sec"]
            pattern.advance(t)
            need_cq = rng.random() < cfg.dx_p_cq
        run["actual_end_sec"] = round(last_end, 3)

    def assign_exchanges(self, stations, qsos, overs):
        """
        Completează raportul trimis de fiecare parte și generează textul final al emisiilor cu raport.
        "serial": numerele de serie se atribuie în ordinea cronologică a QSO-urilor fiecărei stații.
        "cqzone": zona CQ a stației (aceeași în toate QSO-urile).
        `qsos` trebuie să fie deja sortat după start_sec.
        """
        sent = {}
        for q in qsos:
            for side, key in (("runner", "runner_sent"), ("caller", "caller_sent")):
                st = stations[q[side]]
                if self.cfg.exchange == "cqzone":
                    nr = f"{st['zone']:02d}"
                else:
                    nr = f"{st['serial']:03d}"
                    st["serial"] += 1
                q[key] = f"599 {nr}"
                sent[(q["qso_id"], side)] = nr
        for ov in overs:
            tmpl = ov.pop("_nr_template", None)
            if tmpl is not None:
                nr = sent[(ov["qso_id"], EXCHANGE_ROLES[ov["role"]])]
                self.render_over(ov, tmpl.replace(NR_PLACEHOLDER, nr))

    # --- interferențe CW --------------------------------------------------------------------------
    def schedule_cw(self, exclude):
        cfg, rng = self.cfg, self.rng
        events = []
        if not cfg.cw_qrm:
            return events
        duration_sec = cfg.duration_sec
        count = rng.poisson(cfg.cw_events_per_min * cfg.duration_min)
        # Indicative diferite de cele din concurs; dacă nu ajung (indicative sintetice), se repetă
        fake_calls = self.pool.pick(max(count, 1), rng, exclude=exclude, allow_repeat=True)
        for i in range(count):
            wpm = float(rng.uniform(16, 32))
            unit = 1.2 / wpm
            text = " ".join([CW_TEXTS[rng.integers(len(CW_TEXTS))].format(X=fake_calls[i])]
                            * int(rng.integers(1, 4)))
            levels, durs = build_morse_levels(text)
            n = int(np.ceil(durs.sum() * unit * cfg.sample_rate))
            if n / cfg.sample_rate > duration_sec - 4:
                continue
            s0 = int(rng.integers(cfg.sample_rate, duration_sec * cfg.sample_rate - n - cfg.sample_rate))
            snr = float(rng.uniform(*cfg.cw_snr_db_range))
            events.append({
                "kind": "cw",
                "start_sample": s0, "end_sample": s0 + n,
                "start_sec": s0 / cfg.sample_rate, "end_sec": (s0 + n) / cfg.sample_rate,
                "freq_hz": round(float(rng.uniform(-cfg.sample_rate * 0.42, cfg.sample_rate * 0.42)), 2),
                "wpm": round(wpm, 1),
                "snr_db": round(snr, 1),
                "amplitude": snr_to_amplitude(cfg, snr),
                "text": text,
                "_levels": levels, "_durs": durs, "_unit": unit,
            })
        return events

    # --- tot concursul ----------------------------------------------------------------------------
    def build(self):
        station_pool = self.pool
        if self.cfg.exchange == "cqzone":     # doar indicative cu zona CQ cunoscută
            station_pool = self.pool.filtered(lambda c: cq_zone(c) is not None)
        calls = station_pool.pick(self.cfg.stations, self.rng)
        if self.cfg.dx_split and self.cfg.dx_call and self.cfg.dx_call not in calls:
            calls[-1] = self.cfg.dx_call
        stations = {c: self.make_station(i, c) for i, c in enumerate(calls)}
        dx_runs = [self.make_dx_run(stations)] if self.cfg.dx_split else []
        runs, run_map = self.place_runs(stations, calls, dx_runs)
        overs, qsos = [], []
        for run in dx_runs:        # întâi DX-ul: apelanții lui își rezervă timpul înaintea celorlalte RUN-uri
            self.fill_dx(run, stations, calls, overs, qsos)
        for run in sorted(runs[len(dx_runs):], key=lambda r: r["start_sec"]):
            self.fill_run(run, stations, calls, overs, qsos)
        # Renumerotare cronologică a QSO-urilor
        qsos.sort(key=lambda q: q["start_sec"])
        remap = {q["qso_id"]: i + 1 for i, q in enumerate(qsos)}
        for q in qsos:
            q["qso_id"] = remap[q["qso_id"]]
        for ov in overs:
            if ov["qso_id"] is not None:
                ov["qso_id"] = remap[ov["qso_id"]]
        self.assign_exchanges(stations, qsos, overs)
        overs.sort(key=lambda o: o["start_sample"])
        for i, ov in enumerate(overs):
            ov["tx_id"] = i + 1
            ov["_station"]["tx_count"] += 1
        cw = self.schedule_cw(exclude=set(calls))
        return Contest(stations, runs, run_map, qsos, overs, cw, self.dx_summary(dx_runs, qsos))

    def dx_summary(self, dx_runs, qsos):
        if not dx_runs:
            return None
        cfg, run = self.cfg, dx_runs[0]
        f = run["center_freq_hz"]
        lo, hi = cfg.dx_up_khz
        rf = lambda hz: round((cfg.center_freq_hz + hz) / 1000.0, 3)   # noqa: E731
        return {
            "callsign": run["callsign"], "run_id": run["run_id"],
            "freq_hz": f, "mark_rf_khz": rf(f + cfg.shift_hz / 2),
            "up_khz": [lo, hi],
            "up_mark_rf_khz": [rf(f + lo * 1000 + cfg.shift_hz / 2), rf(f + hi * 1000 + cfg.shift_hz / 2)],
            "pattern": cfg.dx_pattern, "step_hz": cfg.dx_step_hz, "listen_bw_hz": cfg.dx_listen_bw_hz,
            "qsos": sum(1 for q in qsos if q["run_id"] == run["run_id"]),
            "note": "fiecare QSO al DX-ului are 'split': unde a ascultat DX-ul (listen_*), tiparul folosit "
                    "si apelantii (frecventa fiecaruia); cel lucrat are worked=true",
        }
