import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from src.config import settings
from src.migrate import run_migrations
import src.models  # noqa: F401


def _ensure_test_database() -> None:
    with psycopg.connect(settings.admin_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                (settings.test_db,),
            )
            if cur.fetchone() is None:
                cur.execute(f'CREATE DATABASE "{settings.test_db}"')


def _reset_and_migrate_test_db() -> None:
    with psycopg.connect(settings.test_psycopg_dsn, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    run_migrations(settings.test_psycopg_dsn, include_seed=False)


@pytest.fixture(scope="session")
def test_engine():
    _ensure_test_database()
    _reset_and_migrate_test_db()
    engine = create_engine(settings.test_database_url, echo=False, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def session_factory(test_engine):
    return sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session(session_factory):
    session: Session = session_factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        with session_factory() as cleanup_session:
            cleanup_session.execute(
                text(
                    "TRUNCATE TABLE match_player, player_inventory, match, player, item, server "
                    "RESTART IDENTITY CASCADE;"
                )
            )
            cleanup_session.commit()