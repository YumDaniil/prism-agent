"""Pure unit conversion and password generation for Prism's everyday tools.

Kept free of I/O and macOS calls so both can be unit-tested directly.
"""

from __future__ import annotations

import math
import re
import secrets
from dataclasses import dataclass
from typing import Any

from tools.prism_daily_common import DailyToolError


@dataclass(frozen=True)
class _Unit:
    category: str
    canonical: str
    factor: float  # to the category's base unit


# Length base: metre. Mass base: kilogram. Volume base: litre. Speed base: m/s.
# Area base: m². Data base: byte (decimal kB; binary KiB is separate). Time base: second.
_UNITS: dict[str, _Unit] = {}


def _normalize_alias(value: Any) -> str:
    """Fold a user-written unit name to one lookup key.

    Handles case, ``ё``/``е`` spelling, superscripts (``м²``), non-breaking
    spaces and abbreviation dots (``кв. м``) so that every Russian case form
    and every common way of writing a unit reaches the same entry.
    """
    text = str(value or "").casefold().strip()
    text = text.replace("ё", "е").replace("\u00a0", " ")
    text = text.replace("²", "2").replace("³", "3")
    text = re.sub(r"(?<=[а-яa-z])\.(?=[а-яa-z])", " ", text)
    text = re.sub(r"(?<=[а-яa-z])\.", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _register(category: str, canonical: str, factor: float, *aliases: str) -> None:
    unit = _Unit(category, canonical, factor)
    for alias in (canonical, *aliases):
        _UNITS[_normalize_alias(alias)] = unit


# ── length ──────────────────────────────────────────────────────────────────
_register("length", "mm", 0.001,
          "millimeter", "millimeters", "millimetre", "millimetres",
          "миллиметр", "миллиметра", "миллиметров", "миллиметры", "мм")
_register("length", "cm", 0.01,
          "centimeter", "centimeters", "centimetre", "centimetres",
          "сантиметр", "сантиметра", "сантиметров", "сантиметры", "см")
_register("length", "m", 1.0,
          "meter", "meters", "metre", "metres",
          "метр", "метра", "метров", "метры", "м")
_register("length", "km", 1000.0,
          "kilometer", "kilometers", "kilometre", "kilometres",
          "километр", "километра", "километров", "километры", "км")
_register("length", "in", 0.0254,
          "inch", "inches", "дюйм", "дюйма", "дюймов", "дюймы")
_register("length", "ft", 0.3048,
          "foot", "feet", "фут", "фута", "футов", "футы")
_register("length", "yd", 0.9144,
          "yard", "yards", "ярд", "ярда", "ярдов", "ярды")
_register("length", "mi", 1609.344,
          "mile", "miles", "миля", "мили", "миль", "милю")
_register("length", "nmi", 1852.0,
          "nautical_mile", "nautical mile", "nautical miles",
          "морская миля", "морской мили", "морские мили", "морских миль")

# ── mass ────────────────────────────────────────────────────────────────────
_register("mass", "mg", 1e-6,
          "milligram", "milligrams", "миллиграмм", "миллиграмма", "миллиграммов", "миллиграммы", "мг")
_register("mass", "g", 0.001,
          "gram", "grams", "грамм", "грамма", "граммов", "граммы", "г")
_register("mass", "kg", 1.0,
          "kilogram", "kilograms", "килограмм", "килограмма", "килограммов", "килограммы", "кг")
_register("mass", "t", 1000.0,
          "tonne", "tonnes", "ton", "tons",
          "тонна", "тонны", "тонн", "тонну", "т")
_register("mass", "lb", 0.45359237,
          "pound", "pounds", "фунт", "фунта", "фунтов", "фунты")
_register("mass", "oz", 0.028349523125,
          "ounce", "ounces", "унция", "унции", "унций", "унцию")
_register("mass", "st", 6.35029318,
          "stone", "stones", "стоун", "стоуна", "стоунов", "стоуны")

# ── volume ──────────────────────────────────────────────────────────────────
_register("volume", "ml", 0.001,
          "milliliter", "milliliters", "millilitre", "millilitres",
          "миллилитр", "миллилитра", "миллилитров", "миллилитры", "мл")
_register("volume", "l", 1.0,
          "liter", "liters", "litre", "litres",
          "литр", "литра", "литров", "литры", "л")
_register("volume", "m3", 1000.0,
          "cubic_meter", "cubic meter", "cubic meters",
          "кубометр", "кубометра", "кубометров", "кубометры",
          "кубический метр", "кубических метров", "куб м", "куб. м", "куб.м", "м3")
_register("volume", "gal_us", 3.785411784,
          "gallon", "gallons", "галлон", "галлона", "галлонов", "галлоны", "gal")
_register("volume", "gal_uk", 4.54609,
          "imperial_gallon", "imperial gallon", "imperial gallons",
          "имперский галлон", "имперского галлона", "имперских галлонов")
_register("volume", "qt", 0.946352946,
          "quart", "quarts", "кварта", "кварты", "кварт", "кварту")
_register("volume", "pt", 0.473176473,
          "pint", "pints", "пинта", "пинты", "пинт", "пинту")
_register("volume", "cup", 0.2365882365,
          "cups", "чашка", "чашки", "чашек", "чашку")
_register("volume", "floz_us", 0.0295735295625,
          "fluid_ounce", "fluid ounce", "fluid ounces",
          "жидкая унция", "жидкой унции", "жидкие унции", "жидких унций")

# ── speed ───────────────────────────────────────────────────────────────────
_register("speed", "m/s", 1.0,
          "mps", "meters per second", "meter per second",
          "метр в секунду", "метра в секунду", "метров в секунду", "м/с")
_register("speed", "km/h", 1 / 3.6,
          "kmh", "kph", "kilometers per hour", "kilometer per hour",
          "километр в час", "километра в час", "километров в час", "км/ч", "км/час")
_register("speed", "mph", 0.44704,
          "miles per hour", "mile per hour",
          "миля в час", "мили в час", "миль в час")
_register("speed", "kn", 0.514444444,
          "knot", "knots", "узел", "узла", "узлов")

# ── area ────────────────────────────────────────────────────────────────────
_register("area", "m2", 1.0,
          "m²", "square_meter", "square meter", "square meters",
          "квадратный метр", "квадратного метра", "квадратных метров", "квадратные метры", "кв м", "кв.м", "м2")
_register("area", "km2", 1e6,
          "km²", "square_kilometer", "square kilometer", "square kilometers",
          "квадратный километр", "квадратного километра", "квадратных километров", "квадратные километры",
          "кв км", "км2")
_register("area", "cm2", 1e-4,
          "cm²", "square_centimeter", "square centimeter", "square centimeters",
          "квадратный сантиметр", "квадратного сантиметра", "квадратных сантиметров", "квадратные сантиметры",
          "кв см", "см2")
_register("area", "ha", 10_000.0,
          "hectare", "hectares", "гектар", "гектара", "гектаров", "гектары", "га")
_register("area", "acre", 4046.8564224,
          "acres", "акр", "акра", "акров", "акры")
_register("area", "ft2", 0.09290304,
          "ft²", "square_foot", "square foot", "square feet",
          "квадратный фут", "квадратного фута", "квадратных футов", "квадратные футы", "фут2")
_register("area", "in2", 0.00064516,
          "in²", "square_inch", "square inch", "square inches",
          "квадратный дюйм", "квадратного дюйма", "квадратных дюймов", "квадратные дюймы", "дюйм2")

# ── data ────────────────────────────────────────────────────────────────────
_register("data", "b", 1.0, "byte", "bytes", "байт", "байта", "байтов", "байты")
_register("data", "kb", 1000.0, "kilobyte", "kilobytes", "килобайт", "килобайта", "килобайтов", "килобайты", "кб")
_register("data", "mb", 1e6, "megabyte", "megabytes", "мегабайт", "мегабайта", "мегабайтов", "мегабайты", "мб")
_register("data", "gb", 1e9, "gigabyte", "gigabytes", "гигабайт", "гигабайта", "гигабайтов", "гигабайты", "гб")
_register("data", "tb", 1e12, "terabyte", "terabytes", "терабайт", "терабайта", "терабайтов", "терабайты", "тб")
_register("data", "kib", 1024.0, "kibibyte", "kibibytes", "кибибайт", "кибибайта", "кибибайтов", "кибибайты")
_register("data", "mib", 1024.0 ** 2, "mebibyte", "mebibytes", "мебибайт", "мебибайта", "мебибайтов", "мебибайты")
_register("data", "gib", 1024.0 ** 3, "gibibyte", "gibibytes", "гибибайт", "гибибайта", "гибибайтов", "гибибайты")

# ── time ────────────────────────────────────────────────────────────────────
_register("time", "ms", 0.001,
          "millisecond", "milliseconds", "миллисекунда", "миллисекунды", "миллисекунд", "миллисекунду", "мс")
_register("time", "s", 1.0,
          "sec", "second", "seconds", "секунда", "секунды", "секунд", "секунду", "сек", "с")
_register("time", "min", 60.0,
          "minute", "minutes", "минута", "минуты", "минут", "минуту", "мин")
_register("time", "h", 3600.0,
          "hour", "hours", "час", "часа", "часов", "часы", "ч")
_register("time", "day", 86_400.0,
          "days", "сутки", "суток", "день", "дня", "дней", "дни", "д")
_register("time", "week", 604_800.0,
          "weeks", "неделя", "недели", "недель", "неделю", "нед")

# Temperature is affine, so it cannot use the factor table.
_TEMPERATURE_ALIASES = {
    alias: "c"
    for alias in (
        "c", "celsius", "°c", "℃", "цельсий", "цельсия", "цельсию",
        "градус цельсия", "градуса цельсия", "градусов цельсия", "ц",
    )
}
_TEMPERATURE_ALIASES.update({
    alias: "f"
    for alias in (
        "f", "fahrenheit", "°f", "℉", "фаренгейт", "фаренгейта", "форенгейт", "форенгейта",
        "градус фаренгейта", "градуса фаренгейта", "градусов фаренгейта",
    )
})
_TEMPERATURE_ALIASES.update({
    alias: "k"
    for alias in ("k", "kelvin", "kelvins", "кельвин", "кельвина", "кельвинов")
})
_TEMPERATURE_ALIASES = {
    _normalize_alias(alias): canonical for alias, canonical in _TEMPERATURE_ALIASES.items()
}


def _lookup(unit: str) -> _Unit:
    key = _normalize_alias(unit)
    if not key:
        raise DailyToolError("unit_required")
    if key in _TEMPERATURE_ALIASES:
        return _Unit("temperature", _TEMPERATURE_ALIASES[key], 0.0)
    unit_entry = _UNITS.get(key)
    if unit_entry is None:
        raise DailyToolError("unit_unknown", unit=str(unit))
    return unit_entry


def _to_celsius(value: float, unit: str) -> float:
    if unit == "c":
        return value
    if unit == "f":
        return (value - 32.0) * 5.0 / 9.0
    return value - 273.15


def _from_celsius(value: float, unit: str) -> float:
    if unit == "c":
        return value
    if unit == "f":
        return value * 9.0 / 5.0 + 32.0
    return value + 273.15


def _format_number(value: float) -> str:
    """Human-readable number without float noise or a trailing ``.0``."""
    if not math.isfinite(value):
        return str(value)
    if value == 0:
        return "0"
    magnitude = abs(value)
    if magnitude >= 1e15 or magnitude < 1e-6:
        return f"{value:.6g}"
    text = f"{value:.10g}"
    return text or "0"


def convert_units(value: Any, from_unit: str, to_unit: str) -> dict[str, Any]:
    """Convert *value* between compatible units; raises DailyToolError otherwise."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DailyToolError("value_invalid") from exc
    if not math.isfinite(number):
        raise DailyToolError("value_invalid")
    source = _lookup(from_unit)
    target = _lookup(to_unit)
    if source.category != target.category:
        raise DailyToolError(
            "units_incompatible",
            from_unit=from_unit,
            to_unit=to_unit,
            from_category=source.category,
            to_category=target.category,
        )
    if source.category == "temperature":
        converted = _from_celsius(_to_celsius(number, source.canonical), target.canonical)
    else:
        converted = number * source.factor / target.factor
    return {
        "value": converted,
        "formatted": _format_number(converted),
        "from_value": number,
        "from_unit": source.canonical,
        "to_unit": target.canonical,
        "category": source.category,
    }


# ── password generation ─────────────────────────────────────────────────────

_LOWER = "abcdefghijklmnopqrstuvwxyz"
_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_DIGITS = "0123456789"
_SYMBOLS = "!@#$%^&*()-_=+[]{};:,.?"
_AMBIGUOUS = frozenset("Il1O0o")


def generate_passwords(
    length: int = 20,
    count: int = 1,
    *,
    use_lower: bool = True,
    use_upper: bool = True,
    use_digits: bool = True,
    use_symbols: bool = True,
    avoid_ambiguous: bool = False,
) -> dict[str, Any]:
    """Generate cryptographically strong passwords with at least one char per class."""
    try:
        length = int(length)
    except (TypeError, ValueError) as exc:
        raise DailyToolError("password_length_invalid", minimum=4, maximum=128) from exc
    if not 4 <= length <= 128:
        raise DailyToolError("password_length_invalid", minimum=4, maximum=128)
    try:
        count = int(count)
    except (TypeError, ValueError) as exc:
        raise DailyToolError("password_count_invalid", maximum=20) from exc
    if not 1 <= count <= 20:
        raise DailyToolError("password_count_invalid", maximum=20)

    classes = []
    for enabled, alphabet in (
        (use_lower, _LOWER), (use_upper, _UPPER), (use_digits, _DIGITS), (use_symbols, _SYMBOLS)
    ):
        if enabled:
            chars = "".join(ch for ch in alphabet if not (avoid_ambiguous and ch in _AMBIGUOUS))
            if chars:
                classes.append(chars)
    if not classes:
        raise DailyToolError("password_classes_required")
    if length < len(classes):
        raise DailyToolError("password_length_invalid", minimum=len(classes), maximum=128)
    pool = "".join(classes)

    passwords: list[str] = []
    for _ in range(count):
        required = [secrets.choice(alphabet) for alphabet in classes]
        remainder = [secrets.choice(pool) for _ in range(length - len(required))]
        characters = required + remainder
        secrets.SystemRandom().shuffle(characters)
        passwords.append("".join(characters))

    entropy = round(length * math.log2(len(pool)), 1)
    return {
        "passwords": passwords,
        "length": length,
        "count": count,
        "entropy_bits": entropy,
        "classes": {
            "lower": bool(use_lower),
            "upper": bool(use_upper),
            "digits": bool(use_digits),
            "symbols": bool(use_symbols),
            "avoid_ambiguous": bool(avoid_ambiguous),
        },
    }


__all__ = ["convert_units", "generate_passwords"]
