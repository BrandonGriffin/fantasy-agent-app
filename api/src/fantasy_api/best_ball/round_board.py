"""One card per pod of a DraftKings playoff round: where I stand against the best other team
while the week plays out.

Built only from what league_store.load_round reads out of SQLite. Every pod advances one team,
so the margin is my points minus the best other team's: a lead when positive.
"""

from collections.abc import Sequence
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from fantasy_api.best_ball.league_store import RoundPod


class PodTeam(BaseModel):
    model_config = ConfigDict(frozen=True)

    rank: int
    username: str
    points: float
    minutes_remaining: float | None
    mine: bool


class PodCard(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    contest_id: int
    contest_name: str
    entry_name: str | None
    link: str
    entrants: int
    rank: int | None
    points: float | None
    leader_points: float | None
    margin: float | None
    leading: bool | None
    minutes_remaining: float | None
    max_minutes_remaining: float | None
    fetched_at: datetime | None
    teams: list[PodTeam]


class RoundBoard(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    round: int
    fetched_at: datetime | None
    pods: list[PodCard]


def build_round_board(round_number: int, pods: Sequence[RoundPod], username: str) -> RoundBoard:
    cards = sorted(
        (_card(pod, username) for pod in pods),
        key=lambda card: (card.margin is None, abs(card.margin or 0.0), card.contest_id),
    )
    fetched = [pod.fetched_at for pod in pods if pod.fetched_at is not None]
    return RoundBoard(round=round_number, fetched_at=max(fetched) if fetched else None, pods=cards)


def _card(pod: RoundPod, username: str) -> PodCard:
    mine = next((team for team in pod.standings if team.username == username), None)
    others = [team.points for team in pod.standings if team.username != username]
    best_other = max(others) if others else None
    margin = (
        round(mine.points - best_other, 2) if mine is not None and best_other is not None else None
    )
    return PodCard(
        contest_id=pod.contest_id,
        contest_name=pod.contest_name,
        entry_name=pod.entry_name,
        link=f"https://www.draftkings.com/contest/gamecenter/{pod.contest_id}",
        entrants=pod.entrants,
        rank=mine.rank if mine else None,
        points=mine.points if mine else None,
        leader_points=max((team.points for team in pod.standings), default=None),
        margin=margin,
        leading=margin > 0 if margin is not None else None,
        minutes_remaining=mine.time_remaining if mine else None,
        max_minutes_remaining=mine.max_time_remaining if mine else None,
        fetched_at=pod.fetched_at,
        teams=[
            PodTeam(
                rank=team.rank,
                username=team.username,
                points=team.points,
                minutes_remaining=team.time_remaining,
                mine=team.username == username,
            )
            for team in pod.standings
        ],
    )
