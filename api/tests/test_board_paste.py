from pathlib import Path

from fantasy_api.best_ball.board_paste import draft_id, parse_board, short_name
from fantasy_api.sources.google_sheet import PlayerInfo

BOARD = (Path(__file__).parent / "fixtures" / "underdog_board.txt").read_text()


def info(name: str, position: str, team: str, adp: float | None = 10.0) -> PlayerInfo:
    return PlayerInfo(name=name, position=position, nfl_team=team, adp=adp)


def block(shown: str, overall: int, position: str, team: str, pick: str) -> str:
    return f"{shown}\n\n{overall}\n\n{position} - {team}\n\n{shown}\n{pick}"


POOL = [
    info("Christian McCaffrey", "RB", "SF"),
    info("Amon-Ra St. Brown", "W/T", "DET"),
    info("Kenneth Walker III", "RB", "KC"),
    info("DJ Moore", "W/T", "BUF"),
]


def test_short_names_match_the_boards_initial_and_last_name() -> None:
    assert short_name("Amon-Ra St. Brown") == short_name("A. St. Brown")
    assert short_name("Kenneth Walker III") == short_name("K. Walker III")
    assert short_name("DJ Moore") == short_name("D. Moore")


def test_a_full_board_reads_every_pick_in_order() -> None:
    board = parse_board(BOARD, POOL)

    assert [pick.overall for pick in board.picks] == list(range(1, 49))
    assert board.teams == 6
    assert board.on_the_clock == 49
    first = board.picks[0]
    assert (first.shown, first.round, first.position, first.nfl_team) == (
        "C. McCaffrey",
        1,
        "RB",
        "SF",
    )
    assert first.player == POOL[0]


def test_names_match_by_initial_last_name_and_team() -> None:
    board = parse_board(BOARD, POOL)
    matched = {pick.shown: pick.player.name for pick in board.picks if pick.player}

    assert matched == {
        "C. McCaffrey": "Christian McCaffrey",
        "A. St. Brown": "Amon-Ra St. Brown",
        "K. Walker III": "Kenneth Walker III",
        "D. Moore": "DJ Moore",
    }


def test_the_same_name_on_another_team_doesnt_match() -> None:
    board = parse_board(block("D. Moore", 1, "W/T", "CHI", "1.1"), POOL)

    assert board.picks[0].player is None


def test_position_then_adp_settle_a_shared_initial_and_last_name() -> None:
    by_position = [info("Jaylen Wright", "RB", "MIA"), info("Jaden Wright", "W/T", "MIA")]
    by_adp = [info("Bijan Robinson", "RB", "ATL"), info("Brian Robinson", "RB", "ATL", adp=0.0)]

    [running_back] = parse_board(block("J. Wright", 1, "RB", "MIA", "1.1"), by_position).picks
    [bijan] = parse_board(block("B. Robinson", 1, "RB", "ATL", "1.1"), by_adp).picks

    assert running_back.player == by_position[0]
    assert bijan.player == by_adp[0]


def test_a_name_still_shared_is_left_unmatched() -> None:
    twins = [info("Nicholas Singleton", "RB", "TEN"), info("Nick Singleton", "RB", "TEN")]

    [pick] = parse_board(block("N. Singleton", 1, "RB", "TEN", "1.1"), twins).picks

    assert pick.player is None


def test_a_pick_cut_off_at_the_end_of_the_selection_is_left_out() -> None:
    text = block("C. McCaffrey", 1, "RB", "SF", "1.1") + "\n\nP. Washington\n\n1"

    board = parse_board(text, POOL)

    assert [pick.overall for pick in board.picks] == [1]


def test_round_one_alone_doesnt_tell_the_number_of_teams() -> None:
    board = parse_board(block("C. McCaffrey", 1, "RB", "SF", "1.1"), POOL)

    assert board.teams is None
    assert board.on_the_clock is None


def test_windows_line_endings_read_the_same() -> None:
    assert parse_board(BOARD.replace("\n", "\r\n"), POOL) == parse_board(BOARD, POOL)


def test_text_with_no_board_has_no_picks() -> None:
    board = parse_board("Lineup\nQB\nRB\nW/T\nW/T\nFLX", POOL)

    assert board.picks == []


def test_the_draft_id_is_read_from_a_link_or_on_its_own() -> None:
    uuid = "0A1B2C3D-0000-4000-8000-00000000ABCD"

    assert draft_id(f"https://app.underdogsports.com/draft/{uuid}?tab=board") == uuid.lower()
    assert draft_id(f" {uuid} ") == uuid.lower()
    assert draft_id("https://app.underdogsports.com/lobby") is None
