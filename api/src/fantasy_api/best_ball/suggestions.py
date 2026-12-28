"""Rank available players by how much they would add to Super Bowl combo coverage.

For each (main, secondary) combo a player touches, the roster's closeness to that combo is
1 / (1 + slots still empty). A pick scores the closeness it adds, so the last piece of a
combo is worth far more than an early step toward one, plus a complete bonus when it
completes the combo. A secondary-team QB for a complete combo earns an ideal bonus.

Only combos between teams on the roster (counting the player being scored) count, and
only those whose main QB is on the roster or is the player being scored: a roster builds
one or two stacks, not one for every team the player's team could meet. Each combo's value
is divided by 1 + the number of existing rosters that already have it (for the ideal bonus,
rosters that already have it with both QBs), so gaps in the portfolio count most. When the
coverage of held combos is given (see combo_health), a combo's value and complete bonus are
instead multiplied by its open share, 1 - coverage / coverage_target, floored at 0: a combo
held by rosters likely to advance counts as done, one held only by long shots stays open.

A roster's viability, its chance to advance relative to an even share of its pod (at most
1), multiplies its combo score and open-pair bonus: completing combos on a roster that's
unlikely to advance adds little.

A combo between two rostered teams with neither team's QB on the roster yet is an open pair.
A non-QB from one of them gets the pair's better direction, multiplied by the open-pair
factor, but only when one of the two teams' starting QBs (the lowest-ADP QB) is still
available and at least open_pair_qb_odds likely to be there at your later pick: a pair whose
QBs you won't get isn't worth building toward. A player with such a pair also gets the
open-pair bonus added to his score, divided by 1 + the rosters that already have its best
open pair, so starting a stack the portfolio lacks counts even though its first step is small.

A player's combo total is his best COMBOS_COUNTED combos, and his combo score is that total
relative to the best total of any available player, or to COMBO_FLOOR if that is larger, so
the small steps every combo starts with don't count as a full combo early in a draft. On top
of it, his ADP value (relative to the best available player) counts value_weight times, so
strong players at their price rank well without a combo.

Past FULL_TEAMMATES players from one team, each more from it has his score multiplied by
the teammate factor once for every teammate over, so a stack doesn't grow without end.
Once the roster has players from TEAM_CAP teams, a player from a team it doesn't have yet
has his score multiplied by the new-team factor once for every team he'd take it past the
cap, so a roster stays built around a few teams.
With your later pick, each player gets the odds he's still there then (availability), and
his score is discounted toward the can-wait factor by those odds: a player sure to be there
is multiplied by the factor, one sure to be gone keeps his score.

Teams expected to get the round-1 bye don't play in the Wild Card round, so a roster needs
enough starters from other teams to field a lineup that week. When byes are given, each
Wild Card lineup slot a player would fill adds a Wild Card bonus, and a bye-team player
who would take the roster past BYE_CAP bye-team players has his score multiplied by a
bye-over-cap factor.

The bonuses and factors are ScoreWeights, defaulting to the constants below.

Position limits give each position a min and max. A player is capped, still listed but
flagged with the reason, when his position is at its max, or when the picks left are only
enough to reach the other positions' mins. A draft is twice as many rounds as the lineup has
starters. Underdog lists receivers as W/T, so its limits are on QB, RB and W/T, and a WR or TE
(a player only DraftKings' tab has) counts as W/T there.

With simulated playoffs, a player from a new team that could meet one of the roster's in the
Wild Card round has his score discounted toward the clash factor by the odds they do (see clashes),
since one of the two is sure to go home.

A player from a new team that could have the bye in the same playoffs as one of the roster's
has his score discounted toward the second bye factor by the odds of it (see second_bye),
since neither would score in the Wild Card round.

A player whose ADP has been rising has his score multiplied up, and one who's been falling
down, by the share of his ADP he moved times the trend weight (see adp_history).

With a simulation weight, the top suggestions also get a lineup simulation (see
lineup_sim), and the points a player would add, relative to the most any of them would,
count that many times, discounted like the rest of his score by his availability and his
teammates. So does his pod win chance, relative to the best any of them has, pod_weight
times, and his upside, ceiling_weight times: how much more he adds to the roster's best
playoffs than he adds on average, relative to the most points any of them would add.

Each suggestion carries its ScoreParts, what every term added, so the app can say what a
player ranks high for.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from fantasy_api.best_ball.adp_history import AdpTrend, trend_factor
from fantasy_api.best_ball.availability import DEFAULT_SPREAD, AdpSpread, availability
from fantasy_api.best_ball.clashes import Clash, clash_discount
from fantasy_api.best_ball.combos import (
    AFC,
    NFC,
    RECEIVER,
    ComboCount,
    check_teams,
    lineup,
    opponents,
    pair_positions,
    positions_by_team,
    unfilled_slots,
)
from fantasy_api.best_ball.exposure import overlap_discount
from fantasy_api.best_ball.lineup_sim import PlayerSim
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.second_bye import SecondBye, second_bye_discount
from fantasy_api.sources.google_sheet import PlayerInfo

COMPLETE_BONUS = 1.0
COMBOS_COUNTED = 2
FULL_TEAMMATES = 3
TEAMMATE_DISCOUNT = 0.75
TEAM_CAP = 4
NEW_TEAM_DISCOUNT = 0.5
IDEAL_BONUS = 0.5
CAN_WAIT_DISCOUNT = 0.5
WILD_CARD_BONUS = 0.25
BYE_CAP = 3
BYE_OVER_CAP_DISCOUNT = 0.8
OPEN_PAIR_DISCOUNT = 0.5
OPEN_PAIR_QB_ODDS = 0.5
OPEN_PAIR_BONUS = 0.3
COVERAGE_TARGET = 0.6
COMBO_FLOOR = 0.05
CLASH_DISCOUNT = 0.25
SECOND_BYE_DISCOUNT = 0.25

_STARTERS = frozenset({"QB", "RB", "WR", "TE", RECEIVER})
FREE_AGENT = "FA"
_SLOT_LABELS = {
    Platform.DRAFTKINGS: ("QB", "RB", "WR", "WR", "TE", "FLX"),
    Platform.UNDERDOG: ("QB", "RB", RECEIVER, RECEIVER, "FLX"),
}


@dataclass(frozen=True)
class PairImpact:
    main: str
    secondary: str
    rosters: int  # existing rosters that already have this combo
    need_before: int  # lineup slots still empty without the player
    need_after: int  # and with the player
    ideal: bool  # the player is the secondary QB for this complete combo
    value: float
    super_bowl_odds: float | None = None  # odds the two teams meet in the Super Bowl
    open: bool = False  # neither team's QB is on the roster yet; valued at the open-pair factor
    coverage: float | None = None  # chance a roster that has it advances; None when not given


@dataclass(frozen=True)
class ScoreParts:
    """What went into a score: the terms added up, with their weights, then what was done
    to them. The bye factor applies to the terms known before the simulation; the wait, clash,
    second bye, trend and overlap factors, and the suggestion's stack and team factors, apply to
    every term."""

    value: float = 0.0
    combo: float = 0.0
    open_pair: float = 0.0
    wild_card: float = 0.0
    points: float = 0.0
    pod: float = 0.0
    upside: float = 0.0
    bye_factor: float = 1.0
    wait_factor: float = 1.0
    clash_factor: float = 1.0
    second_bye_factor: float = 1.0
    trend_factor: float = 1.0
    overlap_factor: float = 1.0


@dataclass(frozen=True)
class Suggestion:
    name: str
    position: str
    nfl_team: str
    adp: float | None
    value: float  # ADP value relative to the best available player, 0 to 1
    can_wait: bool  # more likely than not still available at the later pick
    score: float
    impacts: list[PairImpact]  # highest value first
    ownership: float | None = None  # DK own % from the last draft loaded; None before one is
    exposure: float = 0.0  # share of your rosters on this platform that have the player
    field_ownership: float | None = None  # share of your finished drafts he went in; None
    # until a finished draft has been loaded
    on_bye: bool = False  # his team is expected to get the round-1 bye
    wild_card_gain: int = 0  # Wild Card lineup slots he would fill
    capped: str | None = None  # why a position limit says not to take him, if one does
    simulation: PlayerSim | None = None  # None when simulation is off or he wasn't simulated
    availability: float | None = None  # odds he's there at the later pick; None without one
    combo: float = 0.0  # his best COMBOS_COUNTED combos' values, before scaling
    open_pair_bonus: float = 0.0  # added for starting a stack the portfolio lacks
    teammates: int = 0  # roster players already on his team
    stack_factor: float = 1.0  # what his score is multiplied by for those teammates
    teams: int = 0  # NFL teams on the roster before him
    team_factor: float = 1.0  # what his score is multiplied by for adding a team past the cap
    super_bowl_overlap: float | None = None  # share of your other drafts live in his team's
    # Super Bowls; None without other drafts or odds
    clashes: tuple[Clash, ...] = ()  # roster teams his could meet in the first two rounds
    second_bye: SecondBye | None = None  # a roster team his could share the bye week with
    adp_trend: AdpTrend | None = None  # None until an earlier ADP list has him
    parts: ScoreParts = ScoreParts()


def wait_discount(availability: float | None, can_wait_factor: float) -> float:
    """What a score is multiplied by: the can-wait factor if he's sure to be there at the
    later pick, 1 if he's sure to be gone, and in between by his odds."""
    if availability is None:
        return 1.0
    return 1 - availability * (1 - can_wait_factor)


@dataclass(frozen=True)
class ScoreWeights:
    complete_bonus: float = COMPLETE_BONUS
    ideal_bonus: float = IDEAL_BONUS
    wild_card_bonus: float = WILD_CARD_BONUS
    can_wait_factor: float = CAN_WAIT_DISCOUNT
    bye_over_cap_factor: float = BYE_OVER_CAP_DISCOUNT
    teammate_factor: float = TEAMMATE_DISCOUNT
    new_team_factor: float = NEW_TEAM_DISCOUNT
    open_pair_factor: float = OPEN_PAIR_DISCOUNT
    open_pair_qb_odds: float = OPEN_PAIR_QB_ODDS
    open_pair_bonus: float = OPEN_PAIR_BONUS
    combo_floor: float = COMBO_FLOOR
    coverage_target: float = COVERAGE_TARGET


DEFAULT_WEIGHTS = ScoreWeights()


@dataclass(frozen=True)
class PositionLimit:
    min: int
    max: int


def stack_factor(teammates: int, teammate_factor: float) -> float:
    """What a player's score is multiplied by when the roster already has teammates of his."""
    return teammate_factor ** max(0, teammates - FULL_TEAMMATES)


def team_factor(teams: int, new_team: bool, new_team_factor: float) -> float:
    """What a player's score is multiplied by when his team would be one too many."""
    if not new_team:
        return 1.0
    return new_team_factor ** max(0, teams + 1 - TEAM_CAP)


def draft_rounds(platform: Platform) -> int:
    return 2 * len(lineup(platform))


def limit_position(platform: Platform, position: str) -> str:
    """The position a player counts as for position limits on the platform."""
    if platform == Platform.UNDERDOG and position in {"WR", "TE"}:
        return RECEIVER
    return position


def capped_reason(
    position: str,
    counts: Mapping[str, int],
    limits: Mapping[str, PositionLimit],
    picks_left: int,
) -> str | None:
    have = counts.get(position, 0)
    limit = limits.get(position)
    if limit is not None and have >= limit.max:
        return f"Already {have} {position} (max {limit.max})"
    short = {
        name: need - counts.get(name, 0)
        for name, need in ((name, limit.min) for name, limit in limits.items())
        if counts.get(name, 0) < need
    }
    if position in short or sum(short.values()) < picks_left:
        return None
    needed = ", ".join(f"{count} {name}" for name, count in short.items())
    picks = "pick left needs" if picks_left == 1 else "picks left need"
    return f"Your {picks_left} {picks} {needed}"


@dataclass(frozen=True)
class WildCardLineup:
    filled: int  # lineup slots that starters from Wild Card teams can fill
    slots: int
    bye_players: int  # roster players on teams expected to get the bye
    bye_cap: int


def wild_card_lineup(
    platform: Platform,
    roster: Iterable[PlayerInfo],
    byes: Collection[str],
    excluded: Collection[str] = frozenset(),
) -> WildCardLineup:
    """How much of a Wild Card round lineup the roster can field, and its bye-team count."""
    check_teams(byes)
    slots = lineup(platform)
    players = list(roster)
    playing = Counter(
        info.position
        for info in players
        if info.nfl_team in AFC | NFC and info.nfl_team not in {*byes, *excluded}
    )
    return WildCardLineup(
        filled=len(slots) - unfilled_slots(slots, playing),
        slots=len(slots),
        bye_players=sum(
            1 for info in players if info.nfl_team in byes and info.nfl_team not in excluded
        ),
        bye_cap=BYE_CAP,
    )


@dataclass(frozen=True)
class RosterSpot:
    name: str
    position: str
    nfl_team: str


@dataclass(frozen=True)
class GridRow:
    slot: str
    players: list[RosterSpot]  # alternatives from one conference, or overflow in FLX


@dataclass(frozen=True)
class RosterGrid:
    """The roster laid out like the sheet's draft tracker: lineup slots by NFL team."""

    teams: list[str]  # in the order you first drafted a player from each
    rows: list[GridRow]
    needs: list[str]  # lineup slots no pick fills yet


def roster_grid(platform: Platform, roster: Iterable[PlayerInfo]) -> RosterGrid:
    """Each pick, in draft order, in the lineup slot it would fill in a Super Bowl.

    Only one team from each conference reaches the Super Bowl, so players from different
    teams in the same conference can share a slot: at most one of them plays that week. A
    pick takes the first slot for its position whose players are all such alternatives,
    and FLX when there is none. QBs always go in the QB slot.
    """
    slots = lineup(platform)
    labels = _SLOT_LABELS[platform]
    flex = labels.index("FLX")
    filled: list[list[PlayerInfo]] = [[] for _ in slots]
    teams: list[str] = []
    for info in roster:
        eligible = [i for i, positions in enumerate(slots) if info.position in positions]
        if not eligible:
            continue
        team = info.nfl_team or FREE_AGENT
        if team not in teams:
            teams.append(team)
        if info.position == "QB":
            slot = eligible[0]
        else:
            slot = next(
                (i for i in eligible if all(_alternatives(info, other) for other in filled[i])),
                flex,
            )
        filled[slot].append(info)

    return RosterGrid(
        teams=teams,
        rows=[
            GridRow(label, [_spot(info) for info in players])
            for label, players in zip(labels, filled, strict=True)
        ],
        needs=[label for label, players in zip(labels, filled, strict=True) if not players],
    )


def _alternatives(one: PlayerInfo, other: PlayerInfo) -> bool:
    """Whether at most one of the two can play in any Super Bowl."""
    teams = {one.nfl_team, other.nfl_team}
    return len(teams) == 2 and (teams <= AFC or teams <= NFC)


def _spot(info: PlayerInfo) -> RosterSpot:
    return RosterSpot(info.name, info.position, info.nfl_team or FREE_AGENT)


def suggest_picks(
    platform: Platform,
    roster: Sequence[PlayerInfo],
    available: Iterable[PlayerInfo],
    coverage: Iterable[ComboCount] = (),
    excluded: Collection[str] = frozenset(),
    value_weight: float = 0.0,
    later_pick: int | None = None,
    byes: Collection[str] = frozenset(),
    super_bowl_odds: Mapping[tuple[str, str], float] | None = None,
    odds_weight: float = 0.0,
    limits: Mapping[str, PositionLimit] | None = None,
    weights: ScoreWeights = DEFAULT_WEIGHTS,
    current_pick: int = 1,
    spread: AdpSpread = DEFAULT_SPREAD,
    taken: Iterable[PlayerInfo] = (),
    held_coverage: Mapping[tuple[str, str], float] | None = None,
    viability: float = 1.0,
) -> list[Suggestion]:
    """Score each available player who can start for a non-excluded team, best first.

    With Super Bowl matchup odds (keyed (AFC team, NFC team)), each combo's value is
    multiplied by its odds relative to the average possible matchup, raised to odds_weight:
    0 leaves values alone, 1 makes them proportional to the odds.

    Ties go to the earlier ADP; players without an ADP come last.
    """
    check_teams(excluded)
    slots = lineup(platform)
    wild_card = wild_card_lineup(platform, roster, byes, excluded)
    counts = {(combo.main, combo.secondary): combo for combo in coverage}
    playable = (AFC | NFC) - set(excluded)
    positions = positions_by_team(roster)
    candidates = [
        candidate
        for candidate in available
        if candidate.nfl_team in playable and candidate.position in _STARTERS
    ]
    best_value = max((candidate.value or 0.0 for candidate in candidates), default=0.0)
    matchup_weights = _matchup_weights(super_bowl_odds or {}, playable, odds_weight)
    position_counts = Counter(limit_position(platform, player.position) for player in roster)
    picks_left = draft_rounds(platform) - len(roster)
    held = Counter(player.nfl_team for player in roster)
    teams = len(held.keys() & (AFC | NFC))
    gettable = _gettable_qb_teams(
        roster, candidates, taken, later_pick, current_pick, spread, weights.open_pair_qb_odds
    )

    scored = []
    for candidate in candidates:
        with_candidate = positions_by_team([*roster, candidate])
        impacts = []
        for main, secondary in _touched_pairs(candidate, positions, playable, held):
            impact = _weighted(
                _impact(
                    candidate,
                    main,
                    secondary,
                    slots,
                    positions,
                    with_candidate,
                    counts,
                    weights,
                    held_coverage,
                ),
                super_bowl_odds,
                matchup_weights,
            )
            if impact.value > 0:
                impacts.append(impact)
        for team, other in _open_pairs(candidate, positions, playable, held, gettable):
            impact = max(
                (
                    _weighted(
                        _impact(
                            candidate,
                            main,
                            secondary,
                            slots,
                            positions,
                            with_candidate,
                            counts,
                            weights,
                            held_coverage,
                        ),
                        super_bowl_odds,
                        matchup_weights,
                    )
                    for main, secondary in ((team, other), (other, team))
                ),
                key=lambda impact: impact.value,
            )
            impact = replace(impact, value=impact.value * weights.open_pair_factor, open=True)
            if impact.value > 0:
                impacts.append(impact)
        impacts.sort(key=lambda impact: impact.value, reverse=True)
        combo = sum(impact.value for impact in impacts[:COMBOS_COUNTED])
        scored.append((candidate, impacts, combo))

    best_combo = max(max((combo for _, _, combo in scored), default=0.0), weights.combo_floor)
    suggestions = []
    for candidate, impacts, combo in scored:
        value = (candidate.value or 0.0) / best_value if best_value > 0 else 0.0
        odds = (
            availability(candidate.goes_at, current_pick, later_pick, spread)
            if later_pick is not None
            else None
        )
        open_shares = [_open_share(impact, weights) for impact in impacts if impact.open]
        open_bonus = weights.open_pair_bonus * max(open_shares) * viability if open_shares else 0.0
        combo_score = (combo / best_combo if best_combo > 0 else 0.0) * viability
        score = combo_score + value_weight * value + open_bonus
        with_wild_card = wild_card_lineup(platform, [*roster, candidate], byes, excluded)
        wild_card_gain = with_wild_card.filled - wild_card.filled
        on_bye = candidate.nfl_team in byes
        wild_card_bonus = weights.wild_card_bonus * wild_card_gain if byes else 0.0
        score += wild_card_bonus
        over_bye_cap = on_bye and with_wild_card.bye_players > BYE_CAP
        bye_factor = weights.bye_over_cap_factor if over_bye_cap else 1.0
        score *= bye_factor
        teammates = held[candidate.nfl_team]
        stack = stack_factor(teammates, weights.teammate_factor)
        extra = team_factor(teams, teammates == 0, weights.new_team_factor)
        score *= stack * extra
        wait = wait_discount(odds, weights.can_wait_factor)
        suggestions.append(
            Suggestion(
                name=candidate.name,
                position=candidate.position,
                nfl_team=candidate.nfl_team,
                adp=candidate.adp,
                value=value,
                combo=combo,
                open_pair_bonus=open_bonus,
                can_wait=odds is not None and odds >= 0.5,
                availability=odds,
                score=score * wait,
                impacts=impacts,
                on_bye=on_bye,
                wild_card_gain=wild_card_gain,
                teammates=teammates,
                stack_factor=stack,
                teams=teams,
                team_factor=extra,
                capped=capped_reason(
                    limit_position(platform, candidate.position),
                    position_counts,
                    limits,
                    picks_left,
                )
                if limits
                else None,
                parts=ScoreParts(
                    value=value_weight * value,
                    combo=combo_score,
                    open_pair=open_bonus,
                    wild_card=wild_card_bonus,
                    bye_factor=bye_factor,
                    wait_factor=wait,
                ),
            )
        )

    suggestions.sort(key=_rank)
    return suggestions


def with_simulation(
    ranked: Iterable[Suggestion],
    simulations: Mapping[str, PlayerSim],
    weight: float,
    can_wait_factor: float = CAN_WAIT_DISCOUNT,
    pod_weight: float = 0.0,
    ceiling_weight: float = 0.0,
) -> list[Suggestion]:
    """The suggestions re-ranked with their lineup simulations, keyed by player name.

    Players without one keep their score, so simulating the top of the ranking never lets a
    player below it pass one in it.
    """
    best = max((simulation.points for simulation in simulations.values()), default=0.0)
    best_pod = max((s.pod_win or 0.0 for s in simulations.values()), default=0.0)
    scored = []
    for suggestion in ranked:
        simulation = simulations.get(suggestion.name)
        if simulation is None:
            scored.append(suggestion)
            continue
        points = weight * max(simulation.points, 0.0) / best if best > 0 else 0.0
        pod = pod_weight * (simulation.pod_win or 0.0) / best_pod if best_pod > 0 else 0.0
        spike = max(simulation.tail_points - simulation.points, 0.0)
        upside = ceiling_weight * spike / best if best > 0 else 0.0
        bonus = points + pod + upside
        bonus *= wait_discount(suggestion.availability, can_wait_factor)
        bonus *= suggestion.stack_factor * suggestion.team_factor
        bonus *= suggestion.parts.clash_factor * suggestion.parts.second_bye_factor
        bonus *= suggestion.parts.trend_factor
        scored.append(
            replace(
                suggestion,
                score=suggestion.score + bonus,
                simulation=simulation,
                parts=replace(suggestion.parts, points=points, pod=pod, upside=upside),
            )
        )
    scored.sort(key=_rank)
    return scored


def with_clashes(
    ranked: Iterable[Suggestion], met: Mapping[str, tuple[Clash, ...]], factor: float
) -> list[Suggestion]:
    """The suggestions re-ranked with each score discounted by the odds his team, the key,
    plays one of the roster's teams in the Wild Card round. A player whose team is already
    on the roster isn't discounted, since taking him adds no new clash. Run it before
    with_simulation, which discounts what it adds the same way."""
    scored = []
    for suggestion in ranked:
        his = met.get(suggestion.nfl_team, ())
        discount = clash_discount(his, factor) if suggestion.teammates == 0 else 1.0
        scored.append(
            replace(
                suggestion,
                score=suggestion.score * discount,
                clashes=his,
                parts=replace(suggestion.parts, clash_factor=discount),
            )
        )
    scored.sort(key=_rank)
    return scored


def with_second_byes(
    ranked: Iterable[Suggestion], found: Mapping[str, SecondBye], factor: float
) -> list[Suggestion]:
    """The suggestions re-ranked with each score discounted by the odds his team, the key,
    has the bye along with one of the roster's. A player whose team is already on the roster
    isn't discounted; the bye cap covers him. Run it before with_simulation, which discounts
    what it adds the same way."""
    scored = []
    for suggestion in ranked:
        his = found.get(suggestion.nfl_team)
        discount = second_bye_discount(his, factor) if suggestion.teammates == 0 else 1.0
        scored.append(
            replace(
                suggestion,
                score=suggestion.score * discount,
                second_bye=his,
                parts=replace(suggestion.parts, second_bye_factor=discount),
            )
        )
    scored.sort(key=_rank)
    return scored


def with_trends(
    ranked: Iterable[Suggestion], moved: Mapping[str, AdpTrend], weight: float
) -> list[Suggestion]:
    """The suggestions re-ranked with each score scaled by how the player's ADP, keyed by
    name, has moved. Run it before with_simulation, which scales what it adds the same way."""
    scored = []
    for suggestion in ranked:
        trend = moved.get(suggestion.name)
        factor = trend_factor(trend, weight)
        scored.append(
            replace(
                suggestion,
                score=suggestion.score * factor,
                adp_trend=trend,
                parts=replace(suggestion.parts, trend_factor=factor),
            )
        )
    scored.sort(key=_rank)
    return scored


def with_overlap(
    ranked: Iterable[Suggestion], overlaps: Mapping[str, float], factor: float
) -> list[Suggestion]:
    """The suggestions re-ranked with each score discounted by his team's Super Bowl
    overlap with your other drafts, keyed by team."""
    scored = []
    for suggestion in ranked:
        overlap = overlaps.get(suggestion.nfl_team)
        discount = overlap_discount(overlap, factor)
        scored.append(
            replace(
                suggestion,
                score=suggestion.score * discount,
                super_bowl_overlap=overlap,
                parts=replace(suggestion.parts, overlap_factor=discount),
            )
        )
    scored.sort(key=_rank)
    return scored


def _weighted(
    impact: PairImpact,
    super_bowl_odds: Mapping[tuple[str, str], float] | None,
    matchup_weights: Mapping[tuple[str, str], float],
) -> PairImpact:
    if super_bowl_odds is None:
        return impact
    matchup = _matchup(impact.main, impact.secondary)
    return replace(
        impact,
        value=impact.value * matchup_weights.get(matchup, 1.0),
        super_bowl_odds=super_bowl_odds.get(matchup, 0.0),
    )


def _gettable_qb_teams(
    roster: Iterable[PlayerInfo],
    available: Iterable[PlayerInfo],
    taken: Iterable[PlayerInfo],
    later_pick: int | None,
    current_pick: int,
    spread: AdpSpread,
    min_odds: float,
) -> frozenset[str]:
    """Teams whose starting QB, the lowest-ADP QB on the roster, available or taken, is
    available and at least min_odds likely to be there at the later pick."""
    if later_pick is None:
        return frozenset()
    available = list(available)
    still_open = {player.name for player in available}
    starters: dict[str, PlayerInfo] = {}
    for player in [*roster, *available, *taken]:
        if player.position != "QB" or player.adp is None:
            continue
        current = starters.get(player.nfl_team)
        if current is None or player.adp < (current.adp or 0.0):
            starters[player.nfl_team] = player
    return frozenset(
        team
        for team, starter in starters.items()
        if starter.name in still_open
        and availability(starter.goes_at, current_pick, later_pick, spread) >= min_odds
    )


def _open_pairs(
    candidate: PlayerInfo,
    positions: dict[str, Counter[str]],
    playable: frozenset[str],
    held: Counter[str],
    gettable: Collection[str],
) -> Iterable[tuple[str, str]]:
    """Pairs of the candidate's team and a rostered team with no QB from either yet, where
    one of their starting QBs is likely there at the later pick. Only for non-QBs."""
    if candidate.position == "QB":
        return
    team = candidate.nfl_team
    if positions[team]["QB"] > 0:
        return
    for other in sorted(opponents(team) & playable):
        if held[other] == 0 or positions[other]["QB"] > 0:
            continue
        if team in gettable or other in gettable:
            yield team, other


def _matchup(main: str, secondary: str) -> tuple[str, str]:
    return (main, secondary) if main in AFC else (secondary, main)


def _matchup_weights(
    odds: Mapping[tuple[str, str], float], playable: Collection[str], strength: float
) -> dict[tuple[str, str], float]:
    possible = [(afc, nfc) for afc in AFC & set(playable) for nfc in NFC & set(playable)]
    mean = sum(odds.get(pair, 0.0) for pair in possible) / len(possible) if possible else 0.0
    if mean == 0 or strength == 0:
        return {}
    return {pair: (odds.get(pair, 0.0) / mean) ** strength for pair in possible}


def _touched_pairs(
    candidate: PlayerInfo,
    positions: dict[str, Counter[str]],
    playable: frozenset[str],
    held: Counter[str],
) -> Iterable[tuple[str, str]]:
    """Combos of the candidate's team and a rostered team whose main QB is rostered or is them."""
    team = candidate.nfl_team
    for other in sorted(opponents(team) & playable):
        if held[other] == 0:
            continue
        for main, secondary in ((team, other), (other, team)):
            is_main_qb = candidate.position == "QB" and main == team
            if positions[main]["QB"] > 0 or is_main_qb:
                yield main, secondary


def _impact(
    candidate: PlayerInfo,
    main: str,
    secondary: str,
    slots: Sequence[frozenset[str]],
    before: dict[str, Counter[str]],
    after: dict[str, Counter[str]],
    counts: dict[tuple[str, str], ComboCount],
    weights: ScoreWeights,
    held_coverage: Mapping[tuple[str, str], float] | None = None,
) -> PairImpact:
    need_before = unfilled_slots(slots, pair_positions(before, main, secondary))
    need_after = unfilled_slots(slots, pair_positions(after, main, secondary))
    existing = counts.get((main, secondary))
    rosters = existing.rosters if existing else 0
    ideal_rosters = existing.ideal if existing else 0
    covered = held_coverage.get((main, secondary), 0.0) if held_coverage is not None else None
    share = _share(covered, weights.coverage_target) if covered is not None else 1 / (1 + rosters)

    value = (_closeness(need_after) - _closeness(need_before)) * share
    if need_after == 0 and need_before > 0:
        value += weights.complete_bonus * share

    ideal = (
        candidate.position == "QB"
        and candidate.nfl_team == secondary
        and need_after == 0
        and before[secondary]["QB"] == 0
    )
    if ideal:
        value += weights.ideal_bonus / (1 + ideal_rosters)

    return PairImpact(
        main=main,
        secondary=secondary,
        rosters=rosters,
        need_before=need_before,
        need_after=need_after,
        ideal=ideal,
        value=value,
        coverage=covered,
    )


def _share(covered: float, target: float) -> float:
    """How open a held combo still is: 1 with no coverage, 0 at the target or above."""
    return max(0.0, 1 - covered / target) if target > 0 else float(covered == 0)


def _open_share(impact: PairImpact, weights: ScoreWeights) -> float:
    if impact.coverage is not None:
        return _share(impact.coverage, weights.coverage_target)
    return 1 / (1 + impact.rosters)


def _closeness(need: int) -> float:
    return 1 / (1 + need)


def _rank(suggestion: Suggestion) -> tuple[float, bool, float, str]:
    adp = suggestion.adp
    return (-suggestion.score, adp is None, adp or 0.0, suggestion.name)
