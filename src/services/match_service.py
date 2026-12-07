from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from src.exceptions import (
    ConflictError,
    NotFoundError,
    OptimisticLockError,
    ValidationError,
)
from src.models.match import Match
from src.models.player import Player
from src.repositories.match_repository import MatchRepository

VALID_MATCH_RESULTS = frozenset({"Victory", "Defeat", "Draw"})

RATING_DELTAS: dict[str, int] = {
    "Victory": 25,
    "Defeat": -15,
    "Draw": 5,
}


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def calculate_rating_delta(result: str) -> int:
    """Повертає зміну рейтингу за підсумком матчу."""
    if result not in RATING_DELTAS:
        raise ValidationError(
            f"Некоректний результат матчу '{result}'. Допустимі: {sorted(VALID_MATCH_RESULTS)}."
        )
    return RATING_DELTAS[result]


def validate_pagination(limit: int, offset: int, *, max_limit: int = 100) -> None:
    if not _is_strict_int(limit) or limit < 1 or limit > max_limit:
        raise ValidationError(f"Параметр limit має бути в межах від 1 до {max_limit}.")
    if not _is_strict_int(offset) or offset < 0:
        raise ValidationError("Параметр offset не може бути від'ємним.")


def validate_match_payload(
    *,
    duration: int,
    participants: Sequence[dict[str, Any]],
) -> None:
    """Чиста валідація даних матчу до звернення в БД."""
    if not _is_strict_int(duration) or duration <= 0:
        raise ValidationError("Тривалість матчу (duration) має бути додатним цілим числом.")

    if not participants:
        raise ValidationError("У матчі має бути щонайменше один учасник.")

    seen_player_ids: set[int] = set()
    for idx, item in enumerate(participants):
        if "player_id" not in item or not _is_strict_int(item["player_id"]) or item["player_id"] <= 0:
            raise ValidationError(f"Учасник #{idx}: некоректний player_id.")

        player_id = item["player_id"]
        if player_id in seen_player_ids:
            raise ConflictError(f"Гравець player_id={player_id} вказаний у матчі двічі.")
        seen_player_ids.add(player_id)

        result = item.get("result")
        if result not in VALID_MATCH_RESULTS:
            raise ValidationError(
                f"Учасник player_id={player_id}: некоректний result '{result}'."
            )

        for field in ("score", "resources_earned", "kills", "deaths"):
            val = item.get(field, 0)
            if not _is_strict_int(val) or val < 0:
                raise ValidationError(
                    f"Учасник player_id={player_id}: поле '{field}' має бути цілим числом >= 0."
                )


class MatchService:
    """Сервісний шар для проведення матчів, optimistic locking та аналітики."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = MatchRepository(session)

    # ------------------------------------------------------------------
    # Транзакційне проведення матчу (Atomic Write + Optimistic Lock)
    # ------------------------------------------------------------------

    def record_match(
        self,
        *,
        server_id: int,
        duration: int,
        participants: Sequence[dict[str, Any]],
        match_date: datetime | None = None,
    ) -> Match:
        """
        Атомарно створює матч, додає результати учасників та оновлює рейтинг
        кожного гравця з перевіркою версії (optimistic locking).
        """
        validate_match_payload(duration=duration, participants=participants)

        try:
            if not self.repo.server_exists(server_id):
                raise NotFoundError(f"Сервер server_id={server_id} не знайдено.")

            requested_ids = [item["player_id"] for item in participants]
            active_players = self.repo.get_active_players_by_ids(requested_ids)
            players_by_id = {player.player_id: player for player in active_players}

            missing_ids = [pid for pid in requested_ids if pid not in players_by_id]
            if missing_ids:
                raise NotFoundError(
                    f"Активних гравців не знайдено (або видалено): {missing_ids}."
                )

            match = self.repo.create_match(
                server_id=server_id,
                duration=duration,
                match_date=match_date,
            )
            self.repo.add_participants(match.match_id, participants)

            for item in participants:
                player = players_by_id[item["player_id"]]
                delta = calculate_rating_delta(item["result"])
                new_rating = max(0, player.rating + delta)

                updated = self.repo.update_player_rating_optimistic(
                    player_id=player.player_id,
                    new_rating=new_rating,
                    expected_version=player.version,
                )
                if updated is None:
                    raise OptimisticLockError(
                        f"Конфлікт версій при оновленні рейтингу гравця player_id={player.player_id}."
                    )

            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

        created = self.repo.get_match_by_id(match.match_id, include_participants=True)
        assert created is not None
        return created

    # ------------------------------------------------------------------
    # Читання та жорстке видалення матчів (Hard Delete + CASCADE)
    # ------------------------------------------------------------------

    def get_match(self, match_id: int, *, include_participants: bool = True) -> Match:
        match = self.repo.get_match_by_id(
            match_id, include_participants=include_participants
        )
        if match is None:
            raise NotFoundError(f"Матч match_id={match_id} не знайдено.")
        return match

    def list_server_matches(
        self,
        server_id: int,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Match]:
        validate_pagination(limit, offset)
        if date_from is not None and date_to is not None and date_from > date_to:
            raise ValidationError("Дата початку (date_from) не може бути пізнішою за date_to.")

        if not self.repo.server_exists(server_id):
            raise NotFoundError(f"Сервер server_id={server_id} не знайдено.")

        return self.repo.list_matches_by_server(
            server_id,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )

    def delete_match(self, match_id: int) -> None:
        """Жорстко видаляє матч разом із записами match_player через ON DELETE CASCADE."""
        try:
            deleted = self.repo.delete_match(match_id)
            if not deleted:
                raise NotFoundError(f"Матч match_id={match_id} не знайдено.")
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    # ------------------------------------------------------------------
    # Optimistic Locking (явне оновлення рейтингу з перевіркою версії)
    # ------------------------------------------------------------------

    def update_player_rating(
        self,
        *,
        player_id: int,
        new_rating: int,
        expected_version: int,
    ) -> Player:
        """
        Оновлює рейтинг гравця за механізмом optimistic locking.
        Викидає OptimisticLockError, якщо інша транзакція вже змінила рядок.
        """
        if not _is_strict_int(new_rating) or new_rating < 0:
            raise ValidationError("Рейтинг (new_rating) має бути цілим числом >= 0.")
        if not _is_strict_int(expected_version) or expected_version < 1:
            raise ValidationError("Очікувана версія (expected_version) має бути >= 1.")

        try:
            updated = self.repo.update_player_rating_optimistic(
                player_id=player_id,
                new_rating=new_rating,
                expected_version=expected_version,
            )
            if updated is None:
                active = self.repo.get_active_players_by_ids([player_id])
                if not active:
                    raise NotFoundError(
                        f"Активного гравця player_id={player_id} не знайдено."
                    )
                raise OptimisticLockError(
                    f"Версія гравця player_id={player_id} застаріла (очікувалась {expected_version})."
                )
            self.session.commit()
            return updated
        except Exception:
            self.session.rollback()
            raise

    # ------------------------------------------------------------------
    # Аналітичні методи
    # ------------------------------------------------------------------

    def get_server_match_summary(self) -> list[dict[str, Any]]:
        return self.repo.get_server_match_summary()

    def get_player_combat_stats(
        self,
        player_id: int,
        *,
        include_deleted: bool = False,
    ) -> dict[str, Any]:
        stats = self.repo.get_player_combat_stats(
            player_id, include_deleted=include_deleted
        )
        if stats is None:
            raise NotFoundError(f"Гравця player_id={player_id} не знайдено.")
        return stats

    def get_player_match_history(
        self,
        player_id: int,
        *,
        limit: int = 10,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        validate_pagination(limit, offset)
        # Перевіряємо існування гравця (включно з soft-deleted, бо історія боїв зберігається)
        if self.repo.get_player_combat_stats(player_id, include_deleted=True) is None:
            raise NotFoundError(f"Гравця player_id={player_id} не знайдено.")
        return self.repo.get_player_match_history(
            player_id, limit=limit, offset=offset
        )

    def get_top_players_by_server(
        self,
        *,
        server_id: int | None = None,
        limit_per_server: int = 5,
    ) -> list[dict[str, Any]]:
        if not _is_strict_int(limit_per_server) or limit_per_server < 1 or limit_per_server > 100:
            raise ValidationError("limit_per_server має бути в межах від 1 до 100.")
        if server_id is not None and not self.repo.server_exists(server_id):
            raise NotFoundError(f"Сервер server_id={server_id} не знайдено.")

        return self.repo.get_top_players_by_server(
            server_id=server_id,
            limit_per_server=limit_per_server,
        )