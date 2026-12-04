from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

if TYPE_CHECKING:
    from src.models.inventory import PlayerInventory


class Item(Base):
    __tablename__ = "item"
    __table_args__ = (
        CheckConstraint(
            "category IN ('Character', 'Ship', 'Resource')",
            name="ck_item_category",
        ),
    )

    item_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    characteristics: Mapped[str | None] = mapped_column(Text, nullable=True)

    inventory_entries: Mapped[list[PlayerInventory]] = relationship(back_populates="item")