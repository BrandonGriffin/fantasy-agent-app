"""`uv run round-ownership`: fetch my playoff-round rosters, then compare my shares with my pods.

Only entries never stored are fetched, so after the first run each run costs one My Contests
request. `--opponents` also fetches every opponent's roster in my pods, using the entry keys in
the pod leaderboards the league sync stored: one request per opponent the first time.
`--no-fetch` skips DraftKings entirely and reports from the stored rosters.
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
    sync_opponent_rosters,
    sync_round_rosters,
)
from fantasy_api.config import Settings
from fantasy_api.sources import draftkings


def missing_settings(settings: Settings, *, fetch: bool, opponents: bool = False) -> list[str]:
    needed: dict[str, object] = {"BEST_BALL_DB": settings.best_ball_db}
    if fetch:
        needed["DRAFTKINGS_COOKIE"] = settings.draftkings_cookie
        needed["DRAFTKINGS_ROUND_DRAFT_GROUPS"] = settings.draftkings_round_draft_groups or None
    if fetch and opponents:
        needed["DRAFTKINGS_USERNAME"] = settings.draftkings_username
    return [name for name, value in needed.items() if value is None]


async def fetch(settings: Settings, *, opponents: bool) -> list[tuple[str, RoundSyncResult]]:
    assert settings.best_ball_db and settings.draftkings_cookie
    results: list[tuple[str, RoundSyncResult]] = []
    async with draftkings.draftkings_client(settings.draftkings_cookie) as client:
        results.append(
            (
                "my entries",
                await sync_round_rosters(
                    settings.best_ball_db,
                    client,
                    settings.draftkings_round_draft_groups,
                    max_concurrent=settings.draftkings_max_concurrent_requests,
                ),
            )
        )
        if opponents:
            assert settings.draftkings_username
            results.append(
                (
                    "opponent entries",
                    await sync_opponent_rosters(
                        settings.best_ball_db,
                        client,
                        settings.draftkings_round_draft_groups,
                        settings.draftkings_username,
                        max_concurrent=settings.draftkings_max_concurrent_requests,
                    ),
                )
            )
    return results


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
    parser.add_argument(
        "--opponents", action="store_true", help="also fetch every opponent's roster in my pods"
    )
    args = parser.parse_args(argv)
    settings = settings or Settings()

    missing = missing_settings(settings, fetch=not args.no_fetch, opponents=args.opponents)
    if missing:
        print(f"Can't run yet: set {', '.join(missing)} in api/.env", file=sys.stderr)
        return 2
    assert settings.best_ball_db

    failures: list[str] = []
    if not args.no_fetch:
        try:
            results = asyncio.run(fetch(settings, opponents=args.opponents))
        except draftkings.DraftKingsAuthError as err:
            print(f"{err}. Copy a fresh cookie into DRAFTKINGS_COOKIE.", file=sys.stderr)
            return 1
        for label, result in results:
            failures.extend(result.failures)
            print(
                f"{result.entries} {label}: {result.already_stored} already stored,"
                f" {result.fetched} fetched, {len(result.failures)} failed"
            )
    else:
        league_store.create_schema(settings.best_ball_db)

    rows = league_store.round_rosters(settings.best_ball_db, args.round)
    players = ownership(rows)
    entries = len({row.contest_id for row in rows})
    opponents = sum({row.contest_id: row.entrants - 1 for row in rows}.values())
    print(f"round {args.round}: {entries} of my teams, {opponents} opponents in their pods")
    stored_opponents = len(
        {row.entry_key for row in league_store.opponent_rosters(settings.best_ball_db, args.round)}
    )
    print(f"{stored_opponents} opponent rosters stored")
    if players:
        print("\n".join(table("\nOverweight vs my pods", players[: args.top])))
        print("\n".join(table("\nUnderweight vs my pods", players[::-1][: args.top])))
    for failure in failures:
        print(f"  {failure}", file=sys.stderr)
    return 1 if failures else 0


def run() -> None:
    sys.exit(main())
