import pytest

from fantasy_api import normalize
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.player_stats import (
    HALF_LIFE_WEEKS,
    USAGE_CAP,
    USAGE_WEIGHT,
    form_for,
    injury_statuses,
    score,
    season_form,
    status_for,
)
from fantasy_api.sources.sleeper import PlayerStatus, StatLine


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
    name: str,
    team: str,
    week: int,
    rec: float,
    position: str = "WR",
    **stats: float,
) -> StatLine:
    return StatLine(name=name, position=position, team=team, week=week, stats={"rec": rec} | stats)


def test_season_form_weights_each_game_by_how_recent_it_is() -> None:
    lines = [
        line("Khalil Shakir", "BUF", 1, 4.0),
        line("Khalil Shakir", "BUF", 5, 8.0),
        line("Other Guy", "DAL", 1, 1.0),
    ]

    forms = season_form(Platform.DRAFTKINGS, lines, normalize.player_name, through_week=5)

    [shakir] = forms["khalilshakir"]
    old = 0.5 ** (4 / HALF_LIFE_WEEKS)
    assert (shakir.team, shakir.games) == ("BUF", 2)
    assert shakir.weight == pytest.approx(1 + old)
    assert shakir.mean == pytest.approx((4 * old + 8) / (1 + old))
    assert shakir.recent.games == 2
    assert shakir.recent.mean == 6.0


def test_a_strong_last_month_beats_the_same_season_average_with_a_weak_one() -> None:
    lines = [
        line(name, "BUF", week, rec)
        for name, early, late in [("Rising", 2.0, 10.0), ("Fading", 10.0, 2.0)]
        for week, rec in [*((w, early) for w in range(1, 5)), *((w, late) for w in range(5, 9))]
    ]

    forms = season_form(Platform.DRAFTKINGS, lines, normalize.player_name)

    [rising], [fading] = forms["rising"], forms["fading"]
    assert rising.mean > fading.mean + 2
    assert (rising.recent.mean, fading.recent.mean) == (10.0, 2.0)


def receivers(early_targets: float, late_targets: float) -> list[StatLine]:
    """A receiver with the same points every week, and a teammate taking the other targets."""
    lines = []
    for week in range(1, 9):
        targets = early_targets if week <= 4 else late_targets
        lines.append(line("Riser", "BUF", week, 5.0, rec_tgt=targets))
        lines.append(line("Teammate", "BUF", week, 5.0, rec_tgt=30 - targets))
    return lines


def test_a_rise_in_target_share_nudges_the_mean_up_by_part_of_it() -> None:
    forms = season_form(Platform.DRAFTKINGS, receivers(5.0, 6.0), normalize.player_name)

    [riser] = forms["riser"]
    rise = (6 / 30) / (11 / 60) - 1
    assert riser.recent.share == pytest.approx(0.2)
    assert riser.recent.share_of == "targets"
    assert riser.recent.usage == pytest.approx(1 + USAGE_WEIGHT * rise)
    assert riser.mean == pytest.approx(5.0 * riser.recent.usage)


def test_the_usage_nudge_is_capped_both_ways() -> None:
    jump = season_form(Platform.DRAFTKINGS, receivers(3.0, 12.0), normalize.player_name)
    drop = season_form(Platform.DRAFTKINGS, receivers(12.0, 3.0), normalize.player_name)

    assert jump["riser"][0].recent.usage == 1 + USAGE_CAP
    assert drop["riser"][0].recent.usage == 1 - USAGE_CAP


def test_a_steady_role_leaves_the_mean_alone() -> None:
    forms = season_form(Platform.DRAFTKINGS, receivers(6.0, 6.0), normalize.player_name)

    [steady] = forms["riser"]
    assert steady.recent.usage == 1.0
    assert steady.mean == pytest.approx(5.0)


def test_backs_count_carries_and_targets_and_quarterbacks_count_snaps() -> None:
    lines = [
        line("Back", "BUF", 1, 0.0, position="RB", rush_att=15.0, rec_tgt=5.0),
        line("Other Back", "BUF", 1, 0.0, position="RB", rush_att=5.0),
        line("Receiver", "BUF", 1, 0.0, rec_tgt=15.0),
        line("Passer", "BUF", 1, 0.0, position="QB", off_snp=60.0, tm_off_snp=64.0),
    ]

    forms = season_form(Platform.DRAFTKINGS, lines, normalize.player_name)

    back, passer = forms["back"][0].recent, forms["passer"][0].recent
    assert back.share == pytest.approx(20 / 40)
    assert back.share_of == "carries and targets"
    assert passer.share == pytest.approx(60 / 64)
    assert passer.share_of == "snaps"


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


def test_status_for_prefers_the_player_on_the_sheets_team_and_skips_unclear_names() -> None:
    statuses = injury_statuses(
        [
            PlayerStatus("Puka Nacua", "WR", "LAR", "IR"),
            PlayerStatus("Mike Williams", "WR", "NYJ", "Out"),
            PlayerStatus("Mike Williams", "TE", "LAC", "IR"),
        ],
        normalize.player_name,
    )

    assert status_for(statuses, "pukanacua", "LAR") == "IR"
    assert status_for(statuses, "pukanacua", "SEA") == "IR"
    assert status_for(statuses, "mikewilliams", "LAC") == "IR"
    assert status_for(statuses, "mikewilliams", "SEA") is None
    assert status_for(statuses, "nobody", "LAR") is None
