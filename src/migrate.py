from __future__ import annotations

import hashlib
import time
from pathlib import Path

import psycopg

from src.config import settings

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
MIGRATION_LOCK_ID = 770011

CREATE_HISTORY_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version           VARCHAR(50) PRIMARY KEY,
    name              VARCHAR(255) NOT NULL,
    applied_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    checksum          VARCHAR(64) NOT NULL,
    execution_time_ms INTEGER NOT NULL,
    success           BOOLEAN NOT NULL DEFAULT TRUE
);
"""


class MigrationError(RuntimeError):
    """Помилка валідації або виконання міграції."""


def _parse_migration_filename(path: Path) -> tuple[str, str]:
    stem = path.stem
    parts = stem.split("_", 1)
    if len(parts) != 2 or not parts[0].isdigit():
        raise MigrationError(f"Некоректне ім'я файлу міграції: {path.name}")
    return parts[0], parts[1]


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _split_statements(sql: str) -> list[str]:
    cleaned_lines = [
        line for line in sql.splitlines() if not line.lstrip().startswith("--")
    ]
    cleaned_sql = "\n".join(cleaned_lines)
    return [stmt.strip() for stmt in cleaned_sql.split(";") if stmt.strip()]


def _is_non_transactional(sql: str) -> bool:
    cleaned = sql.lstrip("\ufeff")
    return any(
        line.strip().lower() == "-- no-transaction"
        for line in cleaned.splitlines()[:5]
    )


def run_migrations(
    dsn: str,
    migrations_dir: Path = MIGRATIONS_DIR,
    include_seed: bool = True,
) -> list[str]:
    files = sorted(migrations_dir.glob("*.sql"))
    if not include_seed:
        files = [f for f in files if not f.stem.endswith("_seed_data")]

    file_map: dict[str, tuple[str, Path, str, str]] = {}
    for path in files:
        version, name = _parse_migration_filename(path)
        sql = path.read_text(encoding="utf-8")
        file_map[version] = (name, path, sql, _sha256(sql))

    applied_now: list[str] = []

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK_ID,))
        try:
            conn.execute(CREATE_HISTORY_TABLE_SQL)

            rows = conn.execute(
                "SELECT version, name, checksum, success "
                "FROM schema_migrations ORDER BY version"
            ).fetchall()

            applied_versions: set[str] = set()
            max_applied_version: str | None = None

            for version, name, stored_checksum, success in rows:
                if not success:
                    raise MigrationError(
                        f"Міграція {version}_{name} позначена як неуспішна (success = FALSE). "
                        "Потрібне ручне виправлення стану БД перед продовженням."
                    )
                if version not in file_map:
                    raise MigrationError(
                        f"Виконана міграція {version}_{name} відсутня у каталозі migrations/."
                    )
                _, _, _, actual_checksum = file_map[version]
                if stored_checksum != actual_checksum:
                    raise MigrationError(
                        f"Порушено незмінність міграції {version}_{name}: "
                        f"чек-сума в БД ({stored_checksum[:12]}...) != файлу ({actual_checksum[:12]}...)."
                    )
                applied_versions.add(version)
                max_applied_version = version

            for version in sorted(file_map.keys()):
                if version in applied_versions:
                    continue

                name, _, sql, checksum = file_map[version]

                if max_applied_version is not None and version < max_applied_version:
                    raise MigrationError(
                        f"Міграція {version}_{name} має версію меншу за вже виконану {max_applied_version}."
                    )

                start = time.perf_counter()

                if _is_non_transactional(sql):
                    try:
                        for statement in _split_statements(sql):
                            conn.execute(statement)
                    except Exception as exc:
                        elapsed_ms = int((time.perf_counter() - start) * 1000)
                        conn.execute(
                            "INSERT INTO schema_migrations "
                            "(version, name, checksum, execution_time_ms, success) "
                            "VALUES (%s, %s, %s, %s, FALSE)",
                            (version, name, checksum, elapsed_ms),
                        )
                        raise MigrationError(
                            f"Помилка позатранзакційної міграції {version}_{name}: {exc}"
                        ) from exc

                    elapsed_ms = int((time.perf_counter() - start) * 1000)
                    conn.execute(
                        "INSERT INTO schema_migrations "
                        "(version, name, checksum, execution_time_ms, success) "
                        "VALUES (%s, %s, %s, %s, TRUE)",
                        (version, name, checksum, elapsed_ms),
                    )
                else:
                    with conn.transaction():
                        conn.execute(sql)
                        elapsed_ms = int((time.perf_counter() - start) * 1000)
                        conn.execute(
                            "INSERT INTO schema_migrations "
                            "(version, name, checksum, execution_time_ms, success) "
                            "VALUES (%s, %s, %s, %s, TRUE)",
                            (version, name, checksum, elapsed_ms),
                        )

                applied_now.append(f"{version}_{name}")
                max_applied_version = version
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK_ID,))

    return applied_now


if __name__ == "__main__":
    applied = run_migrations(settings.psycopg_dsn, include_seed=True)
    if applied:
        print("Applied migrations:", ", ".join(applied))
    else:
        print("Database is up to date (0 pending migrations).")