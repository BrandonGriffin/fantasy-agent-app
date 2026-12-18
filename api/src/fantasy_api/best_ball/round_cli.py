"""`uv run round-ownership`: fetch my playoff-round rosters, then compare my shares with my pods.

Only entries never stored are fetched, so after the first run each run costs one My Contests
request. `--no-fetch` skips DraftKings entirely and reports from the stored rosters.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from fantasy_api.best_ball import league_store
from fantasy_api.best_ball.round_rosters import (
    PlayerOwnership,
    RoundSyncResult,
    ownership,
    sync_round_rosters,
)
from fantasy_api.config import Settings
from fantasy_api.sources import draftkings


def missing_settings(settings: Settings, *, fetch: bool) -> list[str]:
    needed: dict[str, object] = {"BEST_BALL_DB": settings.best_ball_db}
    if fetch:
        needed["DRAFTKINGS_COOKIE"] = settings.draftkings_cookie
        needed["DRAFTKINGS_ROUND_DRAFT_GROUPS"] = settings.draftkings_round_draft_groups or None
    return [name for name, value in needed.items() if value is None]


async def fetch(settings: Settings) -> RoundSyncResult:
    assert settings.best_ball_db and settings.draftkings_cookie
    async with draftkings.draftkings_client(settings.draftkings_cookie) as client:
        return await sync_round_rosters(
            settings.best_ball_db,
            client,
            settings.draftkings_round_draft_groups,
            max_concurrent=settings.draftkings_max_concurrent_requests,
        )


def table(title: str, players: Sequence[PlayerOwnership]) -> list[str]:
    lines = [title, f"{'player':<28}{'mine':>11}{'field':>14}{'edge':>8}"]
    for player in players:
        lines.append(
            f"{player.name:<28}"
            f"{player.my_teams:>4} {player.my_share:>6.1%}"
            f"{player.field_teams:>4}/{player.field_slots:<4}{player.field_share:>5.1%}"
            f"{player.edge:>+8.1%}"
        )
    return lines


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="round-ownership",
        description="Compare my playoff-round player shares with the rest of my pods.",
    )
    parser.add_argument("--round", type=int, default=2, help="playoff round to report (default 2)")
    parser.add_argument("--top", type=int, default=20, help="players per list (default 20)")
    parser.add_argument("--no-fetch", action="store_true", help="report from stored rosters only")
    args = parser.parse_args(argv)
    settings = settings or Settings()

    missing = missing_settings(settings, fetch=not args.no_fetch)
    if missing:
        print(f"Can't run yet: set {', '.join(missing)} in api/.env", file=sys.stderr)
        return 2
    assert settings.best_ball_db

    failures: list[str] = []
    if not args.no_fetch:
        try:
            result = asyncio.run(fetch(settings))
        except draftkings.DraftKingsAuthError as err:
            print(f"{err}. Copy a fresh cookie into DRAFTKINGS_COOKIE.", file=sys.stderr)
            return 1
        failures = result.failures
        print(
            f"{result.entries} entries: {result.already_stored} already stored,"
            f" {result.fetched} fetched, {len(failures)} failed"
        )
    else:
        league_store.create_schema(settings.best_ball_db)

    rows = league_store.round_rosters(settings.best_ball_db, args.round)
    players = ownership(rows)
    entries = len({row.contest_id for row in rows})
    opponents = sum({row.contest_id: row.entrants - 1 for row in rows}.values())
    print(f"round {args.round}: {entries} of my teams, {opponents} opponents in their pods")
    if players:
        print("\n".join(table("\nOverweight vs my pods", players[: args.top])))
        print("\n".join(table("\nUnderweight vs my pods", players[::-1][: args.top])))
    for failure in failures:
        print(f"  {failure}", file=sys.stderr)
    return 1 if failures else 0


def run() -> None:
    sys.exit(main())
