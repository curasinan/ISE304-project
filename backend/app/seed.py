"""Demo data (FR-49): python -m app.seed

Makes the sample accounts and matches of the web client. Safe to run again: it does nothing when
the demo team exists. DEMO_PASSWORD is the password of all demo accounts, the administrator
included, so it has to be a good one on a server.
"""

import json
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from app.db import make_engine
from app.models import Appearance, Event, Match, Membership, Player, Season, Team, User
from app.security import check_password_rule, hash_password
from app.settings import Settings, get_settings

SAMPLE = Path(__file__).parent / "sample" / "matches.json"
# User ID, name, e-mail, role in the demo team, linked player
ACCOUNTS = [
    ("user-murat", "Murat Kaya", "murat.kaya@itu.edu.tr", "coach", None),
    ("user-selin", "Selin Ateş", "selin.ates@itu.edu.tr", "analyst", None),
    ("user-can", "Can Aydın", "can.aydin@itu.edu.tr", "player", "player-3"),
    ("user-elif", "Elif Demir", "elif.demir@example.com", None, None),
    ("user-deniz", "Deniz Yıldız", "deniz.yildiz@example.com", None, None),
]
ADMIN = "user-deniz"


def seed(db: Session, password: str) -> bool:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    team_id = data["team"]["team_id"]
    if db.get(Team, team_id):
        return False
    check_password_rule(password)
    db.add(Team(**data["team"]))
    db.flush()
    db.add_all(Season(team_id=team_id, **season) for season in data["seasons"])
    names = {p["player_id"]: p["name"] for m in data["matches"] for p in m["players"]}
    db.add_all(
        Player(player_id=i, team_id=team_id, source="sample", source_player_id=i, name=name)
        for i, name in names.items()
    )
    db.flush()
    for user_id, name, email, role, player_id in ACCOUNTS:
        db.add(
            User(
                user_id=user_id,
                name=name,
                email=email,
                password_hash=hash_password(password),
                is_admin=user_id == ADMIN,
            )
        )
        db.flush()
        if role:
            db.add(
                Membership(user_id=user_id, team_id=team_id, role=role, linked_player_id=player_id)
            )
    for match in data["matches"]:
        _add_match(db, team_id, match)
    db.commit()
    return True


def _add_match(db: Session, team_id: str, m: dict) -> None:
    match_id = m["match_id"]
    fields = ("season_id", "source", "home_team", "away_team", "home_score", "away_score")
    db.add(
        Match(
            match_id=match_id,
            team_id=team_id,
            source_match_id=match_id,
            match_date=date.fromisoformat(m["match_date"]),
            has_tracking=m["has_tracking"],
            **{field: m[field] for field in fields},
        )
    )
    db.flush()
    db.add_all(
        Appearance(
            match_id=match_id,
            player_id=p["player_id"],
            side=p["side"],
            position=p["position"],
            shirt_number=p["shirt_number"],
            line_up_order=order,
            minutes_played=90,
        )
        for order, p in enumerate(m["players"])
    )
    for number, e in enumerate(m["events"]):
        values = {k: v for k, v in e.items() if k not in ("player", "recipient")}
        db.add(
            Event(
                event_id=f"{match_id}-{number}",
                match_id=match_id,
                player_id=e.get("player"),
                recipient_id=e.get("recipient"),
                **values,
            )
        )


def main(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    if not settings.demo_password:
        raise SystemExit("Set DEMO_PASSWORD first.")
    with Session(make_engine(settings.database_url)) as db:
        made = seed(db, settings.demo_password)
    print("Demo data loaded." if made else "The demo team exists already; nothing changed.")


if __name__ == "__main__":
    main()
