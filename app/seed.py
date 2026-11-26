"""Create a demo database with synthetic users and patients, and print their tokens.

  python -m app.seed            -> lab_records.db + .env.demo (key, salt, tokens)
"""
from __future__ import annotations

import json
from pathlib import Path

from .security import Crypto, new_token
from .store import Store

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    db = ROOT / "lab_records.db"
    if db.exists():
        db.unlink()
    key, salt = Crypto.new_key(), new_token()
    store = Store(str(db), Crypto(key), salt)
    tokens = {}

    def add(name, role, **kw):
        t = new_token()
        uid = store.add_user(name, role, t, **kw)
        tokens[name] = t
        return uid

    dr = add("dr_adeyemi", "doctor")
    add("dr_bello", "doctor")
    add("nurse_ward_a", "nurse", ward="A")
    add("nurse_ward_b", "nurse", ward="B")
    add("lab_tech", "lab_tech")
    add("admin", "admin")
    goldens = json.loads((ROOT / "evals" / "goldens" / "goldens.json").read_text())
    for i, g in enumerate(goldens[:6]):
        pid = store.add_patient(f"SYN-{10000 + i}", g["patient_name"], "A" if i % 2 == 0 else "B", dr,
                                f"19{60 + i * 5}-0{1 + i}-1{i}", None)
        if i == 0:
            add("patient_0", "patient", patient_id=pid)
    env = [f"LAB_RECORDS_KEY={key}", f"LAB_RECORDS_SALT={salt}", "LAB_RECORDS_DB=lab_records.db"]
    env += [f"# token {n}={t}" for n, t in tokens.items()]
    (ROOT / ".env.demo").write_text("\n".join(env) + "\n")
    print("demo database: lab_records.db; key, salt and user tokens written to .env.demo (git-ignored)")


if __name__ == "__main__":
    main()
