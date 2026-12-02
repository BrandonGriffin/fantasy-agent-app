"""How likely a player is to still be on the board at a later pick.

A player's draft slot is taken as normal around his ADP, with a spread that widens later in
the draft: base + per_pick * ADP picks. The spread is fit to your finished drafts by
comparing where each player went with his ADP; with fewer than MIN_PICKS picks to go on, the
defaults (fit to five DraftKings playoff drafts in December 2026) are used.

The odds he's there at a later pick are the odds he lasts past it, given that he has lasted
to the current pick.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import NormalDist

MIN_PICKS = 200
_STANDARD = NormalDist()
_SD_FROM_MEAN_GAP = math.sqrt(math.pi / 2)  # a normal's sd over its mean absolute deviation
_MIN_BASE = 0.5


@dataclass(frozen=True)
class AdpSpread:
    base: float  # picks of spread for a player with an ADP of 0
    per_pick: float  # added for each pick of ADP
    picks: int  # picks the spread was fit to; 0 for the defaults

    def sd(self, adp: float) -> float:
        return self.base + self.per_pick * adp


DEFAULT_SPREAD = AdpSpread(base=1.5, per_pick=0.12, picks=0)


def fit_spread(picks: Iterable[tuple[float, int]]) -> AdpSpread:
    """The spread fit to (ADP, overall pick) pairs, or the defaults with too few of them.

    A least-squares line through each pick's distance from its ADP, scaled from a mean
    distance to a standard deviation.
    """
    pairs = [(adp, overall) for adp, overall in picks if adp > 0]
    if len(pairs) < MIN_PICKS:
        return DEFAULT_SPREAD
    xs = [adp for adp, _ in pairs]
    ys = [abs(overall - adp) * _SD_FROM_MEAN_GAP for adp, overall in pairs]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    spread_x = sum((x - mean_x) ** 2 for x in xs)
    slope = (
        sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / spread_x
        if spread_x > 0
        else 0.0
    )
    slope = max(slope, 0.0)
    base = max(mean_y - slope * mean_x, _MIN_BASE)
    return AdpSpread(base=base, per_pick=slope, picks=len(pairs))


def availability(
    adp: float | None, current_pick: int, later_pick: int, spread: AdpSpread = DEFAULT_SPREAD
) -> float:
    """The odds a player still on the board at current_pick is there at later_pick.

    Players without an ADP are taken to last.
    """
    if adp is None or adp <= 0 or later_pick <= current_pick:
        return 1.0
    sd = spread.sd(adp)
    lasts_to_now = _STANDARD.cdf((adp - current_pick + 0.5) / sd)
    lasts_to_later = _STANDARD.cdf((adp - later_pick + 0.5) / sd)
    if lasts_to_now <= 0:
        return 0.0
    return min(1.0, lasts_to_later / lasts_to_now)
