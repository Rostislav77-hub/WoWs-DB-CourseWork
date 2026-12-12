from __future__ import annotations

from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.exceptions import ConflictError


class PlayerRepository:
    """Шар доступу до даних для серверів, гравців, предметів та інвентарю (Блок 2)."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Servers CRUD & locking
    # ------------------------------------------------------------------

    def create_server(
        self,
        name: str,
        region: str,
        max_capacity: int,
    ) -> dict[str, Any]:
        stmt = text(
            """
            INSERT INTO server (name, region, max_capacity)
            VALUES (:name, :region, :max_capacity)
            RETURNING server_id, name, region, max_capacity
            """
        )
        try:
            with self.session.begin_nested():
                row = (
                    self.session.execute(
                        stmt,
                        {
                            "name": name,
                            "region": region,
                            "max_capacity": max_capacity,
                        },
                    )
                    .mappings()
                    .one()
                )
        except IntegrityError as exc:
            raise ConflictError(
                f"Server with name '{name}' already exists."
            ) from exc
        return dict(row)

    def get_server_by_id(
        self,
        server_id: int,
        *,
        for_update: bool = False,
    ) -> dict[str, Any] | None:
        lock_clause = " FOR UPDATE" if for_update else ""
        stmt = text(
            f"""
            SELECT server_id, name, region, max_capacity
            FROM server
            WHERE server_id = :server_id
            {lock_clause}
            """
        )
        row = (
            self.session.execute(stmt, {"server_id": server_id})
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None

    def list_servers(
        self,
        *,
        region: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: dict[str, Any] = {"limit": limit, "offset": offset}

        if region is not None:
            conditions.append("region = :region")
            params["region"] = region

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        stmt = text(
            f"""
            SELECT server_id, name, region, max_capacity
            FROM server
            {where_sql}
            ORDER BY server_id ASC
            LIMIT :limit OFFSET :offset
            """
        )
        rows = self.session.execute(stmt, params).mappings().all()
        return [dict(row) for row in rows]

    def update_server(
        self,
        server_id: int,
        *,
        name: str | None = None,
        region: str | None = None,
        max_capacity: int | None = None,
    ) -> dict[str, Any] | None:
        updates: list[str] = []
        params: dict[str, Any] = {"server_id": server_id}

        if name is not None:
            updates.append("name = :name")
            params["name"] = name
        if region is not None:
            updates.append("region = :region")
            params["region"] = region
        if max_capacity is not None:
            updates.append("max_capacity = :max_capacity")
            params["max_capacity"] = max_capacity

        if not updates:
            return self.get_server_by_id(server_id)

        stmt = text(
            f"""
            UPDATE server
            SET {', '.join(updates)}
            WHERE server_id = :server_id
            RETURNING server_id, name, region, max_capacity
            """
        )
        try:
            with self.session.begin_nested():
                row = self.session.execute(stmt, params).mappings().first()
        except IntegrityError as exc:
            raise ConflictError(
                f"Server update conflicts with existing server constraints."
            ) from exc
        return dict(row) if row is not None else None

    def delete_server(self, server_id: int) -> bool:
        stmt = text(
            """
            DELETE FROM server
            WHERE server_id = :server_id
            RETURNING server_id
            """
        )
        try:
            with self.session.begin_nested():
                row = self.session.execute(
                    stmt, {"server_id": server_id}
                ).first()
        except IntegrityError as exc:
            raise ConflictError(
                f"Cannot delete server {server_id} while players or matches reference it."
            ) from exc
        return row is not None

    def count_active_players_on_server(self, server_id: int) -> int:
        stmt = text(
            """
            SELECT COUNT(*)
            FROM player
            WHERE server_id = :server_id
              AND deleted_at IS NULL
            """
        )
        count = self.session.execute(stmt, {"server_id": server_id}).scalar_one()
        return int(count)

    # ------------------------------------------------------------------
    # Players CRUD, soft delete & locking
    # ------------------------------------------------------------------

    def create_player(
        self,
        server_id: int,
        nickname: str,
        email: str,
        *,
        level: int = 1,
        rating: int = 1000,
    ) -> dict[str, Any]:
        stmt = text(
            """
            INSERT INTO player (server_id, nickname, email, level, rating)
            VALUES (:server_id, :nickname, :email, :level, :rating)
            RETURNING player_id, server_id, nickname, email, created_at,
                      level, rating, version, deleted_at
            """
        )
        try:
            with self.session.begin_nested():
                row = (
                    self.session.execute(
                        stmt,
                        {
                            "server_id": server_id,
                            "nickname": nickname,
                            "email": email,
                            "level": level,
                            "rating": rating,
                        },
                    )
                    .mappings()
                    .one()
                )
        except IntegrityError as exc:
            raise ConflictError(
                f"Player with nickname '{nickname}' or email '{email}' already exists."
            ) from exc
        return dict(row)

    def get_player_by_id(
        self,
        player_id: int,
        *,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> dict[str, Any] | None:
        deleted_filter = "" if include_deleted else " AND deleted_at IS NULL"
        lock_clause = " FOR UPDATE" if for_update else ""
        stmt = text(
            f"""
            SELECT player_id, server_id, nickname, email, created_at,
                   level, rating, version, deleted_at
            FROM player
            WHERE player_id = :player_id{deleted_filter}
            {lock_clause}
            """
        )
        row = (
            self.session.execute(stmt, {"player_id": player_id})
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None

    def list_players(
        self,
        *,
        server_id: int | None = None,
        min_rating: int | None = None,
        include_deleted: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: dict[str, Any] = {"limit": limit, "offset": offset}

        if not include_deleted:
            conditions.append("deleted_at IS NULL")
        if server_id is not None:
            conditions.append("server_id = :server_id")
            params["server_id"] = server_id
        if min_rating is not None:
            conditions.append("rating >= :min_rating")
            params["min_rating"] = min_rating

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        stmt = text(
            f"""
            SELECT player_id, server_id, nickname, email, created_at,
                   level, rating, version, deleted_at
            FROM player
            {where_sql}
            ORDER BY rating DESC, player_id ASC
            LIMIT :limit OFFSET :offset
            """
        )
        rows = self.session.execute(stmt, params).mappings().all()
        return [dict(row) for row in rows]

    def update_player_profile(
        self,
        player_id: int,
        *,
        nickname: str | None = None,
        email: str | None = None,
        level: int | None = None,
    ) -> dict[str, Any] | None:
        updates: list[str] = []
        params: dict[str, Any] = {"player_id": player_id}

        if nickname is not None:
            updates.append("nickname = :nickname")
            params["nickname"] = nickname
        if email is not None:
            updates.append("email = :email")
            params["email"] = email
        if level is not None:
            updates.append("level = :level")
            params["level"] = level

        if not updates:
            return self.get_player_by_id(player_id, include_deleted=False)

        updates.append("version = version + 1")
        stmt = text(
            f"""
            UPDATE player
            SET {', '.join(updates)}
            WHERE player_id = :player_id
              AND deleted_at IS NULL
            RETURNING player_id, server_id, nickname, email, created_at,
                      level, rating, version, deleted_at
            """
        )
        try:
            with self.session.begin_nested():
                row = self.session.execute(stmt, params).mappings().first()
        except IntegrityError as exc:
            raise ConflictError(
                "Nickname or email is already taken by another player."
            ) from exc
        return dict(row) if row is not None else None

    def soft_delete_player(self, player_id: int) -> dict[str, Any] | None:
        stmt = text(
            """
            UPDATE player
            SET deleted_at = CURRENT_TIMESTAMP,
                version = version + 1
            WHERE player_id = :player_id
              AND deleted_at IS NULL
            RETURNING player_id, server_id, nickname, email, created_at,
                      level, rating, version, deleted_at
            """
        )
        row = (
            self.session.execute(stmt, {"player_id": player_id})
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None

    # ------------------------------------------------------------------
    # Items CRUD
    # ------------------------------------------------------------------

    def create_item(
        self,
        name: str,
        category: str,
        characteristics: str | None = None,
    ) -> dict[str, Any]:
        stmt = text(
            """
            INSERT INTO item (name, category, characteristics)
            VALUES (:name, :category, :characteristics)
            RETURNING item_id, name, category, characteristics
            """
        )
        try:
            with self.session.begin_nested():
                row = (
                    self.session.execute(
                        stmt,
                        {
                            "name": name,
                            "category": category,
                            "characteristics": characteristics,
                        },
                    )
                    .mappings()
                    .one()
                )
        except IntegrityError as exc:
            raise ConflictError(
                f"Item with name '{name}' already exists."
            ) from exc
        return dict(row)

    def get_item_by_id(self, item_id: int) -> dict[str, Any] | None:
        stmt = text(
            """
            SELECT item_id, name, category, characteristics
            FROM item
            WHERE item_id = :item_id
            """
        )
        row = (
            self.session.execute(stmt, {"item_id": item_id}).mappings().first()
        )
        return dict(row) if row is not None else None

    def list_items(
        self,
        *,
        category: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: dict[str, Any] = {"limit": limit, "offset": offset}

        if category is not None:
            conditions.append("category = :category")
            params["category"] = category

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        stmt = text(
            f"""
            SELECT item_id, name, category, characteristics
            FROM item
            {where_sql}
            ORDER BY item_id ASC
            LIMIT :limit OFFSET :offset
            """
        )
        rows = self.session.execute(stmt, params).mappings().all()
        return [dict(row) for row in rows]

    def update_item(
        self,
        item_id: int,
        *,
        name: str | None = None,
        category: str | None = None,
        characteristics: str | None = None,
    ) -> dict[str, Any] | None:
        updates: list[str] = []
        params: dict[str, Any] = {"item_id": item_id}

        if name is not None:
            updates.append("name = :name")
            params["name"] = name
        if category is not None:
            updates.append("category = :category")
            params["category"] = category
        if characteristics is not None:
            updates.append("characteristics = :characteristics")
            params["characteristics"] = characteristics

        if not updates:
            return self.get_item_by_id(item_id)

        stmt = text(
            f"""
            UPDATE item
            SET {', '.join(updates)}
            WHERE item_id = :item_id
            RETURNING item_id, name, category, characteristics
            """
        )
        try:
            with self.session.begin_nested():
                row = self.session.execute(stmt, params).mappings().first()
        except IntegrityError as exc:
            raise ConflictError(
                "Item update conflicts with existing item name."
            ) from exc
        return dict(row) if row is not None else None

    def delete_item(self, item_id: int) -> bool:
        stmt = text(
            """
            DELETE FROM item
            WHERE item_id = :item_id
            RETURNING item_id
            """
        )
        try:
            with self.session.begin_nested():
                row = self.session.execute(stmt, {"item_id": item_id}).first()
        except IntegrityError as exc:
            raise ConflictError(
                f"Cannot delete item {item_id} while it exists in player inventories."
            ) from exc
        return row is not None

    # ------------------------------------------------------------------
    # Inventory & pessimistic locking (SELECT ... FOR UPDATE)
    # ------------------------------------------------------------------

    def add_inventory_item(
        self,
        player_id: int,
        item_id: int,
        *,
        quantity: int = 1,
        item_level: int | None = None,
    ) -> dict[str, Any]:
        stmt = text(
            """
            INSERT INTO player_inventory (player_id, item_id, quantity, item_level)
            VALUES (:player_id, :item_id, :quantity, :item_level)
            ON CONFLICT (player_id, item_id) DO UPDATE
            SET quantity = player_inventory.quantity + EXCLUDED.quantity
            RETURNING player_id, item_id, quantity, item_level, acquired_date
            """
        )
        row = (
            self.session.execute(
                stmt,
                {
                    "player_id": player_id,
                    "item_id": item_id,
                    "quantity": quantity,
                    "item_level": item_level,
                },
            )
            .mappings()
            .one()
        )
        return dict(row)

    def get_inventory_entry(
        self,
        player_id: int,
        item_id: int,
        *,
        for_update: bool = False,
    ) -> dict[str, Any] | None:
        lock_clause = " FOR UPDATE OF pi" if for_update else ""
        stmt = text(
            f"""
            SELECT
                pi.player_id,
                pi.item_id,
                pi.quantity,
                pi.item_level,
                pi.acquired_date,
                i.name AS item_name,
                i.category AS item_category
            FROM player_inventory pi
            JOIN item i ON i.item_id = pi.item_id
            WHERE pi.player_id = :player_id
              AND pi.item_id = :item_id
            {lock_clause}
            """
        )
        row = (
            self.session.execute(
                stmt, {"player_id": player_id, "item_id": item_id}
            )
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None

    def lock_inventory_entries(
        self,
        player_id: int,
        item_ids: list[int],
    ) -> dict[int, dict[str, Any]]:
        """Блокує рядки інвентарю гравця у детермінованому порядку (захист від deadlock)."""
        unique_ids = sorted(set(item_ids))
        if not unique_ids:
            return {}

        stmt = text(
            """
            SELECT
                pi.player_id,
                pi.item_id,
                pi.quantity,
                pi.item_level,
                pi.acquired_date,
                i.name AS item_name,
                i.category AS item_category
            FROM player_inventory pi
            JOIN item i ON i.item_id = pi.item_id
            WHERE pi.player_id = :player_id
              AND pi.item_id IN :item_ids
            ORDER BY pi.item_id ASC
            FOR UPDATE OF pi
            """
        ).bindparams(bindparam("item_ids", expanding=True))

        rows = (
            self.session.execute(
                stmt, {"player_id": player_id, "item_ids": unique_ids}
            )
            .mappings()
            .all()
        )
        return {int(row["item_id"]): dict(row) for row in rows}

    def set_inventory_quantity(
        self,
        player_id: int,
        item_id: int,
        new_quantity: int,
    ) -> dict[str, Any] | None:
        """Оновлює залишок ресурсу або видаляє рядок, якщо залишок == 0 (CHECK quantity > 0)."""
        if new_quantity <= 0:
            delete_stmt = text(
                """
                DELETE FROM player_inventory
                WHERE player_id = :player_id
                  AND item_id = :item_id
                """
            )
            self.session.execute(
                delete_stmt, {"player_id": player_id, "item_id": item_id}
            )
            return None

        update_stmt = text(
            """
            UPDATE player_inventory
            SET quantity = :new_quantity
            WHERE player_id = :player_id
              AND item_id = :item_id
            RETURNING player_id, item_id, quantity, item_level, acquired_date
            """
        )
        row = (
            self.session.execute(
                update_stmt,
                {
                    "player_id": player_id,
                    "item_id": item_id,
                    "new_quantity": new_quantity,
                },
            )
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None

    def increment_inventory_item_level(
        self,
        player_id: int,
        item_id: int,
        delta: int = 1,
    ) -> dict[str, Any] | None:
        stmt = text(
            """
            UPDATE player_inventory
            SET item_level = COALESCE(item_level, 0) + :delta
            WHERE player_id = :player_id
              AND item_id = :item_id
            RETURNING player_id, item_id, quantity, item_level, acquired_date
            """
        )
        row = (
            self.session.execute(
                stmt,
                {
                    "player_id": player_id,
                    "item_id": item_id,
                    "delta": delta,
                },
            )
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None

    def get_player_inventory(self, player_id: int) -> list[dict[str, Any]]:
        stmt = text(
            """
            SELECT
                pi.player_id,
                pi.item_id,
                i.name AS item_name,
                i.category,
                i.characteristics,
                pi.quantity,
                pi.item_level,
                pi.acquired_date
            FROM player_inventory pi
            JOIN item i ON i.item_id = pi.item_id
            WHERE pi.player_id = :player_id
            ORDER BY i.category ASC, i.item_id ASC
            """
        )
        rows = (
            self.session.execute(stmt, {"player_id": player_id})
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # Analytics (Block 2)
    # ------------------------------------------------------------------

    def get_server_load_stats(self) -> list[dict[str, Any]]:
        """Завантаженість серверів активними гравцями відносно max_capacity."""
        stmt = text(
            """
            SELECT
                s.server_id,
                s.name AS server_name,
                s.region,
                s.max_capacity,
                COUNT(p.player_id) AS active_players,
                ROUND(COUNT(p.player_id) * 100.0 / s.max_capacity, 2) AS load_percent,
                COALESCE(AVG(p.rating), 0) AS avg_active_rating
            FROM server s
            LEFT JOIN player p
                ON p.server_id = s.server_id
               AND p.deleted_at IS NULL
            GROUP BY s.server_id, s.name, s.region, s.max_capacity
            ORDER BY active_players DESC, s.server_id ASC
            """
        )
        rows = self.session.execute(stmt).mappings().all()
        return [dict(row) for row in rows]

    def get_item_popularity_stats(
        self,
        *,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Популярність предметів серед активних гравців (використовує idx_player_inventory_item_id)."""
        params: dict[str, Any] = {}
        where_sql = ""
        if category is not None:
            where_sql = "WHERE i.category = :category"
            params["category"] = category

        stmt = text(
            f"""
            WITH active_inv AS (
                SELECT
                    pi.item_id,
                    pi.player_id,
                    pi.quantity,
                    pi.item_level
                FROM player_inventory pi
                JOIN player p
                    ON p.player_id = pi.player_id
                   AND p.deleted_at IS NULL
            )
            SELECT
                i.item_id,
                i.name AS item_name,
                i.category,
                COUNT(ai.player_id) AS owners_count,
                COALESCE(SUM(ai.quantity), 0) AS total_quantity,
                AVG(ai.item_level) AS avg_item_level
            FROM item i
            LEFT JOIN active_inv ai ON ai.item_id = i.item_id
            {where_sql}
            GROUP BY i.item_id, i.name, i.category
            ORDER BY owners_count DESC, i.item_id ASC
            """
        )
        rows = self.session.execute(stmt, params).mappings().all()
        return [dict(row) for row in rows]