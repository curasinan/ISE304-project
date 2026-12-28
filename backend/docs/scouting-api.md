# Scouting API (WBS-8.1, 8.2)

For the screen of WBS-8.3 (UC-13). Both paths need the token and `team_id`. Coaches and analysts only:
a player gets 403 `forbidden`, a user of another team 404 `team_not_found`.

The search covers the players in the matches of the own team (`"origin": "library"`, opponents included)
and a pool of players from StatsBomb Open Data (`"origin": "open_data"`). Players of other teams'
libraries are never returned. One row is one player in one season.

## 1. Search for a player

`GET /api/scouting/players?team_id=...&search=...`

`search` is optional: words from name, team, competition or season, in any order, without regard to
accents. At most 50 players come back, the own library first; `total` counts all. An empty list means
"No player found".

```json
{
  "attribution": "Data provided by StatsBomb (...)",
  "total": 1,
  "players": [
    {
      "profile_id": "season-2026:player-3",
      "origin": "library",
      "name": "Can Aydın",
      "team": "ITU Football",
      "competition": null,
      "season": "2026/27",
      "gender": null,
      "position": "LCB",
      "matches": 2,
      "minutes": 180,
      "totals": { "passes": 96, "passing_accuracy": 88.5, "goals": 0, "xg": 0.07, "...": 0 },
      "profile": { "passes": 48, "passing_accuracy": 88.5, "xg": 0.04, "...": 0 }
    }
  ]
}
```

(The numbers are an example.)

- `profile_id` can contain a colon: use `encodeURIComponent` in the path below.
- `totals` are sums over the season, `profile` has the measures of the comparison. Both have the names
  of the metrics API where the value is the same.
- `profile` is null when the player has too few minutes (180 in the library). Such a player can be shown
  but not compared.
- `minutes` is null when the source has no line-ups (Metrica, some uploads); then there is no profile.
- `competition` and `gender` are null for the own library, `position` when it is unknown.
- A value is null when the source does not record it: IDSSE has no clearances and dribbles.
- Show `attribution` on the page (NFR-17).

| Key | `totals` | `profile` |
|---|---|---|
| `passes`, `progressive_passes`, `shots`, `xg`, `defensive_actions`, `clearances`, `dribbles` | sum | per 90 minutes |
| `passing_accuracy` | % | % |
| `shots_on_target`, `goals` | sum | - |
| `advance` | - | metres from the own goal line, where the passes of the player start |
| `width` | - | metres from the middle of the pitch, where they start |

`defensive_actions` are tackles and interceptions, `dribbles` are attempts.

## 2. The most similar players

`GET /api/scouting/players/{profile_id}/similar?team_id=...&k=5`

`k` is 1 to 20, 5 without it. `gender` (`female` or `male`) limits the open data. Without it, a player of
the open data is compared with players of the same gender; for a player of the library both are searched,
because the library does not know the gender. So offer the choice on the page.

```json
{
  "attribution": "...",
  "player": { "profile_id": "season-2026:player-3", "...": "as above" },
  "similar": [{ "score": 0.71, "profile_id": "sb-11-27-5503", "...": "as above" }]
}
```

- The most similar player comes first. `score` is between 0 and 1: 1 is the same profile, 0.5 means one
  standard deviation apart in the average measure. **It is not a percentage**: write "0.71", not "71 %".
- A person appears once, with the best season, and never as similar to himself or herself.
- The list can have fewer than `k` players.

| Error | Meaning |
|---|---|
| 404 `player_not_found` | |
| 409 `profile_missing` | Too few matches or unknown minutes; show `message` (UC-13 E1) |
| 422 | `k` is not 1 to 20 |

## Notes

- The position is shown but not used in the comparison.
- The names of positions differ by source: a striker is `CF` at StatsBomb and `ST` at IDSSE.

- For the comparison chart, `totals` and `profile` of the chosen players are already in the answers.
- The open data have whole leagues for some seasons only, for example the big European leagues of
  2015/16. In the seasons of La Liga around Lionel Messi only the matches of Barcelona are there.
- Two sources do not record events in the same way, so a comparison within one source is more exact.
