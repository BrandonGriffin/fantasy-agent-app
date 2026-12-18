"""Refresh the stored DraftKings standings, store new finalized weeks and simulate odds history.

A port of the old app's sync-weekly-scores.js. Run it once a week after Monday night's games:
the refresh re-reads every league's standings and weeks list, then only weeks that aren't stored
yet are fetched, one at a time with a pause, since finalized weeks never change. Odds are then
simulated for any stored week that has none, so the dashboard never has to.
"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from fantasy_api.best_ball import league_store
from fantasy_api.best_ball.advance_odds import (
    SIMULATIONS,
    WeeklyStats,
    simulate,
    team_inputs,
    weekly_stats,
)
from fantasy_api.sources import draftkings

PAUSE_SECONDS = 0.5
ADVANCING_SPOTS_BY_LEAGUE_SIZE = {6: 1, 12: 2}

Log = Callable[[str], None]


@dataclass
class SyncResult:
    leagues: int = 0
    requests: int = 0
    weeks_added: int = 0
    odds_weeks_added: int = 0
    failures: list[str] = field(default_factory=list)


def current_season(today: date) -> int:
    """NFL seasons run September to February, so January and February count as last year's."""
    return today.year - 1 if today.month < 3 else today.year


def best_ball_leagues(
    contests: Sequence[dict[str, Any]], draft_group_ids: Collection[int]
) -> list[dict[str, Any]]:
    leagues: dict[int, dict[str, Any]] = {}
    for contest in contests:
        if contest.get("DraftGroupId") in draft_group_ids:
            leagues[contest["ContestId"]] = contest
    return list(leagues.values())


class LeagueSync:
    def __init__(
        self,
        path: Path,
        client: httpx.AsyncClient,
        *,
        user_key: str,
        draft_group_ids: Collection[int],
        round_draft_groups: Collection[int] = (),
        max_concurrent: int = 4,
        pause_seconds: float = PAUSE_SECONDS,
        runs: int = SIMULATIONS,
        log: Log = print,
    ) -> None:
        self._path = path
        self._client = client
        self._user_key = user_key
        self._draft_groups = draft_group_ids
        self._round_groups = round_draft_groups
        self._max_concurrent = max_concurrent
        self._pause = pause_seconds
        self._runs = runs
        self._log = log
        self.result = SyncResult()

    async def run(self, season: int, *, refresh: bool = True) -> SyncResult:
        league_store.create_schema(self._path)
        if refresh:
            leagues = await self.refresh()
        else:
            leagues = best_ball_leagues(await self._stored_live_contests(), self._draft_groups)
            self._log("--no-refresh: using the stored DraftKings responses")
        self.result.leagues = len(leagues)
        self._log(f"syncing {len(leagues)} leagues for the {season} season")
        for contest in leagues:
            try:
                added = await self.sync_league(contest, season)
            except draftkings.DraftKingsAuthError:
                raise
            except draftkings.DraftKingsError as err:
                self.result.failures.append(f"league {contest['ContestId']}: {err}")
                self._log(f"  league {contest['ContestId']} failed: {err}")
                continue
            if added:
                self._log(f"  {contest['ContestName']} ({contest['ContestId']}): {added} new weeks")
        return self.result

    async def refresh(self) -> list[dict[str, Any]]:
        """Re-fetch the live contests, every best-ball league's standings and weeks, and
        the live leaderboard of every pod in a later round.

        A failed live contests read (usually an expired cookie) raises before anything is
        replaced, so the stored data stays as it was.
        """
        html = await self._fetch(draftkings.fetch_live_contests(self._client))
        contests = draftkings.parse_live_contest_list(html)
        league_store.save_responses(
            self._path, [(league_store.LIVE_CONTESTS_KEY, json.dumps(contests))], _now_ms()
        )
        leagues = best_ball_leagues(contests, self._draft_groups)
        pods = best_ball_leagues(contests, self._round_groups)
        slots = asyncio.Semaphore(self._max_concurrent)

        async def store(key: str, fetch: Callable[[], Awaitable[str]]) -> None:
            async with slots:
                try:
                    body = await self._fetch(fetch())
                except draftkings.DraftKingsAuthError:
                    raise
                except draftkings.DraftKingsError as err:
                    self.result.failures.append(f"{key}: {err}")
                    return
                league_store.save_responses(self._path, [(key, body)], _now_ms())

        try:
            async with asyncio.TaskGroup() as tasks:
                for contest in leagues:
                    league_id = int(contest["ContestId"])
                    tasks.create_task(
                        store(league_store.league_key(league_id), self._leaderboard(league_id))
                    )
                    tasks.create_task(
                        store(league_store.contests_key(league_id), self._weeks(league_id))
                    )
                for contest in pods:
                    pod_id = int(contest["ContestId"])
                    tasks.create_task(store(league_store.round_key(pod_id), self._pod(pod_id)))
        except* draftkings.DraftKingsAuthError as rejected:
            raise rejected.exceptions[0] from None
        self._log(
            f"refreshed {len(leagues)} leagues and {len(pods)} round pods:"
            f" {self.result.requests} DraftKings requests,"
            f" {len(self.result.failures)} failed"
        )
        return leagues

    async def sync_league(self, contest: dict[str, Any], season: int) -> int:
        league_id = int(contest["ContestId"])
        leaderboard = json.loads(
            await self._stored_or_fetch(
                league_store.league_key(league_id), self._leaderboard(league_id)
            )
        )
        if league_store.advancing_spots(self._path, league_id) is None:
            size = len(leaderboard.get("Leaderboard") or [])
            league_store.add_league(
                self._path,
                league_id,
                contest["ContestName"],
                season,
                size,
                ADVANCING_SPOTS_BY_LEAGUE_SIZE.get(size, 2),
            )
        weeks = json.loads(
            await self._stored_or_fetch(
                league_store.contests_key(league_id), self._weeks(league_id)
            )
        )
        finalized = sorted(
            weeks.get("FinalizedContestsEntries") or [], key=lambda entry: entry["ContestId"]
        )
        stored = league_store.stored_weeks(self._path, league_id)
        added = 0
        for index, entry in enumerate(finalized):
            weekly_id = int(entry["ContestId"])
            if weekly_id in stored:
                continue
            text = await self._fetch(
                draftkings.fetch_weekly_leaderboard(self._client, str(weekly_id))
            )
            await asyncio.sleep(self._pause)
            scores = draftkings.parse_weekly_leaderboard(text)
            league_store.add_week(
                self._path,
                league_id,
                weekly_id,
                [
                    (s.week_number or index + 1, s.entry_key, s.username, s.points, s.rank)
                    for s in scores
                ],
            )
            added += 1
        self.result.weeks_added += added
        total_weeks = len(weeks.get("Contests") or [])
        if total_weeks:
            spots = league_store.advancing_spots(self._path, league_id) or 2
            self.result.odds_weeks_added += await asyncio.to_thread(
                ensure_odds_history, self._path, league_id, season, total_weeks, spots, self._runs
            )
        return added

    def _leaderboard(self, league_id: int) -> Callable[[], Awaitable[str]]:
        return lambda: draftkings.fetch_leaderboard(self._client, str(league_id))

    def _pod(self, contest_id: int) -> Callable[[], Awaitable[str]]:
        return lambda: draftkings.fetch_weekly_leaderboard(self._client, str(contest_id))

    def _weeks(self, league_id: int) -> Callable[[], Awaitable[str]]:
        return lambda: draftkings.fetch_league_weeks(self._client, self._user_key, str(league_id))

    async def _stored_live_contests(self) -> list[dict[str, Any]]:
        body = await self._stored_or_fetch(
            league_store.LIVE_CONTESTS_KEY, self._fetch_live_contest_list
        )
        contests: list[dict[str, Any]] = json.loads(body)
        return contests

    async def _fetch_live_contest_list(self) -> str:
        html = await draftkings.fetch_live_contests(self._client)
        return json.dumps(draftkings.parse_live_contest_list(html))

    async def _stored_or_fetch(self, key: str, fetch: Callable[[], Awaitable[str]]) -> str:
        body = league_store.stored_response(self._path, key)
        if body is not None:
            return body
        body = await self._fetch(fetch())
        league_store.save_responses(self._path, [(key, body)], _now_ms())
        return body

    async def _fetch(self, request: Awaitable[str]) -> str:
        self.result.requests += 1
        return await request


def ensure_odds_history(
    path: Path, league_id: int, season: int, total_weeks: int, spots: int, runs: int = SIMULATIONS
) -> int:
    """Simulate the odds as they stood after each stored week that has none yet."""
    done = league_store.odds_weeks(path, league_id)
    added = 0
    for index, week in enumerate(league_store.synced_week_numbers(path, league_id)):
        if week in done:
            continue
        scores = league_store.scores_through_week(path, league_id, week)
        count, mean, variance = league_store.season_week_stats(path, season, week)
        if not scores or count == 0:
            continue
        stats: dict[str, WeeklyStats] = {
            user: stat for user, points in scores.items() if (stat := weekly_stats(points))
        }
        totals = {user: sum(points) for user, points in scores.items()}
        odds = simulate(
            team_inputs(totals, stats, WeeklyStats(weeks=count, mean=mean, variance=variance)),
            max(total_weeks - (index + 1), 0),
            spots,
            runs=runs,
            seed=league_id * 100 + week,
        )
        league_store.add_week_odds(path, league_id, week, odds)
        added += 1
    return added


def _now_ms() -> int:
    return int(time.time() * 1000)
