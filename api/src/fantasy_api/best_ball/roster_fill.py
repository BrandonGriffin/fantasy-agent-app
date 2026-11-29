"""Fill your picks from a live DraftKings draft into the playoff sheet's Rosters tab.

A draft's block is the one whose League ID is the contest key; a new draft claims the first
unused block. Only blank cells are written, so anything typed by hand is never overwritten,
and loading the same draft again only adds the picks made since.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

import httpx

from fantasy_api.best_ball.models import LiveDraft, SheetFill
from fantasy_api.best_ball.playoff import ROSTERS_TAB
from fantasy_api.config import Settings
from fantasy_api.sources.google_sheet import BLOCK_SIZE, PLAYOFF_ROSTERS, SheetError
from fantasy_api.sources.sheets_api import SheetsAuth, fetch_tabs, update_cells

DRAFT_URL = "https://www.draftkings.com/draft/snake/{contest_key}"

_LABELS = PLAYOFF_ROSTERS.meta_labels
_COLUMNS = PLAYOFF_ROSTERS.columns or {}
_VALUE = _COLUMNS["Metadata"]
_NAME = _COLUMNS["Player Name"]
_LEAGUE_ID_ROW = _LABELS.index("League ID (Required)") + 1
_PLATFORM_ROW = _LABELS.index("Fantasy Platform") + 1


class NoRosterBlockError(SheetError):
    """Every block on the Rosters tab belongs to another draft."""


@dataclass(frozen=True)
class RosterFillPlan:
    sheet_row: int  # 1-based row of the block's header
    cells: dict[str, str]  # A1 cell, e.g. "E23" -> value


def plan_roster_fill(
    rows: Sequence[Sequence[str]],
    contest_key: str,
    draft: LiveDraft,
    *,
    league_name: str | None,
    today: date,
) -> RosterFillPlan:
    """The blank cells of the draft's block to fill, from what DraftKings knows about it."""
    start = _block_start(rows, contest_key)
    meta = {
        "Fantasy Platform": "DraftKings",
        "League ID (Required)": contest_key,
        "League Type": "Playoff",
        "League Name": league_name or "",
        "Draft Start Date": f"{today.month}/{today.day}/{today.year}",
        "Draft Pick": str(_first_pick(draft) or ""),
        "Draft URL": DRAFT_URL.format(contest_key=contest_key),
    }

    cells: dict[str, str] = {}
    for label, value in meta.items():
        row = start + _LABELS.index(label) + 1
        if value and _cell(rows, row, _VALUE) == "":
            cells[_a1(row, _VALUE)] = value
    for pick in draft.picks:
        row = start + pick.round
        if pick.mine and 1 <= pick.round < BLOCK_SIZE and _cell(rows, row, _NAME) == "":
            cells[_a1(row, _NAME)] = pick.name

    return RosterFillPlan(sheet_row=start + 1, cells=cells)


def _block_start(rows: Sequence[Sequence[str]], contest_key: str) -> int:
    """0-based row of the draft's own block, or else of the first unused one."""
    starts = range(0, len(rows) - BLOCK_SIZE + 1, BLOCK_SIZE)
    for start in starts:
        if _cell(rows, start + _LEAGUE_ID_ROW, _VALUE) == contest_key:
            return start
    for start in starts:
        no_platform = _cell(rows, start + _PLATFORM_ROW, _VALUE) == ""
        no_picks = all(_cell(rows, start + r, _NAME) == "" for r in range(1, BLOCK_SIZE))
        if no_platform and no_picks:
            return start
    raise NoRosterBlockError("every Rosters block is in use; add more blocks to the sheet")


def _first_pick(draft: LiveDraft) -> int | None:
    """Your round-1 pick: the one you made, or else your first one still to come."""
    made = (pick.overall for pick in draft.picks if pick.mine and pick.round == 1)
    return next(made, draft.my_upcoming_picks[0] if draft.my_upcoming_picks else None)


def _cell(rows: Sequence[Sequence[str]], row: int, column: int) -> str:
    if row >= len(rows) or column >= len(rows[row]):
        return ""
    return rows[row][column].strip()


def _a1(row: int, column: int) -> str:
    return f"{chr(ord('A') + column)}{row + 1}"


class RosterFiller:
    """Reads the Rosters tab fresh and writes the planned cells, reporting errors as a result."""

    def __init__(
        self,
        load_auth: Callable[[], SheetsAuth],
        spreadsheet_id: str,
        *,
        new_client: Callable[[], httpx.AsyncClient] = httpx.AsyncClient,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._load_auth = load_auth
        self._auth: SheetsAuth | None = None
        self._spreadsheet_id = spreadsheet_id
        self._new_client = new_client
        self._today = today

    async def fill(self, contest_key: str, draft: LiveDraft, league_name: str | None) -> SheetFill:
        try:
            if self._auth is None:
                self._auth = self._load_auth()
            token = await self._auth.token()
            async with self._new_client() as client:
                [rows] = await fetch_tabs(client, token, self._spreadsheet_id, [ROSTERS_TAB])
                plan = plan_roster_fill(
                    rows, contest_key, draft, league_name=league_name, today=self._today()
                )
                if plan.cells:
                    await update_cells(client, token, self._spreadsheet_id, ROSTERS_TAB, plan.cells)
        except SheetError as err:
            return SheetFill(sheet_row=None, written=0, error=str(err))
        return SheetFill(sheet_row=plan.sheet_row, written=len(plan.cells), error=None)


def roster_filler(settings: Settings) -> RosterFiller | None:
    """A filler for the playoff sheet, or None if it isn't configured."""
    if settings.google_service_account_file is None or settings.google_sheet_playoff_id is None:
        return None
    key_file = settings.google_service_account_file
    return RosterFiller(
        lambda: SheetsAuth.from_key_file(key_file),
        settings.google_sheet_playoff_id.get_secret_value(),
    )
