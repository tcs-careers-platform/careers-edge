import json
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from backend import main, auth


def test_sign_in(tmp_path, monkeypatch):
    path = tmp_path / "accounts.json"
    account = {"email": "demo@example.invalid", "password": "only-this-fixture"}
    path.write_text(json.dumps({"candidate": account}))
    monkeypatch.setenv("CAREERS_ACCOUNTS", str(path))
    monkeypatch.setattr(
        auth, "engine", create_engine("sqlite:///" + str(tmp_path / "sessions.db"))
    )
    with TestClient(main.app, headers={"x-careers": "local"}) as c:
        assert c.post("/api/recruiter/login", json=account).status_code == 401
        assert c.post("/api/candidate/login", json=account).is_success
        assert c.get("/api/recruiter/state").status_code == 401
        assert c.post("/api/candidate/logout").is_success
        assert c.get("/api/candidate/state").status_code == 401
