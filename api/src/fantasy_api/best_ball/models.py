from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Platform(StrEnum):
    DRAFTKINGS = "DraftKings"
    DRAFTERS = "Drafters"
    UNDERDOG = "Underdog"


class DraftPick(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    round: int
    overall: int
    name: str
    slot: str  # roster slot by draft order, e.g. "RB1", "WR3"
    nfl_team: str


class DraftedTeam(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    platform: Platform
    league_id: str
    league_type: str
    league_name: str
    entry_fee_cents: int | None  # None while the sheet's Entry Fee cell is blank
    draft_speed: str
    draft_date: date
    draft_pick: int
    draft_url: str
    tags: str | None = None
    notes: str | None = None
    picks: list[DraftPick]


class LeaderboardEntry(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    rank: int
    username: str
    points: float


class Leaderboard(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    contest_id: str
    entries: list[LeaderboardEntry]


class LeaderboardsResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    leaderboards: list[Leaderboard]
    failed: dict[str, str]


class LivePick(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    overall: int
    round: int
    name: str
    nfl_team: str  # "" when DraftKings' team ID isn't one of the 32
    drafter: str
    mine: bool


class LiveDraft(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    state: str  # DraftKings' draftLifecycleState, e.g. "Scheduled"
    next_pick_deadline: datetime | None
    picks: list[LivePick]  # in pick order; picks not made yet are left out
    my_upcoming_picks: list[int]  # overall numbers of your picks still to come, in order


class SheetFill(BaseModel):
    """What loading a live draft wrote to the playoff sheet's Rosters tab."""

    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    sheet_row: int | None  # the block's first sheet row; None when the write failed
    written: int  # cells filled in; cells that already had a value are never changed
    error: str | None
    draft_speed: str | None = None  # the block's Draft Speed after the write; None if blank


class DraftSpeed(StrEnum):
    FAST = "Fast"
    SLOW = "Slow"


class DraftSpeedRequest(BaseModel):
    speed: DraftSpeed


class LiveDraftResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    contest_key: str
    entry_key: str
    draft: LiveDraft
    sheet: SheetFill | None = None  # None for saved drafts, or when the sheet isn't configured


class EnteredContest(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    contest_key: str
    entry_key: str
    draft_group_id: int


class UpcomingContest(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    entry_fee: float


class EnteredDraft(EnteredContest):
    tournament_name: str | None  # from your upcoming contests; None once it has started
    entry_fee: float | None
    in_sheet: bool  # the playoff sheet's Rosters tab already has this league
    state: str | None  # as of the last time it was loaded here; None if it never was


class DraftsResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    drafts: list[EnteredDraft]  # drafts missing from the sheet first, then DraftKings' order
