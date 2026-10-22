from __future__ import annotations

from enum import Enum


class ExperimentalDesign(str, Enum):
    UNKNOWN = "UNKNOWN"
    INDEPENDENT_GROUPS = "INDEPENDENT_GROUPS"
    REPEATED_MEASURES = "REPEATED_MEASURES"
    MIXED_OR_NESTED_DESIGN = "MIXED_OR_NESTED_DESIGN"


class WorkflowError(RuntimeError):
    """Raised when an operation would violate the persisted workflow."""
