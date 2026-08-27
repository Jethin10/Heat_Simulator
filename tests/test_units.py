import pytest

from simulation.units import celsius_to_kelvin, kelvin_to_celsius


def test_temperature_round_trip() -> None:
    assert kelvin_to_celsius(celsius_to_kelvin(37.25)) == pytest.approx(37.25)


def test_kelvin_rejects_negative_absolute_temperature() -> None:
    with pytest.raises(ValueError):
        kelvin_to_celsius(-0.01)
