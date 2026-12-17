import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def env(tmp_path):
    """Isolated data + state dirs per test; the repo's data/ is never written."""
    data = tmp_path / "data"
    shutil.copytree(DATA, data)
    app = create_app(data, tmp_path / "state")
    return type("Env", (), {"client": TestClient(app), "store": app.state.store, "data": data})


@pytest.fixture
def client(env):
    return env.client


@pytest.fixture
def call(client):
    def _call(tool, caller, role, **args):
        return client.post(f"/tools/{tool}", json={"caller_id": caller, "role": role, "args": args}).json()
    return _call


def code(resp):
    assert resp["ok"] is False, resp
    return resp["error"]["code"]


def read_state(env, name):
    return json.loads((env.store.state_dir / name).read_text(encoding="utf-8"))
