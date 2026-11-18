"""Operator model validation must reject dangerous silent coercion and bound recipes."""
import pytest
from loadframe.models import AxisConfig, AxisRecipe, Recipe, axis_index
from loadframe.errors import ValidationError


@pytest.mark.parametrize("value", [True, None, "NaN", float("inf"), 1.5, 3])
def test_axis_identifiers_are_not_silently_coerced(value):
    with pytest.raises(ValidationError):
        axis_index(value)


@pytest.mark.parametrize("duration", [0, .9, 86401, float("nan")])
def test_duration_bounds(duration):
    with pytest.raises(ValidationError):
        Recipe.from_dict({"duration_s": duration})


def test_linked_phase_and_waveform_bounds():
    recipe = Recipe.from_dict({"duration_s": 86400, "sync_mode": "opposite", "axes": [
        {"frequency_hz": .5}, {"frequency_hz": 1}]})
    assert recipe.axes[1].frequency_hz == .5
    assert recipe.axes[1].phase_deg == 180
    assert abs(recipe.axes[0].position(86400.5) - 1) < 1e-8
    with pytest.raises(ValidationError):
        Recipe.from_dict({"axes": [{"amplitude_mm": 100}, {}]}).validate_motion([AxisConfig(), AxisConfig()])


@pytest.mark.parametrize("bad", ["false", "true", 0, 1, None, []])
def test_motion_booleans_are_explicit(bad):
    with pytest.raises(ValidationError):
        AxisRecipe.from_dict({"enabled": bad})
    with pytest.raises(ValidationError):
        AxisConfig.from_dict({"invert_direction": bad})
