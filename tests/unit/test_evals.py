"""The eval harness runs on a generated set and its metrics mean what they say."""

import asyncio

from evals.run import ece, main_async, pct


def test_calibration_error_is_zero_when_confidence_matches_accuracy() -> None:
    assert ece([(1.0, True)] * 4) == 0
    assert ece([(0.5, True), (0.5, False)]) == 0
    assert ece([(0.95, False)] * 4) > 0.9


def test_percentile_picks_a_sample() -> None:
    assert pct([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95) == 10
    assert pct([], 0.5) == 0


def test_the_deterministic_skills_score_on_the_dev_set() -> None:
    r = asyncio.run(main_async("dev"))
    assert r["bom"]["recall"] == 1 and r["bids"]["landed_cost_mape"] < 1e-4
    assert r["bids"]["gap_recall"] == 1 and r["leadtime"]["risk_level_accuracy"] == 1
    assert r["cost"]["model_calls"] == 0
