"""API keys and principals. Keys are shown once and stored only as a SHA-256 hash.

Keys are 256-bit random secrets, so a fast hash is the right tool (passwords, which are
guessable, use argon2 in the web login).
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from ulid import ULID

from silp_core.clock import Clock
from silp_core.errors import AuthError
from silp_core.policy import Actor, Role
from silp_db.models import ApiKey, User

KEY_PREFIX = "silp_"


def new_secret(prefix: str = KEY_PREFIX) -> str:
    """A fresh random secret such as an API key."""
    return prefix + secrets.token_urlsafe(32)


def hash_secret(secret: str) -> str:
    """Stable hash used to store and look up secrets."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Principal:
    """The authenticated caller: a real user row, a role and the projects it may touch."""

    user_id: str
    role: Role
    name: str
    key_id: str | None = None
    project_scope: tuple[str, ...] = ()  # empty means every project

    @property
    def actor(self) -> Actor:
        """The same caller as the policy engine sees it."""
        return Actor(self.user_id, self.role)

    def can_see_project(self, project_id: str) -> bool:
        """True when the key is not restricted to other projects."""
        return not self.project_scope or project_id in self.project_scope


class Authenticator:
    """Creates and checks API keys."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._sessions = sessions
        self._clock = clock

    async def create_user(
        self,
        name: str,
        role: Role,
        *,
        email: str | None = None,
        telegram_user_id: int | None = None,
    ) -> str:
        """Add a user and return its id."""
        now = self._clock.now()
        user = User(
            id=str(ULID()), name=name, email=email, telegram_user_id=telegram_user_id,
            role=role, is_active=True, created_at=now, updated_at=now,
        )  # fmt: skip
        async with self._sessions() as session, session.begin():
            session.add(user)
        return user.id

    async def create_api_key(
        self,
        name: str,
        role: Role,
        *,
        user_id: str | None = None,
        project_scope: tuple[str, ...] = (),
    ) -> tuple[str, str]:
        """Create a key and return (key_id, secret). The secret cannot be shown again.

        A key without a user gets its own user row, so jobs and events always name an author.
        """
        if user_id is None:
            user_id = await self.create_user(name, role)
        now = self._clock.now()
        secret = new_secret()
        key = ApiKey(
            id=str(ULID()), name=name, hash=hash_secret(secret), role=role, user_id=user_id,
            project_scope_json=list(project_scope), created_at=now, updated_at=now,
        )  # fmt: skip
        async with self._sessions() as session, session.begin():
            session.add(key)
        return key.id, secret

    async def authenticate(self, secret: str | None) -> Principal:
        """The principal for a key, or AuthError. Revoked keys and inactive users are refused."""
        if not secret:
            raise AuthError("missing API key")
        digest = hash_secret(secret)
        async with self._sessions() as session:
            key = await session.scalar(select(ApiKey).where(ApiKey.hash == digest))
            user = await session.get(User, key.user_id) if key and key.user_id else None
        # compare_digest keeps the failure path free of timing differences between near-misses
        if key is None or not hmac.compare_digest(key.hash, digest):
            raise AuthError("unknown API key")
        if key.revoked_at is not None:
            raise AuthError("this API key has been revoked")
        if user is None or not user.is_active:
            raise AuthError("this API key belongs to a disabled user")
        return Principal(
            user_id=user.id, role=user.role,  # type: ignore[arg-type]
            name=key.name, key_id=key.id, project_scope=tuple(key.project_scope_json),
        )  # fmt: skip

    async def revoke(self, key_id: str) -> None:
        """Stop a key from working."""
        async with self._sessions() as session, session.begin():
            key = await session.get(ApiKey, key_id)
            if key is not None and key.revoked_at is None:
                key.revoked_at = self._clock.now()

    async def principal_for_telegram(self, telegram_user_id: int) -> Principal:
        """The principal for a linked Telegram account, or AuthError when it is not linked."""
        async with self._sessions() as session:
            user = await session.scalar(
                select(User).where(User.telegram_user_id == telegram_user_id)
            )
        if user is None or not user.is_active:
            raise AuthError("this Telegram account is not linked; ask an admin for a link code")
        return Principal(user_id=user.id, role=user.role, name=user.name)  # type: ignore[arg-type]
