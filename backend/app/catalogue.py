"""What the open data sources offer, and one match from them (WBS-2.3; FR-06, UC-04)."""

import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from functools import lru_cache
from typing import Any, NamedTuple

from kloppy._providers.sportec import get_IDSSE_url
from kloppy.infra.serializers.event.sportec.deserializer import sportec_metadata_from_xml_elm
from lxml import objectify
from statsbombpy.config import OPEN_DATA_PATHS

from tacticlens_ml.fetch import fetch_bytes, fetch_json
from tacticlens_ml.loaders import idsse, metrica, statsbomb
from tacticlens_ml.schema import Match


class Offer(NamedTuple):
    """One match that can be imported."""

    source_match_id: str
    competition: str
    season: str | None
    match_date: date | None
    home_team: str
    away_team: str
    home_score: int | None
    away_score: int | None
    params: dict[str, Any]  # what the loader needs


class LineUpEntry(NamedTuple):
    position: str | None
    shirt_number: int | None


class Source(NamedTuple):
    attribution: str
    offers: Callable[[], list[Offer]]
    load: Callable[[dict[str, Any]], Match]
    # Shirt numbers and positions, which the common schema does not have.
    line_up: Callable[[dict[str, Any]], dict[str, LineUpEntry]]


def _statsbomb_offers() -> list[Offer]:
    seasons = [(c["competition_id"], c["season_id"]) for c in statsbomb.competitions()]
    with ThreadPoolExecutor(16) as pool:
        files = list(pool.map(lambda season: statsbomb.matches(*season), seasons))
    return [
        Offer(
            source_match_id=str(m["match_id"]),
            competition=m["competition"]["competition_name"],
            season=m["season"]["season_name"],
            match_date=date.fromisoformat(m["match_date"]),
            home_team=m["home_team"]["home_team_name"],
            away_team=m["away_team"]["away_team_name"],
            home_score=m["home_score"],
            away_score=m["away_score"],
            params={"match_id": m["match_id"], "competition_id": season[0], "season_id": season[1]},
        )
        for season, matches in zip(seasons, files, strict=True)
        for m in matches
    ]


def _statsbomb_line_up(params: dict[str, Any]) -> dict[str, LineUpEntry]:
    entries = {}
    for team in fetch_json(OPEN_DATA_PATHS["lineups"].format(match_id=params["match_id"])):
        for player in team["lineup"]:
            first = next((p["position"] for p in player["positions"]), None)
            # "Right Center Back" is RCB
            short = "".join(word[0] for word in first.split()) if first else None
            entries[str(player["player_id"])] = LineUpEntry(
                "GK" if first == "Goalkeeper" else short, player["jersey_number"]
            )
    return entries


def _metrica_offers() -> list[Offer]:
    teams = {1: ("Home", "Away"), 2: ("Home", "Away"), 3: ("Team A", "Team B")}
    return [
        Offer(str(n), f"Metrica sample game {n}", None, None, *names, None, None, {"game": n})
        for n, names in teams.items()
    ]


def _idsse_meta(match_id: str) -> Any:
    return objectify.fromstring(fetch_bytes(get_IDSSE_url(match_id, "meta")))


def _idsse_offer(match_id: str) -> Offer:
    meta = _idsse_meta(match_id)
    general = meta.MatchInformation.General.attrib
    home, away = sportec_metadata_from_xml_elm(meta).teams
    goals = general.get("Result", "").split(":")
    scores = [int(g) for g in goals] if len(goals) == 2 else [None, None]
    return Offer(
        source_match_id=match_id,
        competition=general["CompetitionName"],
        season=general["Season"],
        match_date=datetime.fromisoformat(general["KickoffTime"]).date(),
        home_team=home.name,
        away_team=away.name,
        home_score=scores[0],
        away_score=scores[1],
        params={"match_id": match_id},
    )


def _idsse_offers() -> list[Offer]:
    with ThreadPoolExecutor(len(idsse.MATCHES)) as pool:
        return list(pool.map(_idsse_offer, idsse.MATCHES))


def _idsse_line_up(params: dict[str, Any]) -> dict[str, LineUpEntry]:
    return {
        p.player_id: LineUpEntry(
            p.starting_position.code if p.starting_position else None, p.jersey_no
        )
        for team in sportec_metadata_from_xml_elm(_idsse_meta(params["match_id"])).teams
        for p in team.players
    }


SOURCES = {
    "statsbomb": Source(
        statsbomb.ATTRIBUTION,
        _statsbomb_offers,
        lambda params: statsbomb.load(**params),
        _statsbomb_line_up,
    ),
    "metrica": Source(
        metrica.ATTRIBUTION, _metrica_offers, lambda params: metrica.load(**params), lambda _: {}
    ),
    "idsse": Source(
        idsse.ATTRIBUTION, _idsse_offers, lambda params: idsse.load(**params), _idsse_line_up
    ),
}


def _plain(text: str) -> str:
    """Lower case and without accents, so that "atletico" finds "Atlético"."""
    # The dotless i has no accent to take away.
    parts = unicodedata.normalize("NFKD", text.casefold().replace("ı", "i"))
    return "".join(c for c in parts if not unicodedata.combining(c))


@lru_cache(maxsize=len(SOURCES))
def _offers(source: str) -> list[tuple[str, Offer]]:
    """All matches of a source, the newest first, each with its text for the search.

    An error is not kept, so the next request tries again.
    """
    offers = sorted(
        SOURCES[source].offers(),
        key=lambda o: (o.match_date or date.min, o.source_match_id),
        reverse=True,
    )
    return [(_plain(" ".join(str(v) for v in o[1:6] if v is not None)), o) for o in offers]


def search(source: str, text: str) -> list[Offer]:
    words = _plain(text).split()
    return [offer for searched, offer in _offers(source) if all(w in searched for w in words)]


def find(source: str, source_match_id: str) -> Offer | None:
    offers = (offer for _, offer in _offers(source))
    return next((o for o in offers if o.source_match_id == source_match_id), None)
