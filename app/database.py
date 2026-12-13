"""
Database setup — SQLAlchemy 2.x with SQLite.

Creates the engine, session factory, and ORM base.
Tables are created automatically on first run.
The database file lives in the configured data directory.
"""

import logging
import sqlite3
from pathlib import Path

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    func,
    inspect,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker

from app.config import settings

logger = logging.getLogger("labmate.database")


class Base(DeclarativeBase):
    """Base class for all ORM models."""
    pass


class Practical(Base):
    """
    A saved practical document.

    Stores the original question, generation metadata,
    and the structured content sections as a JSON string.
    """
    __tablename__ = "practicals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    subject = Column(String(200), nullable=False, index=True)
    practical_number = Column(String(20), nullable=True)
    title = Column(String(500), nullable=False)
    question = Column(Text, nullable=False)
    language = Column(String(50), nullable=True)
    # Sections stored as JSON string:
    # {"aim": "...", "theory": "...", "code": "...", ...}
    sections_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    def __repr__(self):
        return f"<Practical id={self.id} subject='{self.subject}' title='{self.title[:30]}'>"


class CodeSnippet(Base):
    """
    A saved code snippet in Code Lab.
    """
    __tablename__ = "code_snippets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(300), nullable=False)
    language = Column(String(50), nullable=False, default="python")
    code = Column(Text, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    def __repr__(self):
        return f"<CodeSnippet id={self.id} title='{self.title[:30]}' lang='{self.language}'>"


class VivaSession(Base):
    """
    A persisted Viva Arena examination session.
    """
    __tablename__ = "viva_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    practical_id = Column(
        Integer,
        ForeignKey("practicals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    practical_title = Column(String(500), nullable=False)
    subject = Column(String(200), nullable=False, index=True)
    language = Column(String(50), nullable=True)
    is_custom_topic = Column(Boolean, nullable=False, default=False)
    difficulty = Column(String(30), nullable=False, default="mixed")
    categories_json = Column(Text, nullable=False, default="[]")
    question_count = Column(Integer, nullable=False)
    current_question_index = Column(Integer, nullable=False, default=0)
    status = Column(String(30), nullable=False, default="in_progress", index=True)
    average_score = Column(Float, nullable=True)
    percentage = Column(Float, nullable=True)
    summary_json = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    completed_at = Column(DateTime, nullable=True)

    questions = relationship(
        "VivaQuestion",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="VivaQuestion.order_index",
    )

    def __repr__(self):
        return f"<VivaSession id={self.id} subject='{self.subject}' status='{self.status}'>"


class VivaQuestion(Base):
    """
    A single AI-generated viva question belonging to a VivaSession.
    """
    __tablename__ = "viva_questions"
    __table_args__ = (
        UniqueConstraint("session_id", "order_index", name="uq_viva_question_order"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(
        Integer,
        ForeignKey("viva_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_index = Column(Integer, nullable=False)
    question_text = Column(Text, nullable=False)
    category = Column(String(80), nullable=False)
    difficulty = Column(String(30), nullable=False)
    topic_tag = Column(String(150), nullable=True)
    expected_key_points_json = Column(Text, nullable=False, default="[]")
    ideal_answer = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    session = relationship("VivaSession", back_populates="questions")
    answer = relationship(
        "VivaAnswer",
        back_populates="question",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<VivaQuestion id={self.id} session_id={self.session_id} order={self.order_index}>"


class VivaAnswer(Base):
    """
    A student's submitted answer and AI evaluation for a VivaQuestion.
    """
    __tablename__ = "viva_answers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(
        Integer,
        ForeignKey("viva_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question_id = Column(
        Integer,
        ForeignKey("viva_questions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    student_answer = Column(Text, nullable=False)
    score = Column(Float, nullable=False)
    correctness = Column(String(40), nullable=False)
    what_was_right = Column(Text, nullable=False, default="")
    missing_or_incorrect = Column(Text, nullable=False, default="")
    suggested_improvements = Column(Text, nullable=False, default="")
    ideal_answer = Column(Text, nullable=False, default="")
    follow_up_question = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    question = relationship("VivaQuestion", back_populates="answer")

    def __repr__(self):
        return f"<VivaAnswer id={self.id} question_id={self.question_id} score={self.score}>"


# ---------------------------------------------------------------------------
# Engine and session setup
# ---------------------------------------------------------------------------

def _ensure_data_dir():
    """Create the data directory if it doesn't exist."""
    data_dir = Path(settings.database_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Data directory ready: %s", data_dir.resolve())


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    """Ensure SQLite enforces foreign key constraints on every connection."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _ensure_schema_migrations(engine):
    """
    Apply safe, non-destructive additive column migrations for existing tables.

    Preserves existing SQLite rows while adding any columns introduced by new
    ORM model versions.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            existing_cols = {col["name"] for col in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing_cols:
                    col_type = col.type.compile(dialect=engine.dialect)
                    nullable_sql = "NULL" if col.nullable else "NOT NULL"
                    default_sql = ""
                    if col.default is not None and isinstance(col.default.arg, (str, int, float, bool)):
                        val = col.default.arg
                        if isinstance(val, bool):
                            default_sql = f" DEFAULT {1 if val else 0}"
                        elif isinstance(val, str):
                            escaped = val.replace("'", "''")
                            default_sql = f" DEFAULT '{escaped}'"
                        else:
                            default_sql = f" DEFAULT {val}"
                    elif not col.nullable:
                        # Safe fallback default for additive NOT NULL columns
                        default_sql = " DEFAULT ''"
                    stmt = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type} {nullable_sql}{default_sql}'
                    conn.execute(text(stmt))
                    logger.info("Added missing column %s.%s", table.name, col.name)


def create_db_engine():
    """Create and return the SQLAlchemy engine."""
    _ensure_data_dir()
    engine = create_engine(
        settings.database_url,
        echo=settings.app_debug,
        connect_args={"check_same_thread": False},  # Required for SQLite
    )
    return engine


def init_db(engine):
    """Create missing tables and apply safe additive schema migrations."""
    Base.metadata.create_all(bind=engine)
    _ensure_schema_migrations(engine)
    logger.info("Database tables initialized: %s", settings.database_path)


def get_session_factory(engine) -> sessionmaker[Session]:
    """Create a session factory bound to the given engine."""
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)
