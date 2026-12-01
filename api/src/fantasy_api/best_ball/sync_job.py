"""Run the full league sync in the background, so the page can start it and check on it.

One sync at a time: starting while one is running just returns its status. The job lives in
the API process, so a restart forgets it; the data it already stored stays.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from fantasy_api.best_ball.league_sync import Log, SyncResult
from fantasy_api.sources.draftkings import DraftKingsAuthError

logger = logging.getLogger(__name__)

SyncState = Literal["idle", "running", "done", "failed"]
Runner = Callable[[Log], Awaitable[SyncResult]]


class SyncStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: SyncState
    started_at: datetime | None = None
    finished_at: datetime | None = None
    message: str | None = None  # the latest progress line, or why it failed
    leagues: int = 0
    weeks_added: int = 0
    odds_weeks_added: int = 0
    requests: int = 0
    failures: list[str] = []


class SyncJob:
    def __init__(self) -> None:
        self._status = SyncStatus(state="idle")
        self._task: asyncio.Task[None] | None = None

    @property
    def status(self) -> SyncStatus:
        return self._status

    def start(self, runner: Runner) -> SyncStatus:
        if self._status.state == "running":
            return self._status
        self._status = SyncStatus(
            state="running",
            started_at=datetime.now(UTC),
            message="Refreshing standings from DraftKings",
        )
        self._task = asyncio.create_task(self._run(runner))
        return self._status

    async def wait(self) -> None:
        if self._task is not None:
            await self._task

    def _progress(self, line: str) -> None:
        self._status = self._status.model_copy(update={"message": line.strip()})

    async def _run(self, runner: Runner) -> None:
        try:
            result = await runner(self._progress)
        except DraftKingsAuthError as err:
            self._finish(
                "failed",
                f"{err}. Nothing was replaced; copy a fresh cookie into DRAFTKINGS_COOKIE.",
            )
        except Exception as err:
            logger.exception("league sync failed")
            self._finish("failed", f"The sync stopped: {err}")
        else:
            self._status = self._status.model_copy(
                update={
                    "state": "done",
                    "finished_at": datetime.now(UTC),
                    "message": (
                        f"{result.weeks_added} new weeks stored across {result.leagues} leagues"
                    ),
                    "leagues": result.leagues,
                    "weeks_added": result.weeks_added,
                    "odds_weeks_added": result.odds_weeks_added,
                    "requests": result.requests,
                    "failures": list(result.failures),
                }
            )

    def _finish(self, state: SyncState, message: str) -> None:
        self._status = self._status.model_copy(
            update={"state": state, "finished_at": datetime.now(UTC), "message": message}
        )
