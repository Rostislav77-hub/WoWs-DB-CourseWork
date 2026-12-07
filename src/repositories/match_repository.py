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

    # ------------------------------------------------------------------
    # Аналітичні запити (CTE, агрегації, віконні функції)
    # ------------------------------------------------------------------

    def get_server_match_summary(self) -> list[dict[str, Any]]:
        """
        Зведена аналітика по серверах через два окремі CTE,
        щоб уникнути дублювання рядків (fan-out) при підрахунку середньої тривалості матчу.
        """
        match_agg = (
            select(
                Match.server_id.label("server_id"),
                func.count(Match.match_id).label("total_matches"),
                func.coalesce(func.avg(Match.duration), 0).label("avg_duration"),
            )
            .group_by(Match.server_id)
            .cte("match_agg")
        )

        participant_agg = (
            select(
                Match.server_id.label("server_id"),
                func.count(MatchPlayer.player_id).label("total_participations"),
                func.coalesce(func.avg(MatchPlayer.score), 0).label("avg_score"),
                func.coalesce(func.sum(MatchPlayer.kills), 0).label("total_kills"),
            )
            .join(MatchPlayer, MatchPlayer.match_id == Match.match_id)
            .group_by(Match.server_id)
            .cte("participant_agg")
        )

        total_matches_col = func.coalesce(match_agg.c.total_matches, 0)

        stmt = (
            select(
                Server.server_id,
                Server.name.label("server_name"),
                total_matches_col.label("total_matches"),
                func.coalesce(match_agg.c.avg_duration, 0).label("avg_duration"),
                func.coalesce(participant_agg.c.total_participations, 0).label(
                    "total_participations"
                ),
                func.coalesce(participant_agg.c.avg_score, 0).label("avg_score"),
                func.coalesce(participant_agg.c.total_kills, 0).label("total_kills"),
            )
            .outerjoin(match_agg, match_agg.c.server_id == Server.server_id)
            .outerjoin(participant_agg, participant_agg.c.server_id == Server.server_id)
            .order_by(desc(total_matches_col), Server.server_id.asc())
        )

        rows = self.session.execute(stmt).all()
        return [
            {
                "server_id": row.server_id,
                "server_name": row.server_name,
                "total_matches": int(row.total_matches),
                "avg_duration": round(float(row.avg_duration), 2),
                "total_participations": int(row.total_participations),
                "avg_score": round(float(row.avg_score), 2),
                "total_kills": int(row.total_kills),
            }
            for row in rows
        ]

    def get_player_combat_stats(
        self,
        player_id: int,
        *,
        include_deleted: bool = False,
    ) -> dict[str, Any] | None:
        """Бойова статистика гравця (вінрейт, K/D, середній рахунок, ресурси)."""
        stmt = (
            select(
                Player.player_id,
                Player.nickname,
                Player.rating,
                Player.deleted_at,
                func.count(MatchPlayer.match_id).label("matches_played"),
                func.count(MatchPlayer.match_id)
                .filter(MatchPlayer.result == "Victory")
                .label("wins"),
                func.count(MatchPlayer.match_id)
                .filter(MatchPlayer.result == "Defeat")
                .label("defeats"),
                func.count(MatchPlayer.match_id)
                .filter(MatchPlayer.result == "Draw")
                .label("draws"),
                func.coalesce(func.sum(MatchPlayer.kills), 0).label("total_kills"),
                func.coalesce(func.sum(MatchPlayer.deaths), 0).label("total_deaths"),
                func.coalesce(func.avg(MatchPlayer.score), 0).label("avg_score"),
                func.coalesce(func.sum(MatchPlayer.resources_earned), 0).label(
                    "total_resources_earned"
                ),
            )
            .outerjoin(MatchPlayer, MatchPlayer.player_id == Player.player_id)
            .where(Player.player_id == player_id)
            .group_by(
                Player.player_id,
                Player.nickname,
                Player.rating,
                Player.deleted_at,
            )
        )
        if not include_deleted:
            stmt = stmt.where(Player.deleted_at.is_(None))

        row = self.session.execute(stmt).one_or_none()
        if row is None:
            return None

        matches_played = int(row.matches_played)
        wins = int(row.wins)
        total_kills = int(row.total_kills)
        total_deaths = int(row.total_deaths)

        win_rate_pct = (
            round((wins / matches_played) * 100, 2) if matches_played > 0 else 0.0
        )
        kd_ratio = (
            round(total_kills / total_deaths, 2)
            if total_deaths > 0
            else float(total_kills)
        )

        return {
            "player_id": row.player_id,
            "nickname": row.nickname,
            "rating": row.rating,
            "is_deleted": row.deleted_at is not None,
            "matches_played": matches_played,
            "wins": wins,
            "defeats": int(row.defeats),
            "draws": int(row.draws),
            "win_rate_pct": win_rate_pct,
            "total_kills": total_kills,
            "total_deaths": total_deaths,
            "kd_ratio": kd_ratio,
            "avg_score": round(float(row.avg_score), 2),
            "total_resources_earned": int(row.total_resources_earned),
        }

    def get_player_match_history(
        self,
        player_id: int,
        *,
        limit: int = 10,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Історія останніх матчів гравця (використовує індекс idx_match_player_player_id)."""
        stmt = (
            select(
                Match.match_id,
                Match.match_date,
                Match.duration,
                Server.name.label("server_name"),
                MatchPlayer.result,
                MatchPlayer.score,
                MatchPlayer.resources_earned,
                MatchPlayer.kills,
                MatchPlayer.deaths,
            )
            .join(Match, Match.match_id == MatchPlayer.match_id)
            .join(Server, Server.server_id == Match.server_id)
            .where(MatchPlayer.player_id == player_id)
            .order_by(desc(Match.match_date), desc(Match.match_id))
            .limit(limit)
            .offset(offset)
        )
        rows = self.session.execute(stmt).all()
        return [
            {
                "match_id": row.match_id,
                "match_date": row.match_date,
                "duration": row.duration,
                "server_name": row.server_name,
                "result": row.result,
                "score": row.score,
                "resources_earned": row.resources_earned,
                "kills": row.kills,
                "deaths": row.deaths,
            }
            for row in rows
        ]

    def get_top_players_by_server(
        self,
        *,
        server_id: int | None = None,
        limit_per_server: int = 5,
    ) -> list[dict[str, Any]]:
        """
        Рейтинг активних гравців усередині кожного сервера з віконними функціями
        DENSE_RANK() та середнім рейтингом по серверу (AVG OVER PARTITION BY).
        """
        ranked_base = (
            select(
                Player.player_id,
                Player.nickname,
                Player.server_id,
                Server.name.label("server_name"),
                Player.rating,
                func.dense_rank()
                .over(
                    partition_by=Player.server_id,
                    order_by=desc(Player.rating),
                )
                .label("rank_in_server"),
                func.avg(Player.rating)
                .over(partition_by=Player.server_id)
                .label("server_avg_rating"),
            )
            .join(Server, Server.server_id == Player.server_id)
            .where(Player.deleted_at.is_(None))
        )
        if server_id is not None:
            ranked_base = ranked_base.where(Player.server_id == server_id)

        ranked = ranked_base.cte("ranked_players")

        stmt = (
            select(
                ranked.c.player_id,
                ranked.c.nickname,
                ranked.c.server_id,
                ranked.c.server_name,
                ranked.c.rating,
                ranked.c.rank_in_server,
                ranked.c.server_avg_rating,
            )
            .where(ranked.c.rank_in_server <= limit_per_server)
            .order_by(
                ranked.c.server_id.asc(),
                ranked.c.rank_in_server.asc(),
                ranked.c.player_id.asc(),
            )
        )
        rows = self.session.execute(stmt).all()
        return [
            {
                "player_id": row.player_id,
                "nickname": row.nickname,
                "server_id": row.server_id,
                "server_name": row.server_name,
                "rating": row.rating,
                "rank_in_server": int(row.rank_in_server),
                "server_avg_rating": round(float(row.server_avg_rating), 2),
                "rating_diff_from_avg": round(
                    row.rating - float(row.server_avg_rating), 2
                ),
            }
            for row in rows
        ]