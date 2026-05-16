from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends
from sqlalchemy.orm import Session

from authsvc.db.postgres import get_sessionmaker
from authsvc.repositories.postgres.user_repository import PostgresUserRepository
from authsvc.repositories.protocols import UserRepository


def get_session() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


def get_user_repo(session: Session = Depends(get_session)) -> UserRepository:
    """Single place to switch backends. If you ever need Mongo back, branch here."""
    return PostgresUserRepository(session)
