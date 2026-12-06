"""Error types shared across Silp core. Callers catch these, never bare Exception."""


class SilpError(Exception):
    """Base class for all Silp-raised errors."""


class TrustError(SilpError):
    """An envelope broke a trust rule (missing citation, unresolvable claim path, ...)."""

    def __init__(self, issues: list[str]) -> None:
        super().__init__("; ".join(issues))
        self.issues = issues


class ProjectionError(SilpError):
    """An event could not be applied to the projections (bad payload or missing row)."""


class ClaimConflict(ProjectionError):
    """A task could not be leased or reaped: it was not in the required state (lost a race)."""


class LeaseLost(ProjectionError):
    """A worker tried to finish a task whose lease it no longer holds."""


class LLMError(SilpError):
    """A model call failed."""


class TransientLLMError(LLMError):
    """Timeout, rate limit or 5xx. Safe to retry after a delay."""


class PermanentLLMError(LLMError):
    """The provider rejected the request (bad key, no credit, bad request). Do not retry."""


class StructuredOutputError(LLMError):
    """The model never produced output matching the schema, even after a repair and a retry."""

    def __init__(self, issues: list[str]) -> None:
        super().__init__("; ".join(issues))
        self.issues = issues


class BudgetExceeded(SilpError):
    """A task or job reached its spending cap; the job is paused for an admin."""

    def __init__(self, scope: str, spent_usd: float, limit_usd: float) -> None:
        super().__init__(f"{scope} budget reached: ${spent_usd:.4f} of ${limit_usd:.2f}")
        self.scope = scope
        self.spent_usd = spent_usd
        self.limit_usd = limit_usd


class OfflineViolation(SilpError):
    """Offline mode tried to reach a host that is not on the allowlist."""


class AuthError(SilpError):
    """Missing, unknown or revoked credentials (HTTP 401)."""


class PermissionDenied(SilpError):
    """The caller is known but not allowed to do this (HTTP 403)."""


class NotFound(SilpError):
    """The thing asked for does not exist, or the caller may not know it exists (HTTP 404)."""


class Conflict(SilpError):
    """The request is valid but clashes with the current state (HTTP 409)."""


class InvalidRequest(SilpError):
    """The request is malformed or breaks a rule such as a size limit (HTTP 400/413/422)."""

    def __init__(self, message: str, *, status: int = 422) -> None:
        super().__init__(message)
        self.status = status
