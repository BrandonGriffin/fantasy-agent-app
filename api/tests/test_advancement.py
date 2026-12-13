import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from league_db import ME, write_league

from fantasy_api.best_ball import league_store
from fantasy_api.best_ball.advancement import (
    AdvancementWriter,
    Finish,
    plan_advancement,
    regular_season_finishes,
)
from fantasy_api.sources.google_sheet import TEAMS_TAB
from fantasy_api.sources.sheets_api import SheetsAuth


def block(meta: dict[str, str] | None = None) -> list[list[str]]:
    """One 21-row season Rosters block, columns A-G, with blank metadata by default."""
    rows = [["Metadata", "", "Round", "Pick #", "Player Name", "Pos #", "Team"]]
    for round_number, label in enumerate(TEAMS_TAB.meta_labels, start=1):
        rows.append([label, (meta or {}).get(label, ""), str(round_number), "", "", "", ""])
    return rows


def draftkings(league_id: str, **meta: str) -> list[list[str]]:
    return block({"Fantasy Platform": "DraftKings", "League ID (Required)": league_id, **meta})


def test_a_final_league_gets_your_place_and_whether_you_advanced() -> None:
    rows = draftkings("101") + draftkings("102")
    finishes = {"101": Finish(place=2, advanced=True), "102": Finish(place=3, advanced=False)}

    plan = plan_advancement(rows, finishes)

    assert plan.cells == {"B13": "2", "B14": "Yes", "B34": "3", "B35": "No"}
    assert (plan.teams, plan.advanced) == (2, 1)


def test_only_cells_that_change_are_written() -> None:
    rows = draftkings("101", **{"Regular Season Place": "2", "Adv. to Quarterfinals": "No"})

    plan = plan_advancement(rows, {"101": Finish(place=2, advanced=True)})

    assert plan.cells == {"B14": "Yes"}
    assert plan.teams == 1


def test_other_platforms_and_unfinished_or_unstored_leagues_are_left_alone() -> None:
    rows = (
        block({"Fantasy Platform": "Underdog", "League ID (Required)": "101"})
        + draftkings("102")
        + draftkings("103")
        + block()
    )
    finishes = {"101": Finish(place=1, advanced=True), "102": None}

    plan = plan_advancement(rows, finishes)

    assert plan.cells == {}
    assert (plan.teams, plan.not_final, plan.not_stored) == (0, 1, 1)


def test_finishes_come_from_your_rank_once_every_week_is_final(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    teams = [(ME, 290.0), ("user01", 300.0), ("user02", 280.0)]
    two_weeks = {ME: [150.0, 140.0], "user01": [150.0, 150.0], "user02": [140.0, 140.0]}
    write_league(db, 101, teams, two_weeks, weeks_total=2, advancing_spots=2)
    write_league(db, 102, teams, two_weeks, weeks_total=2, advancing_spots=1)
    write_league(db, 103, teams, {ME: [150.0]}, weeks_total=2)
    write_league(db, 104, [("user01", 1.0)], {"user01": [1.0, 1.0]}, weeks_total=2)
    season = league_store.load_season(db, ME)
    assert season is not None

    assert regular_season_finishes(season, ME) == {
        "101": Finish(place=2, advanced=True),
        "102": Finish(place=2, advanced=False),
        "103": None,
    }


class ValidCredentials:
    valid = True
    token: str | None = "test-token"

    def refresh(self, request: Any) -> None:
        raise AssertionError("a valid token is never refreshed")


def writer_with(handler: Any) -> AdvancementWriter:
    return AdvancementWriter(
        lambda: SheetsAuth(ValidCredentials()),
        "season-sheet",
        new_client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.anyio
async def test_the_writer_reads_rosters_then_writes_only_the_changes() -> None:
    writes: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"valueRanges": [{"values": draftkings("101")}]})
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={})

    plan = await writer_with(handler).write({"101": Finish(place=1, advanced=True)})

    assert plan.teams == 1
    [body] = writes
    assert body["data"] == [
        {"range": "'Rosters'!B13", "values": [["1"]]},
        {"range": "'Rosters'!B14", "values": [["Yes"]]},
    ]


@pytest.mark.anyio
async def test_the_writer_skips_the_write_when_nothing_changes() -> None:
    methods: list[str] = []
    done = draftkings("101", **{"Regular Season Place": "1", "Adv. to Quarterfinals": "Yes"})

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        return httpx.Response(200, json={"valueRanges": [{"values": done}]})

    await writer_with(handler).write({"101": Finish(place=1, advanced=True)})

    assert methods == ["GET"]
