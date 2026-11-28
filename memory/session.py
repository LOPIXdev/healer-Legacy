# -*- coding: utf-8 -*-
"""
Aktif oturum bellegi -- SQLite + SQLAlchemy 2.x
"""
import json
import logging
from datetime import datetime
from typing import Optional, List

from sqlalchemy import (
    create_engine, Column, Integer, String, Text,
    DateTime, ForeignKey, select, delete, func,
)
from sqlalchemy.orm import DeclarativeBase, Session, relationship

import config

logger = logging.getLogger(__name__)

_DB_URL = f"sqlite:///{config.DB_PATH}"
engine = create_engine(_DB_URL, echo=False, connect_args={"check_same_thread": False})


class _Base(DeclarativeBase):
    pass


class ActiveSession(_Base):
    __tablename__ = "active_session"
    id               = Column(Integer, primary_key=True, autoincrement=True)
    user_id          = Column(Integer, nullable=False, index=True, unique=True)
    started_at       = Column(DateTime, default=datetime.utcnow)
    last_active      = Column(DateTime, default=datetime.utcnow)
    last_formulation = Column(Text, nullable=True)   # JSON string
    messages         = relationship(
        "ActiveMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ActiveMessage.id",
    )


class ActiveMessage(_Base):
    __tablename__ = "active_message"
    id         = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, ForeignKey("active_session.id"), nullable=False)
    role       = Column(String(16), nullable=False)   # "user" | "model"
    content    = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    session    = relationship("ActiveSession", back_populates="messages")


_Base.metadata.create_all(engine)


class SessionMemory:
    """Tek kullanici icin aktif oturum yoneticisi."""

    def __init__(self, user_id: int) -> None:
        self.user_id = user_id
        self._ensure_session()

    def _ensure_session(self) -> None:
        with Session(engine) as db:
            row = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            if row is None:
                db.add(ActiveSession(user_id=self.user_id))
                db.commit()

    def add_message(self, role: str, content: str) -> None:
        with Session(engine) as db:
            sess = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            if sess is None:
                return
            sess.last_active = datetime.utcnow()
            db.add(ActiveMessage(session_id=sess.id, role=role, content=content))
            # Pencere siniri
            msgs = db.scalars(
                select(ActiveMessage)
                .where(ActiveMessage.session_id == sess.id)
                .order_by(ActiveMessage.id)
            ).all()
            if len(list(msgs)) > config.SESSION_MAX_MESSAGES:
                all_msgs = list(db.scalars(
                    select(ActiveMessage)
                    .where(ActiveMessage.session_id == sess.id)
                    .order_by(ActiveMessage.id)
                ).all())
                to_delete = all_msgs[: len(all_msgs) - config.SESSION_MAX_MESSAGES]
                for old in to_delete:
                    db.delete(old)
            db.commit()

    def get_history(self) -> List[ActiveMessage]:
        with Session(engine) as db:
            sess = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            if sess is None:
                return []
            return list(db.scalars(
                select(ActiveMessage)
                .where(ActiveMessage.session_id == sess.id)
                .order_by(ActiveMessage.id)
            ).all())

    def get_started_at(self) -> Optional[datetime]:
        with Session(engine) as db:
            sess = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            return sess.started_at if sess else None

    def get_last_formulation(self) -> Optional[dict]:
        with Session(engine) as db:
            sess = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            if sess and sess.last_formulation:
                try:
                    return json.loads(sess.last_formulation)
                except Exception:
                    return None
        return None

    def set_last_formulation(self, formulation: dict) -> None:
        with Session(engine) as db:
            sess = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            if sess:
                sess.last_formulation = json.dumps(formulation, ensure_ascii=False)
                db.commit()

    def get_average_mood(self) -> float:
        formulation = self.get_last_formulation()
        if not formulation:
            return 0.0
        risk = formulation.get("pattern_risk", "none")
        risk_map = {"high": -0.7, "medium": -0.3, "low": -0.1, "none": 0.2}
        return risk_map.get(risk, 0.0)
    def clear(self) -> None:
        with Session(engine) as db:
            sess = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            if sess:
                db.execute(
                    delete(ActiveMessage).where(ActiveMessage.session_id == sess.id)
                )
                sess.last_formulation = None
                sess.started_at = datetime.utcnow()
                sess.last_active = datetime.utcnow()
                db.commit()

    def __len__(self) -> int:
        with Session(engine) as db:
            sess = db.scalar(
                select(ActiveSession).where(ActiveSession.user_id == self.user_id)
            )
            if sess is None:
                return 0
            return db.scalar(
                select(func.count(ActiveMessage.id))
                .where(ActiveMessage.session_id == sess.id)
            ) or 0
