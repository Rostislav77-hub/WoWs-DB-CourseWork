from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, desc, func, select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from src.models.match import Match, MatchPlayer
from src.models.player import Player
from src.models.server import Server


class MatchRepository:
    """Репозиторій для операцій з матчами, учасниками, optimistic lock та аналітикою."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Допоміжні перевірки для сервісного шару
    # ------------------------------------------------------------------

    def server_exists(self, server_id: int) -> bool:
        stmt = select(Server.server_id).where(Server.server_id == server_id)
        return self.session.scalar(stmt) is not None

    def get_active_players_by_ids(self, player_ids: Sequence[int]) -> list[Player]:
        if not player_ids:
            return []
        stmt = (
            select(Player)
            .where(
                Player.player_id.in_(player_ids),
                Player.deleted_at.is_(None),
            )
            .order_by(Player.player_id.asc())
        )
        return list(self.session.scalars(stmt).all())

    # ------------------------------------------------------------------
    # CRUD та каскадний Hard Delete
    # ------------------------------------------------------------------

    def create_match(
        self,
        *,
        server_id: int,
        duration: int,
        match_date: datetime | None = None,
    ) -> Match:
        match = (
            Match(server_id=server_id, duration=duration, match_date=match_date)
            if match_date is not None
            else Match(server_id=server_id, duration=duration)
        )
        self.session.add(match)
        self.session.flush()
        return match

    def add_participants(
        self,
        match_id: int,
        participants_data: Sequence[dict[str, Any]],
    ) -> list[MatchPlayer]:
        participants = [
            MatchPlayer(
                match_id=match_id,
                player_id=item["player_id"],
                result=item["result"],
                score=item.get("score", 0),
                resources_earned=item.get("resources_earned", 0),
                kills=item.get("kills", 0),
                deaths=item.get("deaths", 0),
            )
            for item in participants_data
        ]
        self.session.add_all(participants)
        self.session.flush()
        return participants

    def get_match_by_id(
        self,
        match_id: int,
        *,
        include_participants: bool = True,
    ) -> Match | None:
        stmt = select(Match).where(Match.match_id == match_id)
        if include_participants:
            stmt = stmt.options(
                joinedload(Match.server),
                selectinload(Match.participants).joinedload(MatchPlayer.player),
            )
        return self.session.scalars(stmt).unique().one_or_none()

    def list_matches_by_server(
        self,
        server_id: int,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Match]:
        stmt = (
            select(Match)
            .where(Match.server_id == server_id)
            .options(selectinload(Match.participants))
        )
        if date_from is not None:
            stmt = stmt.where(Match.match_date >= date_from)
        if date_to is not None:
            stmt = stmt.where(Match.match_date <= date_to)

        stmt = (
            stmt.order_by(desc(Match.match_date), desc(Match.match_id))
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt).all())

    def delete_match(self, match_id: int) -> bool:
        """Жорстке видалення матчу; записи match_player видаляються через ON DELETE CASCADE."""
        self.session.flush()
        stmt = delete(Match).where(Match.match_id == match_id)
        result = self.session.execute(stmt)
        deleted = (result.rowcount or 0) > 0
        if deleted:
            self.session.expire_all()
        return deleted

    # ------------------------------------------------------------------
    # Optimistic Locking (конкурентне оновлення рейтингу гравця)
    # ------------------------------------------------------------------

    def update_player_rating_optimistic(
        self,
        *,
        player_id: int,
        new_rating: int,
        expected_version: int,
    ) -> Player | None:
        """
        Оновлює рейтинг і збільшує version лише за збігу expected_version.
        Повертає оновленого гравця або None, якщо версія застаріла / гравець видалений.
        """
        stmt = (
            update(Player)
            .where(
                Player.player_id == player_id,
                Player.version == expected_version,
                Player.deleted_at.is_(None),
            )
            .values(
                rating=new_rating,
                version=Player.version + 1,
            )
            .execution_options(synchronize_session=False)
        )
        result = self.session.execute(stmt)
        if (result.rowcount or 0) == 0:
            return None

        refresh_stmt = (
            select(Player)
            .where(Player.player_id == player_id)
            .execution_options(populate_existing=True)
        )
        return self.session.scalars(refresh_stmt).one()
