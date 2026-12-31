"""Units: CF strings in and out, conversions, and where a variable's units come from.

Units are written the CF way (``kg m-2 s-1``, ``J m-2``, ``1``) and handled with pint underneath.
Callers pass the layer a problem belongs to, so a bad units string in a model catalogue is a
``[model]`` error and one in a CMOR table a ``[spec]`` error.

A number in front of the units is a scaling factor, as CF allows: salinity is ``1E-03`` (grams
per kilogram), a mole fraction in ppm ``1E-06``. pint units can't hold a number, so each factor
becomes a dimensionless unit of its own and travels through recipes like any other unit.

>>> to_cf(parse("J m-2", layer="model") / parse("s", layer="model"))
'J m-2 s-1'
>>> c = conversion("J m-2 s-1", "W m-2", layer="finish")
>>> c.scale, c.offset
(1.0, 0.0)
>>> conversion("J m-2", "W m-2", layer="finish", what="rsut")
Traceback (most recent call last):
...
mipwright.errors.MipwrightError: [finish] rsut: can't convert 'J m-2' to 'W m-2' (...time division)
"""

import re
from dataclasses import dataclass
from typing import Literal, cast

import pint
import xarray as xr

from mipwright.errors import Layer, MipwrightError

_REGISTRY = pint.UnitRegistry()
# CF's names for the angles of latitude and longitude.
_REGISTRY.define("degrees_north = degree = degrees_north = degree_north = degree_N = degrees_N")
_REGISTRY.define("degrees_east = degree = degrees_east = degree_east = degree_E = degrees_E")
# Other spellings of degC that udunits, and so CF, takes.
_REGISTRY.define("@alias degree_Celsius = degree_C = degrees_C = degreeC = degreesC = Celsius")

# Parts per billion, and parts by volume, as in UDUNITS. ``ppt`` is refused in ``parse``.
_REGISTRY.define("@alias ppm = ppmv")
_REGISTRY.define("ppb = 1e-9 = ppb = ppbv")
_REGISTRY.define("pptv = 1e-12")

Unit = pint.Unit

# A number in front of the units, like "1E-09", "0.001" or "1e-3 kg".
_SCALE = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)(?:\s+|$)")
# The dimensionless unit that stands for a scaling factor, named after its value.
_FACTOR = "cf_factor_"
# A name directly followed by a signed integer exponent: "m-2" -> "m**-2", "m2" -> "m**2".
_EXPONENT = re.compile(r"\b([A-Za-z_]+)\^?(-?\d+)\b")
_SPACES = re.compile(r"(?<=[\w)])\s+(?=[\w(])")
# CF's other way to write a product: "W.m-2". A dot in a number has a digit after it.
_DOT = re.compile(r"(?<=[\w)])\.(?=[A-Za-z(])")
_PPT = re.compile(r"\bppt(?![A-Za-z_])")
_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(s|min|h|d)\s*$")
_SECONDS = {"s": 1.0, "min": 60.0, "h": 3600.0, "d": 86400.0}


def seconds(duration: str, *, layer: Layer = "recipe") -> float:
    """A duration like ``1h``, ``30min``, ``3600s`` or ``1d`` in seconds.

    >>> seconds("30min")
    1800.0
    """
    match = _DURATION.match(str(duration))
    if not match:
        raise MipwrightError(
            layer, f"duration {duration!r} not understood; write e.g. 1h, 30min, 3600s, 1d"
        )
    return float(match.group(1)) * _SECONDS[match.group(2)]


def parse(text: str, *, layer: Layer, what: str = "") -> Unit:
    """Parse a CF units string. ``what`` names the variable in the error message.

    >>> parse("kg m-2 s-1", layer="spec") == parse("kilogram / meter**2 / second", layer="spec")
    True
    >>> parse("1", layer="spec").dimensionless
    True
    >>> parse("[mmol/m3]", layer="model", what="DIC")
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [model] DIC: units '[mmol/m3]' are not CF (brackets); ...
    """
    where = f"{what}: " if what else ""
    if "[" in text or "]" in text:
        raise MipwrightError(
            layer,
            f"{where}units {text!r} are not CF (brackets); "
            "write a units_correction in the model description",
        )
    rest, factor = text.strip(), 1.0
    if number := _SCALE.match(rest):
        factor, rest = float(number.group(1)), rest[number.end() :]
        if factor <= 0:
            raise MipwrightError(layer, f"{where}units {text!r}: a scaling factor must be positive")
    if _PPT.search(rest):
        raise MipwrightError(
            layer,
            f"{where}units {text!r}: ppt is parts per trillion in CF, and often parts per thousand "
            "for salinity; write a units_correction with 1E-12 or 1E-03",
        )
    expression = _SPACES.sub("*", _EXPONENT.sub(r"\1**\2", _DOT.sub(" ", rest)))
    try:
        parsed = _REGISTRY.parse_units(expression or "1")
    except (pint.errors.PintError, AttributeError, TypeError, ValueError) as err:
        hint = (
            "; practical salinity is 1E-03 in CF: write a units_correction"
            if "psu" in text.lower().split()
            else ""
        )
        raise MipwrightError(layer, f"{where}units {text!r} not understood ({err}){hint}") from err
    return parsed if factor == 1.0 else _factor_unit(factor) * parsed


def _factor_unit(factor: float) -> Unit:
    """The dimensionless unit worth ``factor``, defined on first use."""
    name = _FACTOR + f"{factor:.15g}".replace(".", "p").replace("-", "m").replace("+", "")
    if name not in _REGISTRY:
        _REGISTRY.define(f"{name} = {factor!r}")
    return _REGISTRY.parse_units(name)


def _format_factor(factor: float) -> str:
    """CMOR's spelling of a power of ten (``1E-03``), plain otherwise (``2.5``)."""
    power = f"{factor:.0E}"
    return power if float(power) == factor else f"{factor:.15g}"


_MICRO = ("\u03bc", "\u00b5")  # Greek mu, and the micro sign
# Units whose symbol in pint is another unit in CF, or none: ``u`` is an atomic mass, ``a`` an area.
_CF_SYMBOLS = {"micron": "um", "year": "yr", "degree": "degree", "sverdrup": "sverdrup"}


def to_cf(unit: Unit) -> str:
    """The CF string of a unit: symbols, positive powers first, ``1`` for dimensionless.

    >>> to_cf(parse("kilogram / meter**2 / second", layer="spec"))
    'kg m-2 s-1'
    >>> to_cf(parse("W/m2", layer="spec"))
    'W m-2'
    >>> to_cf(parse("umol m-3", layer="spec"))  # pint's symbol is the micro sign; CF writes u
    'umol m-3'
    >>> to_cf(parse("kg m-2 year-1", layer="spec"))
    'kg m-2 yr-1'
    >>> to_cf(parse("1E-03", layer="spec") ** 2)
    '1E-06'
    """
    factor = 1.0
    terms = []
    for name, power in sorted(unit._units.items(), key=lambda item: cast(float, item[1]) < 0):
        if name.startswith(_FACTOR):
            factor *= float(_REGISTRY.Quantity(1.0, name).to("dimensionless").magnitude) ** cast(
                float, power
            )
        else:
            terms.append((name, power))
    factor = _round(factor)
    out = [] if factor == 1.0 else [_format_factor(factor)]
    if not terms:
        return out[0] if out else "1"
    for name, power in terms:
        symbol = _CF_SYMBOLS.get(name) or _REGISTRY.get_symbol(name.removeprefix("delta_"))
        symbol = symbol.replace("°", "deg")  # CF writes degC, pint °C, and Δ°C in a product
        if symbol[:1] in _MICRO:
            symbol = "u" + symbol[1:]
        out.append(symbol if power == 1 else f"{symbol}{power:g}")
    return " ".join(out)


def _offsets(unit: Unit) -> dict[str, float]:
    """The temperatures on a scale with its own zero (``degC``) that ``unit`` multiplies by, with
    their powers. (Per ``degC`` is per degree, the same as per K.)"""
    found = {}
    for name, power in unit._units.items():
        # pint calls degC delta_degree_Celsius inside a product
        plain = name.removeprefix("delta_")
        zero = _REGISTRY.Quantity(0.0, plain)
        if cast(float, power) > 0 and zero.check("[temperature]") and zero.to("K").magnitude != 0:
            found[plain] = cast(float, power)
    return found


def _is_plain(unit: Unit) -> bool:
    """One unit to the power one, so a value in it can be a temperature and not a product."""
    return list(unit._units.values()) == [1]


def is_offset_temperature(unit: Unit) -> bool:
    """Whether ``unit`` is a temperature with its own zero, like ``degC``. Two of them can't be
    added or subtracted: the difference of two is not a temperature on that scale.

    >>> [is_offset_temperature(parse(u, layer="recipe")) for u in ("degC", "K", "degC2")]
    [True, False, False]
    """
    return _is_plain(unit) and bool(_offsets(unit))


def _mixes_zeros(a: Unit, b: Unit) -> bool:
    """Whether ``a`` and ``b`` are products of temperatures counted from different zeros (``K2``
    and ``degC2``): no factor leads from one to the other."""
    return _offsets(a) != _offsets(b) and not (_is_plain(a) and _is_plain(b))


@dataclass(frozen=True)
class Conversion:
    """``new = old * scale + offset``; offsets only for temperatures like ``degC``."""

    source: str
    target: str
    scale: float
    offset: float

    @property
    def is_identity(self) -> bool:
        """Whether the values stay as they are."""
        return self.scale == 1.0 and self.offset == 0.0

    def apply(self, data: xr.DataArray) -> xr.DataArray:
        """Convert a (lazy) array's values; the identity returns ``data`` itself. Attributes are
        the caller's business.

        >>> conversion("degC", "K", layer="finish").apply(xr.DataArray([0.0])).values
        array([273.15])
        """
        if self.is_identity:
            return data
        return data * self.scale + self.offset


def conversion(source: str, target: str, *, layer: Layer, what: str = "") -> Conversion:
    """How to get from ``source`` to ``target`` units, or an error naming both.

    >>> conversion("mmol m-3", "mol m-3", layer="finish").scale
    0.001
    >>> conversion("g kg-1", "1E-03", layer="finish").scale
    1.0
    >>> conversion("K2", "degC2", layer="finish", what="tossq")
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [finish] tossq: can't convert 'K2' to 'degC2' (a product ...
    """
    where = f"{what}: " if what else ""
    a = parse(source, layer=layer, what=what)
    b = parse(target, layer=layer, what=what)
    if a.dimensionality != b.dimensionality:
        hint = _hint(a, b)
        raise MipwrightError(
            layer, f"{where}can't convert {source!r} to {target!r}{f' ({hint})' if hint else ''}"
        )
    if _mixes_zeros(a, b):
        raise MipwrightError(
            layer,
            f"{where}can't convert {source!r} to {target!r} (a product with a temperature: K and "
            "degC have different zeros, so the temperature must be converted before the product)",
        )
    try:
        offset = float(_REGISTRY.Quantity(0.0, a).to(b).magnitude)
        scale = float(_REGISTRY.Quantity(1.0, a).to(b).magnitude) - offset
    except pint.errors.PintError as err:
        raise MipwrightError(
            layer, f"{where}can't convert {source!r} to {target!r} ({err})"
        ) from err
    return Conversion(source, target, _round(scale), _round(offset))


def _round(x: float) -> float:
    """Drop floating point noise from factors like 1e-3 (0.0010000000000000002)."""
    return float(f"{x:.15g}")


_NAMES = {
    "[mass] / [time] ** 3": "power per area",
    "[mass] / [time] ** 2": "energy per area",
}


def _hint(a: Unit, b: Unit) -> str:
    """A hint for the common mistake: an accumulated field where a rate is wanted."""
    per_second = _REGISTRY.parse_units("s")
    if (a / per_second).dimensionality == b.dimensionality:
        name_a = _NAMES.get(str(a.dimensionality), str(a.dimensionality))
        name_b = _NAMES.get(str(b.dimensionality), str(b.dimensionality))
        return f"{name_a} is not {name_b}: {to_cf(a)} is missing a time division"
    return ""


@dataclass(frozen=True)
class Correction:
    """A reviewed fact: the file says ``found`` but the data is in ``units``, because ``reason``."""

    found: str
    units: str
    reason: str


Source = Literal["file", "declared", "refined", "corrected"]


@dataclass(frozen=True)
class Resolved:
    """The units a variable is in and where they came from, for the run record."""

    units: str
    source: Source
    note: str = ""


def resolve(
    name: str,
    found: str | None,
    declared: str | None = None,
    correction: Correction | None = None,
) -> Resolved:
    """The units of a model variable: the file's, filled from the model description when the
    file has none, refined by it when the file's units name no scale, or replaced only by an
    explicit, reasoned correction.

    A declared value never overwrites the file's: when the two differ, that is an error until
    someone writes a correction. A correction that no longer matches the file is an error too.
    A file that says ``1`` says the data is dimensionless but not on what scale (a fraction,
    percent, grams per kilogram); a dimensionless declared value says which, and is recorded
    as a refinement.

    >>> resolve("2t", "K").source
    'file'
    >>> resolve("tisr", None, declared="J m-2")
    Resolved(units='J m-2', source='declared', note='file has no units')
    >>> fix = Correction(found="[mmol/m3]", units="umol m-3", reason="REcoM writes DFe in umol")
    >>> resolve("DFe", "[mmol/m3]", correction=fix).units
    'umol m-3'
    >>> resolve("so", "1", declared="g kg-1")
    Resolved(units='g kg-1', source='refined', note="file says '1', which names no scale")
    >>> resolve("2t", "degC", declared="K")
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [model] 2t: file says 'degC', model description says 'K'; ...
    """
    if correction is not None:
        if found != correction.found:
            raise MipwrightError(
                "model",
                f"{name}: correction expects the file to say {correction.found!r}, "
                f"it says {found!r}; check the correction is still needed",
            )
        parse(correction.units, layer="model", what=name)
        return Resolved(correction.units, "corrected", correction.reason)
    if found is None or not found.strip():
        if declared is None:
            raise MipwrightError("model", f"{name}: no units in the file or the model description")
        parse(declared, layer="model", what=name)
        return Resolved(declared, "declared", "file has no units")
    parsed = parse(found, layer="model", what=name)
    if (
        declared is not None
        and _bare(parsed)
        and parse(declared, layer="model", what=name).dimensionless
    ):
        return Resolved(declared, "refined", f"file says {found!r}, which names no scale")
    if declared is not None and not same(parse(declared, layer="model", what=name), parsed):
        raise MipwrightError(
            "model",
            f"{name}: file says {found!r}, model description says {declared!r}; "
            "write a correction (with its reason) if the file is wrong",
        )
    return Resolved(found, "file")


def same(a: Unit, b: Unit) -> bool:
    """The same units however spelled: ``W m-2`` and ``J m-2 s-1``, ``g kg-1`` and ``1E-03``."""
    if a.dimensionality != b.dimensionality or _mixes_zeros(a, b):
        return False
    q = _REGISTRY.Quantity
    return _round(float(q(1.0, a).to(b).magnitude)) == 1.0 and float(q(0.0, a).to(b).magnitude) == 0


def _bare(unit: Unit) -> bool:
    """Dimensionless with no unit and no factor at all: ``1`` or nothing."""
    return not unit._units


Fraction = Literal["mass", "mole", ""]

_WORD = re.compile(r"[A-Za-z_]+")
_FRACTIONS: dict[str, Fraction] = {"[mass]": "mass", "[substance]": "mole"}


def fraction(units: str, standard_name: str | None = None) -> Fraction:
    """Whether ``units`` as written, or else a CF ``standard_name``, say a mass fraction or a mole
    fraction. Once parsed, both are plain numbers, and no conversion can tell them apart.

    >>> [fraction(u) for u in ("kg*kg-1", "g/kg", "umol mol-1", "1", "m3 m-3")]
    ['mass', 'mass', 'mole', '', '']
    >>> fraction("1E-06", "mole_fraction_of_carbon_dioxide_in_air")
    'mole'
    """
    words = _WORD.findall(_SCALE.sub("", units))
    if len(words) == 2 and parse(units, layer="model").dimensionless:
        kinds = {str(parse(w, layer="model").dimensionality) for w in words}
        if len(kinds) == 1 and (found := _FRACTIONS.get(kinds.pop())):
            return found
    name = standard_name or ""
    if name.startswith("mass_fraction_of_"):
        return "mass"
    return "mole" if name.startswith("mole_fraction_of_") else ""


def scale_assumption(name: str, units: str, source: str | None = None) -> str:
    """Why ``name``'s values are only assumed to be on the scale its units give, or ``""``.

    Units that name no scale (``1``) taken from the file are read as a plain fraction; whether
    the model meant that the units can't tell. Units from the model description (declared,
    refined or corrected) are a statement, not an assumption.

    >>> scale_assumption("so", "1")
    "so: '1' names no scale; read as a plain fraction"
    >>> scale_assumption("so", "g kg-1"), scale_assumption("so", "1", source="refined")
    ('', '')
    """
    if source is not None or not _bare(parse(units or "1", layer="model", what=name)):
        return ""
    return f"{name}: {units or '1'!r} names no scale; read as a plain fraction"
