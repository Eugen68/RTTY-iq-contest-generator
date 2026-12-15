#!/usr/bin/env python3
"""
Compara jurnalul RttyDecoder Skimmer (Skimmer_yyyyMMdd_HHmmssZ.txt) cu ground truth-ul generatorului.

Skimmer-ul reda WAV-ul IQ si scrie in jurnal, pentru fiecare statie gasita, timpul IQ (pozitia in fisier),
Mark-ul pe RF si indicativul recunoscut. Scriptul raspunde la:

  - Ce sesiuni RUN au fost gasite, cu indicativul corect, si in cat timp (pe intervale de SNR)?
  - Ce indicative raportate sunt gresite: inexistente in fisier (erori de decodare) sau ale altei statii
    (de exemplu un apelant luat drept statia RUN, sau o vecina)?
  - Cat de precis e Mark-ul raportat (si daca e decalat sistematic, de exemplu spectru inversat)?
  - Cate perechi confirmate ca RTTY nu corespund niciunui semnal (false), cate interferente CW au fost respinse?

Exemplu:
    python tools/score_skimmer.py out/rtty_contest_..._ground_truth.json Skimmer_20261215_101500Z.txt -v

Cand IQ-ul vine prin cablu virtual de la simulatorul FTDX10 (simulator/), timpul IQ din jurnal e timpul de la
pornirea skimmer-ului, nu pozitia in fisier; --sim-log Sim_*.txt (jurnalul simulatorului) le leaga:
    python tools/score_skimmer.py out/..._ground_truth.json Skimmer_....txt --sim-log out/Sim_..._Z.txt
"""
import argparse
import bisect
import datetime as dt
import json
import re
import statistics
import sys
from dataclasses import dataclass, field

# Ce nu cauta skimmer-ul (RttySkimmer): cate 3% din banda IQ la fiecare capat si tonurile la < 12 Hz de centru
EDGE_FRACTION = 0.03
DC_GUARD_HZ = 12.0

SNR_BINS = [(-99, 0, "sub 0 dB"), (0, 6, "0..6 dB"), (6, 12, "6..12 dB"), (12, 99, "peste 12 dB")]

LINE_RE = re.compile(r"^(\d\d:\d\d:\d\d)\s+(\d+):(\d\d)\.(\d)\s+(\S+)\s+(.*)$")
# Mark-ul e scris cu punct (InvariantCulture), dar randurile FINAL folosesc cultura Windows (virgula)
STATION_RE = re.compile(r"^#(\d+)\s+(-?\d+(?:[.,]\d+)?)\s+([+-]?\d+) dB  (.*)$")
CENTER_RE = re.compile(r"centrul\s+(\d+(?:[.,]\d+)?)\s*kHz")
STARTED_RE = re.compile(r"pornit (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC")
SIM_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z\s+\S+\s+(\S+)\s+pos\s+(-?\d+(?:\.\d+)?)")


@dataclass
class Event:
    t: float                 # timpul IQ (s), pozitia in fisier
    kind: str                # GASITA, CONFIRMATA, INDICATIV, ...
    sid: int = 0             # numarul statiei in skimmer
    mark_hz: float = 0.0     # Mark-ul pe RF (Hz)
    db: int = 0
    call: str = ""
    rest: str = ""
    wall: str = ""           # ora UTC din jurnal (HH:mm:ss)


@dataclass
class Journal:
    events: list = field(default_factory=list)
    center_hz: float = None
    started: dt.datetime = None   # pornirea skimmer-ului (UTC), din capul jurnalului


def parse_journal(lines):
    j = Journal()
    for line in lines:
        line = line.rstrip("\r\n")
        if not line:
            continue
        if line.startswith("#"):
            st = STARTED_RE.search(line)
            if st and j.started is None:
                j.started = dt.datetime.strptime(st.group(1), "%Y-%m-%d %H:%M:%S")
            continue
        m = LINE_RE.match(line)
        if not m:
            continue
        t = int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 10.0
        kind, details = m.group(5), m.group(6)
        s = STATION_RE.match(details)
        if s:
            rest = s.group(4)
            # coloana indicativului are 10 caractere (mai lunga daca indicativul e mai lung), apoi un spatiu
            call = "" if rest.startswith(" ") else rest.split(" ", 1)[0]
            j.events.append(Event(t, kind, int(s.group(1)), float(s.group(2).replace(",", ".")) * 1000.0, int(s.group(3)),
                                  call.upper(), rest[len(call):].strip(), m.group(1)))
        else:
            if kind in ("START", "CENTRU") and j.center_hz is None:
                c = CENTER_RE.search(details)
                if c:
                    j.center_hz = float(c.group(1).replace(",", ".")) * 1000.0
            j.events.append(Event(t, kind, rest=details, wall=m.group(1)))
    return j


def parse_sim_log(lines):
    """Jurnalul simulatorului FTDX10: [(ora UTC, eveniment, pozitia in fisier)]."""
    out = []
    for line in lines:
        m = SIM_RE.match(line.strip())
        if m:
            out.append((dt.datetime.fromisoformat(m.group(1)), m.group(2), float(m.group(3))))
    return out


def sim_position(sim, wall):
    """Pozitia din WAV la ora <wall>, dupa jurnalul simulatorului; None inainte de prima pornire."""
    pos, since, playing = None, None, False
    for t, kind, p in sim:
        if t > wall:
            break
        if kind in ("PLAY", "LOOP") or (kind == "SEEK" and playing):
            pos, since, playing = p, t, True
        elif kind in ("PAUSE", "STOP", "END", "SEEK"):
            pos, since, playing = p, t, False
    if pos is None:
        return None
    return pos + (wall - since).total_seconds() if playing else pos


def align_to_sim(journal, sim):
    """
    Muta timpul IQ al evenimentelor pe pozitia din WAV. Ora reala a unui eveniment = pornirea skimmer-ului + timpul
    IQ (numarat in esantioane, fara deriva); pornirea, cunoscuta la secunda, se rafineaza cu ora HH:mm:ss a
    randurilor (care e cel mult cu o secunda in urma orei reale). Evenimentele dinainte de PLAY se scot.
    """
    if journal.started is None:
        raise ValueError("jurnalul skimmer-ului nu are ora de pornire in cap")
    start = journal.started
    day = start.date()
    best = None
    for e in journal.events:
        if not e.wall:
            continue
        w = dt.datetime.combine(day, dt.time.fromisoformat(e.wall))
        if w < start - dt.timedelta(hours=12):
            w += dt.timedelta(days=1)          # trecerea de miezul noptii
        off = (w - start).total_seconds() - e.t
        best = off if best is None else max(best, off)
    shift = dt.timedelta(seconds=max(best or 0.0, 0.0))
    kept = []
    for e in journal.events:
        pos = sim_position(sim, start + shift + dt.timedelta(seconds=e.t))
        if pos is not None:
            e.t = pos
            kept.append(e)
    journal.events = kept
    return journal


def mark_at(tx, center_hz, t):
    """Mark-ul pe RF al unei emisii la momentul t (cu drift liniar)."""
    dur = max(tx["end_sec"] - tx["start_sec"], 1e-6)
    frac = min(max((t - tx["start_sec"]) / dur, 0.0), 1.0)
    return center_hz + tx["mark_freq_hz"] + tx["drift_hz"] * frac


class Truth:
    def __init__(self, gt, center_hz=None):
        self.gt = gt
        self.center = float(center_hz if center_hz is not None else gt.get("rf_center_hz", 0))
        self.fs = gt["sample_rate_hz"]
        self.shift = gt["config"]["shift_hz"]
        self.tx = sorted(gt["transmissions"], key=lambda o: o["start_sec"])
        self.by_call = {}
        for o in self.tx:
            self.by_call.setdefault(o["callsign"].upper(), []).append(o)
        self.starts = [o["start_sec"] for o in self.tx]

    def searchable(self, baseband_mark, drift=0.0):
        """Ambele tonuri sunt in zona cautata de skimmer (nu la margini, nu langa centru)."""
        edge = self.fs / 2.0 - EDGE_FRACTION * self.fs
        for f in (baseband_mark, baseband_mark - self.shift):
            for g in (f, f + drift):
                if abs(g) > edge or abs(g) < DC_GUARD_HZ:
                    return False
        return True

    def active(self, t, slack):
        """Emisiile in aer in jurul momentului t."""
        i = bisect.bisect_right(self.starts, t + slack)
        return [o for o in self.tx[:i] if o["end_sec"] >= t - slack]


def classify_call(truth, ev, tol_hz, latency):
    """Clasifica un indicativ din jurnal: (eticheta, emisia potrivita sau cea mai apropiata, diferenta Hz)."""
    txs = truth.by_call.get(ev.call)
    if not txs:
        # o bucata din indicativul unei statii de pe frecventa (de ex. HS0Z pentru HS0ZRR)
        for o in truth.active(ev.t - latency / 2, latency / 2 + 2.0):
            if ev.call in o["callsign"].upper() and abs(ev.mark_hz - mark_at(o, truth.center, ev.t)) <= tol_hz:
                return "trunchiat", o, ev.mark_hz - mark_at(o, truth.center, ev.t)
        return "inexistent", None, None
    best, best_key = None, None
    for o in txs:
        if not (o["start_sec"] - 2.0 <= ev.t <= o["end_sec"] + latency):
            dt = min(abs(ev.t - o["start_sec"]), abs(ev.t - o["end_sec"]))
        else:
            dt = 0.0
        df = ev.mark_hz - mark_at(o, truth.center, min(max(ev.t, o["start_sec"]), o["end_sec"]))
        key = (dt > 0, abs(df) > tol_hz, dt, abs(df))
        if best_key is None or key < best_key:
            best, best_key = o, key
    if best_key[0] or best_key[1]:
        return "alt loc", best, ev.mark_hz - mark_at(best, truth.center, best["end_sec"])
    df = ev.mark_hz - mark_at(best, truth.center, min(max(ev.t, best["start_sec"]), best["end_sec"]))
    return ("run" if best["role"].startswith("run") else "apelant"), best, df


def run_table(truth):
    """Sesiunile RUN care au emis: indicativ, Mark, prima emisie, ultima, SNR, daca sunt in zona cautata."""
    runs = []
    for r in truth.gt["run_sessions"]:
        own = [o for o in truth.tx if o["run_id"] == r["run_id"] and o["role"].startswith("run")
               and o["callsign"] == r["callsign"]]
        if not own:
            continue
        runs.append({
            "run_id": r["run_id"], "call": r["callsign"].upper(), "snr": r["snr_db"],
            "mark_bb": r["center_freq_hz"] + truth.shift / 2, "drift": r.get("drift_total_hz", 0.0),
            "first": own[0]["start_sec"], "last": own[-1]["end_sec"], "own": own,
            "searchable": truth.searchable(r["center_freq_hz"] + truth.shift / 2, r.get("drift_total_hz", 0.0)),
        })
    return runs


def score(gt, journal, tol_hz=30.0, latency=30.0, center_hz=None):
    truth = Truth(gt, center_hz if center_hz is not None else (gt.get("rf_center_hz") or journal.center_hz))
    calls = [e for e in journal.events if e.kind == "INDICATIV" and e.call]
    found = [e for e in journal.events if e.kind == "GASITA"]
    confirmed = [e for e in journal.events if e.kind == "CONFIRMATA"]
    rejected = [e for e in journal.events if e.kind == "RESPINSA"]

    # 1. fiecare indicativ raportat
    rows = []
    for e in calls:
        label, tx, df = classify_call(truth, e, tol_hz, latency)
        rows.append((e, label, tx, df))

    # 2. sesiunile RUN: gasite cu indicativul corect?
    runs = run_table(truth)
    for r in runs:
        hits = [(e, df) for e, label, tx, df in rows
                if label == "run" and e.call == r["call"] and tx["run_id"] == r["run_id"]]
        r["hit"] = hits[0] if hits else None
        r["time_to_id"] = (hits[0][0].t - r["first"]) if hits else None
        # detectata (pereche gasita aproape de Mark, in timpul sesiunii), chiar fara indicativ
        mark_rf = truth.center + r["mark_bb"]
        r["detected"] = any(abs(e.mark_hz - mark_rf) <= tol_hz + abs(r["drift"]) and
                            r["first"] - 2 <= e.t <= r["last"] + latency for e in found + confirmed)

    # 3. perechi confirmate care nu corespund niciunui semnal RTTY in aer
    false_pairs = []
    for e in confirmed:
        near = [o for o in truth.active(e.t, 6.0)
                if abs(e.mark_hz - mark_at(o, truth.center, e.t)) <= tol_hz]
        if not near:
            false_pairs.append(e)

    # ce s-a intamplat cu fiecare pereche falsa: cat a stat in lista, ce indicativ a primit, cat de departe e
    # de cel mai apropiat ton real (Mark sau Space)
    by_sid = {}
    for e in journal.events:
        if e.sid:
            by_sid.setdefault(e.sid, []).append(e)
    ghosts = []
    for e in false_pairs:
        later = by_sid.get(e.sid, [])
        gone = next((x for x in later if x.kind == "SCOASA" and x.t >= e.t), None)
        tones = [(o["callsign"], mark_at(o, truth.center, e.t) - d)
                 for o in truth.active(e.t, 6.0) for d in (0.0, truth.shift)]
        near = min(tones, key=lambda c: abs(c[1] - e.mark_hz)) if tones else None
        ghosts.append({"ev": e, "life": (gone.t - e.t) if gone else None, "why": gone.rest if gone else "",
                       "calls": [x.call for x in later if x.kind == "INDICATIV" and x.call],
                       "near": near})

    # statii cu indicativul corect scoase din lista desi RUN-ul lor mai emite (isi pierd istoricul)
    good_sids = {e.sid: tx for e, label, tx, _ in rows if label == "run"}
    dropped = []
    for e in journal.events:
        if e.kind == "SCOASA" and e.sid in good_sids:
            tx = good_sids[e.sid]
            again = next((o for o in truth.by_call[tx["callsign"].upper()]
                          if o["run_id"] == tx["run_id"] and e.t < o["start_sec"] < e.t + 60), None)
            if again:
                dropped.append((e, tx["callsign"], again["start_sec"] - e.t))

    return {"truth": truth, "rows": rows, "runs": runs, "found": found, "confirmed": confirmed,
            "rejected": rejected, "false_pairs": false_pairs, "ghosts": ghosts, "dropped": dropped,
            "tol_hz": tol_hz, "journal_center": journal.center_hz}


def pct(a, b):
    return f"{a}/{b} ({100.0 * a / b:.0f}%)" if b else f"{a}/0"


def report(res, verbose=False, out=sys.stdout):
    truth, rows, runs = res["truth"], res["rows"], res["runs"]
    w = out.write
    w(f"Centru RF: ground truth {truth.center / 1000:.3f} kHz")
    if res["journal_center"] is not None:
        w(f", jurnal {res['journal_center'] / 1000:.3f} kHz")
        if abs(res["journal_center"] - truth.center) > 500:
            w("  <-- DIFERIT: verifica centrul in Setari > SDR")
    w(f" | toleranta Mark {res['tol_hz']:.0f} Hz\n\n")

    # --- sesiuni RUN
    srch = [r for r in runs if r["searchable"]]
    w(f"SESIUNI RUN: {len(runs)} in fisier, {len(srch)} in zona cautata de skimmer "
      f"(fara marginile de {EDGE_FRACTION * 100:.0f}% si +-{DC_GUARD_HZ:.0f} Hz in jurul centrului)\n")
    hit = [r for r in srch if r["hit"]]
    w(f"  Indicativ corect:  {pct(len(hit), len(srch))}\n")
    w(f"  Doar detectate:    {pct(sum(1 for r in srch if r['detected'] and not r['hit']), len(srch))}"
      " (pereche gasita, fara indicativul corect)\n")
    w(f"  Ratate complet:    {pct(sum(1 for r in srch if not r['detected'] and not r['hit']), len(srch))}\n")
    tti = sorted(r["time_to_id"] for r in hit)
    if tti:
        w(f"  Timp pana la indicativ (de la primul CQ): median {statistics.median(tti):.1f} s, "
          f"90% sub {tti[int(0.9 * (len(tti) - 1))]:.1f} s\n")
    w("  Pe SNR (dB in 2500 Hz, inainte de fading):\n")
    for lo, hi, name in SNR_BINS:
        b = [r for r in srch if lo <= r["snr"] < hi]
        if b:
            w(f"    {name:<12} {pct(sum(1 for r in b if r['hit']), len(b))}\n")

    # --- indicative raportate
    labels = {}
    for _, label, _, _ in rows:
        labels[label] = labels.get(label, 0) + 1
    n = len(rows)
    w(f"\nINDICATIVE RAPORTATE (evenimente INDICATIV): {n}\n")
    w(f"  Statia RUN de pe frecventa:        {pct(labels.get('run', 0), n)}\n")
    w(f"  Un apelant de pe frecventa:        {pct(labels.get('apelant', 0), n)}\n")
    w(f"  Statie reala, alta frecventa/timp: {pct(labels.get('alt loc', 0), n)}\n")
    w(f"  Trunchiat (bucata din indicativ):  {pct(labels.get('trunchiat', 0), n)}\n")
    w(f"  Inexistent in fisier (eroare):     {pct(labels.get('inexistent', 0), n)}\n")
    dfs = [df for _, label, _, df in rows if label in ("run", "apelant")]
    if dfs:
        adf = sorted(abs(d) for d in dfs)
        w(f"  Eroarea Mark-ului: medie {statistics.mean(dfs):+.1f} Hz, |eroare| mediana {statistics.median(adf):.1f} Hz, "
          f"max {adf[-1]:.1f} Hz\n")
    # decalaj sistematic: indicative corecte ca statie, dar toate pe alta frecventa
    off = [df for _, label, _, df in rows if label == "alt loc" and df is not None]
    if len(off) >= 5 and labels.get("alt loc", 0) > labels.get("run", 0):
        med = statistics.median(off)
        w(f"  Atentie: multe indicative au Mark-ul decalat (median {med:+.0f} Hz). "
          f"{'Spectru inversat?' if abs(med) > 200 else 'Raporteaza Space-ul in loc de Mark?' if abs(abs(med) - truth.shift) < 20 else ''}\n")

    # --- perechi
    cw = len(truth.gt.get("cw_qrm_events", []))
    w(f"\nPERECHI: {len(res['found'])} gasite, {len(res['confirmed'])} confirmate RTTY, "
      f"{len(res['rejected'])} respinse (in fisier: {cw} interferente CW)\n")
    w(f"  Confirmate fara niciun semnal RTTY la +-{res['tol_hz']:.0f} Hz: {pct(len(res['false_pairs']), len(res['confirmed']))}\n")
    gh = res["ghosts"]
    if gh:
        lives = sorted(g["life"] for g in gh if g["life"] is not None)
        w(f"    scoase singure: {len(lives)}/{len(gh)}"
          + (f", dupa median {statistics.median(lives):.1f} s" if lives else "")
          + f"; cu indicativ afisat: {sum(1 for g in gh if g['calls'])}\n")
    if res["dropped"]:
        w(f"  Statii corecte scoase din lista desi mai emit: {len(res['dropped'])}"
          " (isi pierd textul si indicativul pana la regasire)\n")

    if verbose:
        bad = [(e, label, tx, df) for e, label, tx, df in rows if label in ("inexistent", "alt loc", "trunchiat")]
        if bad:
            w("\nINDICATIVE GRESITE\n")
            for e, label, tx, df in bad:
                where = ""
                if tx is not None:
                    where = (f" -> {tx['callsign']} a emis la {tx['start_sec']:.0f}-{tx['end_sec']:.0f} s, "
                             f"Mark {truth.center / 1000 + tx['mark_freq_hz'] / 1000:.3f} kHz ({df:+.0f} Hz)")
                w(f"  {mmss(e.t)}  #{e.sid:<4} {e.mark_hz / 1000:10.2f}  {e.call:<10} {label}{where}\n")
        if res["ghosts"]:
            w("\nPERECHI FALSE (confirmate RTTY fara statie pe Mark)\n")
            for g in res["ghosts"]:
                e, near = g["ev"], g["near"]
                where = f"cel mai apropiat ton: {near[0]} la {e.mark_hz - near[1]:+.0f} Hz" if near else ""
                fate = (f"scoasa dupa {g['life']:.1f} s ({g['why'][:50]})" if g["life"] is not None
                        else "ramasa in lista")
                calls = (" | indicativ: " + " ".join(g["calls"])) if g["calls"] else ""
                w(f"  {mmss(e.t)}  #{e.sid:<4} {e.mark_hz / 1000:10.2f}  {where}; {fate}{calls}\n")
        if res["dropped"]:
            w("\nSTATII CORECTE SCOASE DIN LISTA DESI MAI EMIT\n")
            for e, call, dt in res["dropped"]:
                w(f"  {mmss(e.t)}  #{e.sid:<4} {e.mark_hz / 1000:10.2f}  {call:<10} emite din nou dupa {dt:.0f} s; "
                  f"{e.rest[:70]}\n")
        missed = [r for r in srch if not r["hit"]]
        if missed:
            w("\nSESIUNI RUN FARA INDICATIV CORECT\n")
            for r in sorted(missed, key=lambda r: r["first"]):
                said = sorted({e.call for e, label, tx, df in rows
                               if abs(e.mark_hz - truth.center - r["mark_bb"]) <= res["tol_hz"]
                               and r["first"] - 2 <= e.t <= r["last"] + 30})
                w(f"  {mmss(r['first'])}-{mmss(r['last'])}  {r['call']:<10} Mark "
                  f"{(truth.center + r['mark_bb']) / 1000:10.3f} kHz  SNR {r['snr']:+5.1f}  "
                  f"{'detectata' if r['detected'] else 'nedetectata'}"
                  f"{'; jurnalul spune: ' + ' '.join(said) if said else ''}\n")


def mmss(t):
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


def main(argv=None):
    p = argparse.ArgumentParser(description="Scorul RttyDecoder Skimmer fata de ground truth-ul generatorului.")
    p.add_argument("ground_truth", help="..._ground_truth.json")
    p.add_argument("journal", help="jurnalul skimmer-ului (Skimmer_yyyyMMdd_HHmmssZ.txt)")
    p.add_argument("--tol-hz", type=float, default=30.0, help="toleranta Mark-ului (implicit %(default)s Hz)")
    p.add_argument("--latency", type=float, default=30.0,
                   help="cat de tarziu dupa o emisie poate aparea indicativul ei (implicit %(default)s s)")
    p.add_argument("--center-khz", type=float, default=None,
                   help="centrul RF, daca ground truth-ul nu il are (fisiere generate inainte de 0.4)")
    p.add_argument("--sim-log", default=None,
                   help="jurnalul simulatorului FTDX10 (Sim_*.txt), cand IQ-ul a venit prin cablu virtual")
    p.add_argument("-v", "--verbose", action="store_true", help="lista indicativelor gresite si a sesiunilor ratate")
    a = p.parse_args(argv)
    with open(a.ground_truth, encoding="utf-8") as f:
        gt = json.load(f)
    with open(a.journal, encoding="utf-8-sig") as f:
        journal = parse_journal(f)
    if a.sim_log:
        with open(a.sim_log, encoding="utf-8-sig") as f:
            sim = parse_sim_log(f)
        if not sim:
            p.error("jurnalul simulatorului nu are niciun eveniment")
        try:
            align_to_sim(journal, sim)
        except ValueError as e:
            p.error(str(e))
    if not journal.events:
        p.error("jurnalul nu are niciun eveniment (e un fisier Skimmer_*.txt?)")
    center = a.center_khz * 1000 if a.center_khz is not None else None
    if center is None and not gt.get("rf_center_hz") and journal.center_hz is None:
        p.error("centrul RF lipseste: da-l cu --center-khz")
    report(score(gt, journal, a.tol_hz, a.latency, center), a.verbose)


if __name__ == "__main__":
    main()
