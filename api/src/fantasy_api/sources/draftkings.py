"""Fetch and parse best-ball standings and live drafts from the DraftKings API."""

import asyncio
import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from pydantic import SecretStr

from fantasy_api.best_ball.models import (
    EnteredContest,
    Leaderboard,
    LeaderboardEntry,
    LiveDraft,
    LivePick,
    UpcomingContest,
)

_LEADERBOARD_URL = "https://api.draftkings.com/scores/v1/megacontests/{contest_id}/leaderboard"
_MY_CONTESTS_URL = "https://www.draftkings.com/mycontests"
_DRAFT_STATUS_URL = (
    "https://api.draftkings.com/drafts/v1/{contest_key}/entries/{entry_key}/draftStatus"
)
_USER_CONTESTS_URL = "https://api.draftkings.com/contests/v1/users/{username}"
_LEAGUE_WEEKS_URL = (
    "https://api.draftkings.com/scores/v1/contest/entered/{user_key}/megacontest/{league_id}"
)
_WEEKLY_LEADERBOARD_URL = "https://api.draftkings.com/scores/v1/leaderboards/{contest_id}"
_ENTRY_ROSTER_URL = "https://api.draftkings.com/scores/v2/entries/{draft_group_id}/{entry_key}"
_LIVE_CONTESTS_KEY = re.compile(r"\blive:\s*")
_UPCOMING_CONTESTS_KEY = re.compile(r"\bupcoming:\s*")
_TIMEOUT_SECONDS = 20

# DraftKings' NFL team IDs, as the old app recorded them, in the API's abbreviations.
_TEAM_IDS = {
    323: "ATL",
    324: "BUF",
    325: "HOU",
    326: "CHI",
    327: "CIN",
    329: "CLE",
    331: "DAL",
    332: "DEN",
    334: "DET",
    335: "GB",
    336: "TEN",
    338: "IND",
    339: "KC",
    341: "LV",
    343: "LAR",
    345: "MIA",
    347: "MIN",
    348: "NE",
    350: "NO",
    351: "NYG",
    352: "NYJ",
    354: "PHI",
    355: "ARI",
    356: "PIT",
    357: "LAC",
    359: "SF",
    361: "SEA",
    362: "TB",
    363: "WAS",
    364: "CAR",
    365: "JAX",
    366: "BAL",
}


class DraftKingsError(Exception):
    """Base error for the DraftKings source."""


class DraftKingsResponseError(DraftKingsError):
    """The response doesn't contain usable standings."""


class DraftKingsAuthError(DraftKingsError):
    """DraftKings rejected the session cookie; a fresh one is needed in .env."""


def draftkings_client(cookie: SecretStr) -> httpx.AsyncClient:
    """Create an HTTP client that sends the DraftKings session cookie on every request."""

    return httpx.AsyncClient(
        headers={"Cookie": cookie.get_secret_value()},
        timeout=_TIMEOUT_SECONDS,
    )


async def fetch_live_contests(client: httpx.AsyncClient) -> str:
    """Download the My Contests page, which embeds the live contests in an inline script."""

    return await _get(client, _MY_CONTESTS_URL)


async def fetch_leaderboard(client: httpx.AsyncClient, contest_id: str) -> str:
    """Download one megacontest's leaderboard as JSON text."""

    url = _LEADERBOARD_URL.format(contest_id=contest_id)
    return await _get(client, url, params={"format": "json", "embed": "leaderboard"})


async def fetch_draft_status(client: httpx.AsyncClient, contest_key: str, entry_key: str) -> str:
    """Download a snake draft's board, users and player pool as JSON text."""

    url = _DRAFT_STATUS_URL.format(contest_key=contest_key, entry_key=entry_key)
    return await _get(client, url, params={"format": "json"})


async def fetch_entered_contests(client: httpx.AsyncClient, username: str) -> str:
    """Download the contests a user has entered, which hold the entry key each draft needs."""

    url = _USER_CONTESTS_URL.format(username=username)
    return await _get(client, url, params={"format": "json"})


async def fetch_league_weeks(client: httpx.AsyncClient, user_key: str, league_id: str) -> str:
    """Download a league's weekly contests: every week in the format and the ones already final."""

    url = _LEAGUE_WEEKS_URL.format(user_key=user_key, league_id=league_id)
    return await _get(client, url, params={"format": "json"})


async def fetch_weekly_leaderboard(client: httpx.AsyncClient, weekly_contest_id: str) -> str:
    """Download one week's leaderboard for a league as JSON text."""

    url = _WEEKLY_LEADERBOARD_URL.format(contest_id=weekly_contest_id)
    return await _get(client, url, params={"format": "json", "embed": "leaderboard"})


async def fetch_entry_roster(client: httpx.AsyncClient, draft_group_id: int, entry_key: str) -> str:
    """Download one entry's roster, with each player's share of the teams in its contest."""

    url = _ENTRY_ROSTER_URL.format(draft_group_id=draft_group_id, entry_key=entry_key)
    return await _get(client, url, params={"format": "json", "embed": "roster"})


@dataclass(frozen=True)
class RosterPlayer:
    name: str
    percent_drafted: float  # share of the teams in the entry's contest with him, in percent


@dataclass(frozen=True)
class EntryRoster:
    contest_key: str
    entry_key: str
    players: list[RosterPlayer]


@dataclass(frozen=True)
class WeeklyScore:
    week_number: int | None
    entry_key: str
    username: str
    points: float
    rank: int | None


@dataclass(frozen=True)
class FetchedLeaderboards:
    leaderboards: list[Leaderboard]
    failed: dict[str, str]  # contest ID -> why it couldn't be fetched or parsed


async def fetch_leaderboards(
    client: httpx.AsyncClient, contest_ids: Sequence[str], *, max_concurrent: int
) -> FetchedLeaderboards:
    """Fetch and parse many leaderboards at once, keeping the rest when one contest fails.

    A rejected cookie stops everything, since every remaining request would fail the same way.
    """

    request_slots = asyncio.Semaphore(max_concurrent)
    cookie_rejected = asyncio.Event()
    leaderboards: dict[str, Leaderboard] = {}
    failed: dict[str, str] = {}

    async def fetch_one(contest_id: str) -> None:
        async with request_slots:
            if cookie_rejected.is_set():
                return
            try:
                text = await fetch_leaderboard(client, contest_id)
                leaderboards[contest_id] = parse_leaderboard(text)
            except DraftKingsAuthError:
                cookie_rejected.set()
                raise
            except DraftKingsResponseError as err:
                failed[contest_id] = str(err)

    try:
        async with asyncio.TaskGroup() as tasks:
            for contest_id in contest_ids:
                tasks.create_task(fetch_one(contest_id))
    except* DraftKingsAuthError as rejected:
        raise rejected.exceptions[0] from None

    return FetchedLeaderboards(
        leaderboards=[leaderboards[id_] for id_ in contest_ids if id_ in leaderboards],
        failed={id_: failed[id_] for id_ in contest_ids if id_ in failed},
    )


async def _get(client: httpx.AsyncClient, url: str, params: Mapping[str, str] | None = None) -> str:
    try:
        response = await client.get(url, params=params)
    except httpx.HTTPError as err:
        raise DraftKingsResponseError(f"could not reach DraftKings: {type(err).__name__}") from err

    if response.status_code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
        raise DraftKingsAuthError(
            f"DraftKings rejected the session cookie (HTTP {response.status_code})"
        )

    if not response.is_success:
        raise DraftKingsResponseError(f"DraftKings returned HTTP {response.status_code}")

    return response.text


def parse_leaderboard(text: str) -> Leaderboard:
    """Read a megacontest leaderboard response into entries in rank order."""

    try:
        rows = json.loads(text)["Leaderboard"]

        if not rows:
            raise DraftKingsResponseError("leaderboard has no entries")

        return Leaderboard(
            contest_id=rows[0]["MegaContestKey"],
            entries=[_parse_entry(row) for row in rows],
        )
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"response is not a leaderboard ({type(err).__name__})"
        ) from err


def parse_live_contest_list(html: str) -> list[dict[str, Any]]:
    """Every live contest embedded in the My Contests page, as DraftKings lists them."""

    return _contest_list(html, _LIVE_CONTESTS_KEY, "live")


def parse_upcoming_contests(html: str) -> dict[str, UpcomingContest]:
    """The name and buy-in of each contest on the My Contests page that hasn't started,
    keyed by contest key. Drafts stay here until their contest's games begin."""

    contests = _contest_list(html, _UPCOMING_CONTESTS_KEY, "upcoming")
    try:
        return {
            str(contest["ContestId"]): UpcomingContest(
                name=contest["ContestName"], entry_fee=contest["BuyInAmount"]
            )
            for contest in contests
        }
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"could not read the upcoming contests ({type(err).__name__})"
        ) from err


def _contest_list(html: str, key: re.Pattern[str], label: str) -> list[dict[str, Any]]:
    script_start = html.find("var contests")
    if script_start == -1:
        raise DraftKingsAuthError(
            "no contests on the My Contests page; the session cookie has probably expired"
        )

    found = key.search(html, script_start)
    if found is None:
        raise DraftKingsResponseError(f"could not read the {label} contests (no {label} list)")

    try:
        contests, _ = json.JSONDecoder().raw_decode(html, found.end())
    except ValueError as err:
        raise DraftKingsResponseError(
            f"could not read the {label} contests ({type(err).__name__})"
        ) from err
    if not isinstance(contests, list):
        raise DraftKingsResponseError(f"could not read the {label} contests (not a list)")
    return contests


def parse_live_contests(html: str, draft_group_ids: Collection[int]) -> list[str]:
    """Read the IDs of the best-ball leagues embedded in the My Contests page, each listed once."""

    contests = parse_live_contest_list(html)
    try:
        league_ids = [
            str(contest["MegaContestId"])
            for contest in contests
            if contest["DraftGroupId"] in draft_group_ids
        ]
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"could not read the live contests ({type(err).__name__})"
        ) from err

    return list(dict.fromkeys(league_ids))


def parse_weekly_leaderboard(text: str) -> list[WeeklyScore]:
    """Every team's score in one finalized week of a league."""

    try:
        rows = json.loads(text)["leaderBoard"]
        if not rows:
            raise DraftKingsResponseError("weekly leaderboard has no entries")
        return [
            WeeklyScore(
                week_number=row.get("weekNumber"),
                entry_key=str(row["entryKey"]),
                username=row["userName"],
                points=float(row["fantasyPoints"]),
                rank=row.get("rank"),
            )
            for row in rows
        ]
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"response is not a weekly leaderboard ({type(err).__name__})"
        ) from err


def parse_entry_roster(text: str) -> EntryRoster:
    """Read one entry's players; usernames in the response are left behind."""

    try:
        [entry] = json.loads(text)["entries"]
        players = [
            RosterPlayer(name=card["displayName"], percent_drafted=float(card["percentDrafted"]))
            for card in entry["roster"]["scorecards"]
        ]
        if not players:
            raise DraftKingsResponseError("entry has no players")
        return EntryRoster(
            contest_key=str(entry["contestKey"]),
            entry_key=str(entry["entryKey"]),
            players=players,
        )
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"response is not an entry roster ({type(err).__name__})"
        ) from err


def parse_entered_contests(text: str) -> list[EnteredContest]:
    """Every contest the user has entered, with their entry key in it, in DraftKings' order."""

    try:
        contests = json.loads(text)["userProfile"]["enteredContests"]
        return [
            EnteredContest(
                contest_key=str(contest["contestKey"]),
                entry_key=str(contest["entryKey"]),
                draft_group_id=contest["draftGroupId"],
            )
            for contest in contests
        ]
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"response is not a list of entered contests ({type(err).__name__})"
        ) from err


def parse_draft_status(text: str, username: str | None) -> LiveDraft:
    """Read the picks made so far in a snake draft, marking the ones `username` made."""

    try:
        status = json.loads(text)
        players = {
            player["playerId"]: player for player in status["playerPool"]["draftablePlayers"]
        }
        drafters = {user["userKey"]: user["displayName"] for user in status["users"]}
        made = [
            selection for selection in status["draftBoard"] if selection.get("playerId") is not None
        ]
        picks = [_parse_pick(selection, players, drafters, username) for selection in made]
        upcoming = sorted(
            selection["overallSelectionNumber"]
            for selection in status["draftBoard"]
            if selection.get("playerId") is None
            and _is_me(drafters[selection["userKey"]], username)
        )
        return LiveDraft(
            state=status["draftLifecycleState"],
            next_pick_deadline=_parse_deadline(status.get("nextPickDeadline")),
            picks=sorted(picks, key=lambda pick: pick.overall),
            my_upcoming_picks=upcoming,
        )
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"response is not a draft status ({type(err).__name__})"
        ) from err


def parse_draft_ownership(text: str) -> dict[str, float]:
    """Each player's draftPercentage by display name; players without one are left out."""

    try:
        players = json.loads(text)["playerPool"]["draftablePlayers"]
        return {
            player["displayName"]: float(player["draftPercentage"])
            for player in players
            if player.get("draftPercentage") is not None
        }
    except (ValueError, TypeError, KeyError) as err:
        raise DraftKingsResponseError(
            f"response is not a draft status ({type(err).__name__})"
        ) from err


def _parse_pick(
    selection: Mapping[str, Any],
    players: Mapping[int, Mapping[str, Any]],
    drafters: Mapping[str, str],
    username: str | None,
) -> LivePick:
    player = players[selection["playerId"]]
    drafter = drafters[selection["userKey"]]
    return LivePick(
        overall=selection["overallSelectionNumber"],
        round=selection["roundNumber"],
        name=player["displayName"],
        nfl_team=_TEAM_IDS.get(player.get("teamId", 0), ""),
        drafter=drafter,
        mine=_is_me(drafter, username),
    )


def _is_me(drafter: str, username: str | None) -> bool:
    return username is not None and drafter.casefold() == username.casefold()


def _parse_deadline(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _parse_entry(row: Mapping[str, Any]) -> LeaderboardEntry:
    return LeaderboardEntry(
        rank=row["Rank"],
        username=row["UserName"],
        points=row["FantasyPoints"],
    )
