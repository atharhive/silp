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
