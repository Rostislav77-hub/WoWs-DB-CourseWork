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

# ----------------------------------------------------------------------
# Optimistic Locking (реальна конкуренція між двома сесіями + відкат)
# ----------------------------------------------------------------------


def test_optimistic_lock_concurrent_sessions(db_session: Session, session_factory) -> None:
    server = _create_server(db_session)
    player = _create_player(
        db_session, server_id=server.server_id, nickname="DesMoines", email="dm@wows.gg", rating=1500
    )
    db_session.commit()

    with session_factory() as session_a, session_factory() as session_b:
        p_a = session_a.get(Player, player.player_id)
        p_b = session_b.get(Player, player.player_id)
        assert p_a is not None and p_b is not None
        assert p_a.version == 1
        assert p_b.version == 1

        # Транзакція A оновлює першою — успішно (version: 1 -> 2)
        updated_a = MatchService(session_a).update_player_rating(
            player_id=player.player_id,
            new_rating=1550,
            expected_version=p_a.version,
        )
        assert updated_a.rating == 1550
        assert updated_a.version == 2

        # Транзакція B намагається зберегти із застарілою версією 1 — OptimisticLockError
        with pytest.raises(OptimisticLockError):
            MatchService(session_b).update_player_rating(
                player_id=player.player_id,
                new_rating=1600,
                expected_version=p_b.version,
            )

    db_session.expire_all()
    final_player = db_session.get(Player, player.player_id)
    assert final_player is not None
    assert final_player.rating == 1550
    assert final_player.version == 2


def test_record_match_rolls_back_all_changes_on_optimistic_lock_conflict(
    db_session: Session,
    session_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _create_server(db_session)
    p1 = _create_player(
        db_session, server_id=server.server_id, nickname="Conde", email="conde@wows.gg", rating=1400
    )
    p2 = _create_player(
        db_session, server_id=server.server_id, nickname="Napoli", email="napoli@wows.gg", rating=1400
    )
    db_session.commit()

    service = MatchService(db_session)
    original_add_participants = service.repo.add_participants

    def _simulate_concurrent_update(match_id: int, participants_data):
        rows = original_add_participants(match_id, participants_data)
        # Паралельна сесія встигає оновити p2 перед оновленням рейтингу в record_match
        with session_factory() as other_session:
            MatchService(other_session).update_player_rating(
                player_id=p2.player_id,
                new_rating=1700,
                expected_version=1,
            )
        return rows

    monkeypatch.setattr(service.repo, "add_participants", _simulate_concurrent_update)

    with pytest.raises(OptimisticLockError):
        service.record_match(
            server_id=server.server_id,
            duration=750,
            participants=[
                {"player_id": p1.player_id, "result": "Victory", "score": 2000},
                {"player_id": p2.player_id, "result": "Defeat", "score": 900},
            ],
        )

    # Уся транзакція матчу відкочена: ані match, ані match_player, ані рейтинг p1 не змінились
    assert db_session.scalar(select(func.count(Match.match_id))) == 0
    assert db_session.scalar(select(func.count(MatchPlayer.match_id))) == 0

    db_session.expire_all()
    reloaded_p1 = db_session.get(Player, p1.player_id)
    reloaded_p2 = db_session.get(Player, p2.player_id)
    assert reloaded_p1 is not None and reloaded_p2 is not None
    assert reloaded_p1.rating == 1400
    assert reloaded_p1.version == 1
    assert reloaded_p2.rating == 1700
    assert reloaded_p2.version == 2


def test_update_player_rating_not_found_and_validation(db_session: Session) -> None:
    server = _create_server(db_session)
    deleted = _create_player(
        db_session,
        server_id=server.server_id,
        nickname="Ghost",
        email="ghost@wows.gg",
        deleted_at=datetime(2026, 12, 1, 0, 0, 0),
    )
    db_session.commit()

    service = MatchService(db_session)
    with pytest.raises(NotFoundError):
        service.update_player_rating(player_id=deleted.player_id, new_rating=1100, expected_version=1)
    with pytest.raises(NotFoundError):
        service.update_player_rating(player_id=99999, new_rating=1100, expected_version=1)
    with pytest.raises(ValidationError):
        service.update_player_rating(player_id=deleted.player_id, new_rating=-5, expected_version=1)
    with pytest.raises(ValidationError):
        service.update_player_rating(player_id=deleted.player_id, new_rating=100, expected_version=0)


# ----------------------------------------------------------------------
# Читання, фільтрація, пагінація та Hard Delete (ON DELETE CASCADE)
# ----------------------------------------------------------------------


def test_list_server_matches_filtering_and_pagination(db_session: Session) -> None:
    s1 = _create_server(db_session, name="EU-1", region="EU")
    s2 = _create_server(db_session, name="NA-1", region="NA")
    p1 = _create_player(db_session, server_id=s1.server_id, nickname="P1", email="p1@wows.gg")
    db_session.commit()

    service = MatchService(db_session)
    m1 = service.record_match(
        server_id=s1.server_id,
        duration=500,
        match_date=datetime(2026, 12, 1, 10, 0, 0),
        participants=[{"player_id": p1.player_id, "result": "Victory"}],
    )
    m2 = service.record_match(
        server_id=s1.server_id,
        duration=600,
        match_date=datetime(2026, 12, 2, 10, 0, 0),
        participants=[{"player_id": p1.player_id, "result": "Defeat"}],
    )
    m3 = service.record_match(
        server_id=s1.server_id,
        duration=700,
        match_date=datetime(2026, 12, 3, 10, 0, 0),
        participants=[{"player_id": p1.player_id, "result": "Draw"}],
    )
    service.record_match(
        server_id=s2.server_id,
        duration=800,
        match_date=datetime(2026, 12, 4, 10, 0, 0),
        participants=[{"player_id": p1.player_id, "result": "Victory"}],
    )

    page = service.list_server_matches(s1.server_id, limit=2, offset=0)
    assert [m.match_id for m in page] == [m3.match_id, m2.match_id]

    filtered = service.list_server_matches(
        s1.server_id,
        date_from=datetime(2026, 12, 1, 12, 0, 0),
        date_to=datetime(2026, 12, 2, 23, 59, 59),
    )
    assert [m.match_id for m in filtered] == [m2.match_id]
    assert m1.match_id not in [m.match_id for m in filtered]

    with pytest.raises(ValidationError):
        service.list_server_matches(
            s1.server_id,
            date_from=datetime(2026, 12, 5, 0, 0, 0),
            date_to=datetime(2026, 12, 1, 0, 0, 0),
        )


def test_delete_match_hard_delete_cascades_participants(db_session: Session) -> None:
    server = _create_server(db_session)
    p1 = _create_player(db_session, server_id=server.server_id, nickname="H1", email="h1@wows.gg")
    p2 = _create_player(db_session, server_id=server.server_id, nickname="H2", email="h2@wows.gg")
    db_session.commit()

    service = MatchService(db_session)
    match = service.record_match(
        server_id=server.server_id,
        duration=840,
        participants=[
            {"player_id": p1.player_id, "result": "Victory", "score": 1900},
            {"player_id": p2.player_id, "result": "Defeat", "score": 700},
        ],
    )

    assert db_session.scalar(select(func.count(MatchPlayer.match_id))) == 2

    service.delete_match(match.match_id)

    with pytest.raises(NotFoundError):
        service.get_match(match.match_id)

    # Записи match_player видалились каскадно, а самі гравці залишились
    assert db_session.scalar(select(func.count(MatchPlayer.match_id))) == 0
    assert db_session.scalar(select(func.count(Player.player_id))) == 2

    with pytest.raises(NotFoundError):
        service.delete_match(match.match_id)


# ----------------------------------------------------------------------
# Аналітичні запити (CTE без fan-out, статистика, віконні функції)
# ----------------------------------------------------------------------


def test_analytics_server_match_summary_avoids_fanout(db_session: Session) -> None:
    s1 = _create_server(db_session, name="EU-Primary", region="EU")
    s2 = _create_server(db_session, name="ASIA-Empty", region="ASIA")
    p1 = _create_player(db_session, server_id=s1.server_id, nickname="S1", email="s1@wows.gg")
    p2 = _create_player(db_session, server_id=s1.server_id, nickname="S2", email="s2@wows.gg")
    p3 = _create_player(db_session, server_id=s1.server_id, nickname="S3", email="s3@wows.gg")
    db_session.commit()

    service = MatchService(db_session)
    # Матч 1: 600 сек, 3 учасники
    service.record_match(
        server_id=s1.server_id,
        duration=600,
        participants=[
            {"player_id": p1.player_id, "result": "Victory", "score": 1000, "kills": 2},
            {"player_id": p2.player_id, "result": "Victory", "score": 2000, "kills": 3},
            {"player_id": p3.player_id, "result": "Defeat", "score": 3000, "kills": 1},
        ],
    )
    # Матч 2: 1200 сек, 1 учасник
    service.record_match(
        server_id=s1.server_id,
        duration=1200,
        participants=[
            {"player_id": p1.player_id, "result": "Victory", "score": 2000, "kills": 4},
        ],
    )

    summary = service.get_server_match_summary()
    assert len(summary) == 2

    eu = summary[0]
    assert eu["server_id"] == s1.server_id
    assert eu["total_matches"] == 2
    # Середня тривалість має бути (600 + 1200) / 2 = 900.0, а не 750.0 (без fan-out)
    assert eu["avg_duration"] == 900.0
    assert eu["total_participations"] == 4
    assert eu["avg_score"] == 2000.0
    assert eu["total_kills"] == 10

    empty = summary[1]
    assert empty["server_id"] == s2.server_id
    assert empty["total_matches"] == 0
    assert empty["total_participations"] == 0


def test_analytics_player_combat_stats_and_history_with_soft_delete(
    db_session: Session,
) -> None:
    server = _create_server(db_session, name="EU-Ranked", region="EU")
    player = _create_player(
        db_session, server_id=server.server_id, nickname="Shimakaze", email="shima@wows.gg"
    )
    db_session.commit()

    service = MatchService(db_session)
    m1 = service.record_match(
        server_id=server.server_id,
        duration=700,
        match_date=datetime(2026, 12, 1, 14, 0, 0),
        participants=[
            {
                "player_id": player.player_id,
                "result": "Victory",
                "score": 2200,
                "resources_earned": 1200,
                "kills": 3,
                "deaths": 1,
            }
        ],
    )
    m2 = service.record_match(
        server_id=server.server_id,
        duration=800,
        match_date=datetime(2026, 12, 2, 14, 0, 0),
        participants=[
            {
                "player_id": player.player_id,
                "result": "Defeat",
                "score": 1000,
                "resources_earned": 300,
                "kills": 1,
                "deaths": 1,
            }
        ],
    )

    stats = service.get_player_combat_stats(player.player_id)
    assert stats["matches_played"] == 2
    assert stats["wins"] == 1
    assert stats["defeats"] == 1
    assert stats["draws"] == 0
    assert stats["win_rate_pct"] == 50.0
    assert stats["total_kills"] == 4
    assert stats["total_deaths"] == 2
    assert stats["kd_ratio"] == 2.0
    assert stats["avg_score"] == 1600.0
    assert stats["total_resources_earned"] == 1500
    assert stats["is_deleted"] is False

    history = service.get_player_match_history(player.player_id, limit=5)
    assert [row["match_id"] for row in history] == [m2.match_id, m1.match_id]

    # Імітуємо soft delete гравця
    stored = db_session.get(Player, player.player_id)
    assert stored is not None
    stored.deleted_at = datetime(2026, 12, 3, 12, 0, 0)
    db_session.commit()

    with pytest.raises(NotFoundError):
        service.get_player_combat_stats(player.player_id)

    archived_stats = service.get_player_combat_stats(player.player_id, include_deleted=True)
    assert archived_stats["is_deleted"] is True
    assert archived_stats["matches_played"] == 2

    # Історія боїв soft-deleted гравця залишається доступною
    archived_history = service.get_player_match_history(player.player_id)
    assert len(archived_history) == 2


def test_analytics_top_players_by_server_window_functions(db_session: Session) -> None:
    s1 = _create_server(db_session, name="EU-Top", region="EU")
    s2 = _create_server(db_session, name="NA-Top", region="NA")

    p1 = _create_player(db_session, server_id=s1.server_id, nickname="TopA", email="ta@w.gg", rating=2000)
    p2 = _create_player(db_session, server_id=s1.server_id, nickname="TopB", email="tb@w.gg", rating=2000)
    p3 = _create_player(db_session, server_id=s1.server_id, nickname="Mid", email="m@w.gg", rating=1500)
    _create_player(db_session, server_id=s1.server_id, nickname="Low", email="l@w.gg", rating=1100)
    # Soft-deleted гравець з величезним рейтингом не має потрапляти в топ і середнє
    _create_player(
        db_session,
        server_id=s1.server_id,
        nickname="BannedTop",
        email="ban@w.gg",
        rating=9999,
        deleted_at=datetime(2026, 12, 1, 9, 0, 0),
    )

    na1 = _create_player(db_session, server_id=s2.server_id, nickname="NATop", email="na@w.gg", rating=1800)
    db_session.commit()

    service = MatchService(db_session)
    top_all = service.get_top_players_by_server(limit_per_server=2)

    s1_rows = [r for r in top_all if r["server_id"] == s1.server_id]
    s2_rows = [r for r in top_all if r["server_id"] == s2.server_id]

    # DENSE_RANK: двоє на 1-му місці (2000), один на 2-му (1500); Low (ранг 3) відсіяний
    assert [r["player_id"] for r in s1_rows] == [p1.player_id, p2.player_id, p3.player_id]
    assert [r["rank_in_server"] for r in s1_rows] == [1, 1, 2]
    # Середній рейтинг активних на s1: (2000 + 2000 + 1500 + 1100) / 4 = 1650.0
    assert s1_rows[0]["server_avg_rating"] == 1650.0
    assert s1_rows[0]["rating_diff_from_avg"] == 350.0
    assert s1_rows[2]["rating_diff_from_avg"] == -150.0

    assert len(s2_rows) == 1
    assert s2_rows[0]["player_id"] == na1.player_id
    assert s2_rows[0]["rank_in_server"] == 1

    # Фільтрація по конкретному серверу
    only_s2 = service.get_top_players_by_server(server_id=s2.server_id, limit_per_server=5)
    assert len(only_s2) == 1
    assert only_s2[0]["server_id"] == s2.server_id