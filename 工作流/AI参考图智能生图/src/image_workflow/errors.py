"""Domain errors surfaced by the command-line interface."""


class WorkflowError(RuntimeError):
    """Base class for expected workflow failures."""


class ConfigError(WorkflowError):
    """Configuration is missing, invalid, or not portable."""


class ConflictError(WorkflowError):
    """Existing state conflicts with the requested idempotent operation."""


class GateError(WorkflowError):
    """A required human or external-write gate was not satisfied."""
