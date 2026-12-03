"""Independent two-channel deadweight calibration with saved raw observations."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
import copy
from datetime import datetime, timezone
import hashlib
import csv
import json
import math
from pathlib import Path
import statistics
from typing import Any

from .errors import ValidationError
from .models import finite


def utc_now() -> str:
    """Return an unambiguous UTC timestamp for data provenance."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def atomic_json(path: Path, data: dict[str, Any]) -> None:
    """Write JSON through a sibling temporary file and atomically replace it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        import os
        os.fsync(stream.fileno())
    temporary.replace(path)


@dataclass
class CalibrationPoint:
    """A stable acquisition window tied to one known reference force."""

    force_N: float
    voltage_V: float
    voltage_std_V: float
    raw_mean: float
    raw_min: int
    raw_max: int
    count: int
    start_time_us: int
    end_time_us: int
    mass_kg: float | None = None
    gravity_m_s2: float = 9.80665
    included: bool = True
    note: str = ""
    raw_samples: list[int] = field(default_factory=list)

    @classmethod
    def capture(cls, raw: list[int], timestamps: list[int], force_N: float, reference_V: float,
                adc_bits: int, mass_kg: float | None = None, gravity: float = 9.80665) -> "CalibrationPoint":
        """Compute capture statistics while retaining the bounded original window."""
        if len(raw) < 10 or len(raw) != len(timestamps):
            raise ValidationError("Capture at least 10 valid readings before accepting this weight")
        if any(b <= a for a, b in zip(timestamps, timestamps[1:])):
            raise ValidationError("Calibration capture contains repeated or reversed device timestamps")
        maximum = (1 << adc_bits) - 1
        if min(raw) <= 0 or max(raw) >= maximum:
            raise ValidationError("Calibration capture clips the ADC range; check conditioner offset/range")
        mean = statistics.fmean(raw)
        deviation = statistics.stdev(raw) if len(raw) > 1 else 0.0
        voltage_std = deviation * reference_V / maximum
        if voltage_std > max(0.01, reference_V / maximum * 3):
            raise ValidationError("Voltage is not stable enough; allow the weight to settle and capture again")
        return cls(force_N, mean * reference_V / maximum, voltage_std, mean, min(raw), max(raw),
                   len(raw), timestamps[0], timestamps[-1], mass_kg, gravity, raw_samples=list(raw))


@dataclass
class Calibration:
    """Versioned affine calibration of a complete sensor/conditioner/ADC chain."""

    channel: int
    sensor_id: str
    conditioner_id: str = ""
    reference_V: float = 5.0
    adc_bits: int = 10
    points: list[CalibrationPoint] = field(default_factory=list)
    slope_N_per_V: float | None = None
    intercept_N: float | None = None
    maximum_residual_N: float | None = None
    rms_residual_N: float | None = None
    minimum_voltage_V: float | None = None
    maximum_voltage_V: float | None = None
    verification: dict[str, Any] | None = None
    created_utc: str = field(default_factory=utc_now)
    calibration_id: str | None = None
    simulated: bool = False
    audit_log: list[dict[str, Any]] = field(default_factory=list)
    source: str = "measured"
    nominal_spec: dict[str, Any] | None = None

    def invalidate_fit(self) -> None:
        """Require a fresh fit and independent check after any draft observation changes."""
        self.slope_N_per_V = self.intercept_N = None
        self.maximum_residual_N = self.rms_residual_N = None
        self.minimum_voltage_V = self.maximum_voltage_V = None
        self.verification = None
        self.calibration_id = None

    def audit(self, operation: str, reason: str, before: dict[str, Any] | None = None,
              index: int | None = None) -> None:
        """Retain the reason and prior observation when correcting a calibration draft."""
        if not reason.strip():
            raise ValidationError("Enter a reason for changing a captured calibration point")
        if len(self.audit_log) >= 256:
            raise ValidationError("This draft has 256 corrections; begin a fresh calibration")
        self.audit_log.append({"operation": operation, "reason": reason.strip()[:500],
                               "index": index, "before": before, "utc": utc_now()})

    def fit(self, tolerance_N: float) -> dict[str, Any]:
        """Fit accepted points with least squares and reject insufficient or poor data."""
        tolerance = finite(tolerance_N, "Calibration tolerance (N)", 0.000001, 1e9)
        points = [point for point in self.points if point.included]
        if len({round(point.force_N, 9) for point in points}) < 3 or not any(abs(point.force_N) < 1e-9 for point in points):
            raise ValidationError("Capture at least three distinct applied loads, including zero")
        xs = [point.voltage_V for point in points]
        ys = [point.force_N for point in points]
        if max(xs) - min(xs) < 0.005:
            raise ValidationError("Calibration voltage span is too small")
        xmean, ymean = statistics.fmean(xs), statistics.fmean(ys)
        denominator = sum((x - xmean) ** 2 for x in xs)
        slope = sum((x - xmean) * (y - ymean) for x, y in zip(xs, ys)) / denominator
        intercept = ymean - slope * xmean
        residuals = [y - (slope * x + intercept) for x, y in zip(xs, ys)]
        largest = max(abs(value) for value in residuals)
        rms = math.sqrt(statistics.fmean(value * value for value in residuals))
        if not math.isfinite(slope) or abs(slope) < 1e-12:
            raise ValidationError("Calibration does not have a usable force-to-voltage response")
        if largest > tolerance:
            raise ValidationError(f"Maximum fit error {largest:.6g} N exceeds {tolerance:.6g} N")
        groups: dict[float, list[float]] = {}
        for point in points:
            groups.setdefault(point.force_N, []).append(point.voltage_V)
        levels = sorted((force, statistics.fmean(volts)) for force, volts in groups.items())
        sign = 1 if slope > 0 else -1
        if any(sign * (b[1] - a[1]) <= 0 for a, b in zip(levels, levels[1:])):
            raise ValidationError("Voltage does not change consistently across distinct applied loads")
        self.slope_N_per_V, self.intercept_N = slope, intercept
        self.source, self.nominal_spec = "measured", None
        self.maximum_residual_N, self.rms_residual_N = largest, rms
        self.minimum_voltage_V, self.maximum_voltage_V = min(xs), max(xs)
        self.verification = None
        self.calibration_id = None
        return {"slope_N_per_V": slope, "intercept_N": intercept, "maximum_residual_N": largest,
                "rms_residual_N": rms, "residuals_N": residuals, "tolerance_N": tolerance}

    def force(self, voltage: float) -> float:
        """Convert voltage without applying tare; validity range is checked separately."""
        if self.slope_N_per_V is None or self.intercept_N is None:
            raise ValidationError("This load cell has not been calibrated")
        return self.slope_N_per_V * voltage + self.intercept_N

    def verify(self, point: CalibrationPoint, tolerance_N: float) -> dict[str, Any]:
        """Validate with a distinct check load and record the independent result."""
        if any(abs(point.force_N - old.force_N) < 1e-9 for old in self.points if old.included):
            raise ValidationError("Use a check weight that was not used in the calibration fit")
        tolerance = finite(tolerance_N, "Verification tolerance (N)", 0.000001, 1e9)
        error = self.force(point.voltage_V) - point.force_N
        result = {"point": asdict(point), "error_N": error, "tolerance_N": tolerance,
                  "passed": abs(error) <= tolerance, "verified_utc": utc_now()}
        self.verification = result
        if not result["passed"]:
            raise ValidationError(f"Check-weight error {error:.6g} N exceeds {tolerance:.6g} N")
        return result

    @property
    def ready(self) -> bool:
        """Return true only after fitting and independent passing verification."""
        return self.source != "nominal" and self.slope_N_per_V is not None and bool(self.verification and self.verification.get("passed"))

    @property
    def conversion_available(self) -> bool:
        """Allow nominal display values without granting verified motion readiness."""
        return self.ready or (self.source == "nominal" and self.nominal_spec is not None
                              and self.slope_N_per_V is not None and self.intercept_N is not None)

    def to_dict(self, include_raw: bool = True) -> dict[str, Any]:
        """Return JSON-safe calibration state; UI polling can omit raw sample arrays."""
        if include_raw:
            result = asdict(self)
        else:
            result = {item.name: copy.deepcopy(getattr(self, item.name)) for item in fields(self)
                      if item.name not in {"points", "verification", "audit_log"}}
            result["points"] = [{item.name: getattr(point, item.name) for item in fields(point)
                                 if item.name != "raw_samples"} for point in self.points]
            result["verification"] = None
            if self.verification:
                result["verification"] = {key: copy.deepcopy(value) for key, value in self.verification.items() if key != "point"}
                if "point" in self.verification:
                    result["verification"]["point"] = {key: copy.deepcopy(value) for key, value in self.verification["point"].items() if key != "raw_samples"}
            result["audit_log"] = []
            for event in self.audit_log:
                summary = {key: copy.deepcopy(value) for key, value in event.items() if key != "before"}
                if isinstance(event.get("before"), dict):
                    summary["before"] = {key: copy.deepcopy(value) for key, value in event["before"].items() if key != "raw_samples"}
                result["audit_log"].append(summary)
        # Keep existing measured calibration serialization and content IDs stable.
        if self.source == "measured" and self.nominal_spec is None:
            result.pop("source", None)
            result.pop("nominal_spec", None)
        result["ready"] = self.ready
        return result

    def save(self, directory: Path) -> Path:
        """Save an immutable content-addressed calibration after independent verification."""
        if not self.ready:
            raise ValidationError("Fit and independently verify this calibration before saving")
        data = self.to_dict()
        data.pop("ready", None)
        data["calibration_id"] = None
        encoded = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
        self.calibration_id = hashlib.sha256(encoded).hexdigest()[:24]
        path = directory / f"cell{self.channel}_{self.calibration_id}.json"
        if not path.exists():
            atomic_json(path, self.to_dict())
        table = path.with_suffix(".csv")
        if not table.exists():
            self.write_table(table)
        return path

    def write_table(self, path: Path) -> None:
        """Export a human-readable reference-load table without hiding fit/check residuals."""
        fields = ["role", "reference_mass_kg", "reference_force_N", "voltage_V", "voltage_std_V",
                  "adc_raw_mean", "sample_count", "fitted_force_N", "residual_N", "included",
                  "gravity_m_s2", "start_device_time_us", "end_device_time_us", "note"]
        observations = [("fit", asdict(point)) for point in self.points]
        if self.verification and "point" in self.verification:
            observations.append(("verification", self.verification["point"]))
        with path.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fields)
            writer.writeheader()
            for role, point in observations:
                fitted = self.force(point["voltage_V"]) if self.slope_N_per_V is not None else None
                writer.writerow({"role": role, "reference_mass_kg": point.get("mass_kg"),
                    "reference_force_N": point["force_N"], "voltage_V": point["voltage_V"],
                    "voltage_std_V": point["voltage_std_V"], "adc_raw_mean": point["raw_mean"],
                    "sample_count": point["count"], "fitted_force_N": fitted,
                    "residual_N": fitted - point["force_N"] if fitted is not None else None,
                    "included": point.get("included", True), "gravity_m_s2": point.get("gravity_m_s2", 9.80665),
                    "start_device_time_us": point["start_time_us"], "end_device_time_us": point["end_time_us"],
                    "note": point.get("note", "")})

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Calibration":
        """Load saved calibration while reconstructing point objects."""
        values = dict(data)
        values.pop("ready", None)
        values["points"] = [CalibrationPoint(**point) for point in values.get("points", [])]
        result = cls(**values)
        finite(result.reference_V, "ADC reference", 0.001, 5.5)
        if result.adc_bits not in range(8, 17):
            raise ValidationError("Unsupported ADC resolution in calibration")
        if result.slope_N_per_V is not None:
            finite(result.slope_N_per_V, "Calibration slope")
            finite(result.intercept_N, "Calibration intercept")
        if result.calibration_id and not (result.simulated and str(result.calibration_id).startswith("simulation-cell-")):
            # Verify the original schema as saved, including older files that
            # predate optional audit fields; adding a default must not break them.
            original = dict(data)
            original.pop("ready", None)
            original["calibration_id"] = None
            encoded = json.dumps(original, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
            if hashlib.sha256(encoded).hexdigest()[:24] != result.calibration_id:
                raise ValidationError("Saved calibration integrity check failed; select a valid calibration or recalibrate")
        return result


def demo_calibration(channel: int) -> Calibration:
    """Create a clearly labeled simulation-only conversion, never a hardware calibration."""
    result = Calibration(channel, f"SIMULATED-CELL-{channel}", "SIMULATED-CONDITIONER", simulated=True)
    result.slope_N_per_V, result.intercept_N = 100.0, -250.0
    result.minimum_voltage_V, result.maximum_voltage_V = 0.1, 4.9
    result.maximum_residual_N = result.rms_residual_N = 0.0
    result.verification = {"passed": True, "simulated": True}
    result.calibration_id = f"simulation-cell-{channel}"
    return result
