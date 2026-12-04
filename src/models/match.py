from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

if TYPE_CHECKING:
    from src.models.player import Player
    from src.models.server import Server


class Match(Base):
    __tablename__ = "match"
    __table_args__ = (
        CheckConstraint("duration > 0", name="ck_match_duration_positive"),
    )

    match_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    server_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("server.server_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    match_date: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    duration: Mapped[int] = mapped_column(Integer, nullable=False)

    server: Mapped[Server] = relationship(back_populates="matches")
    participants: Mapped[list[MatchPlayer]] = relationship(
        back_populates="match",
        passive_deletes=True,
    )


class MatchPlayer(Base):
    __tablename__ = "match_player"
    __table_args__ = (
        CheckConstraint(
            "result IN ('Victory', 'Defeat', 'Draw')",
            name="ck_mp_result",
        ),
        CheckConstraint("score >= 0", name="ck_mp_score"),
        CheckConstraint("resources_earned >= 0", name="ck_mp_resources_earned"),
        CheckConstraint("kills >= 0", name="ck_mp_kills"),
        CheckConstraint("deaths >= 0", name="ck_mp_deaths"),
    )

    match_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("match.match_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    player_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("player.player_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    result: Mapped[str] = mapped_column(String(20), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resources_earned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kills: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deaths: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    match: Mapped[Match] = relationship(back_populates="participants")
    player: Mapped[Player] = relationship(back_populates="match_results")