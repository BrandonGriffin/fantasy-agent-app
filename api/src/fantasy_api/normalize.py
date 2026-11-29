import re

_NON_ALPHANUMERIC = re.compile(r"[^a-z0-9]")
_SUFFIX = re.compile(r"\s+(?:jr|sr|ii|iii|iv|v)\.?$")
_TEAM_ALIASES = {"JAC": "JAX", "WSH": "WAS", "LA": "LAR"}


def player_name(name: str) -> str:
    return _NON_ALPHANUMERIC.sub("", _SUFFIX.sub("", name.strip().lower()))


def nfl_team(abbreviation: str) -> str:
    """The API's abbreviation for a team, from any site's ("JAC" -> "JAX")."""
    team = abbreviation.strip().upper()
    return _TEAM_ALIASES.get(team, team)
