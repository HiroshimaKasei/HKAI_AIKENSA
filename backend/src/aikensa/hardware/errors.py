"""Errors shared by all hardware drivers."""


class DriverUnavailableError(RuntimeError):
    """The configured driver is not implemented yet or its SDK is not installed."""
