from sqlalchemy import text

from src.models import Player, Server


def test_database_connection_and_schema(db_session):
    tables = db_session.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' ORDER BY table_name"
        )
    ).scalars().all()

    assert tables == [
        "item",
        "match",
        "match_player",
        "player",
        "player_inventory",
        "schema_migrations",
        "server",
    ]


def test_migrations_history_recorded(db_session):
    rows = db_session.execute(
        text("SELECT version, success FROM schema_migrations ORDER BY version")
    ).all()

    assert rows == [
        ("001", True),
        ("002", True),
        ("003", True),
    ]


def test_orm_insert_server_and_player(db_session):
    server = Server(name="EU-Smoke-1", region="Europe", max_capacity=1000)
    db_session.add(server)
    db_session.flush()

    player = Player(
        server_id=server.server_id,
        nickname="SmokeCaptain",
        email="smoke@example.com",
    )
    db_session.add(player)
    db_session.commit()

    assert server.server_id == 1
    assert player.player_id == 1
    assert player.level == 1
    assert player.rating == 1000
    assert player.version == 1
    assert player.deleted_at is None