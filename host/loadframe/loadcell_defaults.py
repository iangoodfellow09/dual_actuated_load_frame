"""User-specified FUTEK conditioner profile, separate from measured calibration."""

from __future__ import annotations

LBF_TO_N = 4.4482216152605
CAPACITY_LBF = 300.0
ZERO_V = 2.5
WARNING_LBF = 200.0
WARNING_N = WARNING_LBF * LBF_TO_N
PROFILE_ID = "futek-300lbf-bipolar-0-5v-v1"


def profile_spec() -> dict:
    """Return nominal references; these are specifications, never captured samples."""
    return {
        "profile_id": PROFILE_ID,
        "description": "FUTEK ±300 lbf · 0–5 V · 2.5 V zero",
        "source": "User-provided nominal sensor/conditioner specification",
        "negative": "tension", "positive": "compression", "zero_voltage_V": ZERO_V,
        "capacity_lbf": CAPACITY_LBF, "warning_lbf": WARNING_LBF,
        "warning_N": WARNING_N, "warning_basis": "absolute force before tare",
        "warning_action": "Visual warning; configured force stop limits are separate",
        "formula_lbf": "120 × (voltage_V − 2.5)",
        "reference_table": [
            {"force_lbf": force, "force_N": force * LBF_TO_N,
             "conditioned_voltage_V": ZERO_V + force / 120.0}
            for force in range(-300, 301, 30)
        ],
        "bridge_reference": [
            {"applied_lbf": force, "force_N": force * LBF_TO_N,
             "output_mV_per_V": force / 150.0, "output_at_10V_mV": force / 15.0}
            for force in range(0, 301, 30)
        ],
    }


def nominal_calibration(channel: int, reference_V: float = 5.0, adc_bits: int = 10, *, simulated: bool = False):
    """Provide the user-authorized default conversion, explicitly unverified."""
    from .calibration import Calibration

    return Calibration(
        channel, f"FUTEK load cell {channel} · nominal ±300 lbf",
        "0–5 V conditioner · hardware zero must be 2.5 V",
        reference_V=reference_V, adc_bits=adc_bits,
        slope_N_per_V=120.0 * LBF_TO_N, intercept_N=-300.0 * LBF_TO_N,
        minimum_voltage_V=0.0, maximum_voltage_V=5.0,
        source="nominal", nominal_spec=profile_spec(),
        simulated=simulated,
    )


def over_warning(force_N: float | None) -> int | None:
    """Unknown readings remain unknown; the threshold is strictly over 200 lbf."""
    return None if force_N is None else int(abs(force_N) > WARNING_N + 1e-9)
