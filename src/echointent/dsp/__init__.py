"""Ultrasonic FMCW signal processing and differential echo profiling."""

from echointent.dsp.fmcw import (
    FMCWConfig,
    FMCWProcessor,
    simulate_mouth_echo_stream,
)

__all__ = [
    "FMCWConfig",
    "FMCWProcessor",
    "simulate_mouth_echo_stream",
]
