"""Engineering unit text preservation, embedded direction parsing, and dimension analysis."""

from __future__ import annotations

import re

from rpc_native.channel_map.models import UnitAnalysis

_EMBEDDED_DIRECTION_RE = re.compile(r"^(.+?)\s+([+-]\S.*)$")

# Lowercased base unit -> (canonical_unit, physical_dimension)
_UNIT_CATALOG: dict[str, tuple[str, str]] = {
    # Force
    "n": ("N", "force"),
    "kn": ("kN", "force"),
    "lbf": ("lbf", "force"),
    "lbs": ("lbf", "force"),
    "lb": ("lbf", "force"),
    "klb": ("klbf", "force"),
    "klbf": ("klbf", "force"),
    # Moment / Torque
    "nm": ("Nm", "moment"),
    "n-m": ("Nm", "moment"),
    "n*m": ("Nm", "moment"),
    "n.m": ("Nm", "moment"),
    "knm": ("kNm", "moment"),
    "kn-m": ("kNm", "moment"),
    "kn*m": ("kNm", "moment"),
    "kn.m": ("kNm", "moment"),
    "ft-lb": ("ft-lbf", "moment"),
    "ft-lbf": ("ft-lbf", "moment"),
    "in-lb": ("in-lbf", "moment"),
    # Displacement / Length
    "mm": ("mm", "displacement"),
    "m": ("m", "displacement"),
    "cm": ("cm", "displacement"),
    "um": ("um", "displacement"),
    "in": ("in", "displacement"),
    "inch": ("in", "displacement"),
    "inches": ("in", "displacement"),
    # Acceleration
    "g": ("g", "acceleration"),
    "g's": ("g", "acceleration"),
    "gs": ("g", "acceleration"),
    "m/s^2": ("m/s^2", "acceleration"),
    "m/s2": ("m/s^2", "acceleration"),
    "mm/s^2": ("mm/s^2", "acceleration"),
    "mm/s2": ("mm/s^2", "acceleration"),
    # Velocity
    "m/s": ("m/s", "velocity"),
    "mm/s": ("mm/s", "velocity"),
    "km/h": ("km/h", "velocity"),
    "kph": ("km/h", "velocity"),
    "mph": ("mph", "velocity"),
    # Angle
    "deg": ("deg", "angle"),
    "degs": ("deg", "angle"),
    "degree": ("deg", "angle"),
    "degrees": ("deg", "angle"),
    "rad": ("rad", "angle"),
    "radian": ("rad", "angle"),
    "radians": ("rad", "angle"),
    # Angular velocity
    "deg/s": ("deg/s", "angular_velocity"),
    "rad/s": ("rad/s", "angular_velocity"),
    "rpm": ("rpm", "angular_velocity"),
    # Pressure
    "pa": ("Pa", "pressure"),
    "kpa": ("kPa", "pressure"),
    "mpa": ("MPa", "pressure"),
    "bar": ("bar", "pressure"),
    "psi": ("psi", "pressure"),
    # Strain
    "ue": ("uE", "strain"),
    "ustrain": ("uE", "strain"),
    "microstrain": ("uE", "strain"),
    "strain": ("strain", "strain"),
    # Temperature
    "c": ("degC", "temperature"),
    "degc": ("degC", "temperature"),
    "deg c": ("degC", "temperature"),
    "f": ("degF", "temperature"),
    "degf": ("degF", "temperature"),
    "k": ("K", "temperature"),
    # Electrical voltage
    "v": ("V", "voltage"),
    "volt": ("V", "voltage"),
    "volts": ("V", "voltage"),
    "mv": ("mV", "voltage"),
    "millivolt": ("mV", "voltage"),
    "millivolts": ("mV", "voltage"),
    # Dimensionless
    "%": ("%", "dimensionless"),
    "ratio": ("ratio", "dimensionless"),
    "count": ("count", "dimensionless"),
    "counts": ("count", "dimensionless"),
}

_DIMENSION_ALIASES: dict[str, str] = {
    "force": "force",
    "load": "force",
    "moment": "moment",
    "torque": "moment",
    "displacement": "displacement",
    "disp": "displacement",
    "length": "displacement",
    "stroke": "displacement",
    "travel": "displacement",
    "acceleration": "acceleration",
    "accel": "acceleration",
    "acc": "acceleration",
    "velocity": "velocity",
    "vel": "velocity",
    "speed": "velocity",
    "angle": "angle",
    "steer": "angle",
    "steering_angle": "angle",
    "angular_velocity": "angular_velocity",
    "pressure": "pressure",
    "strain": "strain",
    "temperature": "temperature",
    "temp": "temperature",
    "voltage": "voltage",
    "dimensionless": "dimensionless",
}

_ENGINEERING_DESC_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(accel(?:eration)?|acc)\b|加速度", re.IGNORECASE), "acceleration"),
    (re.compile(r"\b(force|load|fx|fy|fz)\b|载荷|力", re.IGNORECASE), "force"),
    (re.compile(r"\b(moment|torque|mx|my|mz)\b|力矩|扭矩", re.IGNORECASE), "moment"),
    (re.compile(r"\b(disp(?:lacement)?|stroke|travel)\b|位移|行程", re.IGNORECASE), "displacement"),
    (re.compile(r"\b(strain|microstrain)\b|应变", re.IGNORECASE), "strain"),
    (re.compile(r"\b(pressure)\b|压力", re.IGNORECASE), "pressure"),
)


def normalize_dimension_name(dimension: str | None) -> str | None:
    """Normalize a physical dimension name to a canonical token."""
    if not dimension or not dimension.strip():
        return None
    key = dimension.strip().lower().replace("-", "_").replace(" ", "_")
    return _DIMENSION_ALIASES.get(key, key)


def analyze_unit_text(raw_units: str) -> UnitAnalysis:
    """Parse raw unit text while preserving original case and embedded direction verbatim."""
    stripped = raw_units.strip()
    if not stripped:
        return UnitAnalysis(
            raw_units=raw_units,
            base_unit="",
            embedded_direction=None,
            canonical_unit=None,
            dimension=None,
            is_voltage=False,
        )

    match = _EMBEDDED_DIRECTION_RE.match(stripped)
    if match:
        base_unit = match.group(1).strip()
        embedded_direction: str | None = match.group(2).strip()
    else:
        base_unit = stripped
        embedded_direction = None

    catalog_entry = _UNIT_CATALOG.get(base_unit.lower())
    canonical_unit = catalog_entry[0] if catalog_entry else None
    dimension = catalog_entry[1] if catalog_entry else None
    is_voltage = dimension == "voltage"

    return UnitAnalysis(
        raw_units=raw_units,
        base_unit=base_unit,
        embedded_direction=embedded_direction,
        canonical_unit=canonical_unit,
        dimension=dimension,
        is_voltage=is_voltage,
    )


def infer_engineering_dimension_from_desc(
    raw_desc: str,
    declared_dimension: str | None = None,
) -> str | None:
    """Return implied non-voltage engineering dimension from description or declared dimension."""
    for pattern, dim in _ENGINEERING_DESC_PATTERNS:
        if raw_desc and pattern.search(raw_desc):
            return dim
    norm = normalize_dimension_name(declared_dimension)
    if norm and norm not in ("voltage", "dimensionless"):
        return norm
    return None


__all__ = [
    "analyze_unit_text",
    "infer_engineering_dimension_from_desc",
    "normalize_dimension_name",
]
