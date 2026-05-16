from __future__ import annotations

import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from authsvc.models_orm.user import User as UserORM
from authsvc.repositories.protocols import UserDTO


class DuplicateUserError(Exception):
    """Raised when create() violates the unique constraint on username or email.

    Callers should pre-check via get_by_username / get_by_email, but a
    concurrent registration can still race the pre-check; this lets the
    HTTP layer return a clean 409 instead of a 500.
    """


class PostgresUserRepository:
    """Concrete UserRepository implementation backed by Postgres + SQLAlchemy 2.x."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, user_id: UUID) -> UserDTO | None:
        row = self._session.get(UserORM, user_id)
        return UserDTO.model_validate(row) if row is not None else None

    def get_by_username(self, username: str) -> UserDTO | None:
        stmt = select(UserORM).where(UserORM.username == username)
        row = self._session.execute(stmt).scalar_one_or_none()
        return UserDTO.model_validate(row) if row is not None else None

    def get_by_email(self, email: str) -> UserDTO | None:
        stmt = select(UserORM).where(UserORM.email == email)
        row = self._session.execute(stmt).scalar_one_or_none()
        return UserDTO.model_validate(row) if row is not None else None

    def create(
        self,
        *,
        username: str,
        email: str,
        password_hash: str,
        selected_skin: str = "mullins_jungle",
    ) -> UserDTO:
        row = UserORM(
            username=username,
            email=email,
            password_hash=password_hash,
            selected_skin=selected_skin,
        )
        self._session.add(row)
        try:
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise DuplicateUserError(
                "username or email already registered"
            ) from exc
        self._session.refresh(row)
        return UserDTO.model_validate(row)

    def touch_last_login(self, user_id: UUID) -> None:
        row = self._session.get(UserORM, user_id)
        if row is None:
            return
        row.last_login = datetime.datetime.now(datetime.timezone.utc)
        self._session.commit()

    def update_password_hash(self, user_id: UUID, new_hash: str) -> None:
        row = self._session.get(UserORM, user_id)
        if row is None:
            return
        row.password_hash = new_hash
        self._session.commit()

    def list_all(self, offset: int = 0, limit: int = 50) -> list[UserDTO]:
        stmt = select(UserORM).order_by(UserORM.created_at).offset(offset).limit(limit)
        rows = self._session.execute(stmt).scalars().all()
        return [UserDTO.model_validate(r) for r in rows]
