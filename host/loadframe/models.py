"""Validated, serializable acquisition and motion configuration models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Any

from .errors import ValidationError


def finite(value: Any, label: str, minimum: float | None = None, maximum: float | None = None) -> float:
    """Convert a real numeric value while rejecting booleans, NaN, and infinity."""
    if isinstance(value, bool):
        raise ValidationError(f"{label} must be a number")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValidationError(f"{label} must be a number") from exc
    if not math.isfinite(number):
        raise ValidationError(f"{label} must be finite")
    if minimum is not None and number < minimum:
        raise ValidationError(f"{label} must be at least {minimum:g}")
    if maximum is not None and number > maximum:
        raise ValidationError(f"{label} must be no more than {maximum:g}")
    return number


def boolean(value: Any, label: str) -> bool:
    """Accept only JSON booleans, avoiding truthy strings silently enabling motion."""
    if not isinstance(value, bool):
        raise ValidationError(f"{label} must be true or false")
    return value


def axis_index(value: Any, allow_both: bool = False) -> int:
    """Validate operator axis/channel numbers without truncating fractional values."""
    number = finite(value, "Actuator/channel")
    allowed = (0, 1, 2) if allow_both else (1, 2)
    if number not in allowed:
        raise ValidationError("Select actuator/channel 1 or 2" + (", or both" if allow_both else ""))
    return int(number)


@dataclass
class AxisConfig:
    """Machine coordinates and validated mechanical settings for one actuator."""

    steps_per_mm: float = 400.0
    minimum_mm: float = -25.0
    maximum_mm: float = 25.0
    max_speed_mm_s: float = 5.0
    acceleration_mm_s2: float = 20.0
    invert_direction: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, maximum_speed: float = 1000) -> "AxisConfig":
        """Validate an axis configuration from a GUI request or stored document."""
        if not isinstance(data, dict):
            raise ValidationError("Actuator settings must be an object")
        config = cls(
            finite(data.get("steps_per_mm", 400), "Steps/mm", 0.001, 1_000_000),
            finite(data.get("minimum_mm", -25), "Minimum travel", -1_000_000, 1_000_000),
            finite(data.get("maximum_mm", 25), "Maximum travel", -1_000_000, 1_000_000),
            finite(data.get("max_speed_mm_s", 5), "Maximum speed", 0.001, maximum_speed),
            finite(data.get("acceleration_mm_s2", 20), "Acceleration", 0.001, 100_000),
            boolean(data.get("invert_direction", False), "Direction inversion"),
        )
        if config.minimum_mm >= config.maximum_mm:
            raise ValidationError("Minimum travel must be below maximum travel")
        if config.max_speed_mm_s * config.steps_per_mm > 5000:
            raise ValidationError("Maximum speed exceeds the 5000 steps/s firmware limit")
        minimum_steps = config.minimum_mm * config.steps_per_mm
        maximum_steps = config.maximum_mm * config.steps_per_mm
        if minimum_steps < -2147483000 or maximum_steps > 2147483000:
            raise ValidationError("Travel and steps/mm exceed the controller position range")
        if math.ceil(minimum_steps) >= math.floor(maximum_steps):
            raise ValidationError("Travel limits must contain at least one complete motor step")
        return config


@dataclass
class AxisRecipe:
    """One explicit machine-coordinate oscillation, independent of display zero."""

    enabled: bool = True
    center_mm: float = 0.0
    amplitude_mm: float = 1.0
    frequency_hz: float = 0.5
    phase_deg: float = 0.0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AxisRecipe":
        """Validate waveform parameters without moving a device."""
        if not isinstance(data, dict):
            raise ValidationError("Actuator recipe must be an object")
        return cls(
            boolean(data.get("enabled", True), "Include actuator"),
            finite(data.get("center_mm", 0), "Center", -1_000_000, 1_000_000),
            finite(data.get("amplitude_mm", 1), "Amplitude", 0, 1_000_000),
            finite(data.get("frequency_hz", 0.5), "Frequency", 0.001, 10),
            finite(data.get("phase_deg", 0), "Phase", -360_000, 360_000) % 360,
        )

    def position(self, elapsed_s: float) -> float:
        """Evaluate the preview waveform using bounded phase arithmetic."""
        phase_cycles = (self.frequency_hz * elapsed_s + self.phase_deg / 360.0) % 1.0
        return self.center_mm + self.amplitude_mm * math.sin(2 * math.pi * phase_cycles)


@dataclass
class Recipe:
    """A complete atomic run recipe, including acquisition and force limits."""

    duration_s: float = 10.0
    rate_hz: int = 100
    sync_mode: str = "opposite"
    axes: list[AxisRecipe] = field(default_factory=lambda: [AxisRecipe(), AxisRecipe(phase_deg=180)])
    force_min_N: list[float] = field(default_factory=lambda: [-100.0, -100.0])
    force_max_N: list[float] = field(default_factory=lambda: [100.0, 100.0])

    @classmethod
    def from_dict(cls, data: dict[str, Any], supported_rates: tuple[int, ...] = (100,)) -> "Recipe":
        """Validate and normalize synchronization and both channel limit pairs."""
        if not isinstance(data, dict):
            raise ValidationError("Test recipe must be an object")
        duration = finite(data.get("duration_s", 10), "Duration (s)", 1, 86400)
        rate = finite(data.get("rate_hz", 100), "Acquisition rate (Hz)")
        if rate not in supported_rates:
            raise ValidationError(f"Choose a supported acquisition rate: {', '.join(map(str, supported_rates))} Hz")
        mode = data.get("sync_mode", "opposite")
        if mode not in {"in_phase", "opposite", "custom", "independent"}:
            raise ValidationError("Unknown synchronization mode")
        axis_data = data.get("axes", [{}, {"phase_deg": 180}])
        if not isinstance(axis_data, list) or len(axis_data) != 2:
            raise ValidationError("A recipe must contain exactly two actuator configurations")
        axes = [AxisRecipe.from_dict(item) for item in axis_data]
        if not any(axis.enabled for axis in axes):
            raise ValidationError("Include at least one actuator in the test")
        if mode != "independent":
            axes[1].frequency_hz = axes[0].frequency_hz
            axes[0].phase_deg = 0
            if mode == "in_phase":
                axes[1].phase_deg = 0
            elif mode == "opposite":
                axes[1].phase_deg = 180
        minimum = data.get("force_min_N", [-100, -100])
        maximum = data.get("force_max_N", [100, 100])
        if not isinstance(minimum, list) or not isinstance(maximum, list) or len(minimum) != 2 or len(maximum) != 2:
            raise ValidationError("Provide minimum and maximum force limits for both load cells")
        lo = [finite(v, "Minimum force (N)", -1e9, 1e9) for v in minimum]
        hi = [finite(v, "Maximum force (N)", -1e9, 1e9) for v in maximum]
        if any(a >= b for a, b in zip(lo, hi)):
            raise ValidationError("Minimum force must be below maximum force for each cell")
        return cls(duration, int(rate), mode, axes, lo, hi)

    def validate_motion(self, configs: list[AxisConfig]) -> None:
        """Reject a waveform outside the declared travel, velocity, or acceleration."""
        for index, (axis, config) in enumerate(zip(self.axes, configs), 1):
            if not axis.enabled:
                continue
            if axis.center_mm - axis.amplitude_mm < config.minimum_mm or axis.center_mm + axis.amplitude_mm > config.maximum_mm:
                raise ValidationError(f"Actuator {index} oscillation exceeds machine travel limits")
            peak_speed = 2 * math.pi * axis.frequency_hz * axis.amplitude_mm
            peak_accel = (2 * math.pi * axis.frequency_hz) ** 2 * axis.amplitude_mm
            if peak_speed > config.max_speed_mm_s:
                raise ValidationError(f"Actuator {index} oscillation exceeds its maximum speed")
            if peak_accel > config.acceleration_mm_s2:
                raise ValidationError(f"Actuator {index} oscillation exceeds its acceleration limit")

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe complete recipe suitable for a run snapshot."""
        return asdict(self)
