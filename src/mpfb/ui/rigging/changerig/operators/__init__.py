"""Operators for the change-rig sub-panel."""

from .....services import LogService
_LOG = LogService.get_logger("changerig.operators")
_LOG.trace("initializing change rig operators")

from .changerig import MPFB_OT_ChangeRigOperator

__all__ = [
    "MPFB_OT_ChangeRigOperator"
    ]
