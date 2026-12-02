from fantasy_api.best_ball.availability import DEFAULT_SPREAD
from fantasy_api.best_ball.future_picks import DraftPlan, fill_picks
from fantasy_api.best_ball.lineup_sim import FuturePick
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.suggestions import PositionLimit, draft_rounds
from fantasy_api.sources.google_sheet import PlayerInfo


def player(name: str, position: str, adp: float | None = None) -> PlayerInfo:
    return PlayerInfo(name=name, position=position, nfl_team="KC", adp=adp)


def plan(
    picks: list[int], current_pick: int = 10, limits: dict[str, PositionLimit] | None = None
) -> DraftPlan:
    return DraftPlan(
        platform=Platform.DRAFTKINGS,
        picks=picks,
        current_pick=current_pick,
        spread=DEFAULT_SPREAD,
        limits=limits or {},
    )


def names(filled: list[tuple[FuturePick, PlayerInfo]]) -> list[tuple[int, str]]:
    return [(future.pick, future.name) for future, _ in filled]


def test_each_later_pick_takes_the_best_player_likely_to_last() -> None:
    best, second, third = player("Best", "WR"), player("Second", "RB"), player("Third", "TE")
    value = {best: 30.0, second: 20.0, third: 10.0}

    filled = fill_picks(plan([20, 30]), [], [third, second, best], value)

    assert names(filled) == [(20, "Best"), (30, "Second")]


def test_players_likely_gone_by_the_pick_are_passed_over() -> None:
    gone = player("Gone", "WR", adp=12.0)
    lasts = player("Lasts", "WR", adp=60.0)
    value = {gone: 30.0, lasts: 10.0}

    filled = fill_picks(plan([30]), [], [gone, lasts], value)

    assert names(filled) == [(30, "Lasts")]


def test_position_limits_hold_for_the_rest_of_the_draft() -> None:
    quarterback = player("QB One", "QB")
    another = player("QB Two", "QB")
    back = player("RB", "RB")
    value = {quarterback: 30.0, another: 25.0, back: 5.0}
    limits = {"QB": PositionLimit(min=0, max=1)}

    filled = fill_picks(plan([20, 30], limits=limits), [], [quarterback, another, back], value)

    assert names(filled) == [(20, "QB One"), (30, "RB")]


def test_minimums_are_kept_reachable() -> None:
    roster = [player(f"WR{i}", "WR") for i in range(draft_rounds(Platform.DRAFTKINGS) - 1)]
    receiver = player("Another WR", "WR")
    tight_end = player("TE", "TE")
    value = {receiver: 30.0, tight_end: 1.0}
    limits = {"TE": PositionLimit(min=1, max=3)}

    filled = fill_picks(plan([20], limits=limits), roster, [receiver, tight_end], value)

    assert names(filled) == [(20, "TE")]


def test_a_full_roster_or_players_worth_nothing_fill_nothing() -> None:
    full = [player(f"P{i}", "WR") for i in range(draft_rounds(Platform.DRAFTKINGS))]
    spare = player("Spare", "RB")
    idle = player("Idle", "RB")

    assert fill_picks(plan([20]), full, [spare], {spare: 10.0}) == []
    assert fill_picks(plan([20]), [], [idle], {idle: 0.0}) == []
    assert fill_picks(plan([]), [], [spare], {spare: 10.0}) == []
