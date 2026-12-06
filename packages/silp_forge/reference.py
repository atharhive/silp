"""A reference invented skill (rebar bar-bending weights) used by tests, docs and the demo.

The weight of a steel bar is d^2 / 162 kilograms per metre, with d in millimetres (IS 1786).
"""

from silp_forge.package import ForgePackage

SKILL_PY = '''"""Bar bending schedule: weight of each bar mark and the total, in kilograms."""

from decimal import Decimal


def unit_weight_kg_per_m(dia_mm: float) -> Decimal:
    """d^2 / 162, the standard rule for steel reinforcement."""
    d = Decimal(str(dia_mm))
    return d * d / Decimal(162)


def run(data):
    lines = []
    total = Decimal(0)
    for bar in data["bars"]:
        length = Decimal(str(bar["length_m"])) * int(bar["count"])
        weight = (unit_weight_kg_per_m(bar["dia_mm"]) * length).quantize(Decimal("0.01"))
        total += weight
        lines.append({"mark": bar["mark"], "dia_mm": bar["dia_mm"], "weight_kg": float(weight)})
    tonnes = (total / 1000).quantize(Decimal("0.001"))
    return {"lines": lines, "total_kg": float(total), "total_tonnes": float(tonnes)}
'''

TEST_PY = """from skill import run


def test_one_bar_of_12mm_over_ten_metres():
    out = run({"bars": [{"mark": "A", "dia_mm": 12, "length_m": 10, "count": 1}]})
    assert out["lines"][0]["weight_kg"] == 8.89  # 144 / 162 * 10


def test_total_adds_every_mark():
    out = run({"bars": [{"mark": "A", "dia_mm": 8, "length_m": 5, "count": 10},
                        {"mark": "B", "dia_mm": 16, "length_m": 3, "count": 4}]})
    assert out["total_kg"] == round(sum(line["weight_kg"] for line in out["lines"]), 2)


def test_no_bars_weighs_nothing():
    out = run({"bars": []})
    assert out["total_kg"] == 0 and out["lines"] == []
"""

REFERENCE = ForgePackage(
    name="bar_bending_weights",
    description="Convert a rebar schedule into the weight of each bar mark and the total, in kg and tonnes.",
    when_to_use="A bar bending schedule (mark, diameter, length, count) must be turned into steel weights.",
    skill_py=SKILL_PY,
    test_py=TEST_PY,
    schema_in={
        "type": "object",
        "required": ["bars"],
        "properties": {
            "bars": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["mark", "dia_mm", "length_m", "count"],
                    "properties": {
                        "mark": {"type": "string"},
                        "dia_mm": {"type": "number", "exclusiveMinimum": 0},
                        "length_m": {"type": "number", "minimum": 0},
                        "count": {"type": "integer", "minimum": 0},
                    },
                },
            }
        },
    },
    schema_out={
        "type": "object",
        "required": ["lines", "total_kg"],
        "properties": {
            "lines": {"type": "array"},
            "total_kg": {"type": "number"},
            "total_tonnes": {"type": "number"},
        },
    },
    risk_notes=[
        "Pure arithmetic on the input; no files, network or processes.",
        "Uses d^2/162 kg per metre, which assumes plain steel bars.",
    ],
)
