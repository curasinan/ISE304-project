# TacticLens data and ML package

`tacticlens_ml` turns match data into one common schema and computes team metrics, player summaries and
xG from it. It has no web or database code, so the API and the Celery workers can call it directly.

| Work package | Module |
|---|---|
| WBS-2.1 Common schema and loaders | `schema.py`, `loaders/` (StatsBomb, Metrica Sports, IDSSE/DFL) |
| WBS-2.1 Tracking frames | `tracking.py`, `load_tracking` in `loaders/metrica.py` and `loaders/idsse.py` |
| WBS-2.2 CSV/JSON template and validation | `template.py` |
| WBS-3.1, 3.2 Metrics | `metrics.py` |
| WBS-8.1 Player-season profiles | `scouting/profile.py`; the pool of open data is built by `scouting/pool.py` |
| WBS-8.2 Similar players | `scouting/similarity.py`; API in `app/routers/scouting.py`, `docs/scouting-api.md` |
| WBS-4.1 xG dataset | `xg/dataset.py`, `xg/features.py` |
| WBS-4.2 xG model | `xg/train.py`, `xg/evaluate.py`, `xg/model.py`; results in `../reports/xg_report.md` |

## Use

Run the commands in `backend/`. The tests are in `tests/ml/`.

```bash
pip install -r requirements.txt pytest pytest-cov ruff
```

```python
from tacticlens_ml.loaders import idsse, metrica, statsbomb
from tacticlens_ml.metrics import match_metrics, season_summaries
from tacticlens_ml.template import MatchInfo, UploadError, read_upload
from tacticlens_ml.xg.model import add_xg

match = statsbomb.load(match_id=3869685, competition_id=43, season_id=106)  # World Cup final 2022
# or: idsse.load("J03WMX"), metrica.load(1)

try:
    uploaded = read_upload(data, "match.csv", MatchInfo(match_id="1", home="Home FC", away="Away FC"))
except UploadError as error:
    error.issues  # each has row, field and message

result = match_metrics(add_xg(match))  # Pydantic model: teams, players, attribution
season = season_summaries([result])  # one row per player and team; pass the matches of one season
```

`match.model_dump(mode="json")` gives plain data for the database or a Celery task. Downloads are kept in
`.data/`; set `TACTICLENS_DATA_DIR` to use another folder.

| Command | Purpose |
|---|---|
| `pytest --cov=. --cov-fail-under=80` | Tests, as in CI; no network |
| `pytest -m network` | Checks against the real open data |
| `ruff check . && ruff format --check .` | Lint and format |
| `python -m tacticlens_ml.xg.train` | Build the dataset, train, test and publish the xG model (4 minutes, 1 GB download) |
| `python -m tacticlens_ml.scouting.pool --workers 8` | Build the pool of player profiles again (1 GB download the first time) |
| `python -m tacticlens_ml.xg.report` | Write the report again from `reports/xg_report.json` |

## Schema

Coordinates are metres on a 105 x 68 pitch. Each event is seen from its own team, which attacks towards
x = 105 in both halves; y = 0 is the touchline on its left, as in the web client. One source event gives exactly one schema
event; a source event without a counterpart has the type `other`. A match whose event count differs from
the source is rejected.

Tracking frames are kept apart from `Match`, because a match has about 140,000 of them:

```python
if match.has_tracking:
    tracking = metrica.load_tracking(1)
    sequence = tracking.between(period=1, start=60, end=75)
    frames = list(sequence.frames(step=5))  # 5 frames per second, as plain data
```

A frame has one point of view: the home team attacks towards x = 105 in every period. `seconds` is the clock of
the events. A position can be outside the pitch.

## Definitions

The penalty shootout is left out of every metric. A ratio is `null` when its denominator is zero.

| Metric | Definition |
|---|---|
| Possession | passes of the team / passes of both teams |
| Pass accuracy | completed / attempted passes |
| Progressive pass | completed, not a set piece, and ends at least 25 % closer to the centre of the goal line |
| Shot on target | a goal, or a shot saved by the goalkeeper; not one he touched that was going wide |
| Goals | the score of the match, so own goals of the opponent count |
| PPDA | passes of the opponent in its own 60 % of the pitch / tackles, interceptions, challenges and fouls of the team there |
| Field tilt | passes of the team that start in its attacking third / the same for both teams |
| Player values | the same definitions over the events of the player; possession, PPDA and field tilt exist only per team |
| Season of a player | sums over the matches; pass accuracy from the summed passes, not the mean of the matches |
| xG | sum over the shots of the team; a penalty has a fixed value |

PPDA depends on what a provider records as a tackle or an interception, so compare it only within one source.

## Upload template

`template_csv()` and `template_json()` return an example file. Required: `type`, `period`, `seconds` (from
the start of the period), `team`, `player`, `x`, `y`. Optional: `end_x`, `end_y`, `completed`, `set_piece`,
`body_part`, `shot_outcome`, `related_player`. A pass needs `completed` and a shot needs `shot_outcome`.
CSV files from Excel with semicolons and decimal commas are accepted. The limit is 50 MB.

Minutes are only computed when the file has substitutions (`player` goes off, `related_player` comes on).

## Known limits

- Metrica Sports has no line-ups or substitutions in its event files, so minutes are `null`.
- Tracking data exist for Metrica Sports and IDSSE only. An IDSSE position file has about 400 MB, so load it in a
  background job.
- Players in Metrica games 1 and 2 are anonymous (`Player1`, team `Home`), so do not put these games into one season.
- `xg_model.joblib` only loads with the pinned scikit-learn version. Train again after an upgrade.

## Data sources

- **StatsBomb Open Data**: data provided by StatsBomb. Their terms ask for the source and the StatsBomb logo
  wherever analysis based on the data is published, so the web client has to show both.
- **Metrica Sports** sample data: https://github.com/metrica-sports/sample-data
- **IDSSE / DFL**: Bassek et al., Sci Data 12, 195 (2025), CC BY 4.0
- **Wyscout** (only to test the xG model): Pappalardo et al., Sci Data 6, 236 (2019), CC BY 4.0

Every `Match` and `MatchMetrics` has an `attribution` text to show.
No raw data is stored in this repository; `scouting/pool.json.gz` has sums per player and season.
