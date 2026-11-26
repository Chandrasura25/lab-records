"""Reference ranges, unit conversion and flagging.

Flags are always computed here, in code, from the extracted number and unit. The model never
decides whether a value is normal, so a misleading report (or an instruction hidden in one) can't
turn a critical result into a normal one.

Ranges are illustrative adult ranges for a demo, not clinical guidance.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Test:
    key: str
    name: str
    unit: str                      # canonical unit
    low: float
    high: float
    crit_low: float | None
    crit_high: float | None
    aliases: tuple[str, ...]
    units: dict[str, float]        # accepted unit -> factor to canonical


TESTS: dict[str, Test] = {t.key: t for t in [
    Test("hemoglobin", "Haemoglobin", "g/dL", 12.0, 17.5, 7.0, 20.0,
         ("hemoglobin", "haemoglobin", "hb", "hgb"), {"g/dl": 1.0, "g/l": 0.1}),
    Test("wbc", "White blood cells", "10^9/L", 4.0, 11.0, 2.0, 30.0,
         ("wbc", "white blood cells", "white cell count", "wcc", "leukocytes"),
         {"10^9/l": 1.0, "x10^9/l": 1.0, "10*9/l": 1.0, "10^3/ul": 1.0, "k/ul": 1.0}),
    Test("platelets", "Platelets", "10^9/L", 150, 400, 20, 1000,
         ("platelets", "plt", "platelet count"),
         {"10^9/l": 1.0, "x10^9/l": 1.0, "10*9/l": 1.0, "10^3/ul": 1.0, "k/ul": 1.0}),
    Test("glucose", "Glucose (random)", "mmol/L", 3.9, 7.8, 2.8, 25.0,
         ("glucose", "random glucose", "blood glucose", "rbs", "glucose (random)"),
         {"mmol/l": 1.0, "mg/dl": 1 / 18.0}),
    Test("sodium", "Sodium", "mmol/L", 135, 145, 120, 160,
         ("sodium", "na", "na+"), {"mmol/l": 1.0, "meq/l": 1.0}),
    Test("potassium", "Potassium", "mmol/L", 3.5, 5.1, 2.8, 6.2,
         ("potassium", "k", "k+"), {"mmol/l": 1.0, "meq/l": 1.0}),
    Test("creatinine", "Creatinine", "umol/L", 45, 110, None, 500,
         ("creatinine", "creat", "cr"), {"umol/l": 1.0, "µmol/l": 1.0, "μmol/l": 1.0, "mg/dl": 88.4}),
    Test("alt", "ALT", "U/L", 7, 56, None, 1000,
         ("alt", "alanine aminotransferase", "sgpt", "alt (sgpt)"), {"u/l": 1.0, "iu/l": 1.0}),
]}

_ALIAS = {a: t.key for t in TESTS.values() for a in t.aliases}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def match_test(name: str) -> str | None:
    n = _norm(name)
    if n in _ALIAS:
        return _ALIAS[n]
    n2 = re.sub(r"[^a-z0-9+ ()]", "", n).strip()
    if n2 in _ALIAS:
        return _ALIAS[n2]
    # "Haemoglobin (Hb)" -> try "haemoglobin", then "hb"
    outside = re.sub(r"\(.*?\)", "", n2).strip()
    inside = re.findall(r"\((.*?)\)", n2)
    for cand in [outside, *inside]:
        if cand.strip() in _ALIAS:
            return _ALIAS[cand.strip()]
    return None


def norm_unit(unit: str) -> str:
    u = _norm(unit).replace(" ", "").replace("×", "x").replace("mcmol", "umol")
    return u


def to_canonical(key: str, value: float, unit: str) -> float | None:
    """Convert to the test's canonical unit. None if the unit isn't one we know for this test."""
    factor = TESTS[key].units.get(norm_unit(unit))
    return None if factor is None else value * factor


def flag(key: str, canonical_value: float) -> str:
    t = TESTS[key]
    v = canonical_value
    if t.crit_low is not None and v < t.crit_low:
        return "critical_low"
    if t.crit_high is not None and v > t.crit_high:
        return "critical_high"
    if v < t.low:
        return "low"
    if v > t.high:
        return "high"
    return "normal"


def is_critical(f: str) -> bool:
    return f.startswith("critical")
