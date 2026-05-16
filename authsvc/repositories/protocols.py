from __future__ import annotations

import datetime
from typing import Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    email: EmailStr
    selected_skin: str
    # Excluded from model_dump() and repr so the hash cannot leak into
    # JSON responses or log lines. Attribute access (verify_password,
    # needs_rehash) still works normally.
    password_hash: str = Field(exclude=True, repr=False)
    created_at: datetime.datetime
    updated_at: datetime.datetime
    last_login: datetime.datetime | None = None


@runtime_checkable
class UserRepository(Protocol):
    """Persistence boundary for user accounts.

    Returns Pydantic DTOs only — never leak ORM rows or driver-specific types
    past this seam. Concrete implementations live in app/repositories/<backend>/.
    """

    def get_by_id(self, user_id: UUID) -> UserDTO | None: ...

    def get_by_username(self, username: str) -> UserDTO | None: ...

    def get_by_email(self, email: str) -> UserDTO | None: ...

    def create(
        self,
        *,
        username: str,
        email: str,
        password_hash: str,
        selected_skin: str = "mullins_jungle",
    ) -> UserDTO: ...

    def touch_last_login(self, user_id: UUID) -> None: ...

    def update_password_hash(self, user_id: UUID, new_hash: str) -> None: ...

    def list_all(self, offset: int = 0, limit: int = 50) -> list[UserDTO]: ...
