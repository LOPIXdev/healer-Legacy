# -*- coding: utf-8 -*-
"""
Uzun vadeli bellek -- SessionLog, ProgressNote, ClinicalHypothesis, PatternFlag
"""
import logging
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    create_engine, Column, Integer, String, Text, Float,
    DateTime, Boolean, select, desc, func,
)
from sqlalchemy.orm import DeclarativeBase, Session as DBSession

import config

logger = logging.getLogger(__name__)

_DB_URL = f"sqlite:///{config.DB_PATH}"
engine = create_engine(_DB_URL, echo=False, connect_args={"check_same_thread": False})


class _Base(DeclarativeBase):
    pass


class SessionLog(_Base):
    __tablename__ = "sessions"
    id            = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(Integer, nullable=False, index=True)
    started_at    = Column(DateTime, nullable=True)
    ended_at      = Column(DateTime, default=datetime.utcnow)
    summary       = Column(Text, nullable=True)
    primary_table = Column(String(64), nullable=True)
    risk_level    = Column(String(16), nullable=True)
    message_count = Column(Integer, default=0)
    mood_score    = Column(Float, default=0.0)


class ProgressNote(_Base):
    __tablename__ = "progress_notes"
    id            = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(Integer, nullable=False, index=True)
    created_at    = Column(DateTime, default=datetime.utcnow)
    note_type     = Column(String(32), nullable=False)  # positive | negative | neutral
    content       = Column(Text, nullable=False)
    related_table = Column(String(64), nullable=True)


class ClinicalHypothesis(_Base):
    __tablename__ = "clinical_hypotheses"
    id               = Column(Integer, primary_key=True, autoincrement=True)
    user_id          = Column(Integer, nullable=False, index=True)
    hypothesis       = Column(Text, nullable=False)
    confidence       = Column(Float, default=0.5)
    evidence_count   = Column(Integer, default=1)
    created_at       = Column(DateTime, default=datetime.utcnow)
    updated_at       = Column(DateTime, default=datetime.utcnow)
    decay_after_days = Column(Integer, default=60)
    is_active        = Column(Boolean, default=True)


class PatternFlag(_Base):
    __tablename__ = "pattern_flags"
    id            = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(Integer, nullable=False, index=True)
    primary_table = Column(String(64), nullable=False)
    trigger_hint  = Column(Text, nullable=True)
    session_id    = Column(Integer, nullable=True)
    created_at    = Column(DateTime, default=datetime.utcnow)
    is_active     = Column(Boolean, default=True)


_Base.metadata.create_all(engine)


# ── CRUD ─────────────────────────────────────────────────────────────────────

def save_session_log_sync(
    user_id: int,
    summary: str,
    primary_table: str,
    risk_level: str,
    message_count: int,
    started_at: Optional[datetime] = None,
    mood_score: float = 0.0,
) -> int:
    with DBSession(engine) as db:
        log = SessionLog(
            user_id=user_id,
            summary=summary,
            primary_table=primary_table,
            risk_level=risk_level,
            message_count=message_count,
            started_at=started_at,
            mood_score=mood_score,
        )
        db.add(log)
        db.commit()
        db.refresh(log)
        return log.id


def save_progress_note_sync(
    user_id: int,
    note_type: str,
    content: str,
    related_table: Optional[str] = None,
) -> None:
    with DBSession(engine) as db:
        db.add(ProgressNote(
            user_id=user_id,
            note_type=note_type,
            content=content,
            related_table=related_table,
        ))
        db.commit()


def get_recent_sessions(user_id: int, limit: int = 10) -> List[dict]:
    with DBSession(engine) as db:
        rows = list(db.scalars(
            select(SessionLog)
            .where(SessionLog.user_id == user_id)
            .order_by(desc(SessionLog.ended_at))
            .limit(limit)
        ).all())
        return [
            {
                "ended_at":      s.ended_at,
                "primary_table": s.primary_table,
                "summary":       s.summary,
            }
            for s in rows
        ]


def get_recent_notes(user_id: int, limit: int = 20) -> List[dict]:
    with DBSession(engine) as db:
        rows = list(db.scalars(
            select(ProgressNote)
            .where(ProgressNote.user_id == user_id)
            .order_by(desc(ProgressNote.created_at))
            .limit(limit)
        ).all())
        return [
            {
                "note_type": n.note_type,
                "content":   n.content,
            }
            for n in rows
        ]


def get_active_hypotheses(user_id: int) -> List[dict]:
    with DBSession(engine) as db:
        now = datetime.utcnow()
        rows = list(db.scalars(
            select(ClinicalHypothesis)
            .where(
                ClinicalHypothesis.user_id == user_id,
                ClinicalHypothesis.is_active == True,
            )
            .order_by(desc(ClinicalHypothesis.confidence))
        ).all())
        for h in rows:
            days_old = (now - h.updated_at).days
            if days_old >= h.decay_after_days:
                h.confidence = max(0.1, h.confidence - 0.1)
                h.updated_at = now
        if rows:
            db.commit()
        return [
            {"hypothesis": h.hypothesis, "confidence": h.confidence}
            for h in rows
        ]


def upsert_hypothesis_sync(
    user_id: int,
    hypothesis: str,
    confidence_delta: float = 0.05,
) -> None:
    with DBSession(engine) as db:
        existing = db.scalar(
            select(ClinicalHypothesis).where(
                ClinicalHypothesis.user_id == user_id,
                ClinicalHypothesis.hypothesis == hypothesis,
                ClinicalHypothesis.is_active == True,
            )
        )
        if existing:
            existing.confidence = min(0.99, existing.confidence + confidence_delta)
            existing.evidence_count += 1
            existing.updated_at = datetime.utcnow()
        else:
            db.add(ClinicalHypothesis(
                user_id=user_id,
                hypothesis=hypothesis,
                confidence=0.5,
                evidence_count=1,
            ))
        db.commit()


def format_memory_context(user_id: int) -> str:
    """Uzun vadeli bellek ozetini asistan icin metin olarak dondur."""
    sessions   = get_recent_sessions(user_id, limit=5)
    notes      = get_recent_notes(user_id, limit=10)
    hypotheses = get_active_hypotheses(user_id)

    parts = []

    if sessions:
        parts.append("Son oturumlar (son ornuntulere gore):")
        for s in sessions:
            date_str = s["ended_at"].strftime("%Y-%m-%d") if s["ended_at"] else "?"
            parts.append(f"  * {date_str} | {s['primary_table'] or 'genel'} | {s['summary'] or ''}")

    positive = [n for n in notes if n["note_type"] == "positive"]
    negative = [n for n in notes if n["note_type"] == "negative"]
    if positive:
        parts.append("Olumlu gelismeler:")
        for n in positive[:3]:
            parts.append(f"  + {n['content']}")
    if negative:
        parts.append("Zorluklar:")
        for n in negative[:3]:
            parts.append(f"  - {n['content']}")

    if hypotheses:
        parts.append("Klinik gozlem (olasilik, kesin tani degil):")
        for h in hypotheses[:3]:
            parts.append(f"  ~ {h['hypothesis']} (guven: {h['confidence']:.0%})")

    return "\n".join(parts) if parts else ""
