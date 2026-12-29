# Design decisions

## Fresh repo instead of rewriting history
**Decision:** Started a new repo rather than scrubbing the old fantasyhistory history.
**Why:** The old repo was never made to be public so it had credentials in its history and 4 commits; a clean start was simpler and safer than git filter-repo.
**Tradeoff:** Lost the old commit history (kept locally as an archive).

## FastAPI for the backend
**Decision:** Build the API with FastAPI rather than Django.
**Why:** Deliberately chosen to contrast with my Django experience: async-first, type-driven validation and OpenAPI out of the box. The API mostly aggregates external sources, so Django's admin and auth aren't needed.
**Tradeoff:** No batteries included; ORM, migrations and auth are choices I have to make and wire up myself.

## uv and src layout
**Decision:** Manage the Python version, venv, dependencies and lockfile with uv; package code lives in `src/fantasy_api`.
**Why:** One fast tool with a committed lockfile. The src layout means tests import the installed package, not whatever happens to be on the working directory path.
**Tradeoff:** uv is newer and less universal than pip/Poetry; contributors need it installed.

## Settings: optional secrets, unset means disabled
**Decision:** Config via pydantic-settings; every credential is `SecretStr | None`, and a source with unset credentials is disabled rather than an error.
**Why:** Secrets are masked in repr, logs and JSON dumps. The app, tests and demo run with no credentials at all.
**Tradeoff:** A misconfigured source fails quietly (it just disappears) instead of failing at startup. Plan: log which sources are enabled at startup.

## App factory with no module-level app
**Decision:** `create_app(settings)` is the only entry point; there is no module-level `app`.
**Why:** Importing `fantasy_api.main` reads no config, so tests (which inject `Settings(_env_file=None)`) never touch the real `.env`, and future startup work (DB pools, HTTP clients) only runs when an app is actually built.
**Tradeoff:** `fastapi dev` (fastapi-cli 0.0.32) can't load factories, so the dev server runs via `uvicorn fantasy_api.main:create_app --factory --reload`.

## Postgres replaces Firebase (planned, Phase 6)
**Decision:** Store league history in Postgres instead of Firebase.
**Why:** Removes the Firebase service-account key entirely, history queries are relational, and Postgres fits the Docker Compose / Kubernetes roadmap.
**Tradeoff:** I own the schema, migrations and hosting. Once Firebase is gone, revoke the old key in GCP.

## DraftKings and Underdog are optional
**Decision:** The DraftKings and Underdog adapters use my session credentials, are off by default, and tests and the demo use sanitized recorded fixtures.
**Why:** Session-cookie auth can't be shared or used in CI, and fixtures must not contain other users' data.
**Tradeoff:** Those adapters are only tested against recorded fixtures, which can drift from the live APIs.

## ADP history in the draft database
Each time the playoff sheet is read, a site's ADP list is saved to `DRAFT_DB` if it differs
from the last one saved. Whole lists are stored rather than changes, so "ADP on this date" is a
plain lookup and a player who drops off the list shows up. The cost is a few hundred to about
1,400 rows per new list. Dates are when a list was first read here, not when the site changed it.

Suggestions use the history two ways. The odds a player lasts to a later pick go by his ADP
carried 20% further along its last move, which is what 274 picks in five finished drafts showed
(0.23 ± 0.06). His score is also scaled by how far he moved over two weeks, with a small default
weight, because the history is too short to show that a two-week trend predicts anything. Moves
are measured no later than the draft's last pick, since ADPs past it are stand-ins.

`uv run backfill-adp` recovers partial lists from the suggestion log. It only adds lists older
than the first one saved, so it's safe to run again.

## The real playoff bracket replaces the simulated one
Until the regular season ends, seeds are simulated with the tiebreakers that usually decide
them. Once every regular-season game is final, the seeds come from ESPN's standings instead,
finished playoff games keep their winners, and listed games use their spreads. Replaying the
2025 season showed why: the simulated tiebreakers gave Denver the bye in 54% of runs and never
produced the real Wild Card games.

Ratings stay fit to the regular season. One playoff game says little about a team, and its
result already counts through the bracket. ESPN's playoff week 4 is the Pro Bowl, so it's
never requested, and Wild Card games that contradict the seeds are an error rather than a guess.

Draft history and suggestions reload the odds once they're 12 hours old, so an API left running
picks up results without a manual refresh.

## Playoff pods are scored from Sleeper's stats
Once the Wild Card round starts, Draft history scores each finished draft's pod with its site's
rules and lineup. ESPN supplies the games and clocks and Sleeper the stats, so nothing calls
DraftKings or Underdog. The cost is that a stat correction can put the page briefly out of step
with the site.

Each player keeps his points so far. The rest of his game is drawn from his usual distribution,
scaled by the share of the game left, so his mean shrinks with the clock and his spread with its
square root. Ruled-out players have nothing left, and neither does anyone without a stat by
halftime. Checked on 150 made-up pods from the 2025 Wild Card round: DraftKings rosters given
56% won 59% of the time, and those given 5% won 7%. The pods share one weekend of games, so
that's a sanity check rather than a proof.

The chance at your last pick is never saved once a round is under way, because it would already
include real points.

## Later playoff rounds are read by player, not by layout
After the Wild Card round, each roster that advances joins a new pod, and neither site had shown
one when this was built. The reader takes every player it knows from the pasted text in order and
starts a new roster each time one is full, so it doesn't depend on either page's layout. Your
roster is already known, and finding it whole shows the split is right.

The risk is a player who isn't on the ADP tab, since he'd shift the rosters after him. The paste
is refused when the count isn't a multiple of the roster size or a roster has the same player
twice, and unmatched names are always shown. The sheet's Aliases tab fixes a name that's only
spelled differently.

A later pod gets its odds once every game in the round is set, then uses the same scoring as
the Wild Card round. Usernames in the paste are never stored.
