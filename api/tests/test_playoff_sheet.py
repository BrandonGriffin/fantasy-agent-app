import csv
from pathlib import Path
from typing import Any

import httpx
import pytest

from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.playoff import PlayoffSheet, load_playoff_sheet
from fantasy_api.sources.google_sheet import PlayerInfo
from fantasy_api.sources.sheets_api import SheetsAuth

FIXTURES = Path(__file__).parent / "fixtures"


class ValidCredentials:
    valid = True
    token: str | None = "test-token"

    def refresh(self, request: Any) -> None:
        raise AssertionError("a valid token is never refreshed")


def api_values(rows: list[list[str]]) -> list[list[str]]:
    """Rows as the Sheets API returns them: trailing empty cells left out."""
    trimmed = []
    for row in rows:
        cells = list(row)
        while cells and cells[-1] == "":
            cells.pop()
        trimmed.append(cells)
    return trimmed


def read_rosters() -> list[list[str]]:
    with (FIXTURES / "google_sheet_playoff_rosters.csv").open(newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


ALIAS_HEADER = ["Alias", "Name", "Alias key", "Name key"]


async def load(
    ud_adp: list[list[str]],
    dk_adp: list[list[str]],
    aliases: list[list[str]] | None = None,
) -> tuple[list[str], PlayoffSheet]:
    ranges: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        ranges.extend(request.url.params.get_list("ranges"))
        value_ranges = [
            {"values": api_values(read_rosters())},
            {"values": ud_adp},
            {"values": dk_adp},
            {"values": aliases or [ALIAS_HEADER]},
        ]
        return httpx.Response(200, json={"valueRanges": value_ranges})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sheet = await load_playoff_sheet(client, SheetsAuth(ValidCredentials()), "sheet-id")
    return ranges, sheet


HEADER = ["Player", "Pos", "Team", "ADP"]
DK_HEADER = ["ID", "Name", "Position", "ADP", "Team"]


@pytest.mark.anyio
async def test_load_playoff_sheet_reads_rosters_and_both_adp_tabs() -> None:
    ranges, sheet = await load(
        [HEADER, ["Drake Maye", "QB", "NE", "40.5"]],
        [DK_HEADER, ["1", "Drake Maye", "QB", "38.0", "NE"]],
    )

    assert ranges == ["'Rosters'", "'UD ADP'", "'DK ADP'", "'Name Aliases'"]
    assert [team.platform for team in sheet.rosters.teams] == [
        Platform.DRAFTKINGS,
        Platform.UNDERDOG,
    ]
    assert sheet.rosters.skipped == []
    assert sheet.players == {
        Platform.UNDERDOG: {"drakemaye": PlayerInfo("Drake Maye", "QB", "NE", 40.5)},
        Platform.DRAFTKINGS: {"drakemaye": PlayerInfo("Drake Maye", "QB", "NE", 38.0)},
    }


@pytest.mark.anyio
async def test_players_missing_from_a_sites_tab_come_from_the_other_tab_without_adp() -> None:
    _ranges, sheet = await load(
        [HEADER, ["Drake Maye", "QB", "NE", "40.5"], ["Travis Kelce", "W/T", "KC", "60.1"]],
        [
            DK_HEADER,
            ["2", "Travis Kelce", "TE", "55.2", "KC"],
            ["3", "Puka Nacua", "WR", "3.0", "LAR"],
        ],
    )

    assert sheet.players[Platform.DRAFTKINGS] == {
        "traviskelce": PlayerInfo("Travis Kelce", "TE", "KC", 55.2),
        "pukanacua": PlayerInfo("Puka Nacua", "WR", "LAR", 3.0),
        "drakemaye": PlayerInfo("Drake Maye", "QB", "NE", None),
    }
    assert sheet.players[Platform.UNDERDOG] == {
        "drakemaye": PlayerInfo("Drake Maye", "QB", "NE", 40.5),
        "traviskelce": PlayerInfo("Travis Kelce", "W/T", "KC", 60.1),
        "pukanacua": PlayerInfo("Puka Nacua", "WR", "LAR", None),
    }


@pytest.mark.anyio
async def test_an_empty_dk_tab_falls_back_to_underdog_for_every_player() -> None:
    _ranges, sheet = await load([HEADER, ["Drake Maye", "QB", "NE", "40.5"]], [DK_HEADER])

    assert sheet.players[Platform.DRAFTKINGS] == {
        "drakemaye": PlayerInfo("Drake Maye", "QB", "NE", None)
    }


@pytest.mark.anyio
async def test_players_listed_under_a_nickname_are_keyed_by_the_full_name() -> None:
    _ranges, sheet = await load(
        [HEADER, ["Kenneth Gainwell", "RB", "TB", "150.0"]],
        [DK_HEADER, ["4", "Kenny Gainwell", "RB", "", "TB"]],
        [ALIAS_HEADER, ["Kenny Gainwell", "Kenneth Gainwell"]],
    )

    assert sheet.players[Platform.DRAFTKINGS] == {
        "kennethgainwell": PlayerInfo("Kenny Gainwell", "RB", "TB", None)
    }
    assert sheet.player_key("Kenny Gainwell") == "kennethgainwell"
    assert sheet.player_key("Kenneth Gainwell Jr.") == "kennethgainwell"
