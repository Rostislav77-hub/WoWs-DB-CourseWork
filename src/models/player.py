from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

if TYPE_CHECKING:
    from src.models.inventory import PlayerInventory
    from src.models.match import MatchPlayer
    from src.models.server import Server


class Player(Base):
    __tablename__ = "player"
    __table_args__ = (
        CheckConstraint("level > 0", name="ck_player_level_positive"),
        CheckConstraint("rating >= 0", name="ck_player_rating_non_negative"),
        CheckConstraint("version > 0", name="ck_player_version_positive"),
    )

    player_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    server_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("server.server_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    nickname: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    rating: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)

    server: Mapped[Server] = relationship(back_populates="players")
    inventory_items: Mapped[list[PlayerInventory]] = relationship(
        back_populates="player",
        passive_deletes=True,
    )
    match_results: Mapped[list[MatchPlayer]] = relationship(
        back_populates="player",
        passive_deletes=True,
    )