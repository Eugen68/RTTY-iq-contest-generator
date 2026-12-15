#!/usr/bin/env python3
"""
Verifică regulile (invariantele) pe care trebuie să le respecte un ground truth generat:

  - o stație nu emite de două ori în același timp și nu e în două locuri deodată (RUN / QSO);
  - numerele de serie ale fiecărei stații cresc în timp (schimb "serial"),
    sau zona CQ a fiecărei stații e mereu aceeași (schimb "cqzone");
  - pe aceeași frecvență RUN emisiile nu se suprapun (în afară de apelurile simultane dintr-un pile-up);
  - fiecare pile-up are exact un câștigător, iar QSO-ul îl marchează ca pile-up;
  - emisiile simultane de pe frecvențe diferite respectă distanța minimă între tonuri;
  - toate emisiile sunt în interiorul fișierului și al benzii;
  - textul emisiilor cu raport conține numărul de serie din log-ul de QSO-uri.

Exemplu:
    python tools/check_ground_truth.py out/rtty_contest_..._ground_truth.json
"""
import argparse
import collections
import json
import sys


def check(gt):
    """Întoarce (dict regulă -> [exemple de încălcări], spațierea minimă găsită între tonuri)."""
    tx = gt["transmissions"]
    qsos = gt["qsos"]
    cfg = gt["config"]
    bad = collections.defaultdict(list)

    # 1. o stație nu emite de două ori simultan
    by_call = collections.defaultdict(list)
    for t in tx:
        by_call[t["callsign"]].append(t)
    for call, lst in by_call.items():
        lst.sort(key=lambda t: t["start_sec"])
        for a, b in zip(lst, lst[1:]):
            if b["start_sec"] < a["end_sec"]:
                bad["statie care emite de doua ori simultan"].append((call, a["tx_id"], b["tx_id"]))

    # 2. numerele de serie cresc în timp / zona CQ e constantă
    exchange = cfg.get("exchange", "serial")
    sent = collections.defaultdict(list)
    for q in qsos:
        sent[q["runner"]].append((q["start_sec"], int(q["runner_sent"].split()[1]), q["qso_id"]))
        sent[q["caller"]].append((q["start_sec"], int(q["caller_sent"].split()[1]), q["qso_id"]))
    for call, lst in sent.items():
        lst.sort()
        for (t1, n1, q1), (t2, n2, q2) in zip(lst, lst[1:]):
            if exchange == "serial" and n2 <= n1:
                bad["numar de serie necrescator in timp"].append((call, q1, n1, q2, n2))
            if exchange == "cqzone" and n2 != n1:
                bad["zona CQ diferita pentru aceeasi statie"].append((call, q1, n1, q2, n2))

    # 3. pe aceeași frecvență RUN emisiile nu se suprapun
    by_run = collections.defaultdict(list)
    for t in tx:
        by_run[t["run_id"]].append(t)
    for run_id, lst in by_run.items():
        lst.sort(key=lambda t: t["start_sec"])
        for i, a in enumerate(lst):
            for b in lst[i + 1:]:
                if b["start_sec"] >= a["end_sec"]:
                    break
                same_pileup = a.get("pileup_id") is not None and a.get("pileup_id") == b.get("pileup_id")
                if not same_pileup:
                    bad["emisii suprapuse pe aceeasi frecventa"].append((run_id, a["tx_id"], b["tx_id"]))

    # 3b. pile-up: exact un câștigător (caller_call), restul pileup_call, QSO-ul marcat ca pile-up
    by_qso_events = {q["qso_id"]: q for q in qsos}
    pileups = collections.defaultdict(list)
    for t in tx:
        if t.get("pileup_id") is not None:
            pileups[t["pileup_id"]].append(t)
    for pid, lst in pileups.items():
        roles = sorted(t["role"] for t in lst)
        q = by_qso_events.get(lst[0]["qso_id"])
        if roles.count("caller_call") != 1 or len(lst) < 2 or set(roles) - {"caller_call", "pileup_call"}:
            bad["pile-up incorect"].append((pid, roles))
        elif q is None or "pileup" not in q.get("events", []) or \
                sorted(q["pileup_callers"]) != sorted(t["callsign"] for t in lst if t["role"] == "pileup_call"):
            bad["pile-up nemarcat corect in QSO"].append(pid)

    # 4. distanța între tonurile emisiilor simultane (frecvențe RUN diferite), inclusiv drift
    min_spacing = float("inf")
    ev = sorted(tx, key=lambda t: t["start_sec"])
    for i, a in enumerate(ev):
        for b in ev[i + 1:]:
            if b["start_sec"] >= a["end_sec"]:
                break
            if a["run_id"] == b["run_id"]:
                continue
            for fa in (a["mark_freq_hz"], a["space_freq_hz"]):
                for fb in (b["mark_freq_hz"], b["space_freq_hz"]):
                    for da in (0.0, a["drift_hz"]):
                        for db in (0.0, b["drift_hz"]):
                            d = abs(fa + da - fb - db)
                            min_spacing = min(min_spacing, d)
                            if d < cfg["min_tone_spacing_hz"] - 1e-6:
                                bad["tonuri prea apropiate"].append((a["tx_id"], b["tx_id"], round(d, 1)))

    # 5. în interiorul fișierului și al benzii
    half_band = gt["sample_rate_hz"] / 2
    for t in tx:
        if t["start_sec"] < 0 or t["end_sec"] > gt["duration_sec"]:
            bad["emisie in afara fisierului"].append(t["tx_id"])
        if max(abs(t["mark_freq_hz"]), abs(t["space_freq_hz"])) + abs(t["drift_hz"]) > half_band:
            bad["emisie in afara benzii"].append(t["tx_id"])

    # 6. textul conține numărul de serie din log
    by_qso = {q["qso_id"]: q for q in qsos}
    for t in tx:
        key = {"run_exch": "runner_sent", "run_nr_repeat": "runner_sent", "caller_exch": "caller_sent"}.get(t["role"])
        if key and by_qso[t["qso_id"]][key].split()[1] not in t["text"].split():
            bad["numarul de serie din text difera de log"].append(t["tx_id"])

    # 7. o stație nu e în două locuri deodată (sesiune RUN sau QSO ca apelant)
    busy = collections.defaultdict(list)
    for q in qsos:
        busy[q["caller"]].append((q["start_sec"], q["end_sec"], f"qso {q['qso_id']}"))
    for r in gt["run_sessions"]:
        busy[r["callsign"]].append((r["start_sec"], r["end_sec"], f"run {r['run_id']}"))
    for call, lst in busy.items():
        lst.sort()
        for a, b in zip(lst, lst[1:]):
            if b[0] < a[1]:
                bad["statie in doua locuri deodata"].append((call, a[2], b[2]))

    return dict(bad), min_spacing


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ground_truth")
    args = p.parse_args()
    gt = json.load(open(args.ground_truth, encoding="utf-8"))
    bad, min_spacing = check(gt)
    print(f"Emisii: {len(gt['transmissions'])} | QSO-uri: {len(gt['qsos'])} | "
          f"spatierea minima intre tonuri: {min_spacing:.1f} Hz")
    for rule, items in bad.items():
        print(f"  INCALCAT: {rule}: {len(items)} cazuri, ex. {items[:3]}")
    if not bad:
        print("Toate regulile sunt respectate.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
