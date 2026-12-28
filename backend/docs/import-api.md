# Import API (WBS-2.3)

For the screen UI-03. All paths need the token, except the two templates. Coaches and analysts only:
a player gets 403 `forbidden`, a user of another team 404 `team_not_found`. Errors have the usual
form `{ code, message, field? }`; three of them carry one more key, see below.

## 1. Matches of an open data source

`GET /api/import-sources/{source}/matches?team_id=...&search=...`

`source`: `statsbomb`, `metrica` or `idsse`. `search` is optional: words from competition, season,
team or date, in any order. At most 50 matches come back, the newest first; `total` counts all.

```json
{
  "attribution": "Data provided by StatsBomb (...)",
  "total": 1,
  "matches": [
    {
      "source_match_id": "3869685",
      "competition": "FIFA World Cup",
      "season": "2022",
      "match_date": "2022-12-18",
      "home_team": "Argentina",
      "away_team": "France",
      "home_score": 3,
      "away_score": 3,
      "match_id": null
    }
  ]
}
```

- `match_id` is set when the team has the match already: show "Open match" instead of importing.
- `match_date`, `season` and the scores are null for Metrica: the source does not have them. Then
  ask for the date.
- Show `attribution` under the button (NFR-17).
- 502 `source_unavailable`: the source cannot be reached. Offer to try again.

## 2. Start an import

`POST /api/imports` with JSON, answers 202 with the job:

```json
{ "team_id": "...", "season_id": "...", "source": "statsbomb", "source_match_id": "3869685" }
```

Add `"match_date": "2026-12-28"` for a match whose `match_date` is null.

| Error | Meaning |
|---|---|
| 409 `match_exists` | In the library already; the error has a `match_id` to open |
| 409 `import_running` | Being imported at the moment; the error has a `job_id` |
| 404 `source_match_not_found`, `season_not_found` | |
| 422 `invalid_input`, field `match_date` | The date is missing |
| 503 `queue_unavailable` | No job was created; try again later |

## 3. Upload a file

`POST /api/imports/upload` as `multipart/form-data`: `team_id`, `season_id`, `home_team`, `away_team`,
`match_date` (2026-12-28) and `file` (.csv or .json, at most 50 MB). The team names must be the ones
in the file. Answers 202 with the job, and the errors above.

Templates, as plain links: `/api/imports/template.csv` and `/api/imports/template.json`.

A file with mistakes creates no job. 422 `invalid_file` lists at most 100 of them; `row` and `field`
can be null:

```json
{
  "code": "invalid_file",
  "message": "The file has 2 problems. Nothing was imported.",
  "field": "file",
  "issues": [
    { "row": 14, "field": "type", "message": "'pas' is not allowed; use one of: pass, shot, ..." },
    { "row": 20, "field": "x", "message": "130 is outside 0 to 105" }
  ]
}
```

413 `file_too_large` when the file is over 50 MB.

## 4. Jobs

- `GET /api/imports?team_id=...`: the last 50 jobs of the team, the newest first
- `GET /api/imports/{job_id}`: one job
- `POST /api/imports/{job_id}/retry`: 202 with the job; 409 `not_retryable` when `can_retry` is false

```json
{
  "job_id": "...",
  "team_id": "...",
  "season_id": "...",
  "source": "statsbomb",
  "title": "Argentina - France",
  "status": "running",
  "attempts": 1,
  "max_attempts": 3,
  "error_message": null,
  "match_id": null,
  "requested_by": "Murat Kaya",
  "created_at": "2026-12-28T10:15:00Z",
  "updated_at": "2026-12-28T10:15:02Z",
  "can_retry": false
}
```

- `status`: `queued`, `running`, `succeeded` or `failed`. `source` can also be `upload`.
- Ask again every 2 seconds while a job is `queued` or `running`.
- `succeeded`: `match_id` leads to the match. It is null again when the match was deleted.
- A failed attempt goes back to `queued` with its reason in `error_message`, and to `failed` after
  the third one. Show "Retry import" when `can_retry` is true.
- There is no percentage, so the progress bar can only be an indeterminate one.

## 5. Two small changes for the match pages

- `body_part` of a shot can also be `foot`: some sources do not say which one.
- `minutes` of a player can be null, and `position` is `-` when the source does not have it.
