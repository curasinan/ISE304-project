"""Search for players and for the most similar ones (WBS-8.2; FR-32, FR-33; UC-13)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app import scouting
from app.catalogue import _plain
from app.deps import CurrentUser, Db, team_membership
from app.errors import ApiError
from app.routers.matches import STAFF
from app.schemas import ScoutingPlayer, ScoutingPlayersOut, SimilarOut, SimilarPlayer
from app.scouting import MIN_MINUTES, Entry
from tacticlens_ml.loaders.statsbomb import ATTRIBUTION
from tacticlens_ml.scouting.profile import NOT_RECORDED, profile
from tacticlens_ml.scouting.similarity import most_similar

router = APIRouter(prefix="/api/scouting", tags=["scouting"])
LISTED = 50
Gender = Literal["female", "male"]
_COUNTS = (
    "passes",
    "progressive_passes",
    "shots",
    "shots_on_target",
    "goals",
    "defensive_actions",
    "clearances",
    "dribbles",
)


def _rounded(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _out(e: Entry) -> dict:
    values = profile(e.totals, e.source)
    accuracy = _rounded(values["pass_accuracy"] and 100 * values["pass_accuracy"], 1)
    unknown = NOT_RECORDED.get(e.source, ())
    totals = {name: None if name in unknown else getattr(e.totals, name) for name in _COUNTS}
    totals["passing_accuracy"] = accuracy
    totals["xg"] = None if e.totals.shots_without_xg else round(e.totals.xg, 2)
    measures = None
    if e.has_profile:
        measures = {name: _rounded(v, 2) for name, v in values.items() if name != "pass_accuracy"}
        measures["passing_accuracy"] = accuracy
    return {
        "profile_id": e.profile_id,
        "origin": e.origin,
        "name": e.name,
        "team": e.team,
        "competition": e.competition,
        "season": e.season,
        "gender": e.gender,
        "position": e.position,
        "matches": e.totals.matches,
        "minutes": round(e.totals.minutes) if e.minutes_known else None,
        "totals": totals,
        "profile": measures,
    }


@router.get("/players")
def search_players(
    team_id: str, user: CurrentUser, db: Db, search: Annotated[str, Query(max_length=200)] = ""
) -> ScoutingPlayersOut:
    """The players of the own library come first, then those with the most minutes."""
    team_membership(db, user, team_id, *STAFF)
    words = _plain(search).split()
    entries = [*scouting.library(db, team_id).values(), *(e for e, _ in scouting.pool().values())]
    found = []
    for e in entries:
        text = _plain(" ".join(v for v in (e.name, e.team, e.competition, e.season) if v))
        if all(word in text for word in words):
            found.append(e)
    found.sort(key=lambda e: (e.origin != "library", -e.totals.minutes, e.profile_id))
    return ScoutingPlayersOut(
        attribution=ATTRIBUTION,
        total=len(found),
        players=[ScoutingPlayer(**_out(e)) for e in found[:LISTED]],
    )


@router.get("/players/{profile_id}/similar")
def similar_players(
    profile_id: str,
    team_id: str,
    user: CurrentUser,
    db: Db,
    k: Annotated[int, Query(ge=1, le=20)] = 5,
    gender: Gender | None = None,
) -> SimilarOut:
    """Without `gender`, a player of the pool is compared with players of the same gender only."""
    team_membership(db, user, team_id, *STAFF)
    library, pool = scouting.library(db, team_id), scouting.pool()
    target = library.get(profile_id) or (pool[profile_id][0] if profile_id in pool else None)
    if target is None:
        raise ApiError(404, "player_not_found", "This player does not exist.")
    if not target.minutes_known:
        raise ApiError(
            409,
            "profile_missing",
            "The source of these matches has no minutes, so this player has no profile.",
        )
    if not target.has_profile:
        raise ApiError(
            409,
            "profile_missing",
            f"This player has too few matches for a profile: at least {MIN_MINUTES} minutes "
            "in one season are needed.",
        )
    gender = gender or target.gender
    # The gender of the players in the library is not known; they are the choice of the team.
    entries = {e.profile_id: e for e in library.values() if e.has_profile}
    candidates = [e.candidate() for e in entries.values()]
    for e, candidate in pool.values():
        if gender in (None, e.gender):
            entries[e.profile_id] = e
            candidates.append(candidate)
    return SimilarOut(
        attribution=ATTRIBUTION,
        player=ScoutingPlayer(**_out(target)),
        similar=[
            SimilarPlayer(**_out(entries[found.key]), score=round(found.score, 3))
            for found in most_similar(target.candidate(), candidates, k)
        ],
    )
