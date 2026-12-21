from datetime import date

import pytest

from fantasy_api.best_ball.combo_health import (
    POD_SIZE,
    combo_health,
    coverage,
    pair_coverage,
    roster_chances,
)
from fantasy_api.best_ball.combos import AFC, NFC, Combo, RosterCombos
from fantasy_api.best_ball.models import DraftedTeam, Platform

ALL_BUT_KC_PHI_DET = sorted((AFC | NFC) - {"KC", "PHI", "DET"})


def team(league_id: str, platform: Platform = Platform.DRAFTKINGS) -> DraftedTeam:
    return DraftedTeam(
        platform=platform,
        league_id=league_id,
        league_type="Playoff",
        league_name="Example Pod",
        entry_fee_cents=300,
        draft_speed="Fast",
        draft_date=date(2026, 12, 1),
        draft_pick=1,
        draft_url="https://example.com/draft/1",
        picks=[],
    )


def holding(league_id: str, *pairs: tuple[str, str]) -> RosterCombos:
    return RosterCombos(
        league_id=league_id,
        combos=[Combo(main=main, secondary=secondary, ideal=False) for main, secondary in pairs],
    )


def test_coverage_is_the_chance_at_least_one_roster_advances() -> None:
    assert coverage([0.3, 0.3]) == pytest.approx(0.51)
    assert coverage([]) == 0


def test_a_roster_without_a_saved_chance_gets_an_even_share_of_its_pod() -> None:
    chances = roster_chances(
        [team("1"), team("2"), team("ud", Platform.UNDERDOG)],
        saved={"1": 0.4},
        boards={"ud": (6, 2)},
    )

    assert chances == pytest.approx({"1": 0.4, "2": 1 / POD_SIZE, "ud": 2 / 6})


def test_pair_coverage_combines_every_roster_with_the_combo() -> None:
    rosters = [holding("1", ("KC", "PHI")), holding("2", ("KC", "PHI"), ("PHI", "KC"))]

    covered = pair_coverage(rosters, {"1": 0.5, "2": 0.2})

    assert covered == pytest.approx({("KC", "PHI"): 0.6, ("PHI", "KC"): 0.2})


def test_health_lists_every_playable_combo_thinnest_first() -> None:
    health = combo_health([holding("1", ("KC", "PHI"))], {"1": 0.5}, excluded=ALL_BUT_KC_PHI_DET)

    by_pair = {(h.main, h.secondary): h for h in health}
    assert set(by_pair) == {("KC", "PHI"), ("PHI", "KC"), ("KC", "DET"), ("DET", "KC")}
    assert by_pair["KC", "PHI"].best == 0.5
    assert by_pair["KC", "PHI"].thin == pytest.approx(0.5)
    assert by_pair["PHI", "KC"].best is None
    assert health[-1].main == "KC" and health[-1].secondary == "PHI"


def test_health_weights_open_combos_by_their_super_bowl_odds() -> None:
    odds = {("KC", "PHI"): 0.3, ("KC", "DET"): 0.1}

    health = combo_health([], {}, excluded=ALL_BUT_KC_PHI_DET, super_bowl_odds=odds)

    by_pair = {(h.main, h.secondary): h for h in health}
    assert by_pair["KC", "PHI"].thin == pytest.approx(1.5)
    assert by_pair["DET", "KC"].thin == pytest.approx(0.5)
    assert by_pair["DET", "KC"].super_bowl_odds == 0.1
    assert [(h.main, h.secondary) for h in health][:2] == [("KC", "PHI"), ("PHI", "KC")]
