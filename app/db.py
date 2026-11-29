"""SQLAlchemy persistence. Mutations use CAS and uniqueness, never Redis as truth."""
import uuid
from datetime import datetime, timezone
from sqlalchemy import create_engine, Column, String, Text, JSON, Integer, Float, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from . import config

class Base(DeclarativeBase):
    pass

def uid():
    return str(uuid.uuid4())

def now():
    return datetime.now(timezone.utc).isoformat()

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True,
                       connect_args={'check_same_thread': False, 'timeout': 30}
                       if config.DATABASE_URL.startswith('sqlite') else {})
Session = sessionmaker(engine, expire_on_commit=False)

class Ticket(Base):
    __tablename__ = 'tickets'
    id = Column(String, primary_key=True, default=uid)
    owner = Column(String, nullable=False, index=True)
    model = Column(String, nullable=False)
    serial = Column(String, nullable=False)
    symptom = Column(Text, nullable=False)
    category = Column(String, default='unknown')
    status = Column(String, default='queued', index=True)
    version = Column(Integer, default=1)
    payload = Column(JSON, default=dict)
    created_at = Column(String, default=now)

class Job(Base):
    __tablename__ = 'jobs'
    id = Column(String, primary_key=True, default=uid)
    ticket_id = Column(String, nullable=False, index=True)
    revision = Column(Integer, nullable=False)
    status = Column(String, default='queued', index=True)
    attempts = Column(Integer, default=0)
    lease_until = Column(Float, default=0)
    worker = Column(String, nullable=True)
    error = Column(Text, nullable=True)
    available_at = Column(Float, default=0)
    __table_args__ = (UniqueConstraint('ticket_id', 'revision'),)

class Approval(Base):
    __tablename__ = 'approvals'
    id = Column(String, primary_key=True, default=uid)
    ticket_id = Column(String, nullable=False, index=True)
    version = Column(Integer, nullable=False)
    decision = Column(String, nullable=False)
    reviewer = Column(String, nullable=False)
    reason = Column(Text, nullable=False)
    created_at = Column(String, default=now)
    __table_args__ = (UniqueConstraint('ticket_id', 'version'),)

class Repair(Base):
    __tablename__ = 'repairs'
    id = Column(String, primary_key=True, default=uid)
    idempotency_key = Column(String, unique=True, nullable=False)
    ticket_id = Column(String, unique=True, nullable=False)
    status = Column(String, default='awaiting_shipment')
    cost = Column(Integer, default=0)
    quote_accepted = Column(Integer, default=0)
    detail = Column(JSON, default=dict)

class Snapshot(Base):
    __tablename__ = 'snapshots'
    id = Column(String, primary_key=True, default=uid)
    ticket_id = Column(String, nullable=False, index=True)
    revision = Column(Integer, nullable=False)
    body = Column(JSON, nullable=False)
    created_at = Column(String, default=now)
    __table_args__ = (UniqueConstraint('ticket_id', 'revision'),)

class Event(Base):
    __tablename__ = 'events'
    id = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id = Column(String, nullable=False, index=True)
    kind = Column(String, nullable=False)
    body = Column(JSON, nullable=False)
    created_at = Column(String, default=now)

class Memory(Base):
    __tablename__ = 'memories'
    id = Column(String, primary_key=True, default=uid)
    owner = Column(String, nullable=False, index=True)
    model = Column(String, nullable=False)
    category = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    source_ticket = Column(String, nullable=False)
    active = Column(Integer, default=1)
    confirmed = Column(Integer, default=0)
    expires_at = Column(Float, nullable=False)
    version = Column(Integer, default=1)

class Document(Base):
    __tablename__ = 'documents'
    id = Column(String, primary_key=True)
    model = Column(String, nullable=False)
    category = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    version = Column(String, nullable=False)
    source = Column(String, nullable=False)

class Conversation(Base):
    __tablename__ = 'conversations'
    id = Column(String, primary_key=True, default=uid)
    owner = Column(String, nullable=False, index=True)
    title = Column(String, nullable=False, default='新的售后咨询')
    ticket_id = Column(String, nullable=True, unique=True)
    summary = Column(JSON, default=dict)
    archived = Column(Integer, default=0)
    created_at = Column(String, default=now)

class Message(Base):
    __tablename__ = 'messages'
    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    dedupe = Column(String, nullable=False, unique=True)
    created_at = Column(String, default=now)

class SkillRelease(Base):
    __tablename__ = 'skill_releases'
    id = Column(String, primary_key=True, default=uid)
    category = Column(String, nullable=False)
    document = Column(JSON, nullable=False)
    status = Column(String, default='candidate')
    report = Column(JSON, nullable=True)
    created_at = Column(String, default=now)

def init_db():
    if engine.dialect.name == 'sqlite':
        with engine.connect() as conn:
            conn.execute(text('PRAGMA journal_mode=WAL'))
    Base.metadata.create_all(engine)

def event(ticket_id, kind, **body):
    with Session.begin() as s:
        s.add(Event(ticket_id=ticket_id, kind=kind, body=body))
