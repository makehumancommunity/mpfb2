"""Save a vertex group to file and load it back onto a mesh of the same kind."""

from ....services import LogService
_LOG = LogService.get_logger("vertexgroupops.init")
_LOG.trace("initializing vertex group ops module")

from .vertexgroupopspanel import MPFB_PT_Vertex_Group_Ops_Panel
from .operators import *

__all__ = [
    "MPFB_PT_Vertex_Group_Ops_Panel"
    ]
