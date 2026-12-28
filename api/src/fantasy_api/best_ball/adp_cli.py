"""`uv run backfill-adp`: recover past ADP lists from the suggestion log into the ADP history.

Each logged request kept the ADP of the players it suggested, so the lists are partial. Only
lists older than the first one saved are added, so running it again changes nothing.
"""

import sys

from fantasy_api.best_ball.adp_history import lists_from_logs, recoverable
from fantasy_api.best_ball.draft_store import SqliteDraftStore
from fantasy_api.best_ball.models import Platform
from fantasy_api.config import Settings


def main(settings: Settings | None = None) -> int:
    settings = settings or Settings()
    if settings.draft_db is None:
        print("Can't run yet: set DRAFT_DB in api/.env", file=sys.stderr)
        return 2
    store = SqliteDraftStore(settings.draft_db)
    logs = store.suggestion_logs()
    for platform in (Platform.DRAFTKINGS, Platform.UNDERDOG):
        found = lists_from_logs(
            platform, [log.response for log in logs if log.platform == platform]
        )
        added = recoverable(found, store.adp_lists(platform))
        for old in added:
            store.save_adp_list(old)
        print(f"{platform}: {len(added)} past ADP lists added")
        for old in added:
            print(f"  {old.taken_at:%Y-%m-%d}: {len(old.prices)} players")
    return 0


def run() -> None:
    sys.exit(main())
