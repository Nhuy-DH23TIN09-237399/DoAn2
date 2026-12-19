import os
import re
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture(scope="session")
def app():
    from app import create_app
    tmp = tempfile.mkdtemp()
    os.environ.pop("ANTHROPIC_API_KEY", None)
    application = create_app({"DATABASE": os.path.join(tmp, "test.db"), "MODEL_DIR": os.path.join(tmp, "models"),
                              "SECRET_KEY": "test", "TESTING": True})
    return application


def _login(app, username, password):
    c = app.test_client()
    html = c.get("/login").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = c.post("/login", data={"username": username, "password": password, "csrf_token": token})
    assert r.status_code == 302, f"Đăng nhập thất bại: {username}"
    # Phiên được làm mới khi đăng nhập (chống cố định phiên) nên lấy lại mã CSRF mới
    html = c.get("/profile").get_data(as_text=True)
    c.csrf = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    return c


@pytest.fixture
def login(app):
    return lambda u, p: _login(app, u, p)


@pytest.fixture
def db(app):
    from core.db import connect
    conn = connect(app.config["DATABASE"])
    yield conn
    conn.close()
