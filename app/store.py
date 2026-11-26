"""SQLite storage. PHI columns are encrypted; the audit log is append-only and hash-chained."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone

from .security import GENESIS, Crypto, chain_hash, hash_token, pseudonym

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
  ward TEXT, patient_id INTEGER, token_hash TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS patients (
  id INTEGER PRIMARY KEY, mrn TEXT UNIQUE NOT NULL, ward TEXT NOT NULL, doctor_id INTEGER NOT NULL,
  name_enc TEXT NOT NULL, dob_enc TEXT, phone_enc TEXT);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL, created_at TEXT NOT NULL,
  uploaded_by INTEGER NOT NULL, status TEXT NOT NULL, body_enc TEXT NOT NULL,
  model TEXT, latency_ms INTEGER, cost_usd REAL);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY, report_id INTEGER NOT NULL, patient_id INTEGER NOT NULL,
  doctor_id INTEGER NOT NULL, created_at TEXT NOT NULL, summary_enc TEXT NOT NULL,
  acknowledged_at TEXT);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, user_id INTEGER, role TEXT, action TEXT NOT NULL,
  patient_id INTEGER, allowed INTEGER NOT NULL, reason TEXT, break_glass INTEGER NOT NULL DEFAULT 0,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
  BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
  BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str, crypto: Crypto, salt: str = "dev-salt"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.crypto = crypto
        self.salt = salt
        self.lock = threading.Lock()

    # ---------------------------------------------------------------- users
    def add_user(self, name: str, role: str, token: str, ward: str | None = None,
                 patient_id: int | None = None) -> int:
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO users(name, role, ward, patient_id, token_hash) VALUES (?,?,?,?,?)",
                                  (name, role, ward, patient_id, hash_token(token)))
            return cur.lastrowid

    def user_by_token(self, token: str) -> dict | None:
        row = self.db.execute("SELECT * FROM users WHERE token_hash=?", (hash_token(token),)).fetchone()
        return dict(row) if row else None

    # ---------------------------------------------------------------- patients
    def add_patient(self, mrn: str, name: str, ward: str, doctor_id: int, dob: str | None = None,
                    phone: str | None = None) -> int:
        c = self.crypto
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO patients(mrn, ward, doctor_id, name_enc, dob_enc, phone_enc) VALUES (?,?,?,?,?,?)",
                (mrn, ward, doctor_id, c.enc(name), c.enc(dob), c.enc(phone)))
            return cur.lastrowid

    def patient(self, pid: int) -> dict | None:
        row = self.db.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if not row:
            return None
        c = self.crypto
        return {"id": row["id"], "mrn": row["mrn"], "ward": row["ward"], "doctor_id": row["doctor_id"],
                "name": c.dec(row["name_enc"]), "dob": c.dec(row["dob_enc"]), "phone": c.dec(row["phone_enc"])}

    def patient_ids(self) -> list[int]:
        return [r[0] for r in self.db.execute("SELECT id FROM patients ORDER BY id")]

    # ---------------------------------------------------------------- reports + alerts
    def add_report(self, pid: int, uploaded_by: int, status: str, body: dict, model: str,
                   latency_ms: int, cost_usd: float) -> int:
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO reports(patient_id, created_at, uploaded_by, status, body_enc, model, latency_ms, cost_usd)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (pid, now(), uploaded_by, status, self.crypto.enc(body), model, latency_ms, cost_usd))
            return cur.lastrowid

    def reports(self, pid: int) -> list[dict]:
        rows = self.db.execute("SELECT * FROM reports WHERE patient_id=? ORDER BY id", (pid,)).fetchall()
        return [{"id": r["id"], "created_at": r["created_at"], "status": r["status"],
                 **self.crypto.dec(r["body_enc"])} for r in rows]

    def report_count(self, pid: int) -> int:
        return self.db.execute("SELECT COUNT(*) FROM reports WHERE patient_id=?", (pid,)).fetchone()[0]

    def add_alert(self, report_id: int, pid: int, doctor_id: int, summary: str) -> int:
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO alerts(report_id, patient_id, doctor_id, created_at, summary_enc) VALUES (?,?,?,?,?)",
                (report_id, pid, doctor_id, now(), self.crypto.enc(summary)))
            return cur.lastrowid

    def alerts_for(self, doctor_id: int) -> list[dict]:
        rows = self.db.execute("SELECT * FROM alerts WHERE doctor_id=? ORDER BY id", (doctor_id,)).fetchall()
        return [{"id": r["id"], "report_id": r["report_id"], "patient_id": r["patient_id"],
                 "created_at": r["created_at"], "acknowledged_at": r["acknowledged_at"],
                 "summary": self.crypto.dec(r["summary_enc"])} for r in rows]

    def ack_alert(self, alert_id: int, doctor_id: int) -> bool:
        with self.lock, self.db:
            cur = self.db.execute("UPDATE alerts SET acknowledged_at=? WHERE id=? AND doctor_id=? AND acknowledged_at IS NULL",
                                  (now(), alert_id, doctor_id))
            return cur.rowcount == 1

    # ---------------------------------------------------------------- audit
    def audit(self, user: dict | None, action: str, allowed: bool, reason: str, patient_id: int | None = None,
              break_glass: bool = False) -> None:
        with self.lock, self.db:
            last = self.db.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
            prev = last[0] if last else GENESIS
            entry = {"ts": now(), "user_id": user["id"] if user else None, "role": user["role"] if user else None,
                     "action": action, "patient_id": patient_id, "allowed": int(allowed), "reason": reason,
                     "break_glass": int(break_glass)}
            h = chain_hash(prev, entry)
            self.db.execute("INSERT INTO audit(ts, user_id, role, action, patient_id, allowed, reason, break_glass,"
                            " prev_hash, hash) VALUES (:ts,:user_id,:role,:action,:patient_id,:allowed,:reason,"
                            ":break_glass,:prev,:hash)", {**entry, "prev": prev, "hash": h})

    def audit_rows(self, limit: int = 200) -> list[dict]:
        rows = self.db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def verify_audit(self) -> tuple[bool, int | None]:
        """Recompute the chain. Returns (ok, first bad row id)."""
        prev = GENESIS
        for r in self.db.execute("SELECT * FROM audit ORDER BY id"):
            entry = {k: r[k] for k in ("ts", "user_id", "role", "action", "patient_id", "allowed", "reason",
                                       "break_glass")}
            if r["prev_hash"] != prev or chain_hash(prev, entry) != r["hash"]:
                return False, r["id"]
            prev = r["hash"]
        return True, None

    # ---------------------------------------------------------------- de-identified export
    def deidentified(self) -> list[dict]:
        """Safe-Harbor-style: no names, phone numbers, MRNs or full dates; birth year only (90+ grouped);
        report dates reduced to the year; patients replaced by a salted pseudonym."""
        out = []
        this_year = datetime.now(timezone.utc).year
        for pid in self.patient_ids():
            p = self.patient(pid)
            byear = int(p["dob"][:4]) if p["dob"] else None
            age = this_year - byear if byear else None
            for rep in self.reports(pid):
                out.append({
                    "subject": pseudonym(pid, self.salt),
                    "age": "90+" if age is not None and age >= 90 else age,
                    "report_year": rep["created_at"][:4],
                    "status": rep["status"],
                    "results": [{"test": r["test_key"], "value": r["canonical_value"], "unit": r["canonical_unit"],
                                 "flag": r["flag"]} for r in rep["results"] if r.get("test_key")],
                })
        return out


def to_json(x) -> str:
    return json.dumps(x, indent=2)
