"""Run the eval sets through the real skills and write a report.

    PYTHONPATH=packages:apps:examples:. uv run python -m evals.run --split heldout

What runs here is every deterministic skill path: BOQ parsing without a model, bid levelling and
lead-time risk. Cases that need a language model (messy PDFs, planning) are not included until
a model key is configured, and the report says so. No model is called, so cost is zero.
"""

import argparse
import asyncio
import json
import math
import statistics
import subprocess
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from silp_adapters.artifacts import LocalArtifactStore
from silp_core.procurement.units import canonical
from silp_core.skills import SkillContext
from silp_schemas import SilpEnvelope
from silp_skills.bid_leveler import BidLeveler
from silp_skills.bid_leveler.skill import LevelerInput
from silp_skills.bom_extractor import BomExtractor
from silp_skills.bom_extractor.skill import BomInput
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.leadtime_risk import LeadTimeRiskSkill
from silp_skills.leadtime_risk.skill import LeadTimeInput

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)


class FixedClock:
    def now(self) -> datetime:
        return NOW

    async def sleep_until(self, when: datetime) -> None:  # never used by these skills
        return None


class NullMail:
    async def send(self, mail: object, idempotency_key: str) -> bool:
        return True


def ctx(upstream: list[SilpEnvelope] | None = None) -> SkillContext:
    return SkillContext(
        clock=FixedClock(), mail=NullMail(), trace_id="eval", job_id="eval", task_id="eval",
        idempotency_key="eval", upstream={f"u{i}": e for i, e in enumerate(upstream or [])},
    )  # fmt: skip


def env(skill: str, data: dict[str, Any]) -> SilpEnvelope:
    return EnvelopeBuilder(skill, "1.0.0", "eval", NOW).build(
        data=data, breakdown=breakdown(1, 1, 1, 1)
    )


def cited(e: SilpEnvelope) -> tuple[int, int]:
    """(claims with at least one real citation, claims)."""
    ids = {c.id for c in e.citations}
    good = sum(1 for c in e.claims if c.citation_ids and all(i in ids for i in c.citation_ids))
    return good, len(e.claims)


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, math.ceil(q * len(xs)) - 1)] if xs else 0.0


def ece(pairs: list[tuple[float, bool]], bins: int = 5) -> float:
    """Expected calibration error: how far stated confidence is from how often it was right."""
    total = len(pairs)
    err = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        inside = [(c, ok) for c, ok in pairs if lo <= c < hi or (b == bins - 1 and c == 1.0)]
        if inside:
            err += (
                len(inside)
                / total
                * abs(
                    sum(c for c, _ in inside) / len(inside)
                    - sum(ok for _, ok in inside) / len(inside)
                )
            )
    return err


async def run_bom(
    split: Path,
    lat: dict[str, list[float]],
    claims: list[tuple[int, int]],
    conf: list[tuple[float, bool]],
) -> dict[str, Any]:
    tp = fp = fn = qty_ok = unit_ok = 0
    with tempfile.TemporaryDirectory() as tmp:
        store = LocalArtifactStore(Path(tmp))
        skill = BomExtractor(store, None)
        for f in sorted((split / "bom").glob("*.csv")):
            expected = json.loads(f.with_suffix(".expected.json").read_text())["items"]
            doc = await store.put(f.name, f.read_bytes())
            t0 = time.perf_counter()
            out = await skill.run(ctx(), BomInput(project_id="eval", document_id=doc))
            lat["bom_extractor"].append((time.perf_counter() - t0) * 1000)
            claims.append(cited(out))
            got = {i["description"].strip().lower(): i for i in out.data["items"]}
            want = {e["description"].lower(): e for e in expected}
            hit = set(got) & set(want)
            tp, fp, fn = (
                tp + len(hit),
                fp + len(set(got) - set(want)),
                fn + len(set(want) - set(got)),
            )
            case_ok = got.keys() == want.keys()
            for k in hit:
                q = float(got[k]["quantity"]) == float(want[k]["quantity"])
                u = canonical(got[k]["unit"]) == canonical(
                    want[k]["unit"]
                )  # "ltr" and "litre" agree
                qty_ok, unit_ok = qty_ok + q, unit_ok + u
                case_ok = case_ok and q
            conf.append((out.confidence, case_ok))
    p, r = tp / max(1, tp + fp), tp / max(1, tp + fn)
    return {"cases": len(list((split / "bom").glob("*.csv"))), "precision": p, "recall": r,
            "f1": 2 * p * r / max(1e-9, p + r), "quantity_exact": qty_ok / max(1, tp), "unit_match": unit_ok / max(1, tp)}  # fmt: skip


async def run_bids(
    split: Path,
    lat: dict[str, list[float]],
    claims: list[tuple[int, int]],
    conf: list[tuple[float, bool]],
) -> dict[str, Any]:
    errs: list[float] = []
    gaps_found = gaps_total = false_gaps = top_ok = top_total = 0
    with tempfile.TemporaryDirectory() as tmp:
        skill = BidLeveler(LocalArtifactStore(Path(tmp)))
        files = sorted((split / "bids").glob("*.json"))
        for f in files:
            case = json.loads(f.read_text())
            bom = env("bom_extractor", {"items": case["lines"]})
            quotes = [env("parse_quote", {"quote": q}) for q in case["quotes"]]
            t0 = time.perf_counter()
            out = await skill.run(ctx([bom, *quotes]), LevelerInput())
            lat["bid_leveler"].append((time.perf_counter() - t0) * 1000)
            claims.append(cited(out))
            cmp = out.data["comparison"]
            want = case["expected"]
            case_ok = True
            for vid, total in want["totals"].items():
                e = abs(cmp["totals"].get(vid, 0.0) - total) / total
                errs.append(e)
                case_ok = case_ok and e < 0.0001
            for vid, missing in want["gaps"].items():
                got = set(cmp["scope_gaps"].get(vid, []))
                gaps_total += len(missing)
                gaps_found += len(got & set(missing))
                false_gaps += len(got - set(missing))
                case_ok = case_ok and bool(got) == bool(missing)
            if want["top1"]:
                top_total += 1
                ok = cmp.get("recommendation", {}).get("vendor_id") == want["top1"]
                top_ok += ok
                case_ok = case_ok and ok
            conf.append((out.confidence, case_ok))
    return {"cases": len(files), "landed_cost_mape": statistics.fmean(errs) if errs else 0.0, "gap_recall": gaps_found / max(1, gaps_total),
            "false_gaps": false_gaps, "top1_accuracy": top_ok / max(1, top_total), "top1_cases": top_total}  # fmt: skip


async def run_risk(
    split: Path,
    lat: dict[str, list[float]],
    claims: list[tuple[int, int]],
    conf: list[tuple[float, bool]],
) -> dict[str, Any]:
    right = total = 0
    skill = LeadTimeRiskSkill()
    files = sorted((split / "leadtime").glob("*.json"))
    for f in files:
        case = json.loads(f.read_text())
        quote = {
            "vendor_id": "v1",
            "vendor_name": "V",
            "items": [
                {
                    "line_id": r["line_id"],
                    "unit_price": 1,
                    "unit": "nos",
                    "lead_time_days": r["lead_time_days"],
                }
                for r in case["rows"]
            ],
        }
        lines = {r["line_id"]: date.fromisoformat(r["required"]) for r in case["rows"]}
        t0 = time.perf_counter()
        out = await skill.run(
            ctx([env("parse_quote", {"quote": quote})]),
            LeadTimeInput(required_on_site_date=next(iter(lines.values())), line_dates=lines),
        )
        lat["leadtime_risk"].append((time.perf_counter() - t0) * 1000)
        claims.append(cited(out))
        got = {r["line_id"]: r["level"] for r in out.data["risks"]}
        ok_case = True
        for r in case["rows"]:
            ok = got.get(r["line_id"]) == r["expected_level"]
            right, total, ok_case = right + ok, total + 1, ok_case and ok
        conf.append((out.confidence, ok_case))
    return {"cases": len(files), "risk_level_accuracy": right / max(1, total), "rows": total}


async def main_async(split_name: str) -> dict[str, Any]:
    split = ROOT / "data/eval" / split_name
    lat: dict[str, list[float]] = {"bom_extractor": [], "bid_leveler": [], "leadtime_risk": []}
    claims: list[tuple[int, int]] = []
    conf: list[tuple[float, bool]] = []
    result = {
        "bom": await run_bom(split, lat, claims, conf),
        "bids": await run_bids(split, lat, claims, conf),
        "leadtime": await run_risk(split, lat, claims, conf),
    }
    good, total = sum(g for g, _ in claims), sum(t for _, t in claims)
    result["trust"] = {"claims": total, "claims_cited": good / max(1, total), "ece": ece(conf), "mean_confidence": statistics.fmean(c for c, _ in conf),
                       "case_accuracy": sum(ok for _, ok in conf) / len(conf), "cases": len(conf)}  # fmt: skip
    result["latency_ms"] = {
        k: {"p50": pct(v, 0.5), "p95": pct(v, 0.95), "n": len(v)} for k, v in lat.items()
    }
    result["cost"] = {"model_calls": 0, "inr": 0.0, "usd": 0.0}
    return result


def render(split: str, r: dict[str, Any], commit: str) -> str:
    b, d, t, k = r["bom"], r["bids"], r["leadtime"], r["trust"]
    lines = [
        f"# Eval report: {split}",
        "",
        f"Date: {datetime.now(UTC).date()}  \nCommit: `{commit}`  \nProfile: deterministic (no model called)",
        "",
        "| Area | Metric | Value |",
        "|---|---|---|",
        f"| BOM ({b['cases']} cases) | line-item precision / recall / F1 | {b['precision']:.3f} / {b['recall']:.3f} / {b['f1']:.3f} |",
        f"| BOM | quantity exact match | {b['quantity_exact']:.3f} |",
        f"| BOM | unit match | {b['unit_match']:.3f} |",
        f"| Bid levelling ({d['cases']} cases) | landed-cost error (MAPE) | {d['landed_cost_mape'] * 100:.4f} % |",
        f"| Bid levelling | scope-gap recall / false gaps | {d['gap_recall']:.3f} / {d['false_gaps']} |",
        f"| Bid levelling | top-1 ranking accuracy ({d['top1_cases']} unambiguous cases) | {d['top1_accuracy']:.3f} |",
        f"| Lead time ({t['cases']} cases, {t['rows']} lines) | risk-level accuracy | {t['risk_level_accuracy']:.3f} |",
        f"| Trust ({k['claims']} claims) | claims with a real citation | {k['claims_cited'] * 100:.1f} % |",
        f"| Trust | calibration error (ECE, 5 bins) | {k['ece']:.3f} (mean confidence {k['mean_confidence']:.2f}, case accuracy {k['case_accuracy']:.2f}) |",
        f"| Cost | model calls, spend | {r['cost']['model_calls']}, ₹{r['cost']['inr']:.2f} |",
        "",
        "| Skill | latency p50 | latency p95 | runs |",
        "|---|---|---|---|",
        *[
            f"| {s} | {v['p50']:.1f} ms | {v['p95']:.1f} ms | {v['n']} |"
            for s, v in r["latency_ms"].items()
        ],
        "",
        "## Not measured here",
        "",
        "Model-dependent paths are not in this report: BOQ extraction from messy PDFs and scans, the planner, "
        "and cloud versus offline cost and latency. They need `OPENROUTER_API_KEY` (cloud) or Ollama (offline). "
        "No number for them is claimed anywhere in this repository.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "heldout"], default="heldout")
    args = parser.parse_args()
    result = asyncio.run(main_async(args.split))
    commit = (
        subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=False,
        ).stdout.strip()
        or "unknown"
    )
    out = ROOT / "evals/reports"
    out.mkdir(exist_ok=True)
    stem = f"{datetime.now(UTC).date()}-{args.split}-deterministic"
    (out / f"{stem}.json").write_text(
        json.dumps({"commit": commit, "split": args.split, **result}, indent=1)
    )
    (out / f"{stem}.md").write_text(render(args.split, result, commit))
    print(render(args.split, result, commit))


if __name__ == "__main__":
    main()
