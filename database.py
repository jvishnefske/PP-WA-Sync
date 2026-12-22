"""Links between PayPal recurring profiles and Wild Apricot contacts, and processed payments."""

from sqlalchemy import Boolean, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

import settings


class Base(DeclarativeBase):
    pass


class Link(Base):
    __tablename__ = "link"

    recurring_id: Mapped[str] = mapped_column(String, primary_key=True, autoincrement=False)
    wa_id: Mapped[int] = mapped_column(Integer)
    ended: Mapped[bool] = mapped_column(Boolean, default=False)

    def __repr__(self):
        return f"<Link(recurring_id={self.recurring_id!r}, wa_id={self.wa_id})>"


class Status(Base):
    __tablename__ = "status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    skip: Mapped[int] = mapped_column(Integer, default=0)
    complete: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    def __repr__(self):
        return f"<Status(id={self.id}, skip={self.skip}, complete={self.complete})>"


class Payment(Base):
    __tablename__ = "payment"

    pp_transaction_id: Mapped[str] = mapped_column(String, primary_key=True, autoincrement=False)
    wa_payment_id: Mapped[str | None] = mapped_column(String, nullable=True)

    def __repr__(self):
        return f"<Payment(pp_transaction_id={self.pp_transaction_id!r}, wa_payment_id={self.wa_payment_id!r})>"


def open_session(url=None):
    """Create the tables if needed and return a new session bound to ``url``."""
    engine = create_engine(url or settings.database_url())
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()
