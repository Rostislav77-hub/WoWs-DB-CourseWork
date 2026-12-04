from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

if TYPE_CHECKING:
    from src.models.match import Match
    from src.models.player import Player


class Server(Base):
    __tablename__ = "server"
    __table_args__ = (
        CheckConstraint("max_capacity > 0", name="ck_server_max_capacity_positive"),
    )

    server_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    region: Mapped[str] = mapped_column(String(50), nullable=False)
    max_capacity: Mapped[int] = mapped_column(Integer, nullable=False)

    players: Mapped[list[Player]] = relationship(back_populates="server")
    matches: Mapped[list[Match]] = relationship(back_populates="server")