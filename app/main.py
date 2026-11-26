"""HTTP API. Every request that touches patient data goes through policy.decide() and is audited."""
from __future__ import annotations

import os

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from pydantic import BaseModel

from . import pipeline, policy
from .extract import Extractor
from .security import Crypto
from .store import Store

ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp"}
MAX_BYTES = 8 * 1024 * 1024


class NewPatient(BaseModel):
    mrn: str
    name: str
    ward: str
    doctor_id: int
    dob: str | None = None
    phone: str | None = None


def create_app(store: Store, extractor: Extractor) -> FastAPI:
    app = FastAPI(title="lab-records", version="0.1.0")

    def current_user(authorization: str = Header(default="")) -> dict:
        token = authorization.removeprefix("Bearer ").strip()
        user = store.user_by_token(token) if token else None
        if not user:
            raise HTTPException(401, "missing or invalid token")
        return user

    def check(user, action, patient=None, reason=None) -> policy.Decision:
        d = policy.decide(user, action, patient, reason)
        store.audit(user, action, d.allow, d.reason, patient["id"] if patient else None, d.break_glass)
        if not d.allow:
            raise HTTPException(403, d.reason)
        return d

    def shape(p: dict, view: str) -> dict:
        fields = policy.VIEWS[view]
        out = {"id": p["id"], **{k: p[k] for k in fields if k in p}}
        if "reports" in fields:
            out["reports"] = store.reports(p["id"])
        if "report_count" in fields:
            out["report_count"] = store.report_count(p["id"])
        return out

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/patients", status_code=201)
    def create_patient(body: NewPatient, user=Depends(current_user)):
        check(user, "create_patient")
        pid = store.add_patient(body.mrn, body.name, body.ward, body.doctor_id, body.dob, body.phone)
        store.audit(user, "patient_created", True, "registered", pid)
        return {"id": pid}

    @app.get("/patients/{pid}")
    def read_patient(pid: int, user=Depends(current_user),
                     x_break_glass_reason: str | None = Header(default=None)):
        p = store.patient(pid)
        d = check(user, "read_patient", p, x_break_glass_reason)
        return {"view": d.view, "break_glass": d.break_glass, "patient": shape(p, d.view)}

    @app.post("/patients/{pid}/reports", status_code=201)
    async def upload_report(pid: int, file: UploadFile = File(...), user=Depends(current_user)):
        p = store.patient(pid)
        check(user, "upload_report", p)
        if file.content_type not in ALLOWED_MIME:
            raise HTTPException(415, f"unsupported type {file.content_type}")
        image = await file.read()
        if len(image) > MAX_BYTES:
            raise HTTPException(413, "file too large")
        try:
            ex = extractor.extract(image, file.content_type)
        except Exception as e:  # noqa: BLE001
            store.audit(user, "extract_failed", False, str(e)[:200], pid)
            raise HTTPException(502, "could not read the report; try again or enter it by hand")
        res = pipeline.process(ex, p["name"])
        rid = store.add_report(pid, user["id"], res.status, res.to_dict(), ex.model, ex.latency_ms, ex.cost_usd)
        if res.status == "escalated":
            crit = [f"{r.test_name} {r.value:g} {r.unit} ({r.flag})" for r in res.results
                    if r.flag and r.flag.startswith("critical")]
            store.add_alert(rid, pid, p["doctor_id"], "Critical: " + "; ".join(crit))
            store.audit(None, "alert_raised", True, f"critical result on report {rid}", pid)
        # the uploader learns the outcome, not the patient's results (lab techs are write-only)
        return {"report_id": rid, "status": res.status, "problems": res.problems}

    @app.get("/alerts")
    def alerts(user=Depends(current_user)):
        check(user, "read_alerts")
        return store.alerts_for(user["id"])

    @app.post("/alerts/{aid}/ack")
    def ack(aid: int, user=Depends(current_user)):
        check(user, "read_alerts")
        if not store.ack_alert(aid, user["id"]):
            raise HTTPException(404, "no open alert with that id for you")
        store.audit(user, "alert_acknowledged", True, f"alert {aid}")
        return {"ok": True}

    @app.get("/audit")
    def audit(user=Depends(current_user)):
        check(user, "read_audit")
        return store.audit_rows()

    @app.get("/audit/verify")
    def audit_verify(user=Depends(current_user)):
        check(user, "read_audit")
        ok, bad = store.verify_audit()
        return {"intact": ok, "first_bad_row": bad}

    @app.get("/export/deidentified")
    def export(user=Depends(current_user)):
        check(user, "export_deid")
        return store.deidentified()

    return app


def app_from_env() -> FastAPI:
    """uvicorn app.main:app_from_env --factory"""
    from .extract import GeminiExtractor
    key = os.environ.get("LAB_RECORDS_KEY")
    if not key:
        raise RuntimeError("set LAB_RECORDS_KEY (python -m app.seed prints one)")
    store = Store(os.environ.get("LAB_RECORDS_DB", "lab_records.db"), Crypto(key),
                  os.environ.get("LAB_RECORDS_SALT", "change-me"))
    return create_app(store, GeminiExtractor())
