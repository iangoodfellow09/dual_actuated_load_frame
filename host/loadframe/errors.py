"""Operator-readable errors used by every backend interface."""


class LoadFrameError(Exception):
    """Base class for a recoverable, user-visible application error."""


class ValidationError(LoadFrameError):
    """Configuration or calibration failed a stated precondition."""


class DeviceError(LoadFrameError):
    """The controller rejected an operation or is unavailable."""


class RecordingError(LoadFrameError):
    """Recording cannot continue without risking missing data."""
