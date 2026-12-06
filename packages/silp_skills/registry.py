"""Builds the registry of built-in skills from the adapters the process has configured."""

from collections.abc import Mapping

from silp_adapters.search import PageFetcher, SearchProvider
from silp_core.llm import StructuredLLM
from silp_core.skills import Skill, SkillRegistry
from silp_core.skills.ports import ArtifactPort, EventReader, VendorHistory, VendorRegistry
from silp_skills.bid_leveler import BidLeveler
from silp_skills.bom_extractor import BomExtractor
from silp_skills.config import SkillsConfig
from silp_skills.leadtime_risk import LeadTimeRiskSkill
from silp_skills.po_manager import CheckDelays, DraftPo, IssuePo, UpdateDelivery
from silp_skills.rfq_manager import DraftRfq, ParseQuote, SendRfq
from silp_skills.status_qa import StatusQa
from silp_skills.vendor_discovery import VendorDiscovery


def build_registry(
    *,
    artifacts: ArtifactPort,
    vendors: VendorRegistry,
    history: VendorHistory,
    events: EventReader,
    search: SearchProvider | None = None,
    fetcher: PageFetcher | None = None,
    llm: StructuredLLM | None = None,
    vendor_emails: Mapping[str, str] | None = None,
    config: SkillsConfig | None = None,
) -> SkillRegistry:
    """Every built-in skill, wired to the given ports. `llm=None` means deterministic-only."""
    cfg = config or SkillsConfig()
    registry = SkillRegistry()
    skills: list[Skill] = [
        BomExtractor(artifacts, llm, cfg),
        VendorDiscovery(vendors, search, fetcher, cfg),
        DraftRfq(artifacts, cfg),
        SendRfq(),
        ParseQuote(artifacts, cfg),
        BidLeveler(artifacts, cfg),
        LeadTimeRiskSkill(cfg),
        DraftPo(history, cfg),
        IssuePo(vendor_emails),
        UpdateDelivery(),
        CheckDelays(),
        StatusQa(events, llm, cfg),
    ]
    for skill in skills:
        registry.register(skill)
    return registry
