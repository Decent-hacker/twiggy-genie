from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.mcp.contracts import Profile


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("budget > 0", name="positive_budget"),
        CheckConstraint(
            "diet IN ('veg','jain','eggetarian','nonveg')", name="known_diet"
        ),
        CheckConstraint(
            "(email IS NULL) = (password_hash IS NULL)", name="paired_credentials"
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    address: Mapped[str]
    city: Mapped[str]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(JSONB)
    budget: Mapped[int]
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]

    def profile(self) -> Profile:
        return Profile.model_validate(self, from_attributes=True)


class Login(Base):
    __tablename__ = "logins"
    digest: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[float] = mapped_column(index=True)


class Basket(Base):
    __tablename__ = "carts"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    items: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    limits: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    preview_owner: Mapped[str | None]
    preview: Mapped[dict | None] = mapped_column(JSONB)
    expires_at: Mapped[float | None]
    invite_digest: Mapped[str | None] = mapped_column(unique=True)
    invite_until: Mapped[float | None]

    def stop_sharing(self) -> None:
        self.invite_digest = self.invite_until = None


class Purchase(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[float]
    address: Mapped[str]
    city: Mapped[str]
