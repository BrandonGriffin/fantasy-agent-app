from pathlib import Path

from fastapi.testclient import TestClient

from fantasy_api.config import Settings
from fantasy_api.main import create_app


def built_web(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><title>Fantasy Agent</title>", encoding="utf-8"
    )
    (dist / "assets" / "app.js").write_text("console.log('app')", encoding="utf-8")
    return dist


def test_the_built_web_app_is_served_beside_the_api(tmp_path: Path) -> None:
    app = create_app(Settings(_env_file=None, web_dist=built_web(tmp_path)))

    with TestClient(app) as client:
        page = client.get("/")
        script = client.get("/assets/app.js")
        health = client.get("/healthz")

    assert page.status_code == 200
    assert "<title>Fantasy Agent</title>" in page.text
    assert script.text == "console.log('app')"
    assert health.json() == {"status": "ok"}


def test_api_routes_win_over_the_web_app(tmp_path: Path) -> None:
    app = create_app(Settings(_env_file=None, web_dist=built_web(tmp_path)))

    with TestClient(app) as client:
        response = client.get("/best-ball/leaderboards/dashboard")

    assert response.status_code == 503
    assert "BEST_BALL_DB" in response.json()["detail"]


def test_nothing_is_served_at_the_root_without_a_build(tmp_path: Path) -> None:
    app = create_app(Settings(_env_file=None, web_dist=tmp_path / "missing"))

    with TestClient(app) as client:
        assert client.get("/").status_code == 404
