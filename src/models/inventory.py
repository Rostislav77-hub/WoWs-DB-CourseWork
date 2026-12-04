from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

if TYPE_CHECKING:
    from src.models.item import Item
    from src.models.player import Player


class PlayerInventory(Base):
    __tablename__ = "player_inventory"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_inventory_quantity_positive"),
        CheckConstraint(
            "item_level IS NULL OR item_level >= 0",
            name="ck_inventory_item_level",
        ),
    )

    player_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("player.player_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("item.item_id", ondelete="RESTRICT", onupdate="CASCADE"),
        primary_key=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    item_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    acquired_date: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=func.current_date()
    )

    player: Mapped[Player] = relationship(back_populates="inventory_items")
    item: Mapped[Item] = relationship(back_populates="inventory_entries")