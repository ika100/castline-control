from fastapi import FastAPI
from fastapi.testclient import TestClient

from castline_control.errors import ApiError, install_handlers


def test_envelope_and_native_422() -> None:
    app = FastAPI()
    install_handlers(app)

    @app.get("/boom")
    def boom() -> None:
        raise ApiError(401, "github_signin_missing", "sign in with GitHub")

    @app.get("/n/{n}")
    def num(n: int) -> int:
        return n

    c = TestClient(app)
    r = c.get("/boom")
    assert r.status_code == 401
    assert r.json() == {
        "detail": {"code": "github_signin_missing", "message": "sign in with GitHub"}
    }
    assert isinstance(c.get("/n/x").json()["detail"], list)
