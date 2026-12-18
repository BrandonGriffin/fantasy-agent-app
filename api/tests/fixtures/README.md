# Test fixtures

## google_sheet_teams.csv

Six blocks cut from the best-ball sheet's published CSV (teams tab), in sheet order, in
Google's exact export format: 30 columns, CRLF line endings, minimal quoting.

| Block | Source block | Covers |
|---|---|---|
| 1 | 1 | Underdog, 20 picks; the only row with every column header |
| 2 | 6 | DraftKings, `$0.00` entry fee |
| 3 | 31 | Drafters, 20 picks |
| 4 | 218 | Underdog tournament, 18 picks |
| 5 | 398 | DraftKings with its draft URL pasted into Entry Fee (a real data-entry error) |
| 6 | 770 | Empty template block |

Sanitized before committing:
- League IDs and draft URLs replaced with fakes (`00000000-...-00000000000N` / `10000000N`).
- Pod Size, Contest URL, placements, Winnings, Roster Nickname, Co-manager(s), Tags and
  Notes blanked.
- Columns H onward (derived stats the parser doesn't read) blanked.

Kept as-is: labels, platform, league type and name, entry fee, draft speed, date, draft
position, and picks (round, overall, player, slot, NFL team), which are public draft data.

Never commit an unsanitized export: the live sheet has personal notes, winnings and real
contest entry IDs.

## google_sheet_playoff_rosters.csv

Three blocks in the layout of the playoff sheet's Rosters tab: 30 columns, CRLF line endings.
Built from cell values read through the Sheets API (the 2025 playoff sheet isn't published),
so quoting follows Python's csv writer rather than Google's export.

| Block | Source block | Covers |
|---|---|---|
| 1 | 1 | DraftKings, 12 picks; the first row's partial header (`0`, blank Metadata and Player Name) |
| 2 | 4 | Underdog, 10 picks |
| 3 | n/a | Empty template block |

Team and Pos # are blank, as in the sheet before the ADP Import tab is filled in.

Sanitized before committing: league IDs and draft URLs replaced with fakes; Draft Progress,
Contest URL, placements, Winnings, Roster Nickname, Co-manager(s), Tags and Notes blanked;
columns H onward blanked.

## draftkings_*

Real DraftKings responses, cached by the old app during the 2026 season.

| File | Response | Covers |
|---|---|---|
| `draftkings_mycontests.html` | My Contests page: a minimal HTML shell around the real live contests list, trimmed to 2 contests | The contest list; both best-ball draft groups |
| `draftkings_leaderboard_12.json` | Megacontest leaderboard, contest `100000001` | 12 teams, `fixture-me` 6th (outside the cutoff) |
| `draftkings_leaderboard_6.json` | Megacontest leaderboard, contest `100000002` | A 6-team league, `fixture-me` 2nd |

Sanitized before committing:
- Usernames replaced: `fixture-me` for the account owner, `userNN` for everyone else,
  consistently across files.
- Contest, entry, user and lineup IDs replaced with fakes (`10000000N`, `9000NN` draft
  groups, `00000000-0000-4000-8000-...` keys).
- Winnings, prize pools and prize IDs zeroed.

Kept as-is: ranks, fantasy points, contest names, entry fees and dates.

Never commit an unsanitized response: they include other users' usernames and account keys.

## draftkings_draft_status.json, draftkings_user_contests.json

Synthetic, not captured: built by hand in the shape of the old app's TypeScript types
(`DraftkingsDraft`, `DraftkingsUserProfileResponse`) until a real draft-room capture replaces
them. Field names DraftKings may send that the old types left out are missing here.

| File | Response | Covers |
|---|---|---|
| `draftkings_draft_status.json` | `drafts/v1/{contest}/entries/{entry}/draftStatus` | 3 drafters, 5 of 9 picks made, `fixture-me` on the clock; a Raiders player (team ID 341) and a player with no team |
| `draftkings_user_contests.json` | `contests/v1/users/{username}` | 2 entered contests, contest `100000101` has entry `200000101` |

Uses the same `fixture-me` / `userNN` names and fake `1000001NN` / `2000001NN` / `3000000NN`
IDs as the other DraftKings fixtures.

## espn_scoreboard_week*.json

Real responses from ESPN's public NFL scoreboard
(`site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?seasontype=2&week=N&dates=2026`),
captured on 2026-11-30 and trimmed to a few games each, keeping only the fields around what the
parser reads (week, status, home/away, scores, neutral site, the first odds entry).

| File | Covers |
|---|---|
| `espn_scoreboard_week5.json` | Finals: a tie (WSH 27, NYG 27), a neutral-site game in London (PHI at JAX) |
| `espn_scoreboard_week12.json` | Two finals and a game not played yet, with its line (TB -3.5 at home) |
| `espn_scoreboard_week13.json` | Games not played yet: a home underdog (KC -2.5 at LAR) and a home favorite (SEA -6.5) |

ESPN spells Washington `WSH`, and its `spread` is the home team's line (negative when the
home team is favored). Scheduled games show scores of `"0"`. Nothing personal to sanitize;
sportsbook links and logos were dropped.

## draftkings_entry_roster.json

A real `scores/v2/entries/{draft_group}/{entry}?embed=roster` response for one of my playoff
round-2 entries, captured on 2026-12-16 and trimmed to 3 of its 20 scorecards (a 4-of-12, a
2-of-12 and a 1-of-12 player, the last with no game this week), keeping the fields around what
the parser reads.

Sanitized before committing: usernames replaced (`fixture-me`, `user01`); contest, entry, lineup,
roster, user and draft group IDs replaced with fakes; winnings zeroed; sportsbook links and
per-game display fields dropped. Kept as-is: player names, percentDrafted and draftable IDs.
