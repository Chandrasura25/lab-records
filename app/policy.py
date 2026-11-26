"""Who may do what to which patient's data, and which fields they get (minimum necessary).

One function decides; every endpoint calls it and logs the decision, allowed or denied.

  doctor    assigned patients: everything. Others: only through break-glass with a written reason.
  nurse     patients on their own ward: clinical view (no phone number). Other wards: denied.
  lab_tech  may upload reports for any patient, but can't read records back (write-only).
  admin     registers patients and reads the audit log; sees record metadata only, never names
            or results; can pull the de-identified export.
  patient   their own record only.
"""
from __future__ import annotations

from dataclasses import dataclass

VIEWS = {
    "full": {"name", "dob", "phone", "mrn", "ward", "doctor_id", "reports"},
    "clinical": {"name", "dob", "mrn", "ward", "doctor_id", "reports"},
    "own": {"name", "dob", "phone", "mrn", "reports"},
    "metadata": {"mrn", "ward", "doctor_id", "report_count"},
}

MIN_REASON = 10


@dataclass(frozen=True)
class Decision:
    allow: bool
    reason: str
    view: str | None = None
    break_glass: bool = False


def decide(user: dict, action: str, patient: dict | None = None, break_glass_reason: str | None = None) -> Decision:
    role = user["role"]

    if action in ("read_audit", "export_deid", "create_patient"):
        return Decision(role == "admin", f"{action} is admin-only" if role != "admin" else "admin")

    if action == "read_alerts":
        return Decision(role == "doctor", "doctor alerts" if role == "doctor" else "alerts are for doctors")

    if patient is None:
        return Decision(False, "no such patient")

    if action == "upload_report":
        if role in ("lab_tech", "doctor"):
            return Decision(True, f"{role} may upload")
        return Decision(False, f"{role} may not upload reports")

    if action != "read_patient":
        return Decision(False, f"unknown action {action}")

    if role == "doctor":
        if patient["doctor_id"] == user["id"]:
            return Decision(True, "assigned doctor", "full")
        if break_glass_reason and len(break_glass_reason.strip()) >= MIN_REASON:
            return Decision(True, f"break-glass: {break_glass_reason.strip()[:200]}", "full", True)
        return Decision(False, "not the assigned doctor (break-glass needs a reason)")
    if role == "nurse":
        if user.get("ward") and patient["ward"] == user["ward"]:
            return Decision(True, "nurse on patient's ward", "clinical")
        return Decision(False, "patient is on another ward")
    if role == "patient":
        if user.get("patient_id") == patient["id"]:
            return Decision(True, "own record", "own")
        return Decision(False, "not your record")
    if role == "admin":
        return Decision(True, "admin metadata only", "metadata")
    if role == "lab_tech":
        return Decision(False, "lab technicians can upload but not read records")
    return Decision(False, f"unknown role {role}")
