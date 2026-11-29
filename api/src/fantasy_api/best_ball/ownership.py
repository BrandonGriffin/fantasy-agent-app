"""DraftKings' site-wide ownership of playoff players, as seen in the last draft loaded.

Each draft room's draftStatus response carries a draftPercentage for every player DraftKings
has seen drafted. It's undocumented; it reads as the share of all playoff rosters with the
player (a player taken in every 6-person pod sits near 1/6), so it's shown as "DK own %".
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class OwnershipSnapshot:
    contest_key: str
    fetched_at: datetime
    by_name: dict[str, float]  # DraftKings display name -> draftPercentage


class OwnershipStore:
    """Holds the most recent snapshot in memory; lost when the API restarts."""

    def __init__(self) -> None:
        self.latest: OwnershipSnapshot | None = None

    def record(self, snapshot: OwnershipSnapshot) -> None:
        self.latest = snapshot
