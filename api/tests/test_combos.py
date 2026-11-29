from datetime import date

import pytest

from fantasy_api import normalize
from fantasy_api.best_ball.combos import (
    AFC,
    NFC,
    Combo,
    ComboCount,
    Pair,
    RosterCombos,
    check_teams,
    combo_coverage,
    roster_combos,
)
from fantasy_api.best_ball.models import DraftedTeam, DraftPick, Platform
from fantasy_api.sources.google_sheet import PlayerInfo

PLAYERS = {
    normalize.player_name(name): PlayerInfo(name=name, position=position, nfl_team=team)
    for name, position, team in [
        ("Patrick Mahomes", "QB", "KC"),
        ("Isiah Pacheco", "RB", "KC"),
        ("Xavier Worthy", "WR", "KC"),
        ("Travis Kelce", "TE", "KC"),
        ("Jalen Hurts", "QB", "PHI"),
        ("Saquon Barkley", "RB", "PHI"),
        ("A.J. Brown", "WR", "PHI"),
        ("DeVonta Smith", "WR", "PHI"),
        ("Dallas Goedert", "TE", "PHI"),
        ("Josh Allen", "QB", "BUF"),
        ("James Cook", "RB", "BUF"),
        ("Khalil Shakir", "WR", "BUF"),
        ("Dalton Kincaid", "TE", "BUF"),
        ("Free Agent", "WR", ""),
    ]
}

# QB, TE, WR from KC and RB, WR, WR from PHI: fills a DraftKings lineup with KC as main.
KC_PHI = [
    "Patrick Mahomes",
    "Travis Kelce",
    "Xavier Worthy",
    "Saquon Barkley",
    "A.J. Brown",
    "DeVonta Smith",
]


def roster(
    names: list[str], platform: Platform = Platform.DRAFTKINGS, league_id: str = "1"
) -> DraftedTeam:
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
        picks=[
            DraftPick(round=number, overall=number, name=name, slot="", nfl_team="")
            for number, name in enumerate(names, start=1)
        ],
    )


def test_conferences_split_the_league_in_half() -> None:
    assert len(AFC) == len(NFC) == 16
    assert not AFC & NFC


def test_full_lineup_from_two_teams_is_a_combo() -> None:
    assert roster_combos(roster(KC_PHI), PLAYERS) == [
        Combo(main="KC", secondary="PHI", ideal=False)
    ]


def test_lineup_short_a_receiver_is_not_a_combo() -> None:
    names = ["Patrick Mahomes", "Travis Kelce", "Isiah Pacheco", "Saquon Barkley", "A.J. Brown"]

    assert roster_combos(roster(names), PLAYERS) == []


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        (Platform.UNDERDOG, [Combo(main="KC", secondary="PHI", ideal=False)]),
        (Platform.DRAFTKINGS, []),
    ],
)
def test_underdog_receiver_slots_take_a_tight_end(
    platform: Platform, expected: list[Combo]
) -> None:
    names = ["Patrick Mahomes", "Isiah Pacheco", "Travis Kelce", "Dallas Goedert", "A.J. Brown"]

    assert roster_combos(roster(names, platform), PLAYERS) == expected


# Underdog's ADP tab lists every wide receiver and tight end as "W/T".
RECEIVERS = {
    normalize.player_name(name): PlayerInfo(name=name, position=position, nfl_team=team)
    for name, position, team in [
        ("Patrick Mahomes", "QB", "KC"),
        ("Travis Kelce", "W/T", "KC"),
        ("Xavier Worthy", "W/T", "KC"),
        ("Saquon Barkley", "RB", "PHI"),
        ("A.J. Brown", "W/T", "PHI"),
        ("DeVonta Smith", "W/T", "PHI"),
    ]
}


@pytest.mark.parametrize(
    ("platform", "names"),
    [
        (Platform.UNDERDOG, ["Patrick Mahomes", "Travis Kelce", "Saquon Barkley", "A.J. Brown"]),
        (
            Platform.DRAFTKINGS,
            ["Patrick Mahomes", "Travis Kelce", "Xavier Worthy", "Saquon Barkley", "A.J. Brown"],
        ),
    ],
)
def test_wide_receiver_or_tight_end_fills_any_receiver_slot(
    platform: Platform, names: list[str]
) -> None:
    roster_names = [*names, "DeVonta Smith"]

    assert roster_combos(roster(roster_names, platform), RECEIVERS) == [
        Combo(main="KC", secondary="PHI", ideal=False)
    ]


def test_coverage_reads_each_roster_with_its_platforms_players() -> None:
    names = ["Patrick Mahomes", "Isiah Pacheco", "Travis Kelce", "Dallas Goedert", "A.J. Brown"]
    teams = [
        roster(names, Platform.UNDERDOG, league_id="ud"),
        roster(names, Platform.DRAFTKINGS, league_id="dk"),
    ]

    coverage = combo_coverage(teams, {Platform.UNDERDOG: PLAYERS, Platform.DRAFTKINGS: {}})

    assert coverage.rosters == [
        RosterCombos(league_id="ud", combos=[Combo(main="KC", secondary="PHI", ideal=False)]),
        RosterCombos(league_id="dk", combos=[]),
    ]


def test_picks_are_looked_up_with_the_given_name_key() -> None:
    names = [*KC_PHI[:-1], "Smitty"]

    def key(name: str) -> str:
        return "devontasmith" if name == "Smitty" else normalize.player_name(name)

    assert roster_combos(roster(names), PLAYERS, key=key) == [
        Combo(main="KC", secondary="PHI", ideal=False)
    ]


def test_secondary_quarterback_makes_a_combo_ideal() -> None:
    names = [*KC_PHI, "Jalen Hurts"]

    assert Combo(main="KC", secondary="PHI", ideal=True) in roster_combos(roster(names), PLAYERS)


def test_two_quarterbacks_give_two_main_teams() -> None:
    names = [*KC_PHI, "Jalen Hurts", "Dallas Goedert"]

    assert roster_combos(roster(names), PLAYERS) == [
        Combo(main="KC", secondary="PHI", ideal=True),
        Combo(main="PHI", secondary="KC", ideal=True),
    ]


def test_same_conference_pair_is_never_a_combo() -> None:
    names = [
        "Patrick Mahomes",
        "Travis Kelce",
        "Xavier Worthy",
        "James Cook",
        "Khalil Shakir",
        "Dalton Kincaid",
        "Josh Allen",
    ]

    assert roster_combos(roster(names), PLAYERS) == []


@pytest.mark.parametrize("excluded", [{"KC"}, {"PHI"}])
def test_excluded_teams_are_skipped(excluded: set[str]) -> None:
    assert roster_combos(roster(KC_PHI), PLAYERS, excluded) == []


def test_unknown_excluded_team_is_an_error() -> None:
    with pytest.raises(ValueError, match="unknown teams: KCC"):
        roster_combos(roster(KC_PHI), PLAYERS, {"KC", "KCC"})


def test_players_without_a_team_or_adp_row_are_ignored() -> None:
    names = [*KC_PHI, "Free Agent", "Someone Not In ADP"]

    assert roster_combos(roster(names), PLAYERS) == [Combo(main="KC", secondary="PHI", ideal=False)]


def test_roster_without_a_quarterback_has_no_combos() -> None:
    assert roster_combos(roster(KC_PHI[1:]), PLAYERS) == []


def test_platform_without_a_playoff_lineup_is_an_error() -> None:
    with pytest.raises(ValueError, match="no playoff lineup for Drafters"):
        roster_combos(roster(KC_PHI, Platform.DRAFTERS), PLAYERS)


def test_coverage_lists_each_roster_and_counts_each_pair() -> None:
    teams = [
        roster(KC_PHI, league_id="1"),
        roster([*KC_PHI, "Jalen Hurts", "Dallas Goedert"], league_id="2"),
        roster(KC_PHI[1:], league_id="3"),
    ]

    coverage = combo_coverage(teams, {Platform.DRAFTKINGS: PLAYERS})

    assert coverage.rosters == [
        RosterCombos(league_id="1", combos=[Combo(main="KC", secondary="PHI", ideal=False)]),
        RosterCombos(
            league_id="2",
            combos=[
                Combo(main="KC", secondary="PHI", ideal=True),
                Combo(main="PHI", secondary="KC", ideal=True),
            ],
        ),
        RosterCombos(league_id="3", combos=[]),
    ]
    assert coverage.counts == [
        ComboCount(main="KC", secondary="PHI", rosters=2, ideal=1),
        ComboCount(main="PHI", secondary="KC", rosters=1, ideal=1),
    ]


def test_check_teams_names_the_unknown_ones() -> None:
    check_teams({"KC", "PHI"})
    with pytest.raises(ValueError, match="unknown teams: KCC, PHL"):
        check_teams({"PHL", "KC", "KCC"})


def test_gaps_are_the_playable_pairs_no_roster_covers() -> None:
    excluded = (AFC | NFC) - {"KC", "BUF", "PHI", "DET"}

    coverage = combo_coverage([roster(KC_PHI)], {Platform.DRAFTKINGS: PLAYERS}, excluded)

    assert coverage.gaps == [
        Pair(main="BUF", secondary="DET"),
        Pair(main="BUF", secondary="PHI"),
        Pair(main="DET", secondary="BUF"),
        Pair(main="DET", secondary="KC"),
        Pair(main="KC", secondary="DET"),
        Pair(main="PHI", secondary="BUF"),
        Pair(main="PHI", secondary="KC"),
    ]
