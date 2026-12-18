import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from fantasy_api.best_ball.models import (
    EnteredContest,
    LeaderboardEntry,
    LivePick,
    UpcomingContest,
)
from fantasy_api.sources import draftkings
from fantasy_api.sources.draftkings import DraftKingsAuthError, DraftKingsResponseError

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.mark.anyio
async def test_draftkings_client_sends_session_cookie() -> None:
    async with draftkings.draftkings_client(SecretStr("session=abc")) as client:
        assert client.headers["Cookie"] == "session=abc"


@pytest.mark.anyio
async def test_draftkings_client_waits_for_slow_pages() -> None:
    async with draftkings.draftkings_client(SecretStr("session=abc")) as client:
        assert client.timeout == httpx.Timeout(20)


@pytest.mark.anyio
async def test_fetch_leaderboard_returns_body_text() -> None:
    body = load_fixture("draftkings_leaderboard_12.json")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == (
            "https://api.draftkings.com/scores/v1/megacontests/100000001/leaderboard"
            "?format=json&embed=leaderboard"
        )
        return httpx.Response(200, text=body, headers={"content-type": "application/json"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await draftkings.fetch_leaderboard(client, "100000001") == body


@pytest.mark.anyio
async def test_fetch_live_contests_returns_my_contests_page() -> None:
    page = load_fixture("draftkings_mycontests.html")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == "https://www.draftkings.com/mycontests"
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await draftkings.fetch_live_contests(client) == page


Fetch = Callable[[httpx.AsyncClient], Awaitable[str]]

FETCHES = [
    pytest.param(
        lambda client: draftkings.fetch_leaderboard(client, "100000001"), id="leaderboard"
    ),
    pytest.param(lambda client: draftkings.fetch_live_contests(client), id="live contests"),
    pytest.param(
        lambda client: draftkings.fetch_draft_status(client, "100000101", "200000101"),
        id="draft status",
    ),
    pytest.param(
        lambda client: draftkings.fetch_entered_contests(client, "fixture-me"),
        id="entered contests",
    ),
]


@pytest.mark.anyio
@pytest.mark.parametrize("fetch", FETCHES)
@pytest.mark.parametrize("status", [401, 403])
async def test_fetch_reports_rejected_cookie(fetch: Fetch, status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(DraftKingsAuthError, match=f"HTTP {status}"):
            await fetch(client)


@pytest.mark.anyio
@pytest.mark.parametrize("fetch", FETCHES)
@pytest.mark.parametrize("status", [404, 429, 503])
async def test_fetch_rejects_error_status(fetch: Fetch, status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(DraftKingsResponseError, match=f"HTTP {status}"):
            await fetch(client)


@pytest.mark.anyio
@pytest.mark.parametrize("fetch", FETCHES)
@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
async def test_fetch_wraps_transport_errors(
    fetch: Fetch, error: type[httpx.TransportError]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("simulated failure", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(DraftKingsResponseError, match=error.__name__) as excinfo:
            await fetch(client)

    assert isinstance(excinfo.value.__cause__, error)


def test_parse_leaderboard_reads_every_entry_in_rank_order() -> None:
    leaderboard = draftkings.parse_leaderboard(load_fixture("draftkings_leaderboard_12.json"))

    assert leaderboard.contest_id == "100000001"
    assert [entry.rank for entry in leaderboard.entries] == list(range(1, 13))
    assert leaderboard.entries[0] == LeaderboardEntry(rank=1, username="user01", points=1608.28)
    assert leaderboard.entries[5] == LeaderboardEntry(rank=6, username="fixture-me", points=1313.88)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('{"Leaderboard": []}', id="empty list"),
        pytest.param('{"Leaderboard": null}', id="null"),
    ],
)
def test_parse_leaderboard_rejects_leaderboard_without_entries(text: str) -> None:
    with pytest.raises(DraftKingsResponseError, match="no entries"):
        draftkings.parse_leaderboard(text)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("<!DOCTYPE html><html><title>Log In</title></html>", id="html page"),
        pytest.param("[]", id="not an object"),
        pytest.param('{"errorStatus": {"code": "SCO101"}}', id="missing leaderboard"),
        pytest.param('{"Leaderboard": [{"Rank": 1}]}', id="entry missing fields"),
    ],
)
def test_parse_leaderboard_rejects_unexpected_response(text: str) -> None:
    with pytest.raises(DraftKingsResponseError, match="not a leaderboard"):
        draftkings.parse_leaderboard(text)


BEST_BALL_DRAFT_GROUPS = frozenset({900001, 900002})


def mycontests_page(live: str) -> str:
    return f"<html><script>var contests = {{ live: {live}, upcoming: [] }};</script></html>"


def test_parse_live_contests_returns_megacontest_ids() -> None:
    page = load_fixture("draftkings_mycontests.html")

    contest_ids = draftkings.parse_live_contests(page, BEST_BALL_DRAFT_GROUPS)

    assert contest_ids == ["100000001", "100000002"]


def test_parse_live_contests_skips_other_draft_groups() -> None:
    page = load_fixture("draftkings_mycontests.html")

    contest_ids = draftkings.parse_live_contests(page, frozenset({900002}))

    assert contest_ids == ["100000001"]


def test_parse_live_contests_lists_each_league_once() -> None:
    entry = '{"MegaContestId": 7, "DraftGroupId": 900001, "PrizeIds": []}'
    page = mycontests_page(f"[{entry}, {entry}]")

    assert draftkings.parse_live_contests(page, BEST_BALL_DRAFT_GROUPS) == ["7"]


def test_parse_live_contests_reports_sign_in_page() -> None:
    page = "<!DOCTYPE html><html><title>Log In</title></html>"

    with pytest.raises(DraftKingsAuthError, match="no contests"):
        draftkings.parse_live_contests(page, BEST_BALL_DRAFT_GROUPS)


@pytest.mark.parametrize(
    "live",
    [
        pytest.param("[{not json", id="invalid json"),
        pytest.param('{"MegaContestId": 7}', id="not a list"),
        pytest.param('[{"MegaContestId": 7}]', id="contest missing fields"),
    ],
)
def test_parse_live_contests_rejects_unexpected_contests(live: str) -> None:
    with pytest.raises(DraftKingsResponseError, match="could not read the live contests"):
        draftkings.parse_live_contests(mycontests_page(live), BEST_BALL_DRAFT_GROUPS)


def test_parse_upcoming_contests_names_each_draft_with_its_buy_in() -> None:
    page = load_fixture("draftkings_mycontests.html")

    assert draftkings.parse_upcoming_contests(page) == {
        "100000101": UpcomingContest(
            name="NFL Best Ball Playoffs $5K Fixture Cup [20 Entry Max] (Tournament)",
            entry_fee=3.0,
        )
    }


@pytest.mark.parametrize(
    "page",
    [
        pytest.param("<html><script>var contests = { live: [] };</script></html>", id="no list"),
        pytest.param(
            '<html><script>var contests = { upcoming: [{"ContestId": 7}] };</script></html>',
            id="contest missing fields",
        ),
    ],
)
def test_parse_upcoming_contests_rejects_unexpected_contests(page: str) -> None:
    with pytest.raises(DraftKingsResponseError, match="could not read the upcoming contests"):
        draftkings.parse_upcoming_contests(page)


def leaderboard_response(contest_id: str) -> str:
    entry = {"MegaContestKey": contest_id, "Rank": 1, "UserName": "fixture-me", "FantasyPoints": 1}
    return json.dumps({"Leaderboard": [entry]})


def requested_contest(request: httpx.Request) -> str:
    return request.url.path.split("/")[-2]


@pytest.mark.anyio
async def test_fetch_leaderboards_returns_leaderboards_in_contest_order() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=leaderboard_response(requested_contest(request)))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        fetched = await draftkings.fetch_leaderboards(client, ["3", "1", "2"], max_concurrent=2)

    assert [leaderboard.contest_id for leaderboard in fetched.leaderboards] == ["3", "1", "2"]
    assert fetched.failed == {}


@pytest.mark.anyio
async def test_fetch_leaderboards_keeps_the_rest_when_a_contest_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        contest_id = requested_contest(request)
        if contest_id == "2":
            return httpx.Response(503)
        if contest_id == "3":
            return httpx.Response(200, text='{"Leaderboard": []}')
        return httpx.Response(200, text=leaderboard_response(contest_id))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        fetched = await draftkings.fetch_leaderboards(client, ["1", "2", "3"], max_concurrent=2)

    assert [leaderboard.contest_id for leaderboard in fetched.leaderboards] == ["1"]
    assert fetched.failed == {
        "2": "DraftKings returned HTTP 503",
        "3": "leaderboard has no entries",
    }


@pytest.mark.anyio
async def test_fetch_leaderboards_stops_when_the_cookie_is_rejected() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(requested_contest(request))
        return httpx.Response(401)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(DraftKingsAuthError):
            await draftkings.fetch_leaderboards(client, ["1", "2", "3"], max_concurrent=1)

    assert requested == ["1"]


@pytest.mark.anyio
async def test_fetch_leaderboards_limits_requests_in_flight() -> None:
    in_flight = 0
    most_in_flight = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, most_in_flight
        in_flight += 1
        most_in_flight = max(most_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, text=leaderboard_response(requested_contest(request)))

    contest_ids = [str(n) for n in range(10)]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        fetched = await draftkings.fetch_leaderboards(client, contest_ids, max_concurrent=3)

    assert most_in_flight == 3
    assert len(fetched.leaderboards) == 10


@pytest.mark.anyio
async def test_fetch_draft_status_returns_body_text() -> None:
    body = load_fixture("draftkings_draft_status.json")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == (
            "https://api.draftkings.com/drafts/v1/100000101/entries/200000101/draftStatus"
            "?format=json"
        )
        return httpx.Response(200, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await draftkings.fetch_draft_status(client, "100000101", "200000101") == body


@pytest.mark.anyio
async def test_fetch_entered_contests_returns_body_text() -> None:
    body = load_fixture("draftkings_user_contests.json")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.draftkings.com/contests/v1/users/fixture-me?format=json"
        return httpx.Response(200, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await draftkings.fetch_entered_contests(client, "fixture-me") == body


def test_parse_entered_contests_lists_each_contest_with_its_entry_key() -> None:
    contests = draftkings.parse_entered_contests(load_fixture("draftkings_user_contests.json"))

    assert contests == [
        EnteredContest(
            contest_key="100000101",
            entry_key="200000101",
            draft_group_id=900003,
        ),
        EnteredContest(
            contest_key="100000102",
            entry_key="200000102",
            draft_group_id=900003,
        ),
    ]


@pytest.mark.parametrize("text", ["<html></html>", "{}", '{"userProfile": {}}'])
def test_parse_entered_contests_rejects_unexpected_response(text: str) -> None:
    with pytest.raises(DraftKingsResponseError, match="entered contests"):
        draftkings.parse_entered_contests(text)


def test_parse_draft_status_reads_the_picks_made_so_far() -> None:
    draft = draftkings.parse_draft_status(
        load_fixture("draftkings_draft_status.json"), "fixture-me"
    )

    assert draft.state == "InProgress"
    assert draft.next_pick_deadline == datetime(2026, 12, 1, 20, 4, 30, tzinfo=UTC)
    assert draft.picks == [
        LivePick(
            overall=1,
            round=1,
            name="Christian McCaffrey",
            nfl_team="SF",
            drafter="fixture-me",
            mine=True,
        ),
        LivePick(
            overall=2, round=1, name="Ja'Marr Chase", nfl_team="CIN", drafter="user01", mine=False
        ),
        LivePick(
            overall=3, round=1, name="Josh Allen", nfl_team="BUF", drafter="user02", mine=False
        ),
        LivePick(
            overall=4, round=2, name="Brock Bowers", nfl_team="LV", drafter="user02", mine=False
        ),
        LivePick(
            overall=5,
            round=2,
            name="Travis Etienne Jr.",
            nfl_team="JAX",
            drafter="user01",
            mine=False,
        ),
    ]


def test_parse_draft_status_matches_the_username_ignoring_case() -> None:
    draft = draftkings.parse_draft_status(
        load_fixture("draftkings_draft_status.json"), "Fixture-Me"
    )

    assert [pick.overall for pick in draft.picks if pick.mine] == [1]


def test_parse_draft_status_marks_nothing_mine_without_a_username() -> None:
    draft = draftkings.parse_draft_status(load_fixture("draftkings_draft_status.json"), None)

    assert not any(pick.mine for pick in draft.picks)


def test_parse_draft_status_leaves_unknown_teams_and_deadlines_blank() -> None:
    status = json.loads(load_fixture("draftkings_draft_status.json"))
    status["nextPickDeadline"] = None
    status["draftBoard"][0]["playerId"] = 500000007

    draft = draftkings.parse_draft_status(json.dumps(status), "fixture-me")

    assert draft.next_pick_deadline is None
    assert (draft.picks[0].name, draft.picks[0].nfl_team) == ("Free Agent", "")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda status: status.pop("draftBoard"), id="no board"),
        pytest.param(
            lambda status: status["draftBoard"][0].update(playerId=1), id="unknown player"
        ),
        pytest.param(lambda status: status["users"].clear(), id="unknown drafter"),
    ],
)
def test_parse_draft_status_rejects_unexpected_response(
    change: Callable[[dict[str, Any]], object],
) -> None:
    status = json.loads(load_fixture("draftkings_draft_status.json"))
    change(status)

    with pytest.raises(DraftKingsResponseError, match="draft status"):
        draftkings.parse_draft_status(json.dumps(status), "fixture-me")


def test_parse_draft_status_lists_my_picks_still_to_come() -> None:
    draft = draftkings.parse_draft_status(
        load_fixture("draftkings_draft_status.json"), "fixture-me"
    )

    assert draft.my_upcoming_picks == [6, 7]


def test_parse_draft_status_has_no_upcoming_picks_without_a_username() -> None:
    draft = draftkings.parse_draft_status(load_fixture("draftkings_draft_status.json"), None)

    assert draft.my_upcoming_picks == []


def test_parse_draft_ownership_maps_each_drafted_player_to_his_draft_percentage() -> None:
    ownership = draftkings.parse_draft_ownership(load_fixture("draftkings_draft_status.json"))

    assert ownership["Christian McCaffrey"] == 100
    assert ownership["Brock Bowers"] == 90
    assert ownership["Free Agent"] == 0
    assert len(ownership) == 7


def test_parse_draft_ownership_skips_players_without_a_percentage() -> None:
    status = json.loads(load_fixture("draftkings_draft_status.json"))
    del status["playerPool"]["draftablePlayers"][0]["draftPercentage"]

    ownership = draftkings.parse_draft_ownership(json.dumps(status))

    assert "Christian McCaffrey" not in ownership


@pytest.mark.anyio
async def test_fetch_entry_roster_asks_for_the_entry_with_its_roster() -> None:
    body = load_fixture("draftkings_entry_roster.json")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == (
            "https://api.draftkings.com/scores/v2/entries/900003/200000201?format=json&embed=roster"
        )
        return httpx.Response(200, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await draftkings.fetch_entry_roster(client, 900003, "200000201") == body


def test_parse_entry_roster_reads_each_player_and_his_share_of_the_contest() -> None:
    roster = draftkings.parse_entry_roster(load_fixture("draftkings_entry_roster.json"))

    assert roster == draftkings.EntryRoster(
        contest_key="100000201",
        entry_key="200000201",
        players=[
            draftkings.RosterPlayer(name="Jahmyr Gibbs", percent_drafted=33.33),
            draftkings.RosterPlayer(name="Luther Burden III", percent_drafted=16.67),
            draftkings.RosterPlayer(name="Najee Harris", percent_drafted=8.33),
        ],
    )


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "{}",
        '{"entries": []}',
        '{"entries": [{"contestKey": 1, "entryKey": 2, "roster": {"scorecards": []}}]}',
        '{"entries": [{"contestKey": 1, "entryKey": 2, "roster": {"scorecards": [{}]}}]}',
    ],
)
def test_parse_entry_roster_rejects_unexpected_response(text: str) -> None:
    with pytest.raises(DraftKingsResponseError):
        draftkings.parse_entry_roster(text)
