"""Mark which of your DraftKings teams advanced, on the season sheet's Rosters tab.

Once a league's regular season is final, its block (the DraftKings block whose League ID is
the league) gets your final place in Regular Season Place and Yes or No in Adv. to
Quarterfinals: Yes for a place within the league's advancing spots. Only cells whose value
changes are written. Underdog and Drafters blocks are left alone.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import httpx

from fantasy_api.best_ball.league_store import SeasonData
from fantasy_api.best_ball.playoff import ROSTERS_TAB
from fantasy_api.config import Settings
from fantasy_api.sources.google_sheet import BLOCK_SIZE, TEAMS_TAB
from fantasy_api.sources.sheets_api import SheetsAuth, fetch_tabs, update_cells

DRAFTKINGS = "DraftKings"

_LABELS = TEAMS_TAB.meta_labels
_VALUE = 1  # B
_PLATFORM_ROW = _LABELS.index("Fantasy Platform") + 1
_LEAGUE_ID_ROW = _LABELS.index("League ID (Required)") + 1
_PLACE_ROW = _LABELS.index("Regular Season Place") + 1
_ADVANCED_ROW = _LABELS.index("Adv. to Quarterfinals") + 1


@dataclass(frozen=True)
class Finish:
    place: int
    advanced: bool


@dataclass(frozen=True)
class AdvancementPlan:
    cells: dict[str, str]  # A1 cell -> value, only those that change
    teams: int  # DraftKings blocks marked
    advanced: int  # of those, the ones that advanced
    not_final: int  # DraftKings blocks whose league is stored but its season isn't final
    not_stored: int  # DraftKings blocks with no stored league, or none of your teams in it


def regular_season_finishes(season: SeasonData, username: str) -> dict[str, Finish | None]:
    """League ID -> your finish, or None while the league has weeks left or isn't ranked."""
    finishes: dict[str, Finish | None] = {}
    for league in season.leagues:
        mine = [standing for standing in league.standings if standing.username == username]
        if len(mine) != 1:
            continue
        [standing] = mine
        final = (
            league.weeks_total is not None
            and league.weeks_finalized is not None
            and league.weeks_finalized >= league.weeks_total
        )
        finishes[str(league.league_id)] = (
            Finish(place=standing.rank, advanced=standing.rank <= league.advancing_spots)
            if final
            else None
        )
    return finishes


def plan_advancement(
    rows: Sequence[Sequence[str]], finishes: Mapping[str, Finish | None]
) -> AdvancementPlan:
    cells: dict[str, str] = {}
    teams = advanced = not_final = not_stored = 0
    for start in range(0, len(rows) - BLOCK_SIZE + 1, BLOCK_SIZE):
        if _cell(rows, start + _PLATFORM_ROW) != DRAFTKINGS:
            continue
        league_id = _cell(rows, start + _LEAGUE_ID_ROW)
        if league_id not in finishes:
            not_stored += 1
            continue
        finish = finishes[league_id]
        if finish is None:
            not_final += 1
            continue
        teams += 1
        advanced += finish.advanced
        wanted = {
            start + _PLACE_ROW: str(finish.place),
            start + _ADVANCED_ROW: "Yes" if finish.advanced else "No",
        }
        for row, value in wanted.items():
            if _cell(rows, row) != value:
                cells[f"B{row + 1}"] = value
    return AdvancementPlan(
        cells=cells, teams=teams, advanced=advanced, not_final=not_final, not_stored=not_stored
    )


def _cell(rows: Sequence[Sequence[str]], row: int) -> str:
    if row >= len(rows) or len(rows[row]) <= _VALUE:
        return ""
    return rows[row][_VALUE].strip()


class AdvancementWriter:
    """Reads the season sheet's Rosters tab fresh and writes the planned cells."""

    def __init__(
        self,
        load_auth: Callable[[], SheetsAuth],
        spreadsheet_id: str,
        *,
        new_client: Callable[[], httpx.AsyncClient] = httpx.AsyncClient,
    ) -> None:
        self._load_auth = load_auth
        self._auth: SheetsAuth | None = None
        self._spreadsheet_id = spreadsheet_id
        self._new_client = new_client

    async def write(self, finishes: Mapping[str, Finish | None]) -> AdvancementPlan:
        if self._auth is None:
            self._auth = self._load_auth()
        token = await self._auth.token()
        async with self._new_client() as client:
            [rows] = await fetch_tabs(client, token, self._spreadsheet_id, [ROSTERS_TAB])
            plan = plan_advancement(rows, finishes)
            if plan.cells:
                await update_cells(client, token, self._spreadsheet_id, ROSTERS_TAB, plan.cells)
        return plan


def advancement_writer(settings: Settings) -> AdvancementWriter | None:
    """A writer for the season sheet, or None if it isn't configured."""
    if settings.google_service_account_file is None or settings.google_sheet_season_id is None:
        return None
    key_file = settings.google_service_account_file
    return AdvancementWriter(
        lambda: SheetsAuth.from_key_file(key_file),
        settings.google_sheet_season_id.get_secret_value(),
    )
