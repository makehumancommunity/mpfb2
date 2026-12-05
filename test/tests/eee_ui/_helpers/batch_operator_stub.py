"""BatchOperatorStub: drives MpfbOperator's batch facility on a plain object.

Blender resolves an operator's RNA report() ahead of any Python override, on the instance and on
the class alike, so a registered operator's reports cannot be captured; and a registered operator
cannot be instantiated from Python at all. Testing what a batch operator *reports* therefore has
to go the same way the rest of the suite tests hardened_execute: a plain object standing in for
"self".

The facility's methods are borrowed onto that object by name. The list is explicit so that
renaming one of them in mpfboperator.py breaks these tests loudly, rather than leaving them
silently testing nothing.
"""

from .mock_operator_base import MockOperatorBase
from ... import dynamic_import

_MpfbOperator = dynamic_import("mpfb.ui.mpfboperator", "MpfbOperator")

BATCH_FACILITY_METHODS = [
    "run_batch",
    "cancel",
    "batch_item_label",
    "_reset_batch_state",
    "_run_batch_synchronously",
    "_process_one_batch_item",
    "_update_batch_display",
    "_finish_batch",
    "_call_batch_finished",
    "_batch_cleanup",
    ]


def borrow_batch_facility(target_class):
    """Copy MpfbOperator's batch facility onto a plain class, and return the class."""
    for name in BATCH_FACILITY_METHODS:
        setattr(target_class, name, _MpfbOperator.__dict__[name])
    return target_class


def borrow_operator_methods(target_class, operator_class, names):
    """Copy named methods from a real MPFB operator onto a plain class, and return the class."""
    for name in names:
        setattr(target_class, name, operator_class.__dict__[name])
    return target_class


class BatchOperatorStub(MockOperatorBase):
    """MockOperatorBase plus MpfbOperator's batch facility. Subclass it and add the hooks."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._reset_batch_state()


borrow_batch_facility(BatchOperatorStub)
