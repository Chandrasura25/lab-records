"""Extraction -> checks -> flags -> a decision about who needs to look at it.

Statuses:
  ok            every result read, grounded and in range or merely high/low
  escalated     at least one critical value: an alert goes to the patient's doctor
  needs_review  something we can't trust (ungrounded value, unknown test/unit, name mismatch,
                nothing extracted): a person checks it before anyone relies on it
A critical value always escalates, even if the report also needs review.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import ranges
from .extract import Extraction


@dataclass
class Result:
    test_name: str
    value: float
    unit: str
    evidence: str
    test_key: str | None = None
    canonical_value: float | None = None
    canonical_unit: str | None = None
    flag: str | None = None
    problems: list[str] = field(default_factory=list)


@dataclass
class Processed:
    status: str
    results: list[Result]
    problems: list[str]
    patient_name: str | None
    report_date: str | None
    lab_name: str | None
    notes: str | None

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def _number_forms(v: float) -> set[str]:
    forms = {f"{v:g}", f"{v:.1f}", f"{v:.2f}", str(int(v)) if float(v).is_integer() else f"{v:g}"}
    forms |= {f.replace(".", ",") for f in forms}
    return forms


def grounded(r: Result) -> bool:
    """The evidence line must contain both the number and the test name (or a known alias)."""
    ev = r.evidence.lower()
    nums = set(re.findall(r"\d+(?:[.,]\d+)?", ev))
    if not (_number_forms(r.value) & nums):
        return False
    names = {r.test_name.lower()}
    if r.test_key:
        names |= set(ranges.TESTS[r.test_key].aliases)
    return any(re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", ev) for n in names if n)


def _name_tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z]+", s.lower()) if len(t) > 1}


def names_match(on_report: str | None, on_record: str) -> bool:
    if not on_report:
        return False
    a, b = _name_tokens(on_report), _name_tokens(on_record)
    return len(a & b) >= min(2, len(b))


def process(ex: Extraction, record_name: str) -> Processed:
    data = ex.data or {}
    problems: list[str] = []
    results: list[Result] = []
    for raw in data.get("results") or []:
        try:
            r = Result(str(raw["test_name"]), float(raw["value"]), str(raw["unit"]), str(raw.get("evidence", "")))
        except (KeyError, TypeError, ValueError):
            problems.append("malformed result from extractor")
            continue
        r.test_key = ranges.match_test(r.test_name)
        if not r.test_key:
            r.problems.append("unknown test")
        else:
            cv = ranges.to_canonical(r.test_key, r.value, r.unit)
            if cv is None:
                r.problems.append(f"unknown unit '{r.unit}'")
            else:
                r.canonical_value = round(cv, 3)
                r.canonical_unit = ranges.TESTS[r.test_key].unit
                r.flag = ranges.flag(r.test_key, cv)
        if not grounded(r):
            r.problems.append("value not grounded in evidence line")
        results.append(r)

    if not results:
        problems.append("no results extracted")
    if not names_match(data.get("patient_name"), record_name):
        problems.append("patient name on report does not match the record")
    if any(r.problems for r in results):
        problems.append("some results need a person to check them")

    # A critical flag only counts when the value itself is grounded; an ungrounded critical still
    # escalates (safer to page a doctor about a misread than to miss a real one).
    critical = any(r.flag and ranges.is_critical(r.flag) for r in results)
    status = "escalated" if critical else ("needs_review" if problems else "ok")
    return Processed(status, results, problems, data.get("patient_name"), data.get("report_date"),
                     data.get("lab_name"), data.get("notes"))
