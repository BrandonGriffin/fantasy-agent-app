"""`uv run sync-leagues`: refresh the stored standings and store last week's scores.

Run it once a week, after Monday night's games are final. `--no-refresh` skips re-reading every
league and works from the stored responses; DraftKings is then only asked for weeks and leagues
that were never fetched.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import date

from fantasy_api.best_ball.league_sync import LeagueSync, Log, SyncResult, current_season
from fantasy_api.config import Settings
from fantasy_api.sources import draftkings


def missing_settings(settings: Settings) -> list[str]:
    needed = {
        "BEST_BALL_DB": settings.best_ball_db,
        "DRAFTKINGS_COOKIE": settings.draftkings_cookie,
        "DRAFTKINGS_USER_KEY": settings.draftkings_user_key,
        "DRAFTKINGS_DRAFT_GROUP_IDS": settings.draftkings_draft_group_ids or None,
    }
    return [name for name, value in needed.items() if value is None]


async def sync(settings: Settings, *, refresh: bool, today: date, log: Log = print) -> SyncResult:
    assert settings.best_ball_db and settings.draftkings_cookie and settings.draftkings_user_key
    async with draftkings.draftkings_client(settings.draftkings_cookie) as client:
        league_sync = LeagueSync(
            settings.best_ball_db,
            client,
            user_key=settings.draftkings_user_key.get_secret_value(),
            draft_group_ids=settings.draftkings_draft_group_ids,
            round_draft_groups=settings.draftkings_round_draft_groups.keys(),
            max_concurrent=settings.draftkings_max_concurrent_requests,
            log=log,
        )
        return await league_sync.run(current_season(today), refresh=refresh)


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sync-leagues",
        description="Refresh best-ball standings from DraftKings and store finished weeks.",
    )
    parser.add_argument(
        "--no-refresh",
        action="store_true",
        help="use the stored responses; only fetch weeks and leagues never fetched before",
    )
    args = parser.parse_args(argv)
    settings = settings or Settings()

    missing = missing_settings(settings)
    if missing:
        print(f"Can't sync yet: set {', '.join(missing)} in api/.env", file=sys.stderr)
        return 2
    try:
        result = asyncio.run(sync(settings, refresh=not args.no_refresh, today=date.today()))
    except draftkings.DraftKingsAuthError as err:
        print(
            f"{err}. Nothing was replaced; copy a fresh cookie into DRAFTKINGS_COOKIE.",
            file=sys.stderr,
        )
        return 1

    print(
        f"done: {result.leagues} leagues, {result.weeks_added} new weeks stored,"
        f" {result.odds_weeks_added} weeks of odds simulated,"
        f" {result.requests} DraftKings requests, {len(result.failures)} failed"
    )
    for failure in result.failures:
        print(f"  {failure}", file=sys.stderr)
    return 1 if result.failures else 0


def run() -> None:
    sys.exit(main())
