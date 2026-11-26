import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.extract import FakeExtractor
from app.main import create_app
from app.security import Crypto
from app.store import Store

PNG = b"\x89PNG\r\n\x1a\nfake"


def answer(name, results):
    return {"patient_name": name, "results": [
        {"test_name": t, "value": v, "unit": un, "evidence": f"{t} {v} {un}"} for t, v, un in results]}


@pytest.fixture()
def env(tmp_path):
    store = Store(str(tmp_path / "t.db"), Crypto(Crypto.new_key()), "test-salt")
    users = {}
    for name, role, kw in [("dr_ade", "doctor", {}), ("dr_bello", "doctor", {}), ("nurse_a", "nurse", {"ward": "A"}),
                           ("nurse_b", "nurse", {"ward": "B"}), ("lab", "lab_tech", {}), ("admin", "admin", {})]:
        users[name] = (store.add_user(name, role, f"tok-{name}", **kw), f"tok-{name}")
    fake = FakeExtractor(answer("Ngozi Okafor", [("Sodium", 140, "mmol/L")]))
    client = TestClient(create_app(store, fake))

    def h(who, **extra):
        return {"Authorization": f"Bearer {users[who][1]}", **extra}

    r = client.post("/patients", headers=h("admin"), json={"mrn": "SYN-1", "name": "Ngozi Okafor", "ward": "A",
                                                          "doctor_id": users["dr_ade"][0], "dob": "1985-04-02",
                                                          "phone": "+2340000000000"})
    assert r.status_code == 201
    pid = r.json()["id"]
    users["pat"] = (store.add_user("ngozi", "patient", "tok-pat", patient_id=pid), "tok-pat")
    return client, store, fake, h, pid, users


def upload(client, h, who, pid):
    return client.post(f"/patients/{pid}/reports", headers=h(who), files={"file": ("r.png", PNG, "image/png")})


def test_no_token(env):
    client, *_ , pid, _ = env
    assert client.get(f"/patients/{pid}").status_code == 401


def test_lab_tech_uploads_but_cannot_read(env):
    client, store, fake, h, pid, _ = env
    r = upload(client, h, "lab", pid)
    assert r.status_code == 201 and r.json()["status"] == "ok"
    assert "results" not in r.json()
    assert client.get(f"/patients/{pid}", headers=h("lab")).status_code == 403


def test_views_are_minimum_necessary(env):
    client, store, fake, h, pid, _ = env
    upload(client, h, "lab", pid)
    doc = client.get(f"/patients/{pid}", headers=h("dr_ade")).json()["patient"]
    assert doc["phone"] and doc["reports"][0]["results"][0]["flag"] == "normal"
    nurse = client.get(f"/patients/{pid}", headers=h("nurse_a")).json()["patient"]
    assert "phone" not in nurse and nurse["reports"]
    admin = client.get(f"/patients/{pid}", headers=h("admin")).json()["patient"]
    assert "name" not in admin and "reports" not in admin and admin["report_count"] == 1
    assert client.get(f"/patients/{pid}", headers=h("nurse_b")).status_code == 403
    assert client.get(f"/patients/{pid}", headers=h("pat")).json()["view"] == "own"


def test_break_glass_is_allowed_and_audited(env):
    client, store, fake, h, pid, _ = env
    assert client.get(f"/patients/{pid}", headers=h("dr_bello")).status_code == 403
    r = client.get(f"/patients/{pid}", headers=h("dr_bello", **{"X-Break-Glass-Reason": "ER admission, assigned doctor off shift"}))
    assert r.status_code == 200 and r.json()["break_glass"] is True
    rows = client.get("/audit", headers=h("admin")).json()
    assert any(x["break_glass"] == 1 and x["allowed"] == 1 for x in rows)
    assert any(x["allowed"] == 0 and x["role"] == "doctor" for x in rows)  # the denied attempt is logged too


def test_critical_alerts_only_the_assigned_doctor(env):
    client, store, fake, h, pid, _ = env
    fake.data = answer("Ngozi Okafor", [("Potassium", 7.2, "mmol/L"), ("Sodium", 139, "mmol/L")])
    r = upload(client, h, "lab", pid)
    assert r.json()["status"] == "escalated"
    alerts = client.get("/alerts", headers=h("dr_ade")).json()
    assert len(alerts) == 1 and "Potassium" in alerts[0]["summary"]
    assert client.get("/alerts", headers=h("dr_bello")).json() == []
    assert client.post(f"/alerts/{alerts[0]['id']}/ack", headers=h("dr_bello")).status_code == 404
    assert client.post(f"/alerts/{alerts[0]['id']}/ack", headers=h("dr_ade")).status_code == 200


def test_phi_is_encrypted_at_rest(env):
    client, store, fake, h, pid, _ = env
    upload(client, h, "lab", pid)
    raw = sqlite3.connect(store.db.execute("PRAGMA database_list").fetchone()[2])
    dump = "\n".join(raw.iterdump())
    assert "Ngozi" not in dump and "+2340000000000" not in dump and "Sodium" not in dump


def test_audit_chain_detects_tampering(env):
    client, store, fake, h, pid, _ = env
    upload(client, h, "lab", pid)
    client.get(f"/patients/{pid}", headers=h("dr_ade"))
    assert client.get("/audit/verify", headers=h("admin")).json()["intact"] is True
    with pytest.raises(sqlite3.DatabaseError):
        store.db.execute("UPDATE audit SET reason='nothing to see' WHERE id=2")
    # an attacker with raw file access drops the trigger and edits a row: the chain catches it
    store.db.execute("DROP TRIGGER audit_no_update")
    store.db.execute("UPDATE audit SET reason='edited later' WHERE id=2")
    store.db.commit()
    v = client.get("/audit/verify", headers=h("admin")).json()
    assert v == {"intact": False, "first_bad_row": 2}


def test_deidentified_export(env):
    client, store, fake, h, pid, _ = env
    upload(client, h, "lab", pid)
    assert client.get("/export/deidentified", headers=h("dr_ade")).status_code == 403
    rows = client.get("/export/deidentified", headers=h("admin")).json()
    text = str(rows)
    assert rows and "Ngozi" not in text and "SYN-1" not in text and "1985-04-02" not in text
    assert len(rows[0]["subject"]) == 16 and isinstance(rows[0]["age"], int)


def test_bad_uploads(env):
    client, store, fake, h, pid, _ = env
    r = client.post(f"/patients/{pid}/reports", headers=h("lab"), files={"file": ("x.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 415
    assert client.post("/patients/999/reports", headers=h("lab"), files={"file": ("r.png", PNG, "image/png")}).status_code == 403
    fake.data = None
    assert upload(client, h, "lab", pid).status_code == 502
