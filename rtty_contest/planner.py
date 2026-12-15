"""Planificarea concursului: sesiuni RUN, QSO-uri, emisii, numere de serie și interferențe CW."""
from dataclasses import dataclass, field

import numpy as np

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

CW_TEXTS = ["CQ CQ DE {X} {X} K", "{X} 5NN TU", "TEST {X}", "QRL?", "CQ TEST {X} {X}", "R TU 73 {X}"]

TX_FRAMING = "LTRS + '\\r\\n' + text + ' '"   # cum e încadrat fiecare text la emisie
NR_PLACEHOLDER = "{NR}"   # înlocuit cu numărul de serie real după ordonarea cronologică a QSO-urilor


def is_busy(st, a, b):
    return any(s < b and e > a for s, e in st["busy"])


def interval_dist(a, b):
    return max(0.0, b[0] - a[1], a[0] - b[1])


@dataclass
class Contest:
    stations: dict
    runs: list
    run_map: np.ndarray
    qsos: list
    overs: list
    cw_events: list = field(default_factory=list)


class Planner:
    def __init__(self, cfg, rng, pool):
        self.cfg = cfg
        self.rng = rng
        self.pool = pool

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
        return self.cfg.max_caller_offset_hz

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

    def place_runs(self, stations, calls):
        cfg, rng = self.cfg, self.rng
        duration_sec = cfg.duration_sec
        margin = cfg.sample_rate / 2.0 - 220.0
        spread_std = margin / 2.1
        off = self.caller_offset_reserve()
        run_map = np.zeros(duration_sec, dtype=int)
        runs = []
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
    def try_qso(self, run, stations, calls, t):
        cfg, rng = self.cfg, self.rng
        R = run["callsign"]
        rst = stations[R]
        t_call = t + rng.uniform(*cfg.turnaround_sec)
        cands = [c for c in calls if c != R and not is_busy(stations[c], t_call - 1, t_call + cfg.qso_est_sec)]
        if not cands:
            return None
        # Favorizăm stațiile care au apărut mai rar, ca toate stațiile să fie auzite
        w = np.array([1.0 / (1 + stations[c]["qsos_call"] + stations[c]["qsos_run"]) ** 1.5 for c in cands])
        C = cands[rng.choice(len(cands), p=w / w.sum())]
        cst = stations[C]
        offset = float(rng.uniform(-cfg.max_caller_offset_hz, cfg.max_caller_offset_hz))
        c_snr = round(cst["base_snr_db"] + float(rng.normal(0, cfg.snr_jitter_db)), 1)
        # Numerele de serie se atribuie mai târziu, în ordine cronologică (vezi assign_serials)
        seq = [
            ("caller_call", cst, self.fmt_msg(cst, "call", R=R, C=C)),
            ("run_exch",    rst, self.fmt_msg(rst, "exch_run", R=R, C=C, NR=NR_PLACEHOLDER)),
            ("caller_exch", cst, self.fmt_msg(cst, "exch_call", R=R, C=C, NR=NR_PLACEHOLDER)),
            ("run_tu",      rst, self.fmt_msg(rst, "tu", R=R, C=C)),
        ]
        overs = []
        tt = t_call
        for role, st, text in seq:
            if st is rst:
                ov = self.make_over(st, role, tt, text, self.run_freq_at(run, tt), run["_drift_rate"],
                                    run["snr_db"], run["run_id"])
            else:
                ov = self.make_over(st, role, tt, text, self.run_freq_at(run, tt) + offset, 0.0,
                                    c_snr, run["run_id"])
            overs.append(ov)
            tt = ov["end_sec"] + rng.uniform(*cfg.turnaround_sec)
        q_start, q_end = overs[0]["start_sec"], overs[-1]["end_sec"]
        if q_end > run["end_sec"] or is_busy(cst, q_start - 1, q_end + 1):
            return None
        qso = {
            "runner": R, "caller": C,
            "start_sec": q_start, "end_sec": q_end,
            "freq_hz": round(self.run_freq_at(run, q_start), 2),
            "caller_offset_hz": round(offset, 2),
        }
        return C, overs, qso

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
            next_is_cq = rng.random() >= cfg.p_direct_caller
        run["actual_end_sec"] = round(last_end, 3)

    def assign_serials(self, stations, qsos, overs):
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
                self.render_over(ov, tmpl.replace(NR_PLACEHOLDER, sent[(ov["qso_id"], side_of[ov["role"]])]))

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
        calls = self.pool.pick(self.cfg.stations, self.rng)
        stations = {c: self.make_station(i, c) for i, c in enumerate(calls)}
        runs, run_map = self.place_runs(stations, calls)
        overs, qsos = [], []
        for run in sorted(runs, key=lambda r: r["start_sec"]):
            self.fill_run(run, stations, calls, overs, qsos)
        # Renumerotare cronologică a QSO-urilor
        qsos.sort(key=lambda q: q["start_sec"])
        remap = {q["qso_id"]: i + 1 for i, q in enumerate(qsos)}
        for q in qsos:
            q["qso_id"] = remap[q["qso_id"]]
        for ov in overs:
            if ov["qso_id"] is not None:
                ov["qso_id"] = remap[ov["qso_id"]]
        self.assign_serials(stations, qsos, overs)
        overs.sort(key=lambda o: o["start_sample"])
        for i, ov in enumerate(overs):
            ov["tx_id"] = i + 1
            ov["_station"]["tx_count"] += 1
        cw = self.schedule_cw(exclude=set(calls))
        return Contest(stations, runs, run_map, qsos, overs, cw)
