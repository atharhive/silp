"""Vendor registry backed by a YAML file (the sample vendors in sandbox mode)."""

from pathlib import Path
from typing import Any

import yaml

from silp_core.skills.ports import RegistryVendor


class YamlVendorRegistry:
    """Loads vendors from YAML once; lookups are in memory."""

    def __init__(self, path: Path) -> None:
        raw: dict[str, Any] = yaml.safe_load(path.read_text("utf-8")) or {}
        self._vendors = [
            RegistryVendor(
                id=v["id"],
                name=v["name"],
                city=v["city"],
                categories=tuple(c.lower() for c in v.get("categories", [])),
                website=v.get("website"),
                email=v.get("email"),
                gstin=v.get("gstin"),
                established=v.get("established"),
                evidence=v["evidence"],
                is_sample=v["name"].startswith("Sample"),
            )
            for v in raw.get("vendors", [])
        ]

    async def find(self, category: str, city: str | None = None) -> list[RegistryVendor]:
        wanted = category.lower().strip()
        matches = [
            v for v in self._vendors if any(wanted in c or c in wanted for c in v.categories)
        ]
        here = (city or "").lower().strip()
        return sorted(matches, key=lambda v: (v.city.lower() != here, v.name))

    def emails(self) -> dict[str, str]:
        """Vendor id to email address, for vendors that have one (who an approved PO goes to)."""
        return {v.id: v.email for v in self._vendors if v.email}
