from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fantasy_api import normalize
from fantasy_api.best_ball.adp_history import TREND_WEIGHT
from fantasy_api.best_ball.combo_health import ComboHealth
from fantasy_api.best_ball.combos import ComboCount, Pair, RosterCombos
from fantasy_api.best_ball.exposure import SuperBowlExposure
from fantasy_api.best_ball.models import Platform, SheetFill
from fantasy_api.best_ball.playoff_scores import ROUND_NAMES, PlayoffRound
from fantasy_api.best_ball.pod import POD_SIZE
from fantasy_api.best_ball.suggestions import (
    BYE_OVER_CAP_DISCOUNT,
    CAN_WAIT_DISCOUNT,
    CLASH_DISCOUNT,
    COMBO_FLOOR,
    COMPLETE_BONUS,
    COVERAGE_TARGET,
    IDEAL_BONUS,
    NEW_TEAM_DISCOUNT,
    OPEN_PAIR_BONUS,
    OPEN_PAIR_DISCOUNT,
    OPEN_PAIR_QB_ODDS,
    SECOND_BYE_DISCOUNT,
    TEAMMATE_DISCOUNT,
    WILD_CARD_BONUS,
    RosterGrid,
    ScoreWeights,
    Suggestion,
    WildCardLineup,
)
from fantasy_api.cache import RefreshableCache
from fantasy_api.config import Settings
from fantasy_api.sources import google_sheet
from fantasy_api.sources.google_sheet import ParsedTeams, PlayerInfo, SkippedBlock
from fantasy_api.sources.sheets_api import SheetsAuth, fetch_tabs

ROSTERS_TAB = "Rosters"
UD_ADP_TAB = "UD ADP"
DK_ADP_TAB = "DK ADP"
ALIASES_TAB = "Name Aliases"


@dataclass(frozen=True)
class PlayoffSheet:
    rosters: ParsedTeams
    players: dict[Platform, dict[str, PlayerInfo]]  # inner dicts keyed by player_key
    aliases: dict[str, str] = field(default_factory=dict)  # normalized nickname -> name

    def player_key(self, name: str) -> str:
        """The normalized name, with a nickname swapped for the name it stands for."""
        key = normalize.player_name(name)
        return self.aliases.get(key, key)


class PlayoffCombosResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    fetched_at: datetime
    excluded: list[str]
    combos: list[ComboCount]
    gaps: list[Pair]
    rosters: list[RosterCombos]
    skipped: list[SkippedBlock]
    health: list[ComboHealth]  # every combo of non-excluded teams, thinnest first


class PlayoffSheetStatus(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    fetched_at: datetime
    rosters: int
    players: dict[Platform, int]
    skipped: list[SkippedBlock]


class PositionLimitBody(BaseModel):
    min: int = Field(ge=0, le=20)
    max: int = Field(ge=0, le=20)

    @model_validator(mode="after")
    def min_not_over_max(self) -> PositionLimitBody:
        if self.min > self.max:
            raise ValueError("min can't be more than max")
        return self


class BoardEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    overall: int = Field(ge=1)
    name: str
    mine: bool


class SuggestionsRequest(BaseModel):
    platform: Platform
    picks: list[str] = Field(description="Players on the roster being drafted, by name.")
    taken: list[str] = Field(default=[], description="Players other drafters have taken.")
    exclude: list[str] = Field(default=[], description="Teams expected to miss the playoffs.")
    byes: list[str] = Field(default=[], description="Teams expected to get the round-1 bye.")
    limit: int = Field(default=25, ge=1, le=200)
    value_weight: float = Field(
        default=1.0,
        ge=0,
        le=10,
        description="How much a player's ADP value counts next to his combo score, which is "
        "0 to 1; 0 ignores it.",
    )
    odds_weight: float = Field(
        default=0.0,
        ge=0,
        le=1,
        description="How much Super Bowl matchup odds weight combos: 0 ignores them, "
        "1 makes a combo's value proportional to its odds.",
    )
    complete_bonus: float = Field(
        default=COMPLETE_BONUS,
        ge=0,
        le=5,
        description="Added for completing a Super Bowl combo (divided by 1 + rosters that "
        "already have it).",
    )
    ideal_bonus: float = Field(
        default=IDEAL_BONUS,
        ge=0,
        le=5,
        description="Added for the secondary team's QB in a complete combo.",
    )
    wild_card_bonus: float = Field(
        default=WILD_CARD_BONUS,
        ge=0,
        le=5,
        description="Added per Wild Card lineup slot a player would fill, when byes are given.",
    )
    can_wait_factor: float = Field(
        default=CAN_WAIT_DISCOUNT,
        ge=0,
        le=1,
        description="Multiplies the score of a player likely still there at the later pick.",
    )
    bye_over_cap_factor: float = Field(
        default=BYE_OVER_CAP_DISCOUNT,
        ge=0,
        le=1,
        description="Multiplies the score of a bye-team player past the bye cap.",
    )
    teammate_factor: float = Field(
        default=TEAMMATE_DISCOUNT,
        ge=0,
        le=1,
        description="Multiplies the score of a player whose team already has more than 3 "
        "players on the roster, once per player over 3.",
    )
    new_team_factor: float = Field(
        default=NEW_TEAM_DISCOUNT,
        ge=0,
        le=1,
        description="Multiplies the score of a player from a team the roster doesn't have "
        "once it has 4 teams, once per team past 4.",
    )
    open_pair_factor: float = Field(
        default=OPEN_PAIR_DISCOUNT,
        ge=0,
        le=1,
        description="Multiplies a combo between two rostered teams with neither QB rostered "
        "yet; 0 ignores such combos.",
    )
    open_pair_qb_odds: float = Field(
        default=OPEN_PAIR_QB_ODDS,
        ge=0,
        le=1,
        description="How likely one of an open pair's starting QBs must be to be there at "
        "the later pick for the pair to count.",
    )
    open_pair_bonus: float = Field(
        default=OPEN_PAIR_BONUS,
        ge=0,
        le=5,
        description="Added for starting an open pair, divided by 1 + rosters that already have it.",
    )
    coverage_target: float = Field(
        default=COVERAGE_TARGET,
        gt=0,
        le=1,
        description="The chance at least one of your rosters with a combo advances at which "
        "the combo counts as held; below it, a combo counts as open in proportion.",
    )
    pod_win: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="Your roster's pod chance from the previous suggestions. Below an even "
        "share of the pod, it scales down combo credit: a combo on a roster unlikely to "
        "advance adds little.",
    )
    combo_floor: float = Field(
        default=COMBO_FLOOR,
        ge=0,
        le=5,
        description="Combo totals are relative to the best available, or to this if larger.",
    )
    adjustments: dict[str, float] = Field(
        default={},
        description="Points added to teams' ratings and lines for the Super Bowl odds that "
        'weight combos, e.g. {"KC": -3}.',
    )
    later_pick: int | None = Field(
        default=None,
        ge=1,
        description="Your pick after this one; each player gets the odds he's still there "
        "then, and the more likely, the more his score is discounted by the can-wait factor.",
    )
    position_limits: dict[Literal["QB", "RB", "WR", "TE", "W/T"], PositionLimitBody] = Field(
        default={},
        description='Min and max players per position, e.g. {"QB": {"min": 2, "max": 2}}. '
        "Underdog's are on QB, RB and W/T. "
        "Capped players are still listed, flagged, and don't count toward the limit.",
    )
    simulation_weight: float = Field(
        default=0.0,
        ge=0,
        le=10,
        description="How much simulated playoff lineups count: each top suggestion's points "
        "added, relative to the most any adds, count this many times. 0 skips the simulation.",
    )
    pod_weight: float = Field(
        default=1.0,
        ge=0,
        le=10,
        description="How much the chance of advancing from your pod in Wild Card week counts, "
        "relative to the best chance any simulated player gives, for a DraftKings draft loaded "
        "with its contest_key or an Underdog draft sent with its board. 0 leaves it out of the "
        "score.",
    )
    ceiling_weight: float = Field(
        default=1.0,
        ge=0,
        le=10,
        description="How much spike-week upside counts: what each simulated player adds to "
        "your roster's best 10% of playoff totals beyond what he adds on average, relative to "
        "the most points any adds. 0 leaves it out of the score.",
    )
    overlap_factor: float = Field(
        default=0.5,
        ge=0,
        le=1,
        description="Multiplies the score of a player whose team's Super Bowls every one of "
        "your other DraftKings drafts is already live in, and in proportion for fewer. 1 "
        "leaves your other drafts out of the score.",
    )
    clash_factor: float = Field(
        default=CLASH_DISCOUNT,
        ge=0,
        le=1,
        description="Multiplies the score of a player from a team you don't have yet that is "
        "sure to play one of your roster's teams in the Wild Card round, and in proportion for "
        "less likely meetings. 1 leaves them out of the score. Needs the playoff odds.",
    )
    second_bye_factor: float = Field(
        default=SECOND_BYE_DISCOUNT,
        ge=0,
        le=1,
        description="Multiplies the score of a player from a team you don't have yet that is "
        "sure to have the bye along with one of your roster's teams, and in proportion for less "
        "likely pairs. Two teams in byes are sure to; the rest needs the playoff odds.",
    )
    trend_weight: float = Field(
        default=TREND_WEIGHT,
        ge=0,
        le=1,
        description="How much a move in a player's ADP over the last two weeks scales his "
        "score, by the share of his ADP he moved: up for a riser, down for a faller. 0 leaves "
        "it out of the score.",
    )
    upcoming_picks: list[int] = Field(
        default=[],
        max_length=40,
        description="Your picks after this one, by overall number; the simulation fills "
        "them to score finished rosters. Without them, only the later pick is filled.",
    )
    returning: list[str] = Field(
        default=[],
        description="Players on IR or PUP expected back for the playoffs, by name; the "
        "simulation counts other IR and PUP players as out.",
    )
    contest_key: str | None = Field(
        default=None,
        pattern=r"^\d+$",
        description="The DraftKings draft the picks were loaded from, saved with the "
        "suggestion log so it can be matched to the pick made.",
    )
    board: list[BoardEntry] = Field(
        default=[],
        max_length=400,
        description="Every pick made in an Underdog draft, from a pasted draft board; the "
        "simulation finishes the other rosters in the pod from it for pod chances.",
    )
    pod_size: int = Field(
        default=POD_SIZE,
        ge=2,
        le=20,
        description="Rosters in the pod the board is from, yours included.",
    )
    advancing: int = Field(
        default=1,
        ge=1,
        le=19,
        description="Rosters that advance from the pod. The pod chance is the chance of "
        "finishing in that many in Wild Card week, ties split.",
    )

    @model_validator(mode="after")
    def advancing_under_pod_size(self) -> SuggestionsRequest:
        if self.advancing >= self.pod_size:
            raise ValueError("advancing must be fewer than the pod size")
        return self


class PlayerPriceRow(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    name: str
    position: str  # DraftKings', which tells WR from TE
    nfl_team: str
    dk_adp: float
    ud_adp: float
    dk_share: float  # the ADP's share of the draft, 0 to 1
    ud_share: float
    edge: float  # how much later than his position he goes on Underdog, as a share of the
    # draft: positive is cheaper on Underdog, negative cheaper on DraftKings
    dk_exposure: float  # your DraftKings rosters with him, 0 to 1
    ud_exposure: float
    capped: bool  # his ADP is in a draft's last round, where he's often not drafted at all,
    # so his gap isn't a fair price


class TeamPriceRow(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    nfl_team: str
    players: int  # uncapped, with an ADP on both sites
    edge: float  # the mean of its uncapped players' edges
    dk_per_roster: float  # its players on your average DraftKings roster
    ud_per_roster: float


class SitePricesResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    fetched_at: datetime
    players: list[PlayerPriceRow]  # cheapest on Underdog first
    teams: list[TeamPriceRow]
    position_gaps: dict[str, float]  # each position's median gap, Underdog less DraftKings
    dk_rosters: int
    ud_rosters: int


class BoardRequest(BaseModel):
    text: str = Field(max_length=200_000, description="The draft board, copied from the page.")
    seat: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="Your draft slot, 1 for the first pick; picks from it are yours.",
    )
    draft_link: str | None = Field(
        default=None,
        max_length=500,
        description="The draft's link from the address bar. With a seat, the board is saved"
        " for draft history and your picks are filled into the Rosters tab.",
    )
    league_name: str | None = Field(
        default=None,
        max_length=200,
        description="The League Name for a new block; your latest Underdog block's if not sent.",
    )
    advancing: int = Field(default=1, ge=1, le=19, description="Rosters that advance from the pod.")


class BoardPick(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    overall: int
    round: int
    seat: int
    name: str  # the ADP tab's name; as the board shows it when unmatched
    position: str
    nfl_team: str
    matched: bool
    mine: bool


class BoardResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    teams: int  # rosters in the pod
    picks: list[BoardPick]  # by overall number
    next_pick: int  # the pick on the clock, or the one after the last pick read
    my_upcoming_picks: list[int]  # yours from next_pick on; empty without a seat
    unmatched: list[str]  # picks not found on the ADP tab, as the board shows them
    draft_id: str | None  # from the draft link; None without one
    saved: bool  # kept for draft history: needs the draft link and your seat
    sheet: SheetFill | None  # what was written to the Rosters tab; None if nothing was tried


def score_weights(body: SuggestionsRequest) -> ScoreWeights:
    return ScoreWeights(
        complete_bonus=body.complete_bonus,
        ideal_bonus=body.ideal_bonus,
        wild_card_bonus=body.wild_card_bonus,
        can_wait_factor=body.can_wait_factor,
        bye_over_cap_factor=body.bye_over_cap_factor,
        teammate_factor=body.teammate_factor,
        new_team_factor=body.new_team_factor,
        open_pair_factor=body.open_pair_factor,
        open_pair_qb_odds=body.open_pair_qb_odds,
        open_pair_bonus=body.open_pair_bonus,
        combo_floor=body.combo_floor,
        coverage_target=body.coverage_target,
    )


class SuggestionsResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    fetched_at: datetime
    unknown: list[str]  # names from picks or taken that aren't on the ADP tab
    suggestions: list[Suggestion]
    ownership_fetched_at: datetime | None  # when the DK own % numbers were read
    field_drafts: int  # finished drafts loaded here that field ownership comes from
    wild_card: WildCardLineup  # the roster being drafted, before any suggested pick
    roster: RosterGrid  # the roster being drafted, by lineup slot and NFL team
    super_bowl_odds_fetched_at: datetime | None  # when the odds weighting combos were read
    simulation_runs: int | None  # playoffs simulated; None when off or ESPN couldn't be read
    pod_opponents: int  # other rosters in the pod simulated for pod win chances; 0 without
    other_drafts: int  # your other DraftKings drafts the Super Bowl overlap is from; 0 without
    super_bowl_exposure: list[SuperBowlExposure]  # the likeliest Super Bowls, with how many
    # of those drafts are live in each
    availability_picks: int  # finished-draft picks the availability odds were fit to; 0 for
    # the defaults
    stats_through_week: int | None  # last week of Sleeper stats simulated; None when ADP alone
    pod_win: float | None = None  # your roster's pod win chance as it stands, finished with
    # the simulated later picks; None without a simulated pod


class PodPick(BaseModel):
    model_config = ConfigDict(frozen=True)

    overall: int
    name: str
    position: str  # "" for a player not on the sheet
    nfl_team: str
    simulated: bool  # not made yet: the simulation's guess
    points: float | None = None  # this round; None until his game starts


class PodRoster(BaseModel):
    model_config = ConfigDict(frozen=True)

    slot: int  # draft slot, 1 to the pod size
    drafter: str | None  # DraftKings username; None before their first pick
    mine: bool
    pod_win: float | None  # chance this roster finishes the round in the advancing spots
    wild_card_players: float | None  # expected to play in Wild Card week, simulated picks
    # included; None in a later round's pod
    picks: list[PodPick]  # made, then simulated, each in pick order
    points: float | None = None  # its best lineup's this round; None until it starts
    players_left: int | None = None  # with some of their game still to play


class RoundScore(BaseModel):
    """Where your roster stands in its pod in a round that has started."""

    model_config = ConfigDict(frozen=True)

    round: int  # 1 for the Wild Card round to 4 for the Super Bowl
    name: str
    finished: bool  # every game is final
    points: float
    place: int
    margin: float | None  # points above the first roster out, or below the last one in;
    # None when the whole pod advances
    players_left: int


class LaterRound(BaseModel):
    """The new pod your roster joined after advancing."""

    model_config = ConfigDict(frozen=True)

    round: int  # 2 for the Divisional round to 4 for the Super Bowl
    name: str
    advancing: int
    pod_size: int
    pod_win: float | None  # None until every game in the round is set
    score: RoundScore | None  # once the round starts
    pod: list[PodRoster]  # yours first


class RoundPodRequest(BaseModel):
    round: int = Field(ge=2, le=4, description="2 Divisional, 3 Conference, 4 Super Bowl.")
    advancing: int = Field(default=1, ge=1, description="Rosters that advance from the pod.")
    text: str = Field(max_length=200_000, description="The pod's rosters, copied from the site.")


class RoundPodResponse(BaseModel):
    rosters: int  # in the pod, yours included
    included_yours: bool  # your roster was found whole in the paste
    unmatched: list[str]  # text that looks like a player's name but isn't one on the sheet


class DraftHistoryEntry(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    contest_key: str  # DraftKings' contest key, or the Underdog draft ID
    platform: Platform
    league_name: str
    entry_fee_cents: int | None
    draft_date: date
    state: str | None  # as of the draft's last DraftKings load; None if never loaded
    picks: int  # your picks made
    rounds: int
    advancing: int  # rosters that advance from the pod: 1, or as sent with an Underdog board
    pod_size: int  # rosters in the pod, yours included; 0 without the draft's picks
    pod_win: float | None  # chance your roster finishes in its pod's advancing spots in Wild
    # Card week, unmade picks simulated; None without the draft's picks or the playoff odds
    drafted: float | None  # pod_win as it stood once your last pick was in; None until then
    drafted_at: date | None  # when that was snapshotted
    wild_card_players: float | None  # your players expected to play in Wild Card week
    pod_wild_card_players: float | None  # the same, averaged over the other rosters
    pod: list[PodRoster]  # every roster in the pod by slot; empty without the pod simulated
    score: RoundScore | None = None  # once the round starts; pod_win then counts its points
    later: list[LaterRound] = []  # rounds after the Wild Card whose pods you've pasted


class DraftHistoryResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    drafts: list[DraftHistoryEntry]  # newest first
    simulation_runs: int | None  # playoffs simulated; None when the odds couldn't be read
    stats_through_week: int | None


def round_score(
    played: PlayoffRound, mine: PodRoster, others: Sequence[PodRoster], advancing: int
) -> RoundScore:
    points = mine.points or 0.0
    ranked = sorted((roster.points or 0.0 for roster in others), reverse=True)
    cut = ranked[advancing - 1] if advancing <= len(ranked) else None
    return RoundScore(
        round=played.number,
        name=ROUND_NAMES[played.number],
        finished=played.finished,
        points=points,
        place=1 + sum(other > points for other in ranked),
        margin=None if cut is None else round(points - cut, 2),
        players_left=mine.players_left or 0,
    )


async def load_playoff_sheet(
    client: httpx.AsyncClient, auth: SheetsAuth, spreadsheet_id: str
) -> PlayoffSheet:
    rosters, ud_adp, dk_adp, alias_rows = await fetch_tabs(
        client,
        await auth.token(),
        spreadsheet_id,
        [ROSTERS_TAB, UD_ADP_TAB, DK_ADP_TAB, ALIASES_TAB],
    )
    aliases = google_sheet.parse_aliases(alias_rows)
    underdog = with_aliases(google_sheet.parse_players(ud_adp), aliases)
    draftkings = with_aliases(google_sheet.parse_players(dk_adp), aliases)
    return PlayoffSheet(
        rosters=google_sheet.parse_teams(rosters, google_sheet.PLAYOFF_ROSTERS),
        players={
            Platform.UNDERDOG: with_fallback(underdog, draftkings),
            Platform.DRAFTKINGS: with_fallback(draftkings, underdog),
        },
        aliases=aliases,
    )


def with_aliases(
    players: Mapping[str, PlayerInfo], aliases: Mapping[str, str]
) -> dict[str, PlayerInfo]:
    """Players re-keyed so a row listed under a nickname sits under the full name."""
    keyed: dict[str, PlayerInfo] = {}
    for key, info in players.items():
        keyed.setdefault(aliases.get(key, key), info)
    return keyed


def with_fallback(
    own: Mapping[str, PlayerInfo], other: Mapping[str, PlayerInfo]
) -> dict[str, PlayerInfo]:
    """A site's players, plus players only the other site's tab lists, with no ADP."""
    players = dict(own)
    for key, info in other.items():
        players.setdefault(key, replace(info, adp=None, value=None))
    return players


def playoff_sheet_cache(settings: Settings) -> RefreshableCache[PlayoffSheet] | None:
    """A cache that reads the playoff sheet on first use, or None if it isn't configured."""
    if settings.google_service_account_file is None or settings.google_sheet_playoff_id is None:
        return None
    key_file = settings.google_service_account_file
    spreadsheet_id = settings.google_sheet_playoff_id.get_secret_value()

    async def load() -> PlayoffSheet:
        # Loads happen only on first use and on refresh, so a new client and token is cheap.
        auth = SheetsAuth.from_key_file(key_file)
        async with httpx.AsyncClient() as client:
            return await load_playoff_sheet(client, auth, spreadsheet_id)

    return RefreshableCache(load)
