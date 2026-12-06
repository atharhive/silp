"""Unit conversion for construction materials (T-UNIT-01).

Each unit belongs to one dimension and has a factor to that dimension's base unit. Bags are
material-specific (a cement bag is 50 kg, not a universal mass), so converting to or from a bag
needs an explicit `bag_kg`.
"""

from decimal import Decimal

from silp_core.errors import SilpError


class UnitError(SilpError):
    """A conversion that cannot be done safely (unknown unit, mixed dimensions, no bag size)."""


# unit -> (dimension, factor to the base unit of that dimension)
_UNITS: dict[str, tuple[str, Decimal]] = {
    # mass, base kg
    "kg": ("mass", Decimal(1)),
    "g": ("mass", Decimal("0.001")),
    "quintal": ("mass", Decimal(100)),
    "mt": ("mass", Decimal(1000)),
    # length, base m
    "m": ("length", Decimal(1)),
    "mm": ("length", Decimal("0.001")),
    "cm": ("length", Decimal("0.01")),
    "ft": ("length", Decimal("0.3048")),
    "rmt": ("length", Decimal(1)),
    # area, base sqm
    "sqm": ("area", Decimal(1)),
    "sqft": ("area", Decimal("0.09290304")),
    # volume, base cum
    "cum": ("volume", Decimal(1)),
    "cft": ("volume", Decimal("0.0283168466")),
    "litre": ("volume", Decimal("0.001")),
    # count, base nos
    "nos": ("count", Decimal(1)),
    "dozen": ("count", Decimal(12)),
}

_ALIASES = {
    "tonne": "mt", "tonnes": "mt", "ton": "mt", "tons": "mt", "metric ton": "mt",
    "mts": "mt", "tmt": "mt", "kgs": "kg", "kilogram": "kg", "kilograms": "kg",
    "qtl": "quintal", "quintals": "quintal",
    "meter": "m", "metre": "m", "meters": "m", "metres": "m", "mtr": "m", "rm": "rmt",
    "sq.m": "sqm", "sq m": "sqm", "m2": "sqm", "sq.ft": "sqft", "sq ft": "sqft",
    "m3": "cum", "cu.m": "cum", "cubic meter": "cum", "cubic metre": "cum",
    "l": "litre", "ltr": "litre", "liter": "litre", "litres": "litre",
    "no": "nos", "no.": "nos", "nos.": "nos", "each": "nos", "pcs": "nos", "pc": "nos",
    "piece": "nos", "pieces": "nos", "number": "nos",
}  # fmt: skip

BAG = "bag"


def canonical(unit: str) -> str:
    """Normalise a unit string ("Tonnes", "MT.") to its canonical name, or raise UnitError."""
    key = " ".join(unit.strip().lower().rstrip(".").split())
    for candidate in (key, key.removesuffix("s")):  # "Bags" -> "bag", "cum" stays "cum"
        candidate = _ALIASES.get(candidate, candidate)
        candidate = _ALIASES.get(candidate + ".", candidate)
        if candidate == BAG or candidate in _UNITS:
            return candidate
    raise UnitError(f"unknown unit {unit!r}")


def convert(
    quantity: Decimal | int | str, from_unit: str, to_unit: str, *, bag_kg: Decimal | None = None
) -> Decimal:
    """Convert a quantity between units of the same dimension. Never guesses a bag size."""
    qty = Decimal(quantity)
    src, dst = canonical(from_unit), canonical(to_unit)
    if src == dst:
        return qty
    if BAG in (src, dst):
        if bag_kg is None:
            raise UnitError("converting to or from a bag needs the bag weight in kg")
        if bag_kg <= 0:
            raise UnitError("bag weight must be positive")
        if src == BAG:
            return convert(qty * bag_kg, "kg", dst)
        return convert(qty, src, "kg") / bag_kg
    dim_src, f_src = _UNITS[src]
    dim_dst, f_dst = _UNITS[dst]
    if dim_src != dim_dst:
        raise UnitError(f"cannot convert {dim_src} ({src}) to {dim_dst} ({dst})")
    return qty * f_src / f_dst


def price_per(
    price: Decimal, price_unit: str, target_unit: str, *, bag_kg: Decimal | None = None
) -> Decimal:
    """Price per `price_unit` expressed per `target_unit` (e.g. ₹58,400/MT to ₹/kg)."""
    one_target_in_price_units = convert(Decimal(1), target_unit, price_unit, bag_kg=bag_kg)
    return price * one_target_in_price_units
