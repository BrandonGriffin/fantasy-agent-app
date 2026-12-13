import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fantasy_api.best_ball import underdog_store
from fantasy_api.best_ball.underdog import PodEntry, margin, parse_capture
from fantasy_api.best_ball.underdog_board import build_board
from fantasy_api.config import Settings
from fantasy_api.main import create_app

PUPPY_STYLE = "style-puppy"
POM_STYLE = "style-pom"


def slate() -> dict[str, Any]:
    return {
        "tournament_rounds": [
            {
                "id": "round-puppy",
                "title": "Qualifiers",
                "status": "live",
                "entry_style_id": PUPPY_STYLE,
                "tournament": {
                    "id": "tournament-puppy",
                    "title": "The Puppy",
                    "additional_info": "Round Advancement: 2/12 - 1/10 - 1/6 - 625 Seat Final",
                },
                "user_tournament_entry_count": 3,
                "user_tournament_entry_payouts": "5.0",
            },
            {
                "id": "round-pom",
                "title": "Qualifiers",
                "status": "live",
                "entry_style_id": POM_STYLE,
                "tournament": {
                    "id": "tournament-pom",
                    "title": "The Pomeranian",
                    "additional_info": "Round Advancement: 4/12 - 1/5 - 1/5 - 376 Final",
                },
                "user_tournament_entry_count": 1,
                "user_tournament_entry_payouts": "0.0",
            },
        ]
    }


def draft_row(
    draft_id: str, place: int, points: str, *, title: str = "The Puppy"
) -> dict[str, Any]:
    advancing = place <= 2
    return {
        "id": draft_id,
        "draft_at": "2026-05-17T18:24:59Z",
        "draft_type": "fast",
        "entry_count": 12,
        "entry_style_id": PUPPY_STYLE,
        "status": "live",
        "title": title,
        "user_draft_entry_id": f"entry-{draft_id}",
        "user_draft_entry_payout": "5.0" if advancing else "0.0",
        "user_draft_entry_payout_text": "Adv." if advancing else None,
        "user_draft_entry_place": place,
        "user_draft_entry_points": points,
    }


def drafts() -> dict[str, Any]:
    return {
        "drafts": [
            draft_row("draft-1", 1, "1800.50"),
            draft_row("draft-2", 9, "1339.12", title="Sheet 3"),
        ],
        "meta": {"next": 2},
    }


def pod() -> dict[str, Any]:
    points = [1818.82, 1770.34, 1648.34, 1497.12, 1456.56, 1452.42]
    entries = [
        {
            "id": f"other-{place}",
            "place": place,
            "points": f"{value:.2f}",
            "payout_text": "Adv." if place <= 2 else None,
            "user_id": f"user{place:02d}",
        }
        for place, value in enumerate(points, start=1)
    ]
    entries.append({"id": "entry-draft-2", "place": 9, "points": "1339.12", "payout_text": None})
    return {
        "draft": {
            "id": "draft-2",
            "entry_style_id": PUPPY_STYLE,
            "draft_entries": entries,
            "users": [{"id": "user01", "username": "user01"}],
        }
    }


def pasted(*bodies: dict[str, Any]) -> str:
    return "\n\n".join(json.dumps(body, indent=4) for body in bodies)


def test_parse_reads_every_body_pasted_one_after_another() -> None:
    capture = parse_capture(pasted(slate(), drafts(), pod()))

    assert [row.tournament for row in capture.rounds] == ["The Puppy", "The Pomeranian"]
    assert [row.advancing_spots for row in capture.rounds] == [2, 4]
    assert capture.rounds[0].payouts == 5.0
    assert [(team.place, team.advancing) for team in capture.teams] == [(1, True), (9, False)]
    assert capture.teams[1].points == 1339.12
    assert capture.teams[0].drafted_at == datetime(2026, 5, 17, 18, 24, 59, tzinfo=UTC)
    [stored_pod] = capture.pods
    assert len(stored_pod.entries) == 7
    assert capture.unrecognized == 0


def test_parse_skips_text_around_the_bodies_and_counts_other_json() -> None:
    text = "https://api.example/drafts\n" + pasted(drafts()) + '\n{"other": 1}'

    capture = parse_capture(text)

    assert len(capture.teams) == 2
    assert capture.unrecognized == 1


def test_parse_reports_broken_json() -> None:
    with pytest.raises(ValueError, match="near character"):
        parse_capture('{"drafts": [')


def test_margin_is_against_the_first_team_out_or_the_last_team_in() -> None:
    entries = [
        PodEntry(entry_id=str(place), place=place, points=points, advancing=place <= 2)
        for place, points in [(1, 300.0), (2, 250.0), (3, 240.0), (4, 100.0)]
    ]

    assert margin(2, 250.0, entries, 2) == 10.0
    assert margin(4, 100.0, entries, 2) == -150.0


def test_saving_again_updates_instead_of_duplicating(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    underdog_store.save_capture(db, parse_capture(pasted(slate(), drafts())))
    moved = drafts()
    moved["drafts"][1] = draft_row("draft-2", 2, "1900.00", title="Sheet 3")
    underdog_store.save_capture(db, parse_capture(pasted(moved, pod())))

    stored = underdog_store.load(db)

    assert len(stored.rounds) == 2
    assert [(team.draft_id, team.place) for team in stored.teams] == [
        ("draft-1", 1),
        ("draft-2", 2),
    ]
    assert stored.teams[1].advancing
    assert "user01" not in json.dumps([vars(entry) for entry in stored.pods["draft-2"]])
    assert stored.captured_at is not None


def test_board_groups_teams_by_tournament_and_adds_the_pod_gap(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    underdog_store.save_capture(db, parse_capture(pasted(slate(), drafts(), pod())))

    board = build_board(underdog_store.load(db))

    pomeranian, puppy = board.tournaments
    assert (puppy.name, puppy.entries, puppy.captured, puppy.advancing) == ("The Puppy", 3, 2, 1)
    assert (pomeranian.name, pomeranian.captured, pomeranian.advancing) == ("The Pomeranian", 0, 0)
    first, ninth = board.teams
    assert first.tournament == ninth.tournament == "The Puppy"
    assert ninth.title == "Sheet 3"
    assert ninth.margin == round(1339.12 - 1770.34, 2)
    assert first.margin is None
    assert ninth.link == "https://app.underdogfantasy.com/draft/draft-2"


def test_board_without_the_slate_groups_by_draft_title(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    underdog_store.save_capture(db, parse_capture(pasted(drafts())))

    board = build_board(underdog_store.load(db))

    assert [(row.name, row.entries) for row in board.tournaments] == [
        ("Sheet 3", None),
        ("The Puppy", None),
    ]


def client(db: Path | None) -> TestClient:
    return TestClient(create_app(Settings(_env_file=None, best_ball_db=db)))


def test_import_route_stores_the_paste_and_the_board_shows_it(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    db.touch()
    with client(db) as api:
        imported = api.post(
            "/best-ball/leaderboards/underdog", json={"text": pasted(slate(), drafts())}
        )
        board = api.get("/best-ball/leaderboards/underdog").json()

    assert imported.status_code == 200
    assert imported.json() == {"tournaments": 2, "teams": 2, "pods": 0, "unrecognized": 0}
    assert [team["draft_id"] for team in board["teams"]] == ["draft-1", "draft-2"]


def test_import_route_rejects_a_paste_with_nothing_from_underdog(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    db.touch()
    with client(db) as api:
        response = api.post("/best-ball/leaderboards/underdog", json={"text": '{"a": 1}'})
        incomplete = '{"drafts": [{"user_draft_entry_id": "x"}]}'
        broken = api.post("/best-ball/leaderboards/underdog", json={"text": incomplete})

    assert response.status_code == 422
    assert "Nothing pasted" in response.json()["detail"]
    assert broken.status_code == 422
    assert "whole body" in broken.json()["detail"]


def test_underdog_routes_need_the_league_database() -> None:
    with client(None) as api:
        response = api.get("/best-ball/leaderboards/underdog")

    assert response.status_code == 503


def test_a_shared_entry_style_falls_back_to_the_draft_title(tmp_path: Path) -> None:
    rounds = slate()
    shared = dict(rounds["tournament_rounds"][0])
    shared.update(id="round-puppy-2", tournament={"id": "t2", "title": "The Puppy 2"})
    rounds["tournament_rounds"].append(shared)
    row = draft_row("draft-3", 4, "1500.00", title="The Puppy 2")
    db = tmp_path / "bestball.sqlite3"
    underdog_store.save_capture(db, parse_capture(pasted(rounds, {"drafts": [row]})))

    [team] = build_board(underdog_store.load(db)).teams

    assert team.tournament == "The Puppy 2"


def test_advancing_comes_from_the_slate_payouts_once_a_team_payout_is_known(
    tmp_path: Path,
) -> None:
    rounds = slate()
    rounds["tournament_rounds"][0]["user_tournament_entry_payouts"] = "50.0"
    db = tmp_path / "bestball.sqlite3"
    underdog_store.save_capture(db, parse_capture(pasted(rounds)))
    before = {row.name: row for row in build_board(underdog_store.load(db)).tournaments}
    first_page = {"drafts": [draft_row("draft-1", 1, "1800.00")]}
    underdog_store.save_capture(db, parse_capture(pasted(first_page)))
    after = {row.name: row for row in build_board(underdog_store.load(db)).tournaments}

    assert (before["The Puppy"].advancing, before["The Puppy"].advancing_source) == (0, "teams")
    assert (before["The Pomeranian"].advancing, before["The Pomeranian"].advancing_source) == (
        0,
        "payouts",
    )
    assert after["The Puppy"].payout_per_team == 5.0
    assert (after["The Puppy"].advancing, after["The Puppy"].advancing_source) == (10, "payouts")
