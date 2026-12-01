import pytest

from fantasy_api import normalize
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.player_stats import form_for, score, season_form
from fantasy_api.sources.sleeper import StatLine


def test_draftkings_is_full_ppr_with_yardage_bonuses() -> None:
    quarterback = {"pass_yd": 345.0, "pass_td": 2.0, "pass_int": 1.0, "rush_yd": 15.0}
    receiver = {"rec": 8.0, "rec_yd": 104.0, "rec_td": 1.0, "fum_lost": 1.0}

    assert score(Platform.DRAFTKINGS, quarterback) == pytest.approx(13.8 + 8 - 1 + 1.5 + 3)
    assert score(Platform.DRAFTKINGS, receiver) == pytest.approx(8 + 10.4 + 6 - 1 + 3)


def test_draftkings_scores_return_and_fumble_recovery_touchdowns_once() -> None:
    returner = {"st_td": 1.0, "rec": 2.0, "rec_yd": 15.0}
    recovery = {"fum_rec_td": 1.0, "fum_rec_ez_tds": 1.0}

    assert score(Platform.DRAFTKINGS, returner) == pytest.approx(6 + 2 + 1.5)
    assert score(Platform.DRAFTKINGS, recovery) == 6
    assert score(Platform.UNDERDOG, returner) == pytest.approx(1 + 1.5)


def test_two_point_conversions_score_two_however_they_are_made() -> None:
    conversions = {"pass_2pt": 1.0, "rush_2pt": 1.0, "rec_2pt": 1.0}

    assert score(Platform.DRAFTKINGS, conversions) == 6
    assert score(Platform.UNDERDOG, conversions) == 6


def test_underdog_is_half_ppr_with_no_bonuses_and_minus_two_for_a_lost_fumble() -> None:
    receiver = {"rec": 8.0, "rec_yd": 104.0, "rec_td": 1.0, "fum_lost": 1.0}

    assert score(Platform.UNDERDOG, receiver) == pytest.approx(4 + 10.4 + 6 - 2)


def line(
    name: str, team: str, week: int, rec: float, status: str | None = None, position: str = "WR"
) -> StatLine:
    return StatLine(
        name=name, position=position, team=team, week=week, stats={"rec": rec}, injury_status=status
    )


def test_season_form_averages_each_players_games() -> None:
    lines = [
        line("Khalil Shakir", "BUF", 1, 4.0),
        line("Khalil Shakir", "BUF", 2, 8.0, "Questionable"),
        line("Other Guy", "DAL", 1, 1.0),
    ]

    forms = season_form(Platform.DRAFTKINGS, lines, normalize.player_name)

    [shakir] = forms["khalilshakir"]
    assert (shakir.team, shakir.games, shakir.mean, shakir.variance) == ("BUF", 2, 6.0, 4.0)
    assert shakir.injury_status == "Questionable"


def test_form_for_prefers_the_player_on_the_sheets_team() -> None:
    lines = [
        line("Mike Williams", "NYJ", 1, 5.0),
        line("Mike Williams", "NYJ", 2, 5.0),
        line("Mike Williams", "LAC", 1, 2.0, position="TE"),
    ]
    forms = season_form(Platform.DRAFTKINGS, lines, normalize.player_name)

    on_team = form_for(forms, "mikewilliams", "LAC")
    elsewhere = form_for(forms, "mikewilliams", "SEA")

    assert on_team is not None and on_team.team == "LAC"
    assert elsewhere is not None and elsewhere.games == 2
    assert form_for(forms, "nobody", "LAC") is None
