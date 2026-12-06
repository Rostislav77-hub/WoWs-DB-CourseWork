from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.exceptions import (
    ConflictError,
    NotFoundError,
    OptimisticLockError,
    ValidationError,
)
from src.models.match import Match, MatchPlayer
from src.models.player import Player
from src.models.server import Server
from src.services.match_service import MatchService


def _create_server(
    session: Session,
    *,
    name: str = "EU-Central",
    region: str = "EU",
    max_capacity: int = 1000,
) -> Server:
    server = Server(name=name, region=region, max_capacity=max_capacity)
    session.add(server)
    session.flush()
    return server


def _create_player(
    session: Session,
    *,
    server_id: int,
    nickname: str,
    email: str,
    rating: int = 1000,
    level: int = 10,
    deleted_at: datetime | None = None,
) -> Player:
    player = Player(
        server_id=server_id,
        nickname=nickname,
        email=email,
        rating=rating,
        level=level,
        deleted_at=deleted_at,
    )
    session.add(player)
    session.flush()
    return player


# ----------------------------------------------------------------------
# Транзакційне проведення матчу та відкат (Atomicity & Rollback)
# ----------------------------------------------------------------------


def test_record_match_atomic_success(db_session: Session) -> None:
    server = _create_server(db_session)
    p1 = _create_player(
        db_session, server_id=server.server_id, nickname="Admiral1", email="a1@wows.gg", rating=1000
    )
    p2 = _create_player(
        db_session, server_id=server.server_id, nickname="Admiral2", email="a2@wows.gg", rating=10
    )
    p3 = _create_player(
        db_session, server_id=server.server_id, nickname="Admiral3", email="a3@wows.gg", rating=1200
    )
    db_session.commit()

    service = MatchService(db_session)
    match_dt = datetime(2026, 12, 1, 18, 30, 0)
    match = service.record_match(
        server_id=server.server_id,
        duration=920,
        match_date=match_dt,
        participants=[
            {
                "player_id": p1.player_id,
                "result": "Victory",
                "score": 2450,
                "resources_earned": 1500,
                "kills": 3,
                "deaths": 0,
            },
            {
                "player_id": p2.player_id,
                "result": "Defeat",
                "score": 800,
                "resources_earned": 400,
                "kills": 0,
                "deaths": 1,
            },
            {
                "player_id": p3.player_id,
                "result": "Draw",
                "score": 1600,
                "resources_earned": 900,
                "kills": 1,
                "deaths": 1,
            },
        ],
    )

    assert match.match_id > 0
    assert match.duration == 920
    assert match.match_date == match_dt
    assert len(match.participants) == 3

    db_session.expire_all()
    refreshed = {
        p.player_id: p
        for p in db_session.scalars(select(Player)).all()
    }
    # Victory (+25), Defeat (-15, обмежено знизу 0), Draw (+5)
    assert refreshed[p1.player_id].rating == 1025
    assert refreshed[p1.player_id].version == 2
    assert refreshed[p2.player_id].rating == 0
    assert refreshed[p2.player_id].version == 2
    assert refreshed[p3.player_id].rating == 1205
    assert refreshed[p3.player_id].version == 2


def test_record_match_rejects_deleted_or_missing_player_without_partial_writes(
    db_session: Session,
) -> None:
    server = _create_server(db_session)
    active = _create_player(
        db_session, server_id=server.server_id, nickname="ActiveOne", email="act@wows.gg", rating=1100
    )
    deleted = _create_player(
        db_session,
        server_id=server.server_id,
        nickname="DeletedOne",
        email="del@wows.gg",
        rating=1300,
        deleted_at=datetime(2026, 11, 20, 12, 0, 0),
    )
    db_session.commit()

    service = MatchService(db_session)
    with pytest.raises(NotFoundError):
        service.record_match(
            server_id=server.server_id,
            duration=600,
            participants=[
                {"player_id": active.player_id, "result": "Victory", "score": 1500},
                {"player_id": deleted.player_id, "result": "Defeat", "score": 500},
            ],
        )

    assert db_session.scalar(select(func.count(Match.match_id))) == 0
    assert db_session.scalar(select(func.count(MatchPlayer.match_id))) == 0

    db_session.expire_all()
    reloaded_active = db_session.get(Player, active.player_id)
    assert reloaded_active is not None
    assert reloaded_active.rating == 1100
    assert reloaded_active.version == 1


def test_record_match_validation_and_conflicts(db_session: Session) -> None:
    server = _create_server(db_session)
    p1 = _create_player(
        db_session, server_id=server.server_id, nickname="Captain", email="cap@wows.gg"
    )
    db_session.commit()

    service = MatchService(db_session)

    with pytest.raises(ValidationError):
        service.record_match(
            server_id=server.server_id,
            duration=0,
            participants=[{"player_id": p1.player_id, "result": "Victory"}],
        )

    with pytest.raises(ValidationError):
        service.record_match(
            server_id=server.server_id,
            duration=500,
            participants=[],
        )

    with pytest.raises(ConflictError):
        service.record_match(
            server_id=server.server_id,
            duration=500,
            participants=[
                {"player_id": p1.player_id, "result": "Victory"},
                {"player_id": p1.player_id, "result": "Defeat"},
            ],
        )

    with pytest.raises(NotFoundError):
        service.record_match(
            server_id=99999,
            duration=500,
            participants=[{"player_id": p1.player_id, "result": "Victory"}],
        )
