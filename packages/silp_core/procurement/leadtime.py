"""Lead-time risk (PRD 8.5): deterministic, from slack between the order-by date and today."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Level = Literal["low", "medium", "high", "critical"]


@dataclass(frozen=True)
class LeadTimeRisk:
    """Risk for one line from one vendor."""

    line_id: str
    vendor_id: str
    lead_time_days: int
    slack_days: int
    level: Level
    order_by_date: date
    mitigation: str


def level_for(slack_days: int) -> Level:
    """slack >= 7 low, 3-6 medium, 0-2 high, < 0 critical."""
    if slack_days >= 7:
        return "low"
    if slack_days >= 3:
        return "medium"
    if slack_days >= 0:
        return "high"
    return "critical"


def assess(
    line_id: str, vendor_id: str, lead_time_days: int, required_on_site: date, today: date
) -> LeadTimeRisk:
    """Slack = days between today and the last day the order can be placed."""
    order_by = required_on_site - timedelta(days=lead_time_days)
    slack = (order_by - today).days
    level = level_for(slack)
    return LeadTimeRisk(
        line_id, vendor_id, lead_time_days, slack, level, order_by, _mitigation(level, slack)
    )


def _mitigation(level: Level, slack: int) -> str:
    match level:
        case "low":
            return "Order on the normal schedule."
        case "medium":
            return f"Place the order within {slack} days to keep a buffer."
        case "high":
            return "Order now and confirm dispatch dates with the vendor."
        case "critical":
            return (
                f"Already {-slack} days late for the site date. Ask for expedited delivery, "
                "split the order across vendors, or ask the site team to re-sequence work."
            )
