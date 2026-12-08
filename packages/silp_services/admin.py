"""Admin operations: users, API keys and one-time Telegram link codes."""

import secrets
from datetime import timedelta
from typing import cast, get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from ulid import ULID

from silp_core.clock import Clock
from silp_core.errors import AuthError, Conflict, InvalidRequest, NotFound, PermissionDenied
from silp_core.policy import Deny, PolicyEngine, Role
from silp_db.models import LinkCode, User
from silp_services.auth import Authenticator, Principal, hash_secret

LINK_CODE_TTL = timedelta(minutes=15)
# No 0/O/1/I/L so a code read out loud or typed from a screen is not misread.
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_CODE_LENGTH = 10
ROLES: tuple[str, ...] = get_args(Role)


class AdminService:
    """Everything only an admin may do. Each method checks the `manage_users` permission."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        clock: Clock,
        policy: PolicyEngine,
        auth: Authenticator,
    ) -> None:
        self._sessions = sessions
        self._clock = clock
        self._policy = policy
        self._auth = auth

    def _require_admin(self, who: Principal) -> None:
        if isinstance(self._policy.check(who.actor, "manage_users"), Deny):
            raise PermissionDenied("only an admin may manage users")

    async def create_user(
        self,
        who: Principal,
        name: str,
        role: str,
        *,
        email: str | None = None,
        issue_key: bool = False,
    ) -> dict[str, str | None]:
        """Add a user; with `issue_key`, also mint an API key, returned here and never again."""
        self._require_admin(who)
        if role not in ROLES:
            raise InvalidRequest(f"unknown role {role!r}; choose from {', '.join(ROLES)}")
        checked = cast(Role, role)  # validated against the Role literal just above
        if not name.strip():
            raise InvalidRequest("name is required")
        async with self._sessions() as session:
            if email and await session.scalar(select(User.id).where(User.email == email)):
                raise Conflict(f"a user with email {email} already exists")
        user_id = await self._auth.create_user(name.strip(), checked, email=email)
        secret = None
        if issue_key:
            _, secret = await self._auth.create_api_key(
                name.strip(),
                checked,
                user_id=user_id,
            )
        return {"user_id": user_id, "role": role, "api_key": secret}

    async def set_role(self, who: Principal, user_id: str, role: str) -> dict[str, str]:
        """Change a user's role. Admin only; cannot strand the system without an admin."""
        self._require_admin(who)
        if role not in ROLES:
            raise InvalidRequest(f"unknown role {role!r}; choose from {', '.join(ROLES)}")
        checked = cast(Role, role)  # validated against the Role literal just above
        async with self._sessions() as session, session.begin():
            user = await session.get(User, user_id)
            if user is None:
                raise NotFound(f"user {user_id} not found")
            if user.role == checked:
                return {"user_id": user.id, "role": checked}
            if user.role == "admin" and checked != "admin":
                other_admins = await session.scalar(
                    select(User.id)
                    .where(User.role == "admin", User.id != user_id, User.is_active.is_(True))
                    .limit(1)
                )
                if other_admins is None:
                    raise Conflict("cannot remove the last admin")
                if user_id == who.user_id:
                    raise Conflict("an admin cannot remove their own admin role")
            user.role = checked
            user.updated_at = self._clock.now()
        return {"user_id": user_id, "role": checked}

    async def create_link_code(self, who: Principal, user_id: str) -> dict[str, str]:
        """A one-time code that links `user_id`'s Telegram account. Shown once, stored hashed."""
        self._require_admin(who)
        async with self._sessions() as session:
            user = await session.get(User, user_id)
        if user is None:
            raise NotFound(f"user {user_id} not found")
        code = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))
        now = self._clock.now()
        row = LinkCode(
            id=str(ULID()), code_hash=hash_secret(code), user_id=user_id,
            expires_at=now + LINK_CODE_TTL, created_at=now, updated_at=now,
        )  # fmt: skip
        async with self._sessions() as session, session.begin():
            session.add(row)
        return {"code": code, "expires_at": row.expires_at.isoformat()}

    async def redeem_link_code(self, code: str, telegram_user_id: int) -> Principal:
        """Link a Telegram account using a code. Wrong, expired and used codes all look alike."""
        now = self._clock.now()
        async with self._sessions() as session, session.begin():
            row = await session.scalar(
                select(LinkCode).where(LinkCode.code_hash == hash_secret(code.strip().upper()))
            )
            if row is None or row.used_at is not None or row.expires_at <= now:
                raise AuthError("that link code is not valid")
            taken = await session.scalar(
                select(User).where(User.telegram_user_id == telegram_user_id)
            )
            if taken is not None and taken.id != row.user_id:
                raise Conflict("this Telegram account is already linked to another user")
            user = await session.get(User, row.user_id)
            if user is None or not user.is_active:
                raise AuthError("that link code is not valid")
            user.telegram_user_id = telegram_user_id
            user.updated_at = now
            row.used_at = now
            row.updated_at = now
        return await self._auth.principal_for_telegram(telegram_user_id)
