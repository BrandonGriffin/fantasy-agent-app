from dataclasses import replace

import pytest

from fantasy_api.best_ball.availability import availability
from fantasy_api.best_ball.clashes import Clash
from fantasy_api.best_ball.combos import ComboCount
from fantasy_api.best_ball.lineup_sim import PlayerSim
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.second_bye import SecondBye
from fantasy_api.best_ball.suggestions import (
    BYE_CAP,
    BYE_OVER_CAP_DISCOUNT,
    CAN_WAIT_DISCOUNT,
    COMPLETE_BONUS,
    COVERAGE_TARGET,
    DEFAULT_WEIGHTS,
    IDEAL_BONUS,
    NEW_TEAM_DISCOUNT,
    OPEN_PAIR_BONUS,
    OPEN_PAIR_DISCOUNT,
    TEAMMATE_DISCOUNT,
    WILD_CARD_BONUS,
    PairImpact,
    PositionLimit,
    RosterGrid,
    RosterSpot,
    ScoreWeights,
    Suggestion,
    WildCardLineup,
    capped_reason,
    draft_rounds,
    limit_position,
    roster_grid,
    suggest_picks,
    wild_card_lineup,
    with_clashes,
    with_overlap,
    with_second_byes,
    with_simulation,
)
from fantasy_api.sources.google_sheet import PlayerInfo, parse_players


def player(name: str, position: str, team: str, adp: float | None = None) -> PlayerInfo:
    return PlayerInfo(name=name, position=position, nfl_team=team, adp=adp)


MAHOMES = player("Patrick Mahomes", "QB", "KC", 20.0)
PACHECO = player("Isiah Pacheco", "RB", "KC", 60.0)
WORTHY = player("Xavier Worthy", "WR", "KC", 50.0)
KELCE = player("Travis Kelce", "TE", "KC", 30.0)
HURTS = player("Jalen Hurts", "QB", "PHI", 22.0)
BARKLEY = player("Saquon Barkley", "RB", "PHI", 2.0)
BROWN = player("A.J. Brown", "WR", "PHI", 15.0)
SMITH = player("DeVonta Smith", "WR", "PHI", 40.0)
GOEDERT = player("Dallas Goedert", "TE", "PHI", 90.0)
SHAKIR = player("Khalil Shakir", "WR", "BUF", 70.0)
KICKER = player("Harrison Butker", "K", "KC", 150.0)
FREE_AGENT = player("Free Agent", "WR", "", 200.0)

# One WR short of a KC-main, PHI-secondary DraftKings lineup.
ONE_AWAY = [MAHOMES, KELCE, WORTHY, BARKLEY, BROWN]
ALL_TEAMS_BUT_KC_PHI = {
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB",
    "HOU", "IND", "JAX", "LAC", "LAR", "LV", "MIA", "MIN", "NE", "NO", "NYG", "NYJ",
    "PIT", "SEA", "SF", "TB", "TEN", "WAS",
}  # fmt: skip


def by_name(suggestions: list[Suggestion]) -> dict[str, Suggestion]:
    return {suggestion.name: suggestion for suggestion in suggestions}


def test_completing_a_gap_scores_closeness_gained_plus_the_bonus() -> None:
    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH])

    assert smith.combo == pytest.approx((1 - 1 / 2) + COMPLETE_BONUS)
    assert smith.score == pytest.approx(1.0)
    assert smith.impacts == [
        PairImpact(
            main="KC",
            secondary="PHI",
            rosters=0,
            need_before=1,
            need_after=0,
            ideal=False,
            value=(1 - 1 / 2) + COMPLETE_BONUS,
        )
    ]


def test_pairs_other_rosters_already_have_are_worth_less() -> None:
    covered = [ComboCount(main="KC", secondary="PHI", rosters=1, ideal=0)]

    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], coverage=covered)

    assert smith.combo == pytest.approx(((1 - 1 / 2) + COMPLETE_BONUS) / 2)
    assert smith.impacts[0].rosters == 1


def test_only_combos_with_a_rostered_main_quarterback_count() -> None:
    no_quarterback = [KELCE, WORTHY, BARKLEY, BROWN]

    [smith] = suggest_picks(Platform.DRAFTKINGS, no_quarterback, [SMITH])

    assert smith.score == 0
    assert smith.impacts == []


def test_a_quarterback_starts_combos_for_his_team() -> None:
    roster = [KELCE, WORTHY, PACHECO, BARKLEY, BROWN, SMITH]

    [mahomes] = suggest_picks(Platform.DRAFTKINGS, roster, [MAHOMES], excluded=ALL_TEAMS_BUT_KC_PHI)

    assert [(impact.main, impact.secondary) for impact in mahomes.impacts] == [("KC", "PHI")]
    assert mahomes.impacts[0].need_before == 1
    assert mahomes.impacts[0].need_after == 0


def test_secondary_quarterback_for_a_complete_combo_earns_the_ideal_bonus() -> None:
    roster = [MAHOMES, KELCE, WORTHY, BARKLEY, BROWN, SMITH]

    [hurts] = suggest_picks(Platform.DRAFTKINGS, roster, [HURTS], excluded=ALL_TEAMS_BUT_KC_PHI)

    impacts = {(impact.main, impact.secondary): impact for impact in hurts.impacts}
    assert impacts["KC", "PHI"].ideal is True
    assert impacts["KC", "PHI"].value == pytest.approx(IDEAL_BONUS)
    assert impacts["PHI", "KC"].need_after == 0
    assert hurts.combo == pytest.approx(IDEAL_BONUS + (1 - 1 / 2) + COMPLETE_BONUS)


def test_ideal_bonus_shrinks_when_other_rosters_already_have_both_quarterbacks() -> None:
    roster = [MAHOMES, KELCE, WORTHY, BARKLEY, BROWN, SMITH]
    covered = [ComboCount(main="KC", secondary="PHI", rosters=3, ideal=1)]

    [hurts] = suggest_picks(
        Platform.DRAFTKINGS, roster, [HURTS], coverage=covered, excluded=ALL_TEAMS_BUT_KC_PHI
    )

    impacts = {(impact.main, impact.secondary): impact for impact in hurts.impacts}
    assert impacts["KC", "PHI"].value == pytest.approx(IDEAL_BONUS / 2)


def test_suggestions_are_sorted_by_score_then_adp() -> None:
    suggestions = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SHAKIR, GOEDERT, SMITH, PACHECO])

    names = [suggestion.name for suggestion in suggestions]
    assert names[0] in {"Isiah Pacheco", "DeVonta Smith"}
    assert names[-1] == "Khalil Shakir"
    assert by_name(suggestions)["Khalil Shakir"].score == 0


def test_score_ties_go_to_the_earlier_adp() -> None:
    early = player("Early Receiver", "WR", "PHI", 10.0)
    late = player("Late Receiver", "WR", "PHI", 80.0)
    no_adp = player("Unranked Receiver", "WR", "PHI")

    suggestions = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [no_adp, late, early])

    assert [s.name for s in suggestions] == ["Early Receiver", "Late Receiver", "Unranked Receiver"]


def test_underdog_receiver_slot_lets_a_tight_end_complete_a_combo() -> None:
    roster = [MAHOMES, PACHECO, KELCE, BROWN]

    [goedert] = suggest_picks(Platform.UNDERDOG, roster, [GOEDERT], excluded=ALL_TEAMS_BUT_KC_PHI)

    assert goedert.impacts[0].need_after == 0


def test_players_who_cannot_start_or_have_no_team_are_left_out() -> None:
    suggestions = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [KICKER, FREE_AGENT, SMITH])

    assert [suggestion.name for suggestion in suggestions] == ["DeVonta Smith"]


def test_players_on_excluded_teams_are_left_out() -> None:
    suggestions = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH, SHAKIR], excluded={"BUF"})

    assert [suggestion.name for suggestion in suggestions] == ["DeVonta Smith"]


def test_suggestion_carries_the_players_details() -> None:
    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH])

    assert (smith.name, smith.position, smith.nfl_team, smith.adp) == (
        "DeVonta Smith",
        "WR",
        "PHI",
        40.0,
    )


def test_unknown_excluded_team_is_an_error() -> None:
    with pytest.raises(ValueError, match="unknown teams: XYZ"):
        suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], excluded={"XYZ"})


def valued(base: PlayerInfo, value: float) -> PlayerInfo:
    return PlayerInfo(base.name, base.position, base.nfl_team, base.adp, value)


def test_value_weight_adds_each_players_value_relative_to_the_best_available() -> None:
    star = valued(SHAKIR, 80.0)
    piece = valued(SMITH, 20.0)

    suggestions = by_name(
        suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [star, piece], value_weight=1.0)
    )

    assert suggestions["Khalil Shakir"].value == 1.0
    assert suggestions["Khalil Shakir"].score == pytest.approx(1.0)
    assert suggestions["DeVonta Smith"].value == 0.25
    assert suggestions["DeVonta Smith"].score == pytest.approx(1.0 + 0.25)


def test_a_high_enough_value_weight_ranks_the_best_player_over_a_stack_piece() -> None:
    star = valued(SHAKIR, 80.0)
    piece = valued(SMITH, 20.0)

    ranked = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [star, piece], value_weight=3.0)

    assert [s.name for s in ranked] == ["Khalil Shakir", "DeVonta Smith"]


def test_players_without_a_value_add_nothing_for_it() -> None:
    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], value_weight=1.0)

    assert smith.value == 0.0
    assert smith.score == pytest.approx(1.0)


def test_players_likely_still_there_at_the_later_pick_can_wait() -> None:
    early = valued(player("Early Pick", "WR", "BUF", 10.0), 80.0)
    late = player("Late Pick", "WR", "PHI", 45.0)
    undrafted = player("Nobody's Pick", "WR", "PHI")

    suggestions = by_name(
        suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [early, late, undrafted], later_pick=30)
    )

    assert not suggestions["Early Pick"].can_wait
    assert suggestions["Late Pick"].can_wait
    assert suggestions["Nobody's Pick"].can_wait
    odds = availability(45.0, 1, 30)
    assert suggestions["Late Pick"].availability == odds
    assert suggestions["Nobody's Pick"].availability == 1.0
    assert suggestions["Late Pick"].score == pytest.approx(
        1.0 * (1 - odds * (1 - CAN_WAIT_DISCOUNT))
    )


def test_the_discount_shrinks_with_the_odds_he_is_still_there() -> None:
    coin_flip = player("Coin Flip", "WR", "PHI", 30.0)

    [now] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [coin_flip])
    [later] = suggest_picks(
        Platform.DRAFTKINGS, ONE_AWAY, [coin_flip], later_pick=31, current_pick=20
    )

    assert later.availability is not None
    assert later.availability == pytest.approx(0.5, abs=0.05)
    assert later.score == pytest.approx(
        now.score * (1 - later.availability * (1 - CAN_WAIT_DISCOUNT))
    )


def test_nobody_can_wait_without_a_later_pick() -> None:
    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH])

    assert not smith.can_wait


def test_the_wild_card_lineup_counts_starters_from_teams_that_play_that_round() -> None:
    lineup = wild_card_lineup(Platform.DRAFTKINGS, ONE_AWAY, byes={"KC"})

    assert lineup == WildCardLineup(filled=2, slots=6, bye_players=3, bye_cap=BYE_CAP)


def test_excluded_teams_do_not_play_in_the_wild_card_round_either() -> None:
    lineup = wild_card_lineup(Platform.DRAFTKINGS, ONE_AWAY, byes=set(), excluded={"PHI"})

    assert lineup.filled == 3
    assert lineup.bye_players == 0


def test_with_byes_set_a_player_who_fills_a_wild_card_slot_earns_the_bonus() -> None:
    [shakir] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SHAKIR], byes={"KC"})

    assert shakir.impacts == []
    assert shakir.wild_card_gain == 1
    assert not shakir.on_bye
    assert shakir.score == pytest.approx(WILD_CARD_BONUS)


def test_a_bye_team_player_past_the_cap_is_discounted() -> None:
    [without_byes] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [PACHECO])
    [with_byes] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [PACHECO], byes={"KC"})

    assert with_byes.on_bye
    assert with_byes.wild_card_gain == 0
    assert with_byes.score == pytest.approx(without_byes.score * BYE_OVER_CAP_DISCOUNT)


def test_a_bye_team_player_under_the_cap_keeps_his_score() -> None:
    [without_byes] = suggest_picks(Platform.DRAFTKINGS, [MAHOMES], [KELCE])
    [with_byes] = suggest_picks(Platform.DRAFTKINGS, [MAHOMES], [KELCE], byes={"KC"})

    assert with_byes.on_bye
    assert with_byes.score == pytest.approx(without_byes.score)


def test_without_byes_wild_card_slots_are_reported_but_not_scored() -> None:
    [shakir] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SHAKIR])

    assert shakir.wild_card_gain == 1
    assert shakir.score == 0


def test_unknown_bye_teams_are_rejected() -> None:
    with pytest.raises(ValueError, match="XYZ"):
        suggest_picks(Platform.DRAFTKINGS, [], [], byes={"XYZ"})


def names(grid: RosterGrid) -> list[tuple[str, list[str]]]:
    return [(row.slot, [spot.name for spot in row.players]) for row in grid.rows]


def test_the_roster_grid_puts_each_pick_in_a_lineup_slot_under_its_team() -> None:
    grid = roster_grid(Platform.DRAFTKINGS, [BARKLEY, MAHOMES, KELCE, WORTHY, BROWN, SMITH])

    assert grid.teams == ["PHI", "KC"]
    assert names(grid) == [
        ("QB", ["Patrick Mahomes"]),
        ("RB", ["Saquon Barkley"]),
        ("WR", ["Xavier Worthy"]),
        ("WR", ["A.J. Brown"]),
        ("TE", ["Travis Kelce"]),
        ("FLX", ["DeVonta Smith"]),
    ]
    assert grid.rows[1].players == [RosterSpot("Saquon Barkley", "RB", "PHI")]
    assert grid.needs == []


def test_the_roster_grid_lists_open_slots_as_needs() -> None:
    grid = roster_grid(Platform.DRAFTKINGS, [MAHOMES, WORTHY])

    assert grid.needs == ["RB", "WR", "TE", "FLX"]


def test_players_from_other_teams_in_the_same_conference_share_a_slot() -> None:
    mccaffrey = player("Christian McCaffrey", "RB", "SF")
    charbonnet = player("Zach Charbonnet", "RB", "SEA")

    grid = roster_grid(Platform.DRAFTKINGS, [mccaffrey, charbonnet])

    assert names(grid)[1] == ("RB", ["Christian McCaffrey", "Zach Charbonnet"])
    assert grid.needs == ["QB", "WR", "WR", "TE", "FLX"]


def test_a_player_who_could_play_in_the_same_super_bowl_takes_the_next_slot() -> None:
    walker = player("Kenneth Walker", "RB", "SEA")
    hunt = player("Kareem Hunt", "RB", "KC")

    grid = roster_grid(Platform.DRAFTKINGS, [BARKLEY, PACHECO, walker, hunt])

    assert names(grid)[1] == ("RB", ["Saquon Barkley", "Kenneth Walker"])
    assert names(grid)[-1] == ("FLX", ["Isiah Pacheco", "Kareem Hunt"])


def test_every_qb_goes_in_the_qb_slot() -> None:
    allen = player("Josh Allen", "QB", "BUF")

    grid = roster_grid(Platform.DRAFTKINGS, [MAHOMES, HURTS, allen])

    assert names(grid)[0] == ("QB", ["Patrick Mahomes", "Jalen Hurts", "Josh Allen"])
    assert names(grid)[-1] == ("FLX", [])


def test_players_who_cannot_start_are_left_out() -> None:
    grid = roster_grid(Platform.DRAFTKINGS, [KICKER])

    assert grid.teams == []
    assert all(row.players == [] for row in grid.rows)


def test_underdog_receivers_fill_its_wr_te_slots() -> None:
    grid = roster_grid(Platform.UNDERDOG, [KELCE, WORTHY, GOEDERT])

    assert names(grid) == [
        ("QB", []),
        ("RB", []),
        ("W/T", ["Travis Kelce"]),
        ("W/T", ["Xavier Worthy"]),
        ("FLX", ["Dallas Goedert"]),
    ]


def test_a_player_without_a_team_is_listed_as_a_free_agent() -> None:
    grid = roster_grid(Platform.DRAFTKINGS, [FREE_AGENT])

    assert grid.teams == ["FA"]


# Only KC, BUF, PHI and DET can make it: four possible Super Bowls, averaging 0.25.
ONLY_KC_BUF_PHI_DET = ALL_TEAMS_BUT_KC_PHI - {"BUF", "DET"}
SUPER_BOWLS = {("KC", "PHI"): 0.4, ("BUF", "DET"): 0.1, ("KC", "DET"): 0.5}


def test_combo_value_is_weighted_by_its_super_bowl_odds() -> None:
    [plain] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], excluded=ONLY_KC_BUF_PHI_DET)
    [weighted] = suggest_picks(
        Platform.DRAFTKINGS,
        ONE_AWAY,
        [SMITH],
        excluded=ONLY_KC_BUF_PHI_DET,
        super_bowl_odds=SUPER_BOWLS,
        odds_weight=0.5,
    )

    assert weighted.combo == pytest.approx(plain.combo * (0.4 / 0.25) ** 0.5)
    [kc_phi] = [i for i in weighted.impacts if (i.main, i.secondary) == ("KC", "PHI")]
    assert kc_phi.super_bowl_odds == 0.4


def test_an_nfc_main_combo_uses_the_same_super_bowl_as_its_afc_main_twin() -> None:
    [hurts] = suggest_picks(
        Platform.DRAFTKINGS,
        ONE_AWAY,
        [HURTS],
        excluded=ONLY_KC_BUF_PHI_DET,
        super_bowl_odds=SUPER_BOWLS,
        odds_weight=1,
    )

    assert {(i.main, i.secondary): i.super_bowl_odds for i in hurts.impacts}["PHI", "KC"] == 0.4


def test_a_zero_odds_weight_reports_the_odds_without_changing_scores() -> None:
    [plain] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], excluded=ONLY_KC_BUF_PHI_DET)
    [unweighted] = suggest_picks(
        Platform.DRAFTKINGS,
        ONE_AWAY,
        [SMITH],
        excluded=ONLY_KC_BUF_PHI_DET,
        super_bowl_odds=SUPER_BOWLS,
        odds_weight=0,
    )

    assert unweighted.combo == pytest.approx(plain.combo)
    assert unweighted.impacts[0].super_bowl_odds == 0.4


def test_a_combo_that_cannot_happen_adds_nothing() -> None:
    [smith] = suggest_picks(
        Platform.DRAFTKINGS,
        ONE_AWAY,
        [SMITH],
        excluded=ONLY_KC_BUF_PHI_DET,
        super_bowl_odds={("BUF", "DET"): 1.0},
        odds_weight=0.5,
    )

    assert smith.impacts == []
    assert smith.score == 0


def test_combos_count_only_teams_already_on_the_roster() -> None:
    [kelce] = suggest_picks(Platform.DRAFTKINGS, [MAHOMES, BROWN], [KELCE])

    assert [(impact.main, impact.secondary) for impact in kelce.impacts] == [("KC", "PHI")]


def test_without_a_team_from_the_other_conference_a_teammate_starts_no_combo() -> None:
    [kelce] = suggest_picks(Platform.DRAFTKINGS, [MAHOMES], [KELCE])

    assert kelce.impacts == []
    assert kelce.combo == 0


def test_only_the_best_two_combos_count() -> None:
    lions = player("Amon-Ra St. Brown", "WR", "DET", 8.0)
    niners = player("Christian McCaffrey", "RB", "SF", 5.0)

    [kelce] = suggest_picks(Platform.DRAFTKINGS, [MAHOMES, BROWN, lions, niners], [KELCE])

    assert len(kelce.impacts) == 3
    assert kelce.combo == pytest.approx(sum(impact.value for impact in kelce.impacts[:2]))


def test_combo_scores_are_relative_to_the_best_combo_available() -> None:
    suggestions = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH, HURTS, SHAKIR])

    best = max(suggestion.combo for suggestion in suggestions)
    assert {s.name: s.score for s in suggestions} == pytest.approx(
        {s.name: s.combo / best for s in suggestions}
    )
    assert by_name(suggestions)["DeVonta Smith"].score == pytest.approx(1.0)
    assert 0 < by_name(suggestions)["Jalen Hurts"].score < 1


FOUR_KC = [MAHOMES, KELCE, WORTHY, player("Hollywood Brown", "WR", "KC", 80.0)]


@pytest.mark.parametrize(
    ("roster", "factor"),
    [
        (FOUR_KC[:3], 1.0),
        (FOUR_KC, TEAMMATE_DISCOUNT),
        ([*FOUR_KC, player("Kareem Hunt", "RB", "KC", 120.0)], TEAMMATE_DISCOUNT**2),
    ],
)
def test_each_teammate_past_three_discounts_the_score(
    roster: list[PlayerInfo], factor: float
) -> None:
    [pacheco] = suggest_picks(
        Platform.DRAFTKINGS, roster, [valued(PACHECO, 10.0)], value_weight=1.0
    )

    assert pacheco.teammates == len(roster)
    assert pacheco.stack_factor == pytest.approx(factor)
    assert pacheco.score == pytest.approx(factor)


def test_teammates_from_other_teams_do_not_count() -> None:
    [barkley] = suggest_picks(
        Platform.DRAFTKINGS, FOUR_KC, [valued(BARKLEY, 10.0)], value_weight=1.0
    )

    assert barkley.teammates == 0
    assert barkley.stack_factor == 1.0


ST_BROWN = player("Amon-Ra St. Brown", "WR", "DET", 8.0)
NACUA = player("Puka Nacua", "WR", "LAR", 10.0)
FOUR_TEAMS = [MAHOMES, HURTS, SHAKIR, ST_BROWN]
NO_TEAM_CAP = ScoreWeights(new_team_factor=1.0)


def scored(
    roster: list[PlayerInfo], candidate: PlayerInfo, weights: ScoreWeights = DEFAULT_WEIGHTS
) -> Suggestion:
    [suggestion] = suggest_picks(
        Platform.DRAFTKINGS, roster, [valued(candidate, 10.0)], value_weight=1.0, weights=weights
    )
    return suggestion


@pytest.mark.parametrize(
    ("roster", "factor"),
    [
        (FOUR_TEAMS[:3], 1.0),
        (FOUR_TEAMS, NEW_TEAM_DISCOUNT),
        ([*FOUR_TEAMS, player("Christian McCaffrey", "RB", "SF", 5.0)], NEW_TEAM_DISCOUNT**2),
    ],
)
def test_each_team_past_the_cap_discounts_a_player_from_a_new_team(
    roster: list[PlayerInfo], factor: float
) -> None:
    capped = scored(roster, NACUA)
    uncapped = scored(roster, NACUA, weights=NO_TEAM_CAP)

    assert capped.teams == len(roster)
    assert capped.team_factor == pytest.approx(factor)
    assert capped.score == pytest.approx(uncapped.score * factor)


def test_a_player_from_a_team_already_on_the_roster_is_not_discounted() -> None:
    smith = scored(FOUR_TEAMS, SMITH)

    assert smith.teams == 4
    assert smith.team_factor == 1.0


def test_free_agents_on_the_roster_add_no_team() -> None:
    nacua = scored([*FOUR_TEAMS[:3], FREE_AGENT], NACUA)

    assert nacua.teams == 3
    assert nacua.team_factor == 1.0


DK_LIMITS = {
    "QB": PositionLimit(min=2, max=2),
    "TE": PositionLimit(min=2, max=2),
    "RB": PositionLimit(min=3, max=4),
    "WR": PositionLimit(min=4, max=5),
}


def test_a_draft_is_twice_as_many_rounds_as_starters() -> None:
    assert draft_rounds(Platform.DRAFTKINGS) == 12
    assert draft_rounds(Platform.UNDERDOG) == 10


def test_a_position_at_its_max_is_capped() -> None:
    assert capped_reason("QB", {"QB": 2}, DK_LIMITS, 10) == "Already 2 QB (max 2)"
    assert capped_reason("WR", {"WR": 4}, DK_LIMITS, 8) is None


def test_once_the_picks_left_only_cover_the_mins_other_positions_are_capped() -> None:
    counts = {"QB": 2, "TE": 1, "RB": 2, "WR": 5}

    assert capped_reason("WR", counts, DK_LIMITS, 2) == "Already 5 WR (max 5)"
    assert capped_reason("QB", counts, DK_LIMITS, 2) == "Already 2 QB (max 2)"
    assert capped_reason("RB", counts, DK_LIMITS, 2) is None
    assert capped_reason("TE", counts, DK_LIMITS, 2) is None
    assert capped_reason("RB", {**counts, "WR": 4}, DK_LIMITS, 2) is None
    assert capped_reason("WR", {**counts, "WR": 4}, DK_LIMITS, 2) == (
        "Your 2 picks left need 1 TE, 1 RB"
    )


def test_the_last_pick_reads_as_one_pick() -> None:
    counts = {"QB": 2, "TE": 2, "RB": 2, "WR": 5}

    assert capped_reason("WR", counts, DK_LIMITS, 1) == "Already 5 WR (max 5)"
    assert capped_reason("TE", counts, DK_LIMITS, 1) == "Already 2 TE (max 2)"
    assert capped_reason("TE", {**counts, "TE": 1, "RB": 3}, DK_LIMITS, 1) is None
    assert capped_reason("RB", {**counts, "TE": 1, "RB": 3}, DK_LIMITS, 1) == (
        "Your 1 pick left needs 1 TE"
    )


def test_capped_players_are_still_suggested_with_the_reason() -> None:
    limits = {"QB": PositionLimit(min=0, max=1)}

    suggestions = by_name(
        suggest_picks(
            Platform.DRAFTKINGS,
            ONE_AWAY,
            [SMITH, HURTS],
            excluded=ALL_TEAMS_BUT_KC_PHI,
            limits=limits,
        )
    )

    assert suggestions["Jalen Hurts"].capped == "Already 1 QB (max 1)"
    assert suggestions["DeVonta Smith"].capped is None


def test_without_limits_nobody_is_capped() -> None:
    suggestions = suggest_picks(
        Platform.DRAFTKINGS, ONE_AWAY, [SMITH, HURTS], excluded=ALL_TEAMS_BUT_KC_PHI
    )

    assert [s.capped for s in suggestions] == [None, None]


def test_underdog_limits_count_receivers_as_w_t() -> None:
    assert limit_position(Platform.UNDERDOG, "WR") == "W/T"
    assert limit_position(Platform.UNDERDOG, "TE") == "W/T"
    assert limit_position(Platform.UNDERDOG, "W/T") == "W/T"
    assert limit_position(Platform.DRAFTKINGS, "WR") == "WR"


def test_underdog_receivers_are_capped_by_the_w_t_limit() -> None:
    kelce = player("Travis Kelce", "W/T", "KC", 30.0)
    worthy = player("Xavier Worthy", "W/T", "KC", 50.0)
    smith = player("DeVonta Smith", "W/T", "PHI", 40.0)
    dk_only_wr = player("DK Only", "WR", "PHI")
    limits = {"W/T": PositionLimit(min=0, max=2)}

    suggestions = by_name(
        suggest_picks(
            Platform.UNDERDOG,
            [MAHOMES, kelce, worthy],
            [smith, dk_only_wr, BARKLEY],
            excluded=ALL_TEAMS_BUT_KC_PHI,
            limits=limits,
        )
    )

    assert suggestions["DeVonta Smith"].capped == "Already 2 W/T (max 2)"
    assert suggestions["DK Only"].capped == "Already 2 W/T (max 2)"
    assert suggestions["Saquon Barkley"].capped is None


def ranked(name: str, score: float, availability: float | None = None) -> Suggestion:
    return Suggestion(
        name=name,
        position="WR",
        nfl_team="KC",
        adp=None,
        value=0.0,
        can_wait=availability is not None and availability >= 0.5,
        score=score,
        impacts=[],
        availability=availability,
    )


def sim(points: float) -> PlayerSim:
    return PlayerSim(
        points=points, counted=0.5, games=2.0, per_game=10.0, season_games=0, injury_status=None
    )


def test_simulation_adds_points_relative_to_the_most_any_simulated_player_adds() -> None:
    suggestions = [ranked("Combo", 1.0), ranked("Starter", 0.5), ranked("Unsimulated", 0.4)]

    result = with_simulation(suggestions, {"Combo": sim(2.0), "Starter": sim(8.0)}, 2.0)

    assert [s.name for s in result] == ["Starter", "Combo", "Unsimulated"]
    scores = by_name(result)
    assert scores["Starter"].score == pytest.approx(0.5 + 2.0)
    assert scores["Combo"].score == pytest.approx(1.0 + 2.0 * 0.25)
    assert scores["Starter"].simulation == sim(8.0)
    assert scores["Unsimulated"].score == 0.4
    assert scores["Unsimulated"].simulation is None


def test_simulation_bonus_is_discounted_for_a_player_who_can_wait() -> None:
    [waiting] = with_simulation([ranked("Later", 0.0, 1.0)], {"Later": sim(5.0)}, 1.5)
    [maybe] = with_simulation([ranked("Maybe", 0.0, 0.5)], {"Maybe": sim(5.0)}, 1.5)

    assert waiting.score == pytest.approx(1.5 * CAN_WAIT_DISCOUNT)
    assert maybe.score == pytest.approx(1.5 * (1 - 0.5 * (1 - CAN_WAIT_DISCOUNT)))


def test_simulation_bonus_is_discounted_for_teammates_like_the_rest_of_the_score() -> None:
    stacked = replace(ranked("Fifth Chief", 0.0), stack_factor=0.75)

    [player] = with_simulation([stacked], {"Fifth Chief": sim(5.0)}, 2.0)

    assert player.score == pytest.approx(2.0 * 0.75)


def test_simulation_bonus_is_discounted_for_a_team_past_the_cap() -> None:
    fifth_team = replace(ranked("Fifth Team", 0.0), team_factor=0.5)

    [player] = with_simulation([fifth_team], {"Fifth Team": sim(5.0)}, 2.0)

    assert player.score == pytest.approx(2.0 * 0.5)


def test_the_pod_win_chance_adds_relative_to_the_best_like_the_points() -> None:
    likely, unlikely = ranked("Likely", 0.0), ranked("Unlikely", 0.0)
    simulations = {
        "Likely": replace(sim(4.0), pod_win=0.4),
        "Unlikely": replace(sim(4.0), pod_win=0.1),
    }

    scores = by_name(with_simulation([likely, unlikely], simulations, 1.0, pod_weight=2.0))

    assert scores["Likely"].score == pytest.approx(1.0 + 2.0)
    assert scores["Unlikely"].score == pytest.approx(1.0 + 2.0 * 0.25)


def test_a_zero_pod_weight_leaves_the_pod_out_of_the_score() -> None:
    [player] = with_simulation(
        [ranked("Solo", 0.0)], {"Solo": replace(sim(4.0), pod_win=0.5)}, 1.0, pod_weight=0.0
    )

    assert player.score == pytest.approx(1.0)


def test_upside_beyond_the_average_adds_relative_to_the_most_points() -> None:
    spiky, steady = ranked("Spiky", 0.0), ranked("Steady", 0.0)
    simulations = {
        "Spiky": replace(sim(4.0), tail_points=10.0),
        "Steady": replace(sim(8.0), tail_points=7.0),
    }

    scores = by_name(with_simulation([spiky, steady], simulations, 1.0, ceiling_weight=2.0))

    assert scores["Spiky"].score == pytest.approx(0.5 + 2.0 * 6.0 / 8.0)
    assert scores["Steady"].score == pytest.approx(1.0)


def test_a_zero_ceiling_weight_leaves_the_upside_out_of_the_score() -> None:
    [player] = with_simulation(
        [ranked("Spiky", 0.0)], {"Spiky": replace(sim(4.0), tail_points=10.0)}, 1.0
    )

    assert player.score == pytest.approx(1.0)


def test_a_likely_wild_card_meeting_discounts_the_score_and_reranks() -> None:
    clashing = ranked("Clashing", 1.0)
    clear = replace(ranked("Clear", 0.6), nfl_team="DET")
    met = {"KC": (Clash("BUF", 0.5, 0.0), Clash("DEN", 0.3, 0.1))}

    result = with_clashes([clashing, clear], met, 0.25)

    assert [s.name for s in result] == ["Clear", "Clashing"]
    scores = by_name(result)
    assert scores["Clashing"].score == pytest.approx(1 - 0.8 * 0.75)
    assert scores["Clashing"].clashes == met["KC"]
    assert scores["Clear"].score == 0.6
    assert scores["Clear"].clashes == ()


def test_a_wild_card_meeting_discounts_the_simulation_bonus_too() -> None:
    clashing = with_clashes([ranked("Clashing", 1.0)], {"KC": (Clash("BUF", 1.0, 0.0),)}, 0.25)

    [player] = with_simulation(clashing, {"Clashing": sim(5.0)}, 2.0)

    assert player.score == pytest.approx((1.0 + 2.0) * 0.25)


def test_a_player_from_a_team_already_on_the_roster_adds_no_clash() -> None:
    teammate = replace(ranked("Teammate", 1.0), teammates=1)

    [player] = with_clashes([teammate], {"KC": (Clash("BUF", 0.8, 0.0),)}, 0.25)

    assert player.score == 1.0
    assert player.clashes == (Clash("BUF", 0.8, 0.0),)


def test_a_divisional_meeting_is_shown_but_not_discounted() -> None:
    [player] = with_clashes([ranked("Later", 1.0)], {"KC": (Clash("BUF", 0.0, 0.4),)}, 0.25)

    assert player.score == 1.0
    assert player.clashes == (Clash("BUF", 0.0, 0.4),)


def test_a_second_bye_team_discounts_the_score_and_the_simulation_bonus() -> None:
    shared = {"KC": SecondBye("SF", 0.8)}
    new = with_second_byes([ranked("New", 1.0)], shared, 0.25)

    [player] = with_simulation(new, {"New": sim(5.0)}, 2.0)

    assert player.score == pytest.approx((1.0 + 2.0) * 0.4)
    assert player.second_bye == shared["KC"]


def test_a_teammate_on_a_second_bye_team_is_not_discounted() -> None:
    teammate = replace(ranked("Teammate", 1.0), teammates=1)

    [player] = with_second_byes([teammate], {"KC": SecondBye("SF", 0.8)}, 0.25)

    assert player.score == 1.0


def test_overlap_with_your_other_drafts_discounts_the_score_and_reranks() -> None:
    covered = ranked("Covered", 1.0)
    uncovered = replace(ranked("Uncovered", 0.8), nfl_team="DET")
    unknown = replace(ranked("Unknown", 0.5), nfl_team="NYG")

    result = with_overlap([covered, uncovered, unknown], {"KC": 0.8, "DET": 0.0}, 0.5)

    assert [s.name for s in result] == ["Uncovered", "Covered", "Unknown"]
    scores = by_name(result)
    assert scores["Covered"].score == pytest.approx(1.0 * (1 - 0.8 * 0.5))
    assert scores["Covered"].super_bowl_overlap == 0.8
    assert scores["Uncovered"].score == pytest.approx(0.8)
    assert scores["Unknown"].score == 0.5
    assert scores["Unknown"].super_bowl_overlap is None


def test_simulation_never_takes_points_away() -> None:
    [player] = with_simulation([ranked("Backup", 1.0)], {"Backup": sim(-0.1)}, 1.0)

    assert player.score == 1.0


def test_each_bonus_and_factor_can_be_set() -> None:
    weights = ScoreWeights(
        complete_bonus=2.0,
        ideal_bonus=1.5,
        wild_card_bonus=0.75,
        can_wait_factor=0.25,
        bye_over_cap_factor=0.5,
        teammate_factor=0.5,
    )
    full_roster = [MAHOMES, KELCE, WORTHY, BARKLEY, BROWN, SMITH]
    late = player("Late Pick", "WR", "PHI", 200.0)

    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], weights=weights)
    [hurts] = suggest_picks(
        Platform.DRAFTKINGS, full_roster, [HURTS], excluded=ALL_TEAMS_BUT_KC_PHI, weights=weights
    )
    [waiting] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [late], later_pick=30, weights=weights)
    [shakir] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SHAKIR], byes={"KC"}, weights=weights)
    [pacheco] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [PACHECO], weights=weights)
    [pacheco_on_bye] = suggest_picks(
        Platform.DRAFTKINGS, ONE_AWAY, [PACHECO], byes={"KC"}, weights=weights
    )
    [fifth] = suggest_picks(Platform.DRAFTKINGS, FOUR_KC, [valued(PACHECO, 10.0)], weights=weights)

    assert smith.combo == pytest.approx(0.5 + 2.0)
    assert hurts.combo == pytest.approx(1.5 + 0.5 + 2.0)
    assert waiting.score == pytest.approx(1.0 * 0.25)
    assert fifth.stack_factor == 0.5
    assert shakir.score == pytest.approx(0.75)
    assert pacheco_on_bye.score == pytest.approx(pacheco.score * 0.5)


def test_the_simulation_bonus_uses_the_can_wait_factor_it_is_given() -> None:
    [waiting] = with_simulation(
        [ranked("Later", 0.0, 1.0)], {"Later": sim(5.0)}, 2.0, can_wait_factor=1.0
    )

    assert waiting.score == pytest.approx(2.0)


ST_BROWN = player("Amon-Ra St. Brown", "WR", "DET", 5.0)
HIGGINS = player("Tee Higgins", "WR", "CIN", 11.5)
GOFF = player("Jared Goff", "QB", "DET", 29.0)
BURROW = player("Joe Burrow", "QB", "CIN", 14.5)


def test_an_open_pair_counts_at_the_factor_when_a_starting_qb_should_last() -> None:
    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN],
        [HIGGINS, GOFF, BURROW],
        later_pick=17,
        current_pick=8,
    )

    [impact] = by_name(suggestions)["Tee Higgins"].impacts
    assert impact.open is True
    assert {impact.main, impact.secondary} == {"DET", "CIN"}
    closeness = 1 / (1 + impact.need_after) - 1 / (1 + impact.need_before)
    assert impact.value == pytest.approx(closeness * OPEN_PAIR_DISCOUNT)


def test_an_open_pair_does_not_count_when_neither_starting_qb_should_last() -> None:
    early_goff = replace(GOFF, adp=9.0)
    early_burrow = replace(BURROW, adp=9.0)

    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN],
        [HIGGINS, early_goff, early_burrow],
        later_pick=17,
        current_pick=8,
    )

    assert by_name(suggestions)["Tee Higgins"].impacts == []


def test_a_backup_qb_does_not_keep_an_open_pair_alive() -> None:
    backup = player("Kyle Allen", "QB", "DET", 60.0)

    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN],
        [HIGGINS, backup],
        later_pick=17,
        current_pick=8,
        taken=[GOFF, BURROW],
    )

    assert by_name(suggestions)["Tee Higgins"].impacts == []


def test_a_qb_on_the_roster_closes_the_pair_to_open_credit() -> None:
    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN, GOFF],
        [HIGGINS, BURROW],
        later_pick=17,
        current_pick=8,
    )

    impacts = by_name(suggestions)["Tee Higgins"].impacts
    assert impacts
    assert all(not impact.open for impact in impacts)


def test_small_combos_are_scored_against_the_floor() -> None:
    weights = ScoreWeights(combo_floor=0.2)

    [kelce] = suggest_picks(Platform.DRAFTKINGS, [MAHOMES, BROWN], [KELCE], weights=weights)

    assert kelce.combo < 0.2
    assert kelce.score == pytest.approx(kelce.combo / 0.2)


def test_starting_an_open_pair_adds_the_bonus_to_the_score() -> None:
    suggestions = suggest_picks(
        Platform.UNDERDOG, [ST_BROWN], [HIGGINS, GOFF, BURROW], later_pick=17, current_pick=8
    )

    assert by_name(suggestions)["Tee Higgins"].open_pair_bonus == pytest.approx(OPEN_PAIR_BONUS)
    assert by_name(suggestions)["Jared Goff"].open_pair_bonus == 0


def test_the_open_pair_bonus_shrinks_when_other_rosters_already_have_the_pair() -> None:
    covered = [
        ComboCount(main="DET", secondary="CIN", rosters=1, ideal=0),
        ComboCount(main="CIN", secondary="DET", rosters=1, ideal=0),
    ]

    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN],
        [HIGGINS, GOFF, BURROW],
        coverage=covered,
        later_pick=17,
        current_pick=8,
    )

    assert by_name(suggestions)["Tee Higgins"].open_pair_bonus == pytest.approx(OPEN_PAIR_BONUS / 2)


def test_no_open_pair_bonus_when_neither_starting_qb_should_last() -> None:
    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN],
        [HIGGINS, replace(GOFF, adp=9.0), replace(BURROW, adp=9.0)],
        later_pick=17,
        current_pick=8,
    )

    assert by_name(suggestions)["Tee Higgins"].open_pair_bonus == 0


def test_a_player_listed_with_an_adp_of_zero_does_not_outrank_the_drafted() -> None:
    players = parse_players(
        [
            ["Player", "Pos", "Team", "ADP", "Value"],
            ["Drew Sample", "W/T", "CIN", "0", "98.5"],
            ["Khalil Shakir", "W/T", "BUF", "36.3", "45.8"],
        ]
    )

    result = suggest_picks(Platform.UNDERDOG, [], players.values(), value_weight=1.0)

    assert [s.name for s in result] == ["Khalil Shakir", "Drew Sample"]
    assert [s.value for s in result] == [1.0, 0.0]


def test_a_backup_qb_listed_with_an_adp_of_zero_is_not_the_starter() -> None:
    [backup] = parse_players(
        [["Player", "Pos", "Team", "ADP", "Value"], ["Jake Browning", "QB", "CIN", "0", "98.5"]]
    ).values()
    goff, burrow = replace(GOFF, adp=9.0), replace(BURROW, adp=9.0)

    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN],
        [HIGGINS, goff, burrow, backup],
        later_pick=17,
        current_pick=8,
    )

    assert by_name(suggestions)["Tee Higgins"].impacts == []


def test_held_coverage_replaces_the_roster_count() -> None:
    [smith] = suggest_picks(
        Platform.DRAFTKINGS, ONE_AWAY, [SMITH], held_coverage={("KC", "PHI"): 0.3}
    )

    share = 1 - 0.3 / COVERAGE_TARGET
    assert smith.combo == pytest.approx(((1 - 1 / 2) + COMPLETE_BONUS) * share)
    assert smith.impacts[0].coverage == 0.3


def test_a_combo_covered_to_the_target_adds_nothing() -> None:
    [smith] = suggest_picks(
        Platform.DRAFTKINGS,
        ONE_AWAY,
        [SMITH],
        held_coverage={("KC", "PHI"): COVERAGE_TARGET},
    )

    assert smith.combo == 0
    assert smith.impacts == []


def test_a_combo_held_only_by_rosters_with_no_chance_is_fully_open() -> None:
    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], held_coverage={})

    assert smith.combo == pytest.approx((1 - 1 / 2) + COMPLETE_BONUS)


def test_viability_scales_combo_credit_but_not_value() -> None:
    weak = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH], viability=0.5)

    assert weak[0].score == pytest.approx(0.5)


def test_viability_scales_the_open_pair_bonus() -> None:
    suggestions = suggest_picks(
        Platform.UNDERDOG,
        [ST_BROWN],
        [HIGGINS, GOFF, BURROW],
        later_pick=17,
        current_pick=8,
        held_coverage={},
        viability=0.5,
    )

    assert by_name(suggestions)["Tee Higgins"].open_pair_bonus == pytest.approx(
        OPEN_PAIR_BONUS * 0.5
    )


def test_the_parts_and_factors_make_up_the_score() -> None:
    [pacheco] = suggest_picks(
        Platform.DRAFTKINGS,
        FOUR_KC,
        [valued(PACHECO, 10.0)],
        value_weight=0.8,
        later_pick=60,
        current_pick=50,
        byes={"KC"},
    )
    simulations = {PACHECO.name: replace(sim(6.0), pod_win=0.3, tail_points=9.0)}
    [pacheco] = with_simulation([pacheco], simulations, 1.5, pod_weight=2.0, ceiling_weight=0.5)
    [pacheco] = with_overlap([pacheco], {"KC": 0.6}, 0.5)

    parts = pacheco.parts
    assert parts.value == pytest.approx(0.8)
    assert parts.points == pytest.approx(1.5)
    assert parts.pod == pytest.approx(2.0)
    assert parts.upside == pytest.approx(0.5 * 3.0 / 6.0)
    assert parts.bye_factor < 1
    assert parts.wait_factor < 1
    assert parts.overlap_factor == pytest.approx(0.7)
    before_simulation = parts.value + parts.combo + parts.open_pair + parts.wild_card
    simulated = parts.points + parts.pod + parts.upside
    assert pacheco.score == pytest.approx(
        (before_simulation * parts.bye_factor + simulated)
        * parts.wait_factor
        * pacheco.stack_factor
        * pacheco.team_factor
        * parts.overlap_factor
    )


def test_stack_parts_are_what_combos_and_open_pairs_added() -> None:
    [smith] = suggest_picks(Platform.DRAFTKINGS, ONE_AWAY, [SMITH])
    higgins = by_name(
        suggest_picks(
            Platform.UNDERDOG, [ST_BROWN], [HIGGINS, GOFF, BURROW], later_pick=17, current_pick=8
        )
    )["Tee Higgins"]

    assert smith.parts.combo == pytest.approx(smith.score)
    assert smith.parts.open_pair == 0.0
    assert higgins.parts.open_pair == higgins.open_pair_bonus > 0
