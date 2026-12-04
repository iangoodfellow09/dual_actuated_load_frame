"""Explicit measurement filtering; raw evidence and protection values stay intact."""

from __future__ import annotations

import math
import statistics
from typing import Any

from .errors import ValidationError
from .loadcell_defaults import LBF_TO_N

LIVE_CUTOFF_HZ = 25.0
CALIBRATION_AVERAGE_MS = 100
FILTERED_COLUMNS = [f"cell{channel}_{suffix}" for channel in (1, 2) for suffix in (
    "filtered_voltage_V", "filtered_force_N", "filtered_net_force_N",
    "filtered_force_lbf", "filtered_net_force_lbf", "filter_settled")]


def filter_spec(rate_hz: float = 100.0) -> dict[str, Any]:
    """Describe the processing saved with every run and shown to the operator."""
    lp = LowPass(rate_hz)
    omega = 2 * math.pi * 10 / rate_hz
    z = complex(math.cos(omega), -math.sin(omega))
    response = (lp.b0 + lp.b1*z + lp.b2*z*z) / (1 + lp.a1*z + lp.a2*z*z)
    phase = math.atan2(response.imag, response.real)
    delay_ms = -phase / (2 * math.pi * 10) * 1000
    return {"enabled": True, "type": "Butterworth low-pass", "order": 2,
            "cutoff_hz": LIVE_CUTOFF_HZ, "sample_rate_hz": rate_hz,
            "implementation": "causal biquad, voltage filtered before force conversion",
            "initialization": "first valid sample initializes steady state; 0.2 s settling flag",
            "reset": "connection, ADC reference change, missing/reversed scan or invalid input",
            "phase_note": f"At {rate_hz:g} Hz sampling: 10 Hz amplitude gain {abs(response):.5f}; phase {math.degrees(phase):.2f} degrees ({delay_ms:.2f} ms equivalent delay)",
            "response_10hz": {"amplitude_gain": abs(response), "phase_deg": math.degrees(phase), "equivalent_delay_ms": delay_ms},
            "raw_columns": "cellN_adc_raw, cellN_voltage_V, cellN_force_N/lbf, cellN_net_force_N/lbf",
            "filtered_columns": "cellN_filtered_voltage_V, cellN_filtered_force_N/lbf, cellN_filtered_net_force_N/lbf",
            "raw_location": "samples_*.csv in each run folder; raw and filtered columns share sample_seq and device_time_us",
            "protection_basis": "Unfiltered force before tare; filtering does not delay force-stop checks or 200 lbf warnings",
            "calibration": {"method": "nonoverlapping block averaging for static loads",
                            "window_ms": CALIBRATION_AVERAGE_MS,
                            "reference_voltage": "mean of all raw samples in accepted capture window",
                            "stability": "standard deviation of block means plus first-to-last-half drift check",
                            "evidence": "raw counts, sample timestamps and averaged block voltages saved with each captured point"}}


class LowPass:
    """Second-order Butterworth with bounded state and unity DC gain."""

    def __init__(self, rate_hz: float = 100.0, cutoff_hz: float = LIVE_CUTOFF_HZ) -> None:
        if not 0 < cutoff_hz < rate_hz / 2:
            raise ValidationError("Filter cutoff must be between zero and half the acquisition rate")
        k = math.tan(math.pi * cutoff_hz / rate_hz)
        norm = 1 / (1 + math.sqrt(2) * k + k * k)
        self.b0 = k * k * norm
        self.b1, self.b2 = 2 * self.b0, self.b0
        self.a1 = 2 * (k * k - 1) * norm
        self.a2 = (1 - math.sqrt(2) * k + k * k) * norm
        self.reset()

    def reset(self) -> None:
        self.count = 0
        self.x1 = self.x2 = self.y1 = self.y2 = 0.0

    def update(self, value: float) -> float:
        if not self.count:
            self.x1 = self.x2 = self.y1 = self.y2 = value
        result = self.b0 * value + self.b1 * self.x1 + self.b2 * self.x2 - self.a1 * self.y1 - self.a2 * self.y2
        self.x2, self.x1 = self.x1, value
        self.y2, self.y1 = self.y1, result
        self.count += 1
        return result


class MeasurementFilter:
    """Filter each physical scan once; the GUI and recorder consume the same values."""

    def __init__(self, rate_hz: float = 100.0) -> None:
        self.rate_hz = rate_hz
        self.channels = [LowPass(rate_hz), LowPass(rate_hz)]
        self.previous: tuple[int, int] | None = None

    def reset(self) -> None:
        self.previous = None
        for channel in self.channels:
            channel.reset()

    def process(self, values: dict[str, Any], time_us: int, sequence: int, calibrations,
                tares_N: list[float]) -> dict[str, Any]:
        if self.previous:
            old_time, old_sequence = self.previous
            delta = time_us - old_time
            if sequence != ((old_sequence + 1) & 0xFFFFFFFF) or not 0 < delta <= 5e6 / self.rate_hz:
                self.reset()
        self.previous = (time_us, sequence)
        result: dict[str, Any] = {}
        for index, channel in enumerate(self.channels):
            prefix = f"cell{index + 1}"
            voltage = values.get(prefix + "_voltage_V")
            valid = voltage is not None and math.isfinite(voltage) and not (values["quality_flags"] & (4 << index))
            filtered = channel.update(voltage) if valid else None
            if not valid:
                channel.reset()
            # An invalid raw force must never be made valid by smoothing.
            calibration = calibrations[index]
            force = calibration.force(filtered) if filtered is not None and calibration and values.get(prefix + "_force_N") is not None else None
            net = force - tares_N[index] if force is not None else None
            result.update({prefix + "_filtered_voltage_V": filtered,
                           prefix + "_filtered_force_N": force,
                           prefix + "_filtered_net_force_N": net,
                           prefix + "_filtered_force_lbf": force / LBF_TO_N if force is not None else None,
                           prefix + "_filtered_net_force_lbf": net / LBF_TO_N if net is not None else None,
                           prefix + "_filter_settled": int(valid and channel.count >= math.ceil(self.rate_hz * .2))})
        return result


def calibration_window(raw: list[int], reference_V: float, adc_bits: int,
                       rate_hz: float = 100.0) -> dict[str, Any]:
    """Assess static averaged stability while keeping raw noise and drift visible."""
    scale = reference_V / ((1 << adc_bits) - 1)
    block_size = max(1, round(rate_hz * CALIBRATION_AVERAGE_MS / 1000))
    blocks = [statistics.fmean(raw[start:start + block_size]) * scale
              for start in range(0, len(raw) - block_size + 1, block_size)]
    raw_std = statistics.stdev(raw) * scale if len(raw) > 1 else None
    filtered_std = statistics.stdev(blocks) if len(blocks) > 1 else None
    half = len(blocks) // 2
    drift = abs(statistics.fmean(blocks[:half]) - statistics.fmean(blocks[-half:])) if half else None
    threshold = max(.01, scale * 3)
    clipped = bool(raw and (min(raw) <= 0 or max(raw) >= (1 << adc_bits) - 1))
    stable = len(blocks) >= 5 and not clipped and filtered_std is not None and filtered_std <= threshold and drift <= threshold
    return {"stable": stable, "count": len(raw), "block_count": len(blocks),
            "voltage_V": statistics.fmean(raw) * scale if raw else None,
            "std_voltage_V": filtered_std, "raw_std_voltage_V": raw_std,
            "drift_voltage_V": drift, "clipped": clipped,
            "filtered_block_voltages_V": blocks, "samples_per_block": block_size,
            "averaging_ms": CALIBRATION_AVERAGE_MS, "threshold_V": threshold}
