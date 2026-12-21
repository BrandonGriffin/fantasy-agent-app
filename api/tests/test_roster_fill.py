import json
from datetime import date
from typing import Any

import httpx
import pytest

from fantasy_api.best_ball.models import DraftSpeed, LiveDraft, LivePick, SheetFill
from fantasy_api.best_ball.roster_fill import (
    DraftNotInSheetError,
    NoRosterBlockError,
    RosterFiller,
    league_names,
    match_league,
    plan_adp_snapshot,
    plan_roster_fill,
    plan_speed,
    plan_underdog_fill,
)
from fantasy_api.sources.sheets_api import SheetsAuth

TODAY = date(2026, 11, 29)
LABELS = [
    "Fantasy Platform",
    "League ID (Required)",
    "League Type",
    "League Name",
    "Entry Fee",
    "Draft Speed",
    "Draft Start Date",
    "Draft Pick",
    "Draft URL",
    "Draft Progress",
    "Contest URL",
    "Regular Season Place",
    "Adv. to Quarterfinals",
    "Adv. to Semifinals",
    "Adv. to Finals",
    "Winnings",
    "Roster Nickname",
    "Co-manager(s)",
    "Tags",
    "Notes",
]


def block(meta: dict[str, str] | None = None, names: list[str] | None = None) -> list[list[str]]:
    """One 21-row Rosters block, columns A-G, with blank metadata and picks by default."""
    rows = [["Metadata", "", "Round", "Pick #", "", "Pos #", "Team"]]
    for round_number, label in enumerate(LABELS, start=1):
        name = names[round_number - 1] if names and round_number <= len(names) else ""
        rows.append([label, (meta or {}).get(label, ""), str(round_number), "", name, "", ""])
    return rows


def pick(overall: int, round_number: int, name: str, *, mine: bool) -> LivePick:
    drafter = "fixture-me" if mine else "user01"
    return LivePick(
        overall=overall, round=round_number, name=name, nfl_team="", drafter=drafter, mine=mine
    )


DRAFT = LiveDraft(
    state="InProgress",
    next_pick_deadline=None,
    picks=[
        pick(1, 1, "A.J. Brown", mine=False),
        pick(2, 1, "Josh Allen", mine=True),
        pick(3, 2, "Travis Kelce", mine=True),
        pick(4, 2, "Puka Nacua", mine=False),
    ],
    my_upcoming_picks=[6, 7],
)

CLAIMED = {"Fantasy Platform": "DraftKings", "League ID (Required)": "100000101"}


def test_plan_claims_the_first_empty_block_for_a_new_draft() -> None:
    rows = block(CLAIMED, ["Someone"]) + block() + block()

    plan = plan_roster_fill(rows, "100000102", DRAFT, league_name="PO $3 [20]", today=TODAY)

    assert plan.sheet_row == 22
    assert plan.cells == {
        "B23": "DraftKings",
        "B24": "100000102",
        "B25": "Playoff",
        "B26": "PO $3 [20]",
        "B29": "11/29/2026",
        "B30": "2",
        "B31": "https://www.draftkings.com/draft/snake/100000102",
        "E23": "Josh Allen",
        "E24": "Travis Kelce",
    }


def test_plan_adds_only_new_picks_to_the_drafts_own_block() -> None:
    meta = {**CLAIMED, "League Type": "Playoff", "Draft Pick": "2"}
    rows = block() + block(meta, ["Josh Allen"])

    plan = plan_roster_fill(rows, "100000101", DRAFT, league_name=None, today=TODAY)

    assert plan.sheet_row == 22
    assert plan.cells == {
        "B29": "11/29/2026",
        "B31": "https://www.draftkings.com/draft/snake/100000101",
        "E24": "Travis Kelce",
    }


def test_plan_never_overwrites_cells_you_filled_in() -> None:
    meta = {**CLAIMED, "League Name": "My name", "Draft Start Date": "11/28/2026"}
    rows = block(meta, ["Josh Allen", "George Kittle"])

    plan = plan_roster_fill(rows, "100000101", DRAFT, league_name="PO $3 [20]", today=TODAY)

    assert "B5" not in plan.cells
    assert "B8" not in plan.cells
    assert "E3" not in plan.cells


def test_plan_takes_the_draft_pick_from_upcoming_picks_before_you_have_picked() -> None:
    draft = LiveDraft(
        state="Scheduled", next_pick_deadline=None, picks=[], my_upcoming_picks=[4, 9]
    )

    plan = plan_roster_fill(block(), "100000101", draft, league_name=None, today=TODAY)

    assert plan.cells["B9"] == "4"
    assert not any(cell.startswith("E") for cell in plan.cells)


def test_plan_fails_when_every_block_is_used() -> None:
    rows = block(CLAIMED, ["Someone"])

    with pytest.raises(NoRosterBlockError):
        plan_roster_fill(rows, "100000102", DRAFT, league_name=None, today=TODAY)


PLAY_ACTION = "400K Play-Action [20 Entry Max]"
NICKEL = "100K Nickel [10 Entry Max]"
DK_PLAY_ACTION = "NFL Best Ball Playoffs $400K Play-Action [20 Entry Max]"


def test_plan_names_the_league_from_your_list_and_copies_its_fee() -> None:
    rows = (
        block({**CLAIMED, "League Name": PLAY_ACTION, "Entry Fee": "$2.00"}, ["Someone"])
        + block(
            {
                **CLAIMED,
                "League ID (Required)": "100000103",
                "League Name": NICKEL,
                "Entry Fee": "$5.00",
            },
            ["Someone"],
        )
        + block(
            {
                **CLAIMED,
                "League ID (Required)": "100000104",
                "League Name": PLAY_ACTION,
                "Entry Fee": "$3.00",
            },
            ["Someone"],
        )
        + block()
    )

    plan = plan_roster_fill(
        rows,
        "100000102",
        DRAFT,
        league_name=DK_PLAY_ACTION,
        today=TODAY,
        league_names=[PLAY_ACTION, NICKEL],
    )

    assert plan.cells["B68"] == PLAY_ACTION
    assert plan.cells["B69"] == "$3.00"


def test_draftkings_buy_in_is_the_entry_fee_over_a_copied_one() -> None:
    rows = (
        block({**CLAIMED, "League Name": PLAY_ACTION, "Entry Fee": "$2.00"}, ["Someone"]) + block()
    )

    plan = plan_roster_fill(
        rows,
        "100000102",
        DRAFT,
        league_name=DK_PLAY_ACTION,
        today=TODAY,
        league_names=[PLAY_ACTION],
        entry_fee=1500.0,
    )

    assert plan.cells["B27"] == "$1,500.00"


def test_plan_keeps_draftkings_name_and_no_fee_when_nothing_on_your_list_matches() -> None:
    plan = plan_roster_fill(
        block(), "100000101", DRAFT, league_name=DK_PLAY_ACTION, today=TODAY, league_names=[NICKEL]
    )

    assert plan.cells["B5"] == DK_PLAY_ACTION
    assert "B6" not in plan.cells


@pytest.mark.parametrize(
    ("tournament", "expected"),
    [
        (DK_PLAY_ACTION, PLAY_ACTION),
        ("$400K PLAY ACTION [20 entry max]", PLAY_ACTION),
        ("NFL $100K Nickel [10 Entry Max]", NICKEL),
        ("NFL $400K Play-Action [150 Entry Max]", None),
        ("", None),
    ],
)
def test_a_list_name_matches_when_all_its_words_are_in_draftkings_name(
    tournament: str, expected: str | None
) -> None:
    assert match_league(tournament, [PLAY_ACTION, NICKEL, ""]) == expected


def test_the_most_specific_list_name_wins() -> None:
    assert match_league(DK_PLAY_ACTION, ["Play-Action", PLAY_ACTION]) == PLAY_ACTION


def test_league_names_are_column_e_below_the_header() -> None:
    lists = [
        ["Tutorial", "", "Fantasy Platform", "League Type", "League Name"],
        ["", "", "DraftKings", "Playoff", PLAY_ACTION],
        ["", "", "Underdog", "", NICKEL],
        ["", "", "", "", ""],
        ["", ""],
    ]

    assert league_names(lists) == [PLAY_ACTION, NICKEL]


def test_the_fill_reports_the_drafts_speed() -> None:
    rows = block({**CLAIMED, "Draft Speed": "Fast"})

    assert plan_roster_fill(
        rows, "100000101", DRAFT, league_name=None, today=TODAY
    ).draft_speed == ("Fast")
    assert (
        plan_roster_fill(block(), "100000101", DRAFT, league_name=None, today=TODAY).draft_speed
        is None
    )


def test_a_blank_draft_speed_is_written_to_the_drafts_own_block() -> None:
    rows = block() + block(CLAIMED)

    plan = plan_speed(rows, "100000101", DraftSpeed.SLOW)

    assert plan.sheet_row == 22
    assert plan.cells == {"B28": "Slow"}
    assert plan.draft_speed == "Slow"


def test_a_speed_already_in_the_sheet_is_kept() -> None:
    plan = plan_speed(block({**CLAIMED, "Draft Speed": "Fast"}), "100000101", DraftSpeed.SLOW)

    assert plan.cells == {}
    assert plan.draft_speed == "Fast"


def test_a_draft_not_in_the_sheet_has_no_speed_to_set() -> None:
    with pytest.raises(DraftNotInSheetError):
        plan_speed(block(), "100000101", DraftSpeed.FAST)


def with_adp(
    rows: list[list[str]], now: tuple[str, str], snapshot: tuple[str, str] = ("", "")
) -> list[list[str]]:
    """The block with its ADP CLV and ADP Value labels (T), numbers (V) and snapshots (W)."""
    for row, label, value, saved in zip(
        (9, 10), ("ADP CLV", "ADP Value"), now, snapshot, strict=True
    ):
        rows[row] = rows[row] + [""] * (23 - len(rows[row]))
        rows[row][19], rows[row][21], rows[row][22] = label, value, saved
    return rows


FINISHED = LiveDraft(
    state="Completed",
    next_pick_deadline=None,
    picks=[pick(2, 1, "Josh Allen", mine=True), pick(3, 2, "Travis Kelce", mine=True)],
    my_upcoming_picks=[],
)


def test_claiming_a_block_clears_the_adp_snapshots_left_in_it() -> None:
    rows = with_adp(block(), ("", ""), ("38.2", "39.3"))

    plan = plan_roster_fill(rows, "100000101", DRAFT, league_name=None, today=TODAY)

    assert plan.cells["W10"] == ""
    assert plan.cells["W11"] == ""
    assert not plan.snapshot_due


def test_the_snapshot_is_due_once_all_your_picks_are_in_and_one_is_blank() -> None:
    blank = with_adp(block(CLAIMED, ["Josh Allen", "Travis Kelce"]), ("3.2", "5.0"))
    saved = with_adp(block(CLAIMED, ["Josh Allen", "Travis Kelce"]), ("3.2", "5.0"), ("1", "2"))

    def due(rows: list[list[str]], draft: LiveDraft) -> bool:
        return plan_roster_fill(
            rows, "100000101", draft, league_name=None, today=TODAY
        ).snapshot_due

    assert due(blank, FINISHED)
    assert not due(blank, DRAFT)
    assert not due(saved, FINISHED)


def test_the_adp_snapshot_copies_each_number_into_its_blank_cell() -> None:
    rows = block() + with_adp(block(CLAIMED), ("-45.8", "#N/A"))
    kept = block() + with_adp(block(CLAIMED), ("-45.8", "-48.7"), ("55.1", ""))

    assert plan_adp_snapshot(rows, "100000101").cells == {"W31": "-45.8"}
    assert plan_adp_snapshot(kept, "100000101").cells == {"W32": "-48.7"}


class ValidCredentials:
    valid = True
    token: str | None = "test-token"

    def refresh(self, request: Any) -> None:
        raise AssertionError("a valid token is never refreshed")


def filler_with(handler: Any) -> RosterFiller:
    return RosterFiller(
        lambda: SheetsAuth(ValidCredentials()),
        "sheet-id",
        new_client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        today=lambda: TODAY,
    )


@pytest.mark.anyio
async def test_filler_reads_rosters_then_writes_the_planned_cells() -> None:
    writes: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            ranges = [
                {"values": block(CLAIMED)},
                {"values": [["", "", "", "", "League Name"], ["", "", "", "", PLAY_ACTION]]},
            ]
            return httpx.Response(200, json={"valueRanges": ranges})
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={})

    fill = await filler_with(handler).fill("100000101", DRAFT, DK_PLAY_ACTION)

    assert fill.error is None
    assert fill.sheet_row == 1
    assert fill.written == 7
    [body] = writes
    assert {"range": "'Rosters'!E2", "values": [["Josh Allen"]]} in body["data"]
    assert {"range": "'Rosters'!B5", "values": [[PLAY_ACTION]]} in body["data"]


@pytest.mark.anyio
async def test_filler_skips_the_write_when_nothing_is_new() -> None:
    meta = {
        **CLAIMED,
        "League Type": "Playoff",
        "Draft Start Date": "11/29/2026",
        "Draft Pick": "2",
        "Draft URL": "https://www.draftkings.com/draft/snake/100000101",
    }
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        values = block(meta, ["Josh Allen", "Travis Kelce"])
        return httpx.Response(200, json={"valueRanges": [{"values": values}, {"values": []}]})

    fill = await filler_with(handler).fill("100000101", DRAFT, None)

    assert methods == ["GET"]
    assert fill.written == 0


@pytest.mark.anyio
async def test_filler_snapshots_adp_after_writing_your_last_pick() -> None:
    meta = {**CLAIMED, "League Type": "Playoff", "Draft Pick": "2"}
    before = with_adp(block(meta, ["Josh Allen"]), ("", ""))
    after = with_adp(block(meta, ["Josh Allen", "Travis Kelce"]), ("3.2", "5.0"))
    reads = iter([[{"values": before}, {"values": []}], [{"values": after}]])
    writes: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"valueRanges": next(reads)})
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={})

    fill = await filler_with(handler).fill("100000101", FINISHED, None)

    assert fill.error is None
    picks, snapshot = writes
    assert {"range": "'Rosters'!E3", "values": [["Travis Kelce"]]} in picks["data"]
    assert snapshot["data"] == [
        {"range": "'Rosters'!W10", "values": [["3.2"]]},
        {"range": "'Rosters'!W11", "values": [["5.0"]]},
    ]
    assert fill.written == len(picks["data"]) + 2


@pytest.mark.anyio
async def test_filler_writes_a_blank_draft_speed() -> None:
    writes: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"valueRanges": [{"values": block(CLAIMED)}]})
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={})

    fill = await filler_with(handler).set_speed("100000101", DraftSpeed.FAST)

    assert fill == SheetFill(sheet_row=1, written=1, error=None, draft_speed="Fast")
    [body] = writes
    assert body["data"] == [{"range": "'Rosters'!B7", "values": [["Fast"]]}]


@pytest.mark.anyio
async def test_filler_reports_a_draft_missing_from_the_sheet() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"valueRanges": [{"values": block()}]})

    fill = await filler_with(handler).set_speed("100000101", DraftSpeed.FAST)

    assert fill.sheet_row is None
    assert fill.error is not None
    assert "load it first" in fill.error


@pytest.mark.anyio
async def test_filler_reports_sheet_errors_instead_of_raising() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            ranges = [{"values": block()}, {"values": []}]
            return httpx.Response(200, json={"valueRanges": ranges})
        return httpx.Response(403, json={"error": {"message": "no permission"}})

    fill = await filler_with(handler).fill("100000101", DRAFT, None)

    assert fill.written == 0
    assert fill.sheet_row is None
    assert fill.error is not None
    assert "Editor" in fill.error


UD_DRAFT = "0a1b2c3d-0000-4000-8000-00000000abcd"
UD_BLOCK = {
    "Fantasy Platform": "Underdog",
    "League Name": "The Little Mitten",
    "Entry Fee": "$3.00",
}


def test_an_underdog_board_claims_a_block_named_and_priced_like_your_last_underdog_one() -> None:
    rows = block(CLAIMED, ["Someone"]) + block(UD_BLOCK, ["Someone"]) + block()

    plan = plan_underdog_fill(
        rows,
        UD_DRAFT,
        [(1, "Ja'Marr Chase"), (2, "Joe Burrow")],
        seat=5,
        rounds=10,
        today=TODAY,
    )

    assert plan.sheet_row == 43
    assert plan.cells == {
        "B44": "Underdog",
        "B45": UD_DRAFT,
        "B46": "Playoff",
        "B47": "The Little Mitten",
        "B48": "$3.00",
        "B50": "11/29/2026",
        "B51": "5",
        "B52": f"https://app.underdogsports.com/draft/{UD_DRAFT}",
        "E44": "Ja'Marr Chase",
        "E45": "Joe Burrow",
    }
    assert not plan.snapshot_due


def test_an_underdog_league_you_name_is_used_with_its_own_fee() -> None:
    other = {**UD_BLOCK, "League Name": "Puppy Bowl", "Entry Fee": "$5.00"}
    rows = block(other, ["Someone"]) + block(UD_BLOCK, ["Someone"]) + block()

    plan = plan_underdog_fill(
        rows, UD_DRAFT, [], seat=1, rounds=10, today=TODAY, league_name="Puppy Bowl"
    )

    assert plan.cells["B47"] == "Puppy Bowl"
    assert plan.cells["B48"] == "$5.00"


def test_a_repasted_underdog_board_adds_only_new_picks_to_its_own_block() -> None:
    meta = {**UD_BLOCK, "League ID (Required)": UD_DRAFT, "League Type": "Playoff"}
    rows = block() + block(meta, ["Ja'Marr Chase"])

    plan = plan_underdog_fill(
        rows, UD_DRAFT, [(1, "Ja'Marr Chase"), (2, "Joe Burrow")], seat=5, rounds=10, today=TODAY
    )

    assert plan.sheet_row == 22
    assert plan.cells == {
        "B29": "11/29/2026",
        "B30": "5",
        "B31": f"https://app.underdogsports.com/draft/{UD_DRAFT}",
        "E24": "Joe Burrow",
    }


def test_the_underdog_snapshot_is_due_once_all_your_picks_are_in() -> None:
    meta = {**UD_BLOCK, "League ID (Required)": UD_DRAFT}
    rows = with_adp(block(meta), ("3.2", "5.0"))
    picks = [(n, f"Player {n}") for n in range(1, 11)]

    def due(made: int) -> bool:
        return plan_underdog_fill(
            rows, UD_DRAFT, picks[:made], seat=1, rounds=10, today=TODAY
        ).snapshot_due

    assert due(10)
    assert not due(9)


@pytest.mark.anyio
async def test_filler_writes_an_underdog_board_then_snapshots_adp() -> None:
    meta = {**UD_BLOCK, "League ID (Required)": UD_DRAFT, "League Type": "Playoff"}
    names = [f"Player {n}" for n in range(1, 11)]
    before = with_adp(block(meta, names[:9]), ("", ""))
    after = with_adp(block(meta, names), ("3.2", "5.0"))
    reads = iter([[{"values": before}], [{"values": after}]])
    writes: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"valueRanges": next(reads)})
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={})

    fill = await filler_with(handler).fill_underdog(
        UD_DRAFT, list(enumerate(names, start=1)), seat=3, rounds=10
    )

    assert fill.error is None
    picks, snapshot = writes
    assert {"range": "'Rosters'!E11", "values": [["Player 10"]]} in picks["data"]
    assert len(snapshot["data"]) == 2
