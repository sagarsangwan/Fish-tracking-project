"""Public interfaces for the multi-video fish behavior application."""

from .calibration import TankGeometry, batch_calibrate_workspace, detect_tank_geometry
from .models import ExperimentalDesign, WorkflowError
from .project import FishPhDProject

__version__ = "0.1.0"

__all__ = [
    "ExperimentalDesign",
    "FishPhDProject",
    "TankGeometry",
    "WorkflowError",
    "batch_calibrate_workspace",
    "detect_tank_geometry",
]

