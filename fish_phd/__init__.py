"""Public interfaces for the multi-video fish behavior application."""

from .models import ExperimentalDesign, WorkflowError
from .project import FishPhDProject

__version__ = "0.1.0"

__all__ = ["ExperimentalDesign", "FishPhDProject", "WorkflowError"]
