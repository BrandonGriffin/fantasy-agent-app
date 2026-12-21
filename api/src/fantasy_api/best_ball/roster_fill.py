"""Fill your picks from a live DraftKings draft, or a pasted Underdog board, into the
playoff sheet's Rosters tab.

A draft's block is the one whose League ID is the contest key; a new draft claims the first
unused block. Only blank cells are written, so anything typed by hand is never overwritten,
and loading the same draft again only adds the picks made since.

The League Name is your name for the league from the Lists tab (column E): the one whose
words all appear in DraftKings' tournament name, ignoring case and punctuation, the longest
if several do. Without a match it's DraftKings' name. The Entry Fee is DraftKings' buy-in,
or without one it's copied from your latest other block with the same League Name.

Once every one of your picks is in, the block's ADP CLV and ADP Value (column V) are
copied into the blank cells beside them (column W), the snapshot later ADP moves are measured
against. The copy is a second read, after the picks are written, so V has recalculated. A
block claimed for a new draft first has any snapshot left in it cleared.

DraftKings doesn't say whether a draft is fast or slow, so Draft Speed is set by hand: the
fill reports it, and set_speed writes it to a draft's block when it's blank.

An Underdog draft's League ID is the ID in its draft link. Its board says nothing about the
league or the fee, so the League Name is the one you pick, or else your latest Underdog
block's, and the Entry Fee is copied from your latest block with that League Name. Names
are written as the UD ADP tab spells them, so the sheet's lookups find them.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

import httpx

from fantasy_api.best_ball.models import DraftSpeed, LiveDraft, SheetFill
from fantasy_api.best_ball.playoff import ROSTERS_TAB
from fantasy_api.config import Settings
from fantasy_api.sources.google_sheet import BLOCK_SIZE, PLAYOFF_ROSTERS, SheetError
from fantasy_api.sources.sheets_api import SheetsAuth, fetch_tabs, update_cells

DRAFT_URL = "https://www.draftkings.com/draft/snake/{contest_key}"
UNDERDOG_DRAFT_URL = "https://app.underdogsports.com/draft/{draft_id}"
LISTS_TAB = "Lists"
LEAGUE_NAMES_COLUMN = 4  # E

_LABELS = PLAYOFF_ROSTERS.meta_labels
_COLUMNS = PLAYOFF_ROSTERS.columns or {}
_VALUE = _COLUMNS["Metadata"]
_NAME = _COLUMNS["Player Name"]
_LEAGUE_ID_ROW = _LABELS.index("League ID (Required)") + 1
_PLATFORM_ROW = _LABELS.index("Fantasy Platform") + 1
_LEAGUE_NAME_ROW = _LABELS.index("League Name") + 1
_ENTRY_FEE_ROW = _LABELS.index("Entry Fee") + 1
_SPEED_ROW = _LABELS.index("Draft Speed") + 1
_ADP_LABEL = 19  # T
_ADP_NOW = 21  # V
_ADP_SNAPSHOT = 22  # W
_ADP_ROWS = {"ADP CLV": 9, "ADP Value": 10}  # label -> row in the block


class NoRosterBlockError(SheetError):
    """Every block on the Rosters tab belongs to another draft."""


class DraftNotInSheetError(SheetError):
    """No block on the Rosters tab has the draft's League ID."""


@dataclass(frozen=True)
class RosterFillPlan:
    sheet_row: int  # 1-based row of the block's header
    cells: dict[str, str]  # A1 cell, e.g. "E23" -> value
    draft_speed: str | None = None  # the block's Draft Speed once written; None if blank
    snapshot_due: bool = False  # all your picks are in and an ADP snapshot is blank


def plan_roster_fill(
    rows: Sequence[Sequence[str]],
    contest_key: str,
    draft: LiveDraft,
    *,
    league_name: str | None,
    today: date,
    league_names: Sequence[str] = (),
    entry_fee: float | None = None,
) -> RosterFillPlan:
    """The blank cells of the draft's block to fill, from what DraftKings knows about it
    and your names for its leagues."""
    start = _block_start(rows, contest_key)
    name = (match_league(league_name, league_names) or league_name) if league_name else None
    meta = {
        "Fantasy Platform": "DraftKings",
        "League ID (Required)": contest_key,
        "League Type": "Playoff",
        "League Name": name or "",
        "Entry Fee": _fee(entry_fee, rows, name, start),
        "Draft Start Date": f"{today.month}/{today.day}/{today.year}",
        "Draft Pick": str(_first_pick(draft) or ""),
        "Draft URL": DRAFT_URL.format(contest_key=contest_key),
    }
    mine = [(pick.round, pick.name) for pick in draft.picks if pick.mine]
    done = not draft.my_upcoming_picks and bool(mine)
    return _plan_block(rows, contest_key, meta, mine, done=done)


def plan_underdog_fill(
    rows: Sequence[Sequence[str]],
    draft_id: str,
    picks: Sequence[tuple[int, str]],
    *,
    seat: int,
    rounds: int,
    today: date,
    league_name: str | None = None,
) -> RosterFillPlan:
    """The blank cells of an Underdog draft's block to fill from its pasted board: your
    picks as (round, name), and your seat."""
    start = _block_start(rows, draft_id)
    name = league_name or _latest_league(rows, "Underdog", skip=start)
    meta = {
        "Fantasy Platform": "Underdog",
        "League ID (Required)": draft_id,
        "League Type": "Playoff",
        "League Name": name or "",
        "Entry Fee": (entry_fee(rows, name, start) or "") if name else "",
        "Draft Start Date": f"{today.month}/{today.day}/{today.year}",
        "Draft Pick": str(seat),
        "Draft URL": UNDERDOG_DRAFT_URL.format(draft_id=draft_id),
    }
    return _plan_block(rows, draft_id, meta, picks, done=len(picks) >= rounds)


def _plan_block(
    rows: Sequence[Sequence[str]],
    league_id: str,
    meta: dict[str, str],
    picks: Sequence[tuple[int, str]],
    *,
    done: bool,
) -> RosterFillPlan:
    """The block's blank metadata and pick cells to fill. A block claimed for a new draft
    has any ADP snapshot left in it cleared."""
    start = _block_start(rows, league_id)
    claiming = _own_block(rows, league_id) is None
    cells: dict[str, str] = {}
    if claiming:
        for row in _adp_rows(rows, start):
            if _cell(rows, row, _ADP_SNAPSHOT) != "":
                cells[_a1(row, _ADP_SNAPSHOT)] = ""
    for label, value in meta.items():
        row = start + _LABELS.index(label) + 1
        if value and _cell(rows, row, _VALUE) == "":
            cells[_a1(row, _VALUE)] = value
    for round_number, name in picks:
        row = start + round_number
        if 1 <= round_number < BLOCK_SIZE and _cell(rows, row, _NAME) == "":
            cells[_a1(row, _NAME)] = name

    blank = any(claiming or _cell(rows, row, _ADP_SNAPSHOT) == "" for row in _adp_rows(rows, start))
    return RosterFillPlan(
        sheet_row=start + 1,
        cells=cells,
        draft_speed=_speed(rows, start),
        snapshot_due=done and blank,
    )


def _latest_league(rows: Sequence[Sequence[str]], platform: str, skip: int) -> str | None:
    """The League Name of the last block on this platform other than the one at row skip."""
    name = None
    for start in range(0, len(rows) - BLOCK_SIZE + 1, BLOCK_SIZE):
        if start == skip or _cell(rows, start + _PLATFORM_ROW, _VALUE) != platform:
            continue
        name = _cell(rows, start + _LEAGUE_NAME_ROW, _VALUE) or name
    return name


def plan_adp_snapshot(rows: Sequence[Sequence[str]], contest_key: str) -> RosterFillPlan:
    """The draft's blank ADP snapshot cells, each set to the number beside it."""
    start = _own_block(rows, contest_key)
    if start is None:
        raise DraftNotInSheetError(f"draft {contest_key} isn't on the Rosters tab; load it first")
    cells = {
        _a1(row, _ADP_SNAPSHOT): now
        for row in _adp_rows(rows, start)
        if _cell(rows, row, _ADP_SNAPSHOT) == "" and _is_number(now := _cell(rows, row, _ADP_NOW))
    }
    return RosterFillPlan(sheet_row=start + 1, cells=cells, draft_speed=_speed(rows, start))


def _adp_rows(rows: Sequence[Sequence[str]], start: int) -> list[int]:
    """0-based rows of the block's ADP CLV and ADP Value, where their labels are."""
    return [
        start + offset
        for label, offset in _ADP_ROWS.items()
        if _cell(rows, start + offset, _ADP_LABEL) == label
    ]


def _is_number(text: str) -> bool:
    try:
        float(text.replace(",", ""))
    except ValueError:
        return False
    return True


def plan_speed(
    rows: Sequence[Sequence[str]], contest_key: str, speed: DraftSpeed
) -> RosterFillPlan:
    """The draft's Draft Speed cell to write, unless it already has one."""
    start = _own_block(rows, contest_key)
    if start is None:
        raise DraftNotInSheetError(f"draft {contest_key} isn't on the Rosters tab; load it first")
    current = _speed(rows, start)
    if current is not None:
        return RosterFillPlan(sheet_row=start + 1, cells={}, draft_speed=current)
    cell = _a1(start + _SPEED_ROW, _VALUE)
    return RosterFillPlan(sheet_row=start + 1, cells={cell: speed.value}, draft_speed=speed.value)


def league_names(lists: Sequence[Sequence[str]]) -> list[str]:
    """The Lists tab's league names, column E below its header."""
    return [name for row in lists[1:] if (name := _cell([row], 0, LEAGUE_NAMES_COLUMN))]


def match_league(tournament_name: str, names: Sequence[str]) -> str | None:
    """Your name for the league: the longest of names whose words all appear in DraftKings'
    tournament name; None if none do."""
    words = set(_words(tournament_name))
    matches = [name for name in names if _words(name) and set(_words(name)) <= words]
    return max(matches, key=lambda name: len(_words(name)), default=None)


def entry_fee(rows: Sequence[Sequence[str]], league_name: str, skip: int) -> str | None:
    """The Entry Fee of the last block other than the one at row skip with this League Name."""
    fee = None
    for start in range(0, len(rows) - BLOCK_SIZE + 1, BLOCK_SIZE):
        if start == skip or _cell(rows, start + _LEAGUE_NAME_ROW, _VALUE) != league_name:
            continue
        fee = _cell(rows, start + _ENTRY_FEE_ROW, _VALUE) or fee
    return fee


def _fee(
    dk_fee: float | None, rows: Sequence[Sequence[str]], league_name: str | None, start: int
) -> str:
    if dk_fee is not None:
        return f"${dk_fee:,.2f}"
    return (entry_fee(rows, league_name, start) or "") if league_name else ""


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", name.lower())


def _block_start(rows: Sequence[Sequence[str]], contest_key: str) -> int:
    """0-based row of the draft's own block, or else of the first unused one."""
    own = _own_block(rows, contest_key)
    if own is not None:
        return own
    for start in range(0, len(rows) - BLOCK_SIZE + 1, BLOCK_SIZE):
        no_platform = _cell(rows, start + _PLATFORM_ROW, _VALUE) == ""
        no_picks = all(_cell(rows, start + r, _NAME) == "" for r in range(1, BLOCK_SIZE))
        if no_platform and no_picks:
            return start
    raise NoRosterBlockError("every Rosters block is in use; add more blocks to the sheet")


def _own_block(rows: Sequence[Sequence[str]], contest_key: str) -> int | None:
    """0-based row of the block whose League ID is the contest key; None if there's none."""
    for start in range(0, len(rows) - BLOCK_SIZE + 1, BLOCK_SIZE):
        if _cell(rows, start + _LEAGUE_ID_ROW, _VALUE) == contest_key:
            return start
    return None


def _speed(rows: Sequence[Sequence[str]], start: int) -> str | None:
    return _cell(rows, start + _SPEED_ROW, _VALUE) or None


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

    async def fill(
        self,
        contest_key: str,
        draft: LiveDraft,
        league_name: str | None,
        entry_fee: float | None = None,
    ) -> SheetFill:
        def plan(tabs: Sequence[Sequence[Sequence[str]]]) -> RosterFillPlan:
            rows, lists = tabs
            return plan_roster_fill(
                rows,
                contest_key,
                draft,
                league_name=league_name,
                today=self._today(),
                league_names=league_names(lists),
                entry_fee=entry_fee,
            )

        fill, written = await self._write_plan([ROSTERS_TAB, LISTS_TAB], plan)
        return await self._snapshot_if_due(fill, written, contest_key)

    async def fill_underdog(
        self,
        draft_id: str,
        picks: Sequence[tuple[int, str]],
        *,
        seat: int,
        rounds: int,
        league_name: str | None = None,
    ) -> SheetFill:
        """Writes an Underdog draft's picks, as (round, name), and details to its block."""
        fill, written = await self._write_plan(
            [ROSTERS_TAB],
            lambda tabs: plan_underdog_fill(
                tabs[0],
                draft_id,
                picks,
                seat=seat,
                rounds=rounds,
                today=self._today(),
                league_name=league_name,
            ),
        )
        return await self._snapshot_if_due(fill, written, draft_id)

    async def _snapshot_if_due(
        self, fill: SheetFill, written: RosterFillPlan | None, league_id: str
    ) -> SheetFill:
        if written is None or not written.snapshot_due:
            return fill
        snapshot, _ = await self._write_plan(
            [ROSTERS_TAB], lambda tabs: plan_adp_snapshot(tabs[0], league_id)
        )
        return fill.model_copy(
            update={"written": fill.written + snapshot.written, "error": snapshot.error}
        )

    async def set_speed(self, contest_key: str, speed: DraftSpeed) -> SheetFill:
        """Writes the draft's Draft Speed if it's blank; one already there is kept."""
        return await self._write(
            [ROSTERS_TAB], lambda tabs: plan_speed(tabs[0], contest_key, speed)
        )

    async def _write(
        self,
        tabs: Sequence[str],
        plan_for: Callable[[Sequence[Sequence[Sequence[str]]]], RosterFillPlan],
    ) -> SheetFill:
        return (await self._write_plan(tabs, plan_for))[0]

    async def _write_plan(
        self,
        tabs: Sequence[str],
        plan_for: Callable[[Sequence[Sequence[Sequence[str]]]], RosterFillPlan],
    ) -> tuple[SheetFill, RosterFillPlan | None]:
        """Reads the tabs, plans the Rosters cells from them and writes any there are; the
        plan is None when reading or writing failed."""
        try:
            if self._auth is None:
                self._auth = self._load_auth()
            token = await self._auth.token()
            async with self._new_client() as client:
                plan = plan_for(await fetch_tabs(client, token, self._spreadsheet_id, tabs))
                if plan.cells:
                    await update_cells(client, token, self._spreadsheet_id, ROSTERS_TAB, plan.cells)
        except SheetError as err:
            return SheetFill(sheet_row=None, written=0, error=str(err)), None
        fill = SheetFill(
            sheet_row=plan.sheet_row,
            written=len(plan.cells),
            error=None,
            draft_speed=plan.draft_speed,
        )
        return fill, plan


def roster_filler(settings: Settings) -> RosterFiller | None:
    """A filler for the playoff sheet, or None if it isn't configured."""
    if settings.google_service_account_file is None or settings.google_sheet_playoff_id is None:
        return None
    key_file = settings.google_service_account_file
    return RosterFiller(
        lambda: SheetsAuth.from_key_file(key_file),
        settings.google_sheet_playoff_id.get_secret_value(),
    )
