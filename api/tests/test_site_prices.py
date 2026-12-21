from datetime import date

import pytest

from fantasy_api import normalize
from fantasy_api.best_ball.models import DraftedTeam, DraftPick, Platform
from fantasy_api.best_ball.site_prices import SitePrices, site_prices
from fantasy_api.sources.google_sheet import PlayerInfo

DK_PICKS = 72
UD_PICKS = 60


def tab(*players: tuple[str, str, str, float | None]) -> dict[str, PlayerInfo]:
    return {
        normalize.player_name(name): PlayerInfo(
            name=name, position=position, nfl_team=team, adp=adp
        )
        for name, position, team, adp in players
    }


def roster(platform: Platform, *names: str) -> DraftedTeam:
    return DraftedTeam(
        platform=platform,
        league_id="1",
        league_type="Playoff",
        league_name="Example",
        entry_fee_cents=300,
        draft_speed="Fast",
        draft_date=date(2026, 12, 1),
        draft_pick=1,
        draft_url="",
        picks=[
            DraftPick(round=n, overall=n, name=name, slot="", nfl_team="")
            for n, name in enumerate(names, start=1)
        ],
    )


DK = tab(
    ("Wide One", "WR", "KC", 7.2),
    ("Wide Two", "WR", "KC", 14.4),
    ("Wide Three", "WR", "BUF", 21.6),
    ("Tight End", "TE", "BUF", 36.0),
    ("Late Guy", "WR", "DAL", 70.0),
    ("Only Here", "RB", "KC", 10.0),
)
UD = tab(
    ("Wide One", "W/T", "KC", 6.0),
    ("Wide Two", "W/T", "KC", 18.0),
    ("Wide Three", "W/T", "BUF", 18.0),
    ("Tight End", "W/T", "BUF", 40.0),
    ("Late Guy", "W/T", "DAL", 59.0),
    ("Elsewhere", "QB", "SF", 3.0),
)


def prices(rosters: list[DraftedTeam] | None = None) -> SitePrices:
    return site_prices(
        DK, UD, rosters or [], normalize.player_name, dk_picks=DK_PICKS, ud_picks=UD_PICKS
    )


def test_adps_are_compared_as_shares_of_each_draft() -> None:
    by_name = {price.name: price for price in prices().players}

    assert set(by_name) == {"Wide One", "Wide Two", "Wide Three", "Tight End", "Late Guy"}
    assert by_name["Wide One"].dk_share == pytest.approx(0.1)
    assert by_name["Wide One"].ud_share == pytest.approx(0.1)
    assert by_name["Wide One"].position == "WR"


def test_a_players_edge_is_his_gap_less_his_positions_median_gap() -> None:
    result = prices()
    by_name = {price.name: price for price in result.players}

    assert result.position_gaps["WR"] == pytest.approx(0.0)
    assert by_name["Wide Two"].edge == pytest.approx(0.1)
    assert by_name["Wide Three"].edge == pytest.approx(0.0)
    assert by_name["Wide One"].edge == pytest.approx(0.0, abs=1e-9)
    edges = [price.edge for price in result.players]
    assert edges == sorted(edges, reverse=True)


def test_a_position_with_few_players_is_measured_against_every_player() -> None:
    result = prices()
    by_name = {price.name: price for price in result.players}

    tight_gap = 40 / UD_PICKS - 36 / DK_PICKS
    every_median = (0.0 + 0.1) / 2
    assert result.position_gaps["TE"] == pytest.approx(every_median)
    assert by_name["Tight End"].edge == pytest.approx(tight_gap - every_median)


def test_a_last_round_adp_is_capped_and_left_out_of_medians_and_teams() -> None:
    result = prices()
    late = next(price for price in result.players if price.name == "Late Guy")

    assert late.capped
    assert not any(price.capped for price in result.players if price.name != "Late Guy")
    assert "DAL" not in {team.nfl_team for team in result.teams}


def test_a_teams_edge_is_its_players_mean_with_your_players_per_roster() -> None:
    rosters = [
        roster(Platform.DRAFTKINGS, "Wide One", "Wide Two", "Tight End"),
        roster(Platform.DRAFTKINGS, "Wide One"),
        roster(Platform.UNDERDOG, "Wide Three"),
        roster(Platform.UNDERDOG),
    ]
    result = prices(rosters)
    kc = next(team for team in result.teams if team.nfl_team == "KC")
    by_name = {price.name: price for price in result.players}

    assert result.dk_rosters == 2
    assert result.ud_rosters == 1
    assert kc.players == 2
    assert kc.edge == pytest.approx(0.05)
    assert kc.dk_per_roster == pytest.approx(1.5)
    assert kc.ud_per_roster == 0
    assert by_name["Wide One"].dk_exposure == pytest.approx(1.0)
    assert by_name["Wide Three"].ud_exposure == pytest.approx(1.0)
    assert by_name["Wide Three"].dk_exposure == 0
