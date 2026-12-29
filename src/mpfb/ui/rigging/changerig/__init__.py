from ....services import LogService
_LOG = LogService.get_logger("changerig.init")
_LOG.trace("initializing change rig module")

from .changerigpanel import MPFB_PT_Change_Rig_Panel
from .operators import *

__all__ = [
    "MPFB_PT_Change_Rig_Panel"
    ]
