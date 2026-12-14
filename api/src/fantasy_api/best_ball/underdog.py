"""Underdog responses the user copied out of their own browser and pasted into the app.

The app never calls Underdog: UD rejects replayed sessions, so the only safe source is what the
user's browser already loaded. Three response bodies are understood: a slate's tournament rounds,
a round's drafts list (one row per team of mine), and a single draft (the whole pod). Anything
about other users beyond their place and points is dropped here, before it is stored.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

ADVANCEMENT = re.compile(r"Round Advancement:\s*(\d+)\s*/\s*(\d+)")
ADVANCING_TEXT = "Adv."
VALUE_START = re.compile(r"[{\[]")


@dataclass(frozen=True)
class Round:
    round_id: str
    tournament_id: str
    tournament: str
    round_title: str
    status: str
    entry_style_id: str | None
    advancing_spots: int | None
    entries: int
    payouts: float


@dataclass(frozen=True)
class Team:
    draft_id: str
    entry_id: str
    entry_style_id: str | None
    title: str
    draft_type: str | None
    drafted_at: datetime | None
    place: int | None
    points: float | None
    payout: float
    advancing: bool


@dataclass(frozen=True)
class PodEntry:
    entry_id: str
    place: int | None
    points: float | None
    advancing: bool


@dataclass(frozen=True)
class Pod:
    draft_id: str
    entry_style_id: str | None
    entries: list[PodEntry]


@dataclass(frozen=True)
class Capture:
    rounds: list[Round]
    teams: list[Team]
    pods: list[Pod]
    unrecognized: int


def parse_capture(text: str) -> Capture:
    """Every response body in the pasted text, which may hold several pasted one after another."""
    rounds: list[Round] = []
    teams: list[Team] = []
    pods: list[Pod] = []
    unrecognized = 0
    for body in json_bodies(text):
        if isinstance(body, dict) and isinstance(body.get("tournament_rounds"), list):
            rounds.extend(_round(row) for row in body["tournament_rounds"])
        elif isinstance(body, dict) and isinstance(body.get("drafts"), list):
            teams.extend(_team(row) for row in body["drafts"] if row.get("user_draft_entry_id"))
        elif isinstance(body, dict) and isinstance(body.get("draft"), dict):
            pods.append(_pod(body["draft"]))
        else:
            unrecognized += 1
    return Capture(rounds=rounds, teams=teams, pods=pods, unrecognized=unrecognized)


def json_bodies(text: str) -> list[Any]:
    decoder = json.JSONDecoder()
    bodies: list[Any] = []
    index = 0
    while True:
        start = _next_value(text, index)
        if start is None:
            return bodies
        try:
            body, index = decoder.raw_decode(text, start)
        except json.JSONDecodeError as err:
            message = f"Couldn't read the pasted text as JSON near character {err.pos}"
            raise ValueError(message) from err
        bodies.append(body)


def _next_value(text: str, index: int) -> int | None:
    match = VALUE_START.search(text, index)
    return match.start() if match else None


def _round(row: dict[str, Any]) -> Round:
    tournament = row.get("tournament") or {}
    rule = ADVANCEMENT.search(tournament.get("additional_info") or "")
    return Round(
        round_id=row["id"],
        tournament_id=tournament.get("id", ""),
        tournament=tournament.get("title") or row.get("title") or "",
        round_title=row.get("title") or "",
        status=row.get("status") or "",
        entry_style_id=row.get("entry_style_id"),
        advancing_spots=int(rule.group(1)) if rule else None,
        entries=int(row.get("user_tournament_entry_count") or 0),
        payouts=_money(row.get("user_tournament_entry_payouts")),
    )


def _team(row: dict[str, Any]) -> Team:
    return Team(
        draft_id=row["id"],
        entry_id=row["user_draft_entry_id"],
        entry_style_id=row.get("entry_style_id"),
        title=row.get("title") or "",
        draft_type=row.get("draft_type"),
        drafted_at=_time(row.get("draft_at")),
        place=row.get("user_draft_entry_place"),
        points=_number(row.get("user_draft_entry_points")),
        payout=_money(row.get("user_draft_entry_payout")),
        advancing=row.get("user_draft_entry_payout_text") == ADVANCING_TEXT,
    )


def _pod(draft: dict[str, Any]) -> Pod:
    return Pod(
        draft_id=draft["id"],
        entry_style_id=draft.get("entry_style_id"),
        entries=[
            PodEntry(
                entry_id=entry["id"],
                place=entry.get("place"),
                points=_number(entry.get("points")),
                advancing=entry.get("payout_text") == ADVANCING_TEXT,
            )
            for entry in draft.get("draft_entries") or []
        ],
    )


def _number(value: Any) -> float | None:
    return None if value is None else float(value)


def _money(value: Any) -> float:
    return float(value or 0)


def _time(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def margin(my_place: int, my_points: float, pod: list[PodEntry], spots: int) -> float | None:
    """Points above the first team out when advancing, or below the last team in when not."""
    by_place = {entry.place: entry.points for entry in pod if entry.place is not None}
    other = by_place.get(spots + 1 if my_place <= spots else spots)
    return None if other is None else round(my_points - other, 2)
