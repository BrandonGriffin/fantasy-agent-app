from datetime import datetime

from pydantic import BaseModel, ConfigDict

from fantasy_api.best_ball.underdog import Round, Team, margin
from fantasy_api.best_ball.underdog_store import StoredUnderdog

DRAFT_URL = "https://app.underdogfantasy.com/draft/{draft_id}"


class UnderdogTournament(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    round_title: str | None
    status: str | None
    advancing_spots: int | None
    entries: int | None  # my entries, from the slate's tournament rounds; None until it is pasted
    captured: int
    advancing: int
    payouts: float | None


class UnderdogTeam(BaseModel):
    model_config = ConfigDict(frozen=True)

    draft_id: str
    link: str
    tournament: str
    title: str
    draft_type: str | None
    drafted_at: datetime | None
    place: int | None
    points: float | None
    advancing: bool
    payout: float
    margin: float | None  # None until this pod is pasted


class UnderdogBoard(BaseModel):
    model_config = ConfigDict(frozen=True)

    captured_at: datetime | None
    tournaments: list[UnderdogTournament]
    teams: list[UnderdogTeam]


def build_board(stored: StoredUnderdog) -> UnderdogBoard:
    by_style = {row.entry_style_id: row for row in stored.rounds if row.entry_style_id}
    by_name = {row.tournament: row for row in stored.rounds}

    def round_for(team: Team) -> Round | None:
        matched = by_style.get(team.entry_style_id) if team.entry_style_id else None
        return matched or by_name.get(team.title)

    teams = sorted(
        (_team(team, round_for(team), stored) for team in stored.teams),
        key=lambda team: (team.tournament, team.place or 99, team.draft_id),
    )
    names = {row.tournament for row in stored.rounds} | {team.tournament for team in teams}
    tournaments = [
        _tournament(name, by_name.get(name), [team for team in teams if team.tournament == name])
        for name in sorted(names)
    ]
    return UnderdogBoard(captured_at=stored.captured_at, tournaments=tournaments, teams=teams)


def _team(team: Team, round_: Round | None, stored: StoredUnderdog) -> UnderdogTeam:
    pod = stored.pods.get(team.draft_id)
    spots = round_.advancing_spots if round_ else None
    gap = (
        margin(team.place, team.points, pod, spots)
        if pod and spots and team.place is not None and team.points is not None
        else None
    )
    return UnderdogTeam(
        draft_id=team.draft_id,
        link=DRAFT_URL.format(draft_id=team.draft_id),
        tournament=round_.tournament if round_ else team.title,
        title=team.title,
        draft_type=team.draft_type,
        drafted_at=team.drafted_at,
        place=team.place,
        points=team.points,
        advancing=team.advancing,
        payout=team.payout,
        margin=gap,
    )


def _tournament(name: str, round_: Round | None, teams: list[UnderdogTeam]) -> UnderdogTournament:
    return UnderdogTournament(
        name=name,
        round_title=round_.round_title if round_ else None,
        status=round_.status if round_ else None,
        advancing_spots=round_.advancing_spots if round_ else None,
        entries=round_.entries if round_ else None,
        captured=len(teams),
        advancing=sum(team.advancing for team in teams),
        payouts=round_.payouts if round_ else None,
    )
