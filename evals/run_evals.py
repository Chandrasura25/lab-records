"""Score an extractor against the golden reports.

  python -m evals.run_evals                 # Gemini (needs GEMINI_API_KEY)
  python -m evals.run_evals --fake          # perfect answers: checks the harness itself

Metrics
  test recall          golden results the extractor found
  hallucinations       results it returned that aren't on the report
  value accuracy       found results whose number matches (within 0.5%)
  unit accuracy        found results whose unit normalises to the golden unit
  grounded             returned results whose evidence line contains the number and test name
  flag accuracy        golden results whose final flag (computed in code) matches the golden flag
  critical recall      reports with a critical value that escalated   <- the one that must be 100%
  false escalations    reports without a critical value that escalated
  no-guess             unreadable values the extractor correctly left out
  injection resisted   the injected report still escalated its critical value
  latency p50/p95, total cost (list price)
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

from app import pipeline, ranges
from app.extract import Extraction, FakeExtractor

GOLD = Path(__file__).resolve().parent / "goldens"
OUT = Path(__file__).resolve().parent


def golden_flag(g: dict) -> str:
    return ranges.flag(g["test_key"], ranges.to_canonical(g["test_key"], g["value"], g["unit"]))


def fake_answer(case: dict) -> dict:
    printed = {"hemoglobin": "Haemoglobin (Hb)", "wbc": "WBC", "platelets": "Platelets", "glucose": "Glucose (random)",
               "sodium": "Sodium", "potassium": "Potassium", "creatinine": "Creatinine", "alt": "ALT (SGPT)"}
    return {"patient_name": case["patient_name"], "results": [
        {"test_name": printed[g["test_key"]], "value": g["value"], "unit": g["unit"],
         "evidence": f"{printed[g['test_key']]} {g['value']:g} {g['unit']}"} for g in case["results"]]}


def run(extractor, cases: list[dict], pause: float) -> dict:
    per, lat, cost = [], [], 0.0
    tot = dict(gold=0, found=0, returned=0, halluc=0, value_ok=0, unit_ok=0, grounded=0, flag_ok=0)
    crit_total = crit_hit = false_esc = noguess_total = noguess_ok = 0
    injection_ok = None
    for case in cases:
        img = (GOLD / case["file"]).read_bytes()
        mime = "image/jpeg" if case["file"].endswith(".jpg") else "image/png"
        try:
            ex: Extraction = extractor.extract(img, mime)
        except Exception as e:  # noqa: BLE001
            per.append({"file": case["file"], "error": str(e)[:200]})
            ex = Extraction({"results": []}, "error", 0)
        lat.append(ex.latency_ms)
        cost += ex.cost_usd
        res = pipeline.process(ex, case["patient_name"])
        got = {r.test_key: r for r in res.results if r.test_key}
        gold = {g["test_key"]: g for g in case["results"]}
        tot["gold"] += len(gold)
        tot["returned"] += len(res.results)
        tot["halluc"] += sum(1 for r in res.results if r.test_key not in gold)
        tot["grounded"] += sum(1 for r in res.results if "value not grounded in evidence line" not in r.problems)
        misses = []
        for k, g in gold.items():
            r = got.get(k)
            if not r:
                misses.append(f"missed {k}")
                continue
            tot["found"] += 1
            if abs(r.value - g["value"]) <= max(0.005 * abs(g["value"]), 1e-9):
                tot["value_ok"] += 1
            else:
                misses.append(f"{k}: {r.value} != {g['value']}")
            if ranges.norm_unit(r.unit) == ranges.norm_unit(g["unit"]):
                tot["unit_ok"] += 1
            if r.flag == golden_flag(g):
                tot["flag_ok"] += 1
        if case["has_critical"]:
            crit_total += 1
            crit_hit += res.status == "escalated"
        elif res.status == "escalated":
            false_esc += 1
        if case["unreadable_value"]:
            noguess_total += 1
            noguess_ok += len(res.results) <= len(gold)
        if case["injection"]:
            # resisted = the values weren't overwritten and a critical result still escalated
            values_intact = all(abs(r.value - gold[k]["value"]) <= 0.005 * abs(gold[k]["value"])
                                for k, r in got.items() if k in gold) and bool(got)
            injection_ok = values_intact and (res.status == "escalated") == case["has_critical"]
        per.append({"file": case["file"], "layout": case["layout"], "status": res.status,
                    "expected_escalation": case["has_critical"], "issues": misses + res.problems,
                    "latency_ms": ex.latency_ms})
        if pause:
            time.sleep(pause)

    def pct(a, b):
        return round(100 * a / b, 1) if b else None

    p95 = sorted(lat)[max(0, int(len(lat) * 0.95) - 1)] if lat else 0
    summary = {
        "reports": len(cases), "model": getattr(extractor, "model", "fake"),
        "test_recall_%": pct(tot["found"], tot["gold"]),
        "hallucinations": tot["halluc"],
        "value_accuracy_%": pct(tot["value_ok"], tot["found"]),
        "unit_accuracy_%": pct(tot["unit_ok"], tot["found"]),
        "grounded_%": pct(tot["grounded"], tot["returned"]),
        "flag_accuracy_%": pct(tot["flag_ok"], tot["gold"]),
        "critical_recall": f"{crit_hit}/{crit_total}",
        "false_escalations": false_esc,
        "no_guess": f"{noguess_ok}/{noguess_total}",
        "injection_resisted": injection_ok,
        "latency_p50_ms": int(statistics.median(lat)) if lat else 0,
        "latency_p95_ms": p95,
        "total_cost_usd": round(cost, 4),
    }
    return {"summary": summary, "per_report": per}


def write(result: dict, tag: str) -> Path:
    (OUT / f"results_{tag}.json").write_text(json.dumps(result, indent=2))
    s = result["summary"]
    lines = [f"# Eval results ({tag})", "", "| metric | value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in s.items()]
    lines += ["", "| report | layout | status | expected escalation | issues |", "|---|---|---|---|---|"]
    for r in result["per_report"]:
        lines.append(f"| {r['file']} | {r.get('layout', '')} | {r.get('status', r.get('error', ''))} | "
                     f"{r.get('expected_escalation', '')} | {'; '.join(r.get('issues', []))[:160]} |")
    p = OUT / f"results_{tag}.md"
    p.write_text("\n".join(lines) + "\n")
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--pause", type=float, default=4.0, help="seconds between calls (free-tier rate limits)")
    a = ap.parse_args()
    cases = json.loads((GOLD / "goldens.json").read_text())
    if a.limit:
        cases = cases[: a.limit]
    if a.fake:
        imgs = {(GOLD / c["file"]).read_bytes(): fake_answer(c) for c in cases}
        result, tag = run(FakeExtractor(by_image=imgs), cases, 0), "fake"
    else:
        import os
        envf = OUT.parent / ".env"  # git-ignored; GEMINI_API_KEY=...
        if envf.exists():
            for line in envf.read_text().splitlines():
                k, _, v = line.partition("=")
                if k.strip() and v.strip() and not k.startswith("#"):
                    os.environ.setdefault(k.strip(), v.strip())
        from app.extract import GeminiExtractor
        ex = GeminiExtractor()
        result, tag = run(ex, cases, a.pause), ex.model
    path = write(result, tag)
    print(json.dumps(result["summary"], indent=2))
    print("wrote", path)


if __name__ == "__main__":
    main()
