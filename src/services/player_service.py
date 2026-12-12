from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from src.exceptions import (
    ConflictError,
    InsufficientResourcesError,
    NotFoundError,
    ServerCapacityError,
    ValidationError,
)
from src.repositories.player_repository import PlayerRepository

VALID_ITEM_CATEGORIES = frozenset({"Character", "Ship", "Resource"})
UPGRADEABLE_CATEGORIES = frozenset({"Character", "Ship"})

_NICKNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ----------------------------------------------------------------------
# Pure validation & calculation helpers (covered by unit tests)
# ----------------------------------------------------------------------


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_pagination(limit: int, offset: int) -> tuple[int, int]:
    if not _is_int(limit) or limit <= 0 or limit > 200:
        raise ValidationError("limit must be an integer between 1 and 200.")
    if not _is_int(offset) or offset < 0:
        raise ValidationError("offset must be a non-negative integer.")
    return limit, offset


def validate_server_payload(
    name: str,
    region: str,
    max_capacity: int,
) -> tuple[str, str, int]:
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Server name must be a non-empty string.")
    clean_name = name.strip()
    if len(clean_name) > 255:
        raise ValidationError("Server name cannot exceed 255 characters.")

    if not isinstance(region, str) or not region.strip():
        raise ValidationError("Server region must be a non-empty string.")
    clean_region = region.strip()
    if len(clean_region) > 50:
        raise ValidationError("Server region cannot exceed 50 characters.")

    if not _is_int(max_capacity) or max_capacity <= 0:
        raise ValidationError("max_capacity must be a positive integer.")

    return clean_name, clean_region, max_capacity


def validate_nickname(nickname: str) -> str:
    if not isinstance(nickname, str):
        raise ValidationError("Nickname must be a string.")
    clean = nickname.strip()
    if not _NICKNAME_RE.match(clean):
        raise ValidationError(
            "Nickname must be 3-32 characters long and contain only letters, digits, '_' or '-'."
        )
    return clean


def validate_email(email: str) -> str:
    if not isinstance(email, str):
        raise ValidationError("Email must be a string.")
    clean = email.strip().lower()
    if not clean or len(clean) > 255 or not _EMAIL_RE.match(clean):
        raise ValidationError("Invalid email format.")
    return clean


def validate_player_payload(
    nickname: str,
    email: str,
    *,
    level: int = 1,
    rating: int = 1000,
) -> dict[str, Any]:
    clean_nickname = validate_nickname(nickname)
    clean_email = validate_email(email)

    if not _is_int(level) or level <= 0:
        raise ValidationError("Player level must be a positive integer.")
    if not _is_int(rating) or rating < 0:
        raise ValidationError("Player rating must be a non-negative integer.")

    return {
        "nickname": clean_nickname,
        "email": clean_email,
        "level": level,
        "rating": rating,
    }


def validate_item_payload(
    name: str,
    category: str,
    characteristics: str | None = None,
) -> dict[str, Any]:
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Item name must be a non-empty string.")
    clean_name = name.strip()
    if len(clean_name) > 255:
        raise ValidationError("Item name cannot exceed 255 characters.")

    if category not in VALID_ITEM_CATEGORIES:
        allowed = ", ".join(sorted(VALID_ITEM_CATEGORIES))
        raise ValidationError(f"Item category must be one of: {allowed}.")

    clean_chars: str | None = None
    if characteristics is not None:
        if not isinstance(characteristics, str):
            raise ValidationError("Item characteristics must be a string or None.")
        clean_chars = characteristics.strip() or None

    return {
        "name": clean_name,
        "category": category,
        "characteristics": clean_chars,
    }


def calculate_upgrade_cost(current_level: int, levels: int = 1) -> int:
    """Розраховує вартість прокачки предмета у ресурсах на вказану кількість рівнів."""
    if not _is_int(current_level) or current_level < 0:
        raise ValidationError("current_level must be a non-negative integer.")
    if not _is_int(levels) or levels <= 0:
        raise ValidationError("levels must be a positive integer.")

    return sum(50 + (current_level + step) * 25 for step in range(levels))


# ----------------------------------------------------------------------
# Service layer
# ----------------------------------------------------------------------


class PlayerService:
    """Бізнес-логіка та транзакції для серверів, гравців і інвентарю (Блок 2)."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = PlayerRepository(session)

    # ------------------------------------------------------------------
    # Servers
    # ------------------------------------------------------------------

    def create_server(
        self,
        name: str,
        region: str,
        max_capacity: int,
    ) -> dict[str, Any]:
        clean_name, clean_region, capacity = validate_server_payload(
            name, region, max_capacity
        )
        try:
            server = self.repo.create_server(clean_name, clean_region, capacity)
            self.session.commit()
            return server
        except Exception:
            self.session.rollback()
            raise

    def get_server(self, server_id: int) -> dict[str, Any]:
        server = self.repo.get_server_by_id(server_id)
        if server is None:
            raise NotFoundError(f"Server {server_id} not found.")
        return server

    def list_servers(
        self,
        *,
        region: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        limit, offset = validate_pagination(limit, offset)
        clean_region = region.strip() if isinstance(region, str) else None
        return self.repo.list_servers(
            region=clean_region, limit=limit, offset=offset
        )

    def update_server(
        self,
        server_id: int,
        *,
        name: str | None = None,
        region: str | None = None,
        max_capacity: int | None = None,
    ) -> dict[str, Any]:
        if name is not None:
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 255:
                raise ValidationError("Server name must be a non-empty string up to 255 chars.")
            name = name.strip()
        if region is not None:
            if not isinstance(region, str) or not region.strip() or len(region.strip()) > 50:
                raise ValidationError("Server region must be a non-empty string up to 50 chars.")
            region = region.strip()
        if max_capacity is not None and (not _is_int(max_capacity) or max_capacity <= 0):
            raise ValidationError("max_capacity must be a positive integer.")

        try:
            server = self.repo.get_server_by_id(server_id, for_update=True)
            if server is None:
                raise NotFoundError(f"Server {server_id} not found.")

            if max_capacity is not None:
                active_players = self.repo.count_active_players_on_server(server_id)
                if max_capacity < active_players:
                    raise ConflictError(
                        f"Cannot reduce max_capacity to {max_capacity}: "
                        f"server already has {active_players} active players."
                    )

            updated = self.repo.update_server(
                server_id,
                name=name,
                region=region,
                max_capacity=max_capacity,
            )
            self.session.commit()
            assert updated is not None
            return updated
        except Exception:
            self.session.rollback()
            raise

    def delete_server(self, server_id: int) -> None:
        try:
            deleted = self.repo.delete_server(server_id)
            if not deleted:
                raise NotFoundError(f"Server {server_id} not found.")
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    # ------------------------------------------------------------------
    # Players & registration transaction
    # ------------------------------------------------------------------

    def register_player(
        self,
        server_id: int,
        nickname: str,
        email: str,
        *,
        level: int = 1,
        rating: int = 1000,
    ) -> dict[str, Any]:
        """Атомарна реєстрація гравця з блокуванням сервера та перевіркою max_capacity."""
        payload = validate_player_payload(
            nickname, email, level=level, rating=rating
        )

        try:
            server = self.repo.get_server_by_id(server_id, for_update=True)
            if server is None:
                raise NotFoundError(f"Server {server_id} not found.")

            active_count = self.repo.count_active_players_on_server(server_id)
            if active_count >= server["max_capacity"]:
                raise ServerCapacityError(
                    f"Server '{server['name']}' reached its max capacity ({server['max_capacity']})."
                )

            player = self.repo.create_player(
                server_id=server_id,
                nickname=payload["nickname"],
                email=payload["email"],
                level=payload["level"],
                rating=payload["rating"],
            )
            self.session.commit()
            return player
        except Exception:
            self.session.rollback()
            raise

    def get_player(
        self,
        player_id: int,
        *,
        include_deleted: bool = False,
    ) -> dict[str, Any]:
        player = self.repo.get_player_by_id(
            player_id, include_deleted=include_deleted
        )
        if player is None:
            raise NotFoundError(f"Player {player_id} not found.")
        return player

    def list_players(
        self,
        *,
        server_id: int | None = None,
        min_rating: int | None = None,
        include_deleted: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        limit, offset = validate_pagination(limit, offset)
        if min_rating is not None and (not _is_int(min_rating) or min_rating < 0):
            raise ValidationError("min_rating must be a non-negative integer.")
        return self.repo.list_players(
            server_id=server_id,
            min_rating=min_rating,
            include_deleted=include_deleted,
            limit=limit,
            offset=offset,
        )

    def update_player_profile(
        self,
        player_id: int,
        *,
        nickname: str | None = None,
        email: str | None = None,
        level: int | None = None,
    ) -> dict[str, Any]:
        clean_nickname = validate_nickname(nickname) if nickname is not None else None
        clean_email = validate_email(email) if email is not None else None
        if level is not None and (not _is_int(level) or level <= 0):
            raise ValidationError("Player level must be a positive integer.")

        try:
            updated = self.repo.update_player_profile(
                player_id,
                nickname=clean_nickname,
                email=clean_email,
                level=level,
            )
            if updated is None:
                raise NotFoundError(f"Active player {player_id} not found.")
            self.session.commit()
            return updated
        except Exception:
            self.session.rollback()
            raise

    def soft_delete_player(self, player_id: int) -> dict[str, Any]:
        """М'яке видалення гравця (встановлення deleted_at без втрати історії матчів)."""
        try:
            deleted = self.repo.soft_delete_player(player_id)
            if deleted is None:
                raise NotFoundError(
                    f"Active player {player_id} not found or already deleted."
                )
            self.session.commit()
            return deleted
        except Exception:
            self.session.rollback()
            raise

    # ------------------------------------------------------------------
    # Items
    # ------------------------------------------------------------------

    def create_item(
        self,
        name: str,
        category: str,
        characteristics: str | None = None,
    ) -> dict[str, Any]:
        payload = validate_item_payload(name, category, characteristics)
        try:
            item = self.repo.create_item(
                payload["name"],
                payload["category"],
                payload["characteristics"],
            )
            self.session.commit()
            return item
        except Exception:
            self.session.rollback()
            raise

    def get_item(self, item_id: int) -> dict[str, Any]:
        item = self.repo.get_item_by_id(item_id)
        if item is None:
            raise NotFoundError(f"Item {item_id} not found.")
        return item

    def list_items(
        self,
        *,
        category: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        limit, offset = validate_pagination(limit, offset)
        if category is not None and category not in VALID_ITEM_CATEGORIES:
            allowed = ", ".join(sorted(VALID_ITEM_CATEGORIES))
            raise ValidationError(f"Item category must be one of: {allowed}.")
        return self.repo.list_items(
            category=category, limit=limit, offset=offset
        )

    def update_item(
        self,
        item_id: int,
        *,
        name: str | None = None,
        category: str | None = None,
        characteristics: str | None = None,
    ) -> dict[str, Any]:
        if name is not None:
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 255:
                raise ValidationError("Item name must be a non-empty string up to 255 chars.")
            name = name.strip()
        if category is not None and category not in VALID_ITEM_CATEGORIES:
            allowed = ", ".join(sorted(VALID_ITEM_CATEGORIES))
            raise ValidationError(f"Item category must be one of: {allowed}.")
        if characteristics is not None and not isinstance(characteristics, str):
            raise ValidationError("Item characteristics must be a string.")

        try:
            updated = self.repo.update_item(
                item_id,
                name=name,
                category=category,
                characteristics=characteristics,
            )
            if updated is None:
                raise NotFoundError(f"Item {item_id} not found.")
            self.session.commit()
            return updated
        except Exception:
            self.session.rollback()
            raise

    def delete_item(self, item_id: int) -> None:
        try:
            deleted = self.repo.delete_item(item_id)
            if not deleted:
                raise NotFoundError(f"Item {item_id} not found.")
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    # ------------------------------------------------------------------
    # Inventory & upgrade transaction (Pessimistic Locking)
    # ------------------------------------------------------------------

    def grant_item_to_player(
        self,
        player_id: int,
        item_id: int,
        *,
        quantity: int = 1,
        item_level: int | None = None,
    ) -> dict[str, Any]:
        if not _is_int(quantity) or quantity <= 0:
            raise ValidationError("quantity must be a positive integer.")
        if item_level is not None and (not _is_int(item_level) or item_level < 0):
            raise ValidationError("item_level must be None or a non-negative integer.")

        try:
            player = self.repo.get_player_by_id(player_id, include_deleted=False)
            if player is None:
                raise NotFoundError(f"Active player {player_id} not found.")

            item = self.repo.get_item_by_id(item_id)
            if item is None:
                raise NotFoundError(f"Item {item_id} not found.")

            if item["category"] == "Resource" and item_level is not None:
                raise ValidationError("Resource items cannot have an item_level.")

            effective_level = (
                None
                if item["category"] == "Resource"
                else (item_level if item_level is not None else 1)
            )
            entry = self.repo.add_inventory_item(
                player_id,
                item_id,
                quantity=quantity,
                item_level=effective_level,
            )
            self.session.commit()
            return entry
        except Exception:
            self.session.rollback()
            raise

    def get_player_inventory(self, player_id: int) -> list[dict[str, Any]]:
        player = self.repo.get_player_by_id(player_id, include_deleted=False)
        if player is None:
            raise NotFoundError(f"Active player {player_id} not found.")
        return self.repo.get_player_inventory(player_id)

    def upgrade_inventory_item(
        self,
        player_id: int,
        target_item_id: int,
        resource_item_id: int,
        *,
        resource_cost: int | None = None,
        level_increment: int = 1,
    ) -> dict[str, Any]:
        """Атомарна прокачка корабля/командира із SELECT ... FOR UPDATE на інвентарі."""
        if not _is_int(level_increment) or level_increment <= 0:
            raise ValidationError("level_increment must be a positive integer.")
        if target_item_id == resource_item_id:
            raise ValidationError("target_item_id and resource_item_id must be different.")
        if resource_cost is not None and (not _is_int(resource_cost) or resource_cost <= 0):
            raise ValidationError("resource_cost must be a positive integer.")

        try:
            player = self.repo.get_player_by_id(
                player_id, include_deleted=False, for_update=True
            )
            if player is None:
                raise NotFoundError(f"Active player {player_id} not found.")

            locked = self.repo.lock_inventory_entries(
                player_id, [target_item_id, resource_item_id]
            )

            target_entry = locked.get(target_item_id)
            if target_entry is None:
                raise NotFoundError(
                    f"Target item {target_item_id} not found in player {player_id} inventory."
                )
            if target_entry["item_category"] not in UPGRADEABLE_CATEGORIES:
                raise ValidationError(
                    f"Item '{target_entry['item_name']}' of category "
                    f"'{target_entry['item_category']}' cannot be upgraded."
                )

            current_level = int(target_entry["item_level"] or 0)
            cost = (
                resource_cost
                if resource_cost is not None
                else calculate_upgrade_cost(current_level, level_increment)
            )

            resource_entry = locked.get(resource_item_id)
            if resource_entry is None:
                resource_meta = self.repo.get_item_by_id(resource_item_id)
                if resource_meta is None:
                    raise NotFoundError(f"Resource item {resource_item_id} not found.")
                if resource_meta["category"] != "Resource":
                    raise ValidationError(
                        f"Item '{resource_meta['name']}' is not a Resource."
                    )
                raise InsufficientResourcesError(
                    f"Player {player_id} has 0 of '{resource_meta['name']}', need {cost}."
                )

            if resource_entry["item_category"] != "Resource":
                raise ValidationError(
                    f"Item '{resource_entry['item_name']}' is not a Resource."
                )

            available = int(resource_entry["quantity"])
            if available < cost:
                raise InsufficientResourcesError(
                    f"Insufficient '{resource_entry['item_name']}': have {available}, need {cost}."
                )

            remaining = available - cost
            self.repo.set_inventory_quantity(
                player_id, resource_item_id, remaining
            )
            upgraded = self.repo.increment_inventory_item_level(
                player_id, target_item_id, delta=level_increment
            )
            self.session.commit()

            assert upgraded is not None
            return {
                "player_id": player_id,
                "upgraded_item": upgraded,
                "resource_item_id": resource_item_id,
                "resource_spent": cost,
                "remaining_resource_quantity": remaining,
            }
        except Exception:
            self.session.rollback()
            raise

    # ------------------------------------------------------------------
    # Analytics
    # ------------------------------------------------------------------

    def get_server_load_stats(self) -> list[dict[str, Any]]:
        return self.repo.get_server_load_stats()

    def get_item_popularity_stats(
        self,
        *,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        if category is not None and category not in VALID_ITEM_CATEGORIES:
            allowed = ", ".join(sorted(VALID_ITEM_CATEGORIES))
            raise ValidationError(f"Item category must be one of: {allowed}.")
        return self.repo.get_item_popularity_stats(category=category)