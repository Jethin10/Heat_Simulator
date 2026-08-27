"""Unit conversions at the Python display boundary."""

KELVIN_OFFSET = 273.15


def k_to_c(value_k: float) -> float:
    return value_k - KELVIN_OFFSET


def c_to_k(value_c: float) -> float:
    value_k = value_c + KELVIN_OFFSET
    if value_k < 0:
        raise ValueError("temperature cannot be below absolute zero")
    return value_k


def kelvin_to_celsius(value_k: float) -> float:
    if value_k < 0:
        raise ValueError("Kelvin temperature cannot be negative")
    return k_to_c(value_k)


def celsius_to_kelvin(value_c: float) -> float:
    return c_to_k(value_c)
