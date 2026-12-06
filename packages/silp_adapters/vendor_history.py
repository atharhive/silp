"""Vendor history adapters."""


class StaticVendorHistory:
    """A fixed set of known vendor ids (sandbox, tests). Anything else counts as first-time."""

    def __init__(self, known: set[str] | None = None) -> None:
        self._known = known or set()

    async def has_history(self, vendor_id: str) -> bool:
        return vendor_id in self._known
