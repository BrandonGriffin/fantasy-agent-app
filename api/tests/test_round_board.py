from datetime import UTC, datetime

from league_db import ME

from fantasy_api.best_ball.league_store import PodStanding, RoundPod
from fantasy_api.best_ball.round_board import build_round_board

EARLIER = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 18, 2, 0, tzinfo=UTC)


def standing(rank: int, username: str, points: float, left: float | None = 600.0) -> PodStanding:
    return PodStanding(
        username=username,
        points=points,
        rank=rank,
        time_remaining=left,
        max_time_remaining=1200.0,
    )


def pod(
    contest_id: int,
    standings: list[PodStanding],
    *,
    entrants: int = 12,
    fetched_at: datetime | None = EARLIER,
) -> RoundPod:
    return RoundPod(
        contest_id=contest_id,
        contest_name=f"Fixture Pod {contest_id}",
        entry_name=f"Fixture Picks {contest_id}",
        entrants=entrants,
        standings=standings,
        fetched_at=fetched_at,
    )


def test_a_card_measures_me_against_the_best_other_team() -> None:
    trailing = pod(1, [standing(1, "user01", 65.14), standing(2, ME, 50.94, 1038.7)], entrants=6)
    leading = pod(2, [standing(1, ME, 80.0), standing(2, "user02", 70.0)])

    board = build_round_board(2, [trailing, leading], ME)

    cards = {card.contest_id: card for card in board.pods}
    assert cards[1].rank == 2
    assert cards[1].points == 50.94
    assert cards[1].leader_points == 65.14
    assert cards[1].margin == -14.2
    assert cards[1].leading is False
    assert cards[1].minutes_remaining == 1038.7
    assert cards[1].max_minutes_remaining == 1200.0
    assert cards[1].entrants == 6
    assert cards[1].entry_name == "Fixture Picks 1"
    assert cards[1].link == "https://www.draftkings.com/contest/gamecenter/1"
    assert cards[2].margin == 10.0
    assert cards[2].leading is True
    assert [(team.rank, team.username, team.mine) for team in cards[1].teams] == [
        (1, "user01", False),
        (2, ME, True),
    ]


def test_the_closest_pods_come_first_and_pods_without_standings_last() -> None:
    pods = [
        pod(1, [standing(1, ME, 100.0), standing(2, "user01", 40.0)]),
        pod(2, []),
        pod(3, [standing(1, "user01", 52.0), standing(2, ME, 50.0)]),
        pod(4, [standing(1, ME, 60.0), standing(2, "user02", 55.0)]),
    ]

    board = build_round_board(2, pods, ME)

    assert [card.contest_id for card in board.pods] == [3, 4, 1, 2]


def test_a_pod_without_my_team_has_no_rank_or_margin() -> None:
    board = build_round_board(2, [pod(1, []), pod(2, [standing(1, "user01", 10.0)])], ME)

    for card in board.pods:
        assert card.rank is None
        assert card.points is None
        assert card.margin is None
        assert card.leading is None


def test_the_board_is_as_fresh_as_its_newest_pod() -> None:
    pods = [pod(1, [], fetched_at=None), pod(2, [], fetched_at=LATER), pod(3, [])]

    board = build_round_board(2, pods, ME)

    assert board.round == 2
    assert board.fetched_at == LATER
    assert build_round_board(2, [], ME).fetched_at is None
