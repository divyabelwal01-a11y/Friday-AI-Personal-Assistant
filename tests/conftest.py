
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis import create_app  # noqa: E402
from jarvis.extensions import db  # noqa: E402
from jarvis.models import User, UserSettings  # noqa: E402


@pytest.fixture(autouse=True)
def _no_openai_by_default(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


@pytest.fixture()
def app(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "WTF_CSRF_ENABLED": False,
                      "UPLOAD_FOLDER": str(tmp_path / "up"), "INSTANCE_DIR": str(tmp_path), "SECRET_KEY": "test"})
    with app.app_context():
        for name, role in (("alice", "user"), ("bob", "user"), ("root", "admin")):
            u = User(username=name, email=f"{name}@t.io", role=role, can_automate=(role == "admin"))
            u.set_password("Passw0rd!x")
            u.settings = UserSettings()
            db.session.add(u)
        db.session.commit()
    return app


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, name="alice"):
    return client.post("/login", data={"username": name, "password": "Passw0rd!x"}, follow_redirects=False)


@pytest.fixture()
def alice(client):
    login(client, "alice")
    return client
