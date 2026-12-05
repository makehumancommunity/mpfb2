"""Tests for the batch facility in MpfbOperator.

Everything here runs through run_batch()'s synchronous path, which is the path a headless Blender
takes: there is no event loop in "-b", so the modal path cannot be driven from the suite. The
facility deliberately separates the driver from the display for that reason -- the item
processing, the failure isolation, the completion hook, the concurrency guard and the cleanup are
all reachable synchronously, and only the timer and the status bar are not.

Two kinds of test subject are used, because neither covers everything:

- Operators registered by this module and driven through bpy.ops. This is the real thing, and is
  what proves the facility works inside Blender. It cannot observe what the facility reports,
  because Blender's RNA report() is resolved ahead of any Python override, on the instance and on
  the class alike (verified on Blender 5.1).
- A plain object that borrows the facility's methods, in the same spirit as the MockOperatorBase
  used elsewhere in the suite. This is how self.report() is observed, and how cancel() can be
  called on an operator that never started a batch -- a real registered operator cannot be
  instantiated from Python at all.
"""

import bpy
import pytest
from .. import LogService
from .. import dynamic_import
from ._helpers import BatchOperatorStub

MpfbOperator = dynamic_import("mpfb.ui.mpfboperator", "MpfbOperator")
batch_is_active = dynamic_import("mpfb.ui.mpfboperator", "batch_is_active")
get_batch_progress = dynamic_import("mpfb.ui.mpfboperator", "get_batch_progress")
set_raise_exceptions_in_mpfboperator = dynamic_import("mpfb.ui.mpfboperator", "set_raise_exceptions_in_mpfboperator")
BATCH_TIMER_INTERVAL = dynamic_import("mpfb.ui.mpfboperator", "BATCH_TIMER_INTERVAL")

_LOG = LogService.get_logger("tests.mpfboperator_batch")
_LOG.set_level(LogService.WARN)

# What the registered test operators record. Module level rather than operator state, because
# Blender creates a fresh operator instance per run and the assertions have to outlive it.
RECORDED = {}


def _fresh_record(key):
    RECORDED[key] = {
        "items": [],
        "processed": [],
        "labels": [],
        "finished": [],
        "nested_result": None,
        }
    return RECORDED[key]


def _outcome(item):
    """Decide what a test item does, from its own name."""
    if str(item).startswith("fail-"):
        return "failed because " + str(item)
    if str(item).startswith("raise-"):
        raise ValueError("exploded on " + str(item))
    return None


class MPFB_OT_Batch_Test_Operator(MpfbOperator):
    """Process a list of strings, failing or raising on the ones that are named for it."""
    bl_idname = "mpfb.batch_test"
    bl_label = "Batch test"
    bl_options = {'REGISTER'}

    def get_logger(self):
        return _LOG

    def hardened_execute(self, context):
        return self.run_batch(context, list(RECORDED["plain"]["items"]), "Testing")

    def batch_item_label(self, item):
        RECORDED["plain"]["labels"].append(item)
        return "label:" + str(item)

    def process_batch_item(self, context, index, item):
        RECORDED["plain"]["processed"].append((index, item))
        return _outcome(item)

    def batch_finished(self, context, cancelled, succeeded, failures):
        RECORDED["plain"]["finished"].append((cancelled, succeeded, list(failures)))


class MPFB_OT_Batch_Nested_Test_Operator(MpfbOperator):
    """Try to start a second batch from inside the first one's per-item work."""
    bl_idname = "mpfb.batch_nested_test"
    bl_label = "Batch nested test"
    bl_options = {'REGISTER'}

    def get_logger(self):
        return _LOG

    def hardened_execute(self, context):
        return self.run_batch(context, ["a", "b"], "Outer")

    def process_batch_item(self, context, index, item):
        record = RECORDED["nested"]
        record["processed"].append((index, item))
        if index == 0:
            # A second batch, started while this one is running, must be refused rather than
            # taking over the shared progress display.
            record["nested_result"] = self.run_batch(context, ["x", "y"], "Inner")
        return None

    def batch_finished(self, context, cancelled, succeeded, failures):
        RECORDED["nested"]["finished"].append((cancelled, succeeded, list(failures)))


class MPFB_OT_Batch_Cleanup_Test_Operator(MpfbOperator):
    """Run a batch and then clean it up twice more, to prove cleanup is idempotent."""
    bl_idname = "mpfb.batch_cleanup_test"
    bl_label = "Batch cleanup test"
    bl_options = {'REGISTER'}

    def get_logger(self):
        return _LOG

    def hardened_execute(self, context):
        result = self.run_batch(context, ["a", "b"], "Cleaning")
        self._batch_cleanup(context)
        self._batch_cleanup(context)
        self.cancel(context)
        RECORDED["cleanup"]["processed"].append("survived")
        return result

    def process_batch_item(self, context, index, item):
        return None

    def batch_finished(self, context, cancelled, succeeded, failures):
        RECORDED["cleanup"]["finished"].append((cancelled, succeeded, list(failures)))


class MPFB_OT_Non_Batch_Test_Operator(MpfbOperator):
    """A plain MpfbOperator that never runs a batch, guarding against collateral damage."""
    bl_idname = "mpfb.non_batch_test"
    bl_label = "Non batch test"
    bl_options = {'REGISTER'}

    def get_logger(self):
        return _LOG

    def hardened_execute(self, context):
        RECORDED["nonbatch"]["processed"].append("ran")
        if RECORDED["nonbatch"].get("crash"):
            raise RuntimeError("deliberate crash in a non-batch operator")
        return {'FINISHED'}


_TEST_CLASSES = [
    MPFB_OT_Batch_Test_Operator,
    MPFB_OT_Batch_Nested_Test_Operator,
    MPFB_OT_Batch_Cleanup_Test_Operator,
    MPFB_OT_Non_Batch_Test_Operator,
    ]

class FakeBatchOperator(BatchOperatorStub):
    """A plain object driving the batch facility, so that self.report() can be observed."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.processed = []
        self.finished = []

    def process_batch_item(self, context, index, item):
        self.processed.append((index, item))
        return _outcome(item)

    def batch_finished(self, context, cancelled, succeeded, failures):
        self.finished.append((cancelled, succeeded, list(failures)))


@pytest.fixture(autouse=True, scope="module")
def _register_test_operators():
    for cls in _TEST_CLASSES:
        bpy.utils.register_class(cls)
    yield
    for cls in reversed(_TEST_CLASSES):
        bpy.utils.unregister_class(cls)


@pytest.fixture(autouse=True)
def _clean_records():
    for key in ("plain", "nested", "cleanup", "nonbatch"):
        _fresh_record(key)
    yield
    progress = get_batch_progress()
    assert not batch_is_active(), "A test left a batch registered as active"
    assert not progress["drawing"], "A test left the status bar draw function appended"


def _run_plain(items):
    RECORDED["plain"]["items"] = list(items)
    return bpy.ops.mpfb.batch_test()


def _appended_statusbar_draw_names():
    """Return the names of the draw functions currently appended to the bottom status bar."""
    draw_funcs = getattr(bpy.types.STATUSBAR_HT_header.draw, "_draw_funcs", None) or []
    return [getattr(func, "__name__", "") for func in draw_funcs]


def test_the_shared_timer_interval_is_one_constant():
    assert BATCH_TIMER_INTERVAL == pytest.approx(0.05), \
        "Every batch should share the 50 ms interval defined in mpfboperator.py"


def test_every_item_is_processed_in_order_exactly_once():
    result = _run_plain(["one", "two", "three"])
    assert result == {'FINISHED'}, "A synchronous batch should report FINISHED"
    assert RECORDED["plain"]["processed"] == [(0, "one"), (1, "two"), (2, "three")], \
        "Every item should be processed once, in order, with its own index"


def test_a_failure_string_is_recorded_and_the_batch_continues():
    _run_plain(["one", "fail-two", "three"])
    assert [item for _, item in RECORDED["plain"]["processed"]] == ["one", "fail-two", "three"], \
        "A failed item must not end the batch"
    cancelled, succeeded, failures = RECORDED["plain"]["finished"][0]
    assert cancelled is False, "A batch that ran to the end was not cancelled"
    assert succeeded == 2, "Only the two good items should count as succeeded"
    assert failures == [("fail-two", "failed because fail-two")], \
        "The failure should be recorded as an (item, reason) pair"


def test_an_exception_is_recorded_as_a_failure_and_the_batch_continues():
    """The encrypted-zip case, generalized: an exception of a kind nobody expected."""
    _run_plain(["one", "raise-two", "three"])
    assert [item for _, item in RECORDED["plain"]["processed"]] == ["one", "raise-two", "three"], \
        "An item that raises must not end the batch"
    _, succeeded, failures = RECORDED["plain"]["finished"][0]
    assert succeeded == 2
    assert len(failures) == 1
    item, reason = failures[0]
    assert item == "raise-two"
    assert "ValueError" in reason and "exploded on raise-two" in reason, \
        f"The exception should be recorded as the failure reason, got: {reason}"


def test_batch_finished_receives_the_full_outcome_exactly_once():
    _run_plain(["a", "fail-b", "raise-c", "d"])
    assert len(RECORDED["plain"]["finished"]) == 1, "batch_finished should be called exactly once"
    cancelled, succeeded, failures = RECORDED["plain"]["finished"][0]
    assert cancelled is False
    assert succeeded == 2
    assert [item for item, _ in failures] == ["fail-b", "raise-c"], \
        "Failures should be in the order the items were processed"


def test_batch_item_label_is_used_for_each_item():
    _run_plain(["a", "b"])
    assert RECORDED["plain"]["labels"] == ["a", "b"], \
        "batch_item_label should be asked once per item in the synchronous path"


def test_the_default_item_label_is_the_item_itself():
    operator = FakeBatchOperator()
    assert operator.batch_item_label(42) == "42", "The default label should be str(item)"


def test_items_can_be_any_object():
    """The random-batch operator's items are seed/placement pairs, not paths or simple values."""
    items = [{"seed": 1}, {"seed": 2}]
    operator = FakeBatchOperator()
    operator.run_batch(bpy.context, items, "Objects")
    assert [item for _, item in operator.processed] == items, \
        "Items should be handed back unchanged, whatever they are"


def test_an_empty_item_list_completes_cleanly():
    result = _run_plain([])
    assert result == {'FINISHED'}, "An empty batch should still report FINISHED"
    assert RECORDED["plain"]["processed"] == [], "There is nothing to process"
    assert RECORDED["plain"]["finished"] == [(False, 0, [])], \
        "batch_finished should still be called, with an empty outcome"
    progress = get_batch_progress()
    assert progress["active"] is False and progress["total"] == 0, \
        "An empty batch should not touch the progress registry"


def test_the_registry_is_left_inactive_after_every_kind_of_batch():
    for items in ([], ["a"], ["fail-a"], ["raise-a"], ["a", "fail-b", "raise-c"]):
        _fresh_record("plain")
        _run_plain(items)
        progress = get_batch_progress()
        assert progress["active"] is False, f"Registry left active after {items}"
        assert progress["drawing"] is False, f"Draw function left appended after {items}"
        assert progress["total"] == 0 and progress["label"] == "", \
            f"Registry not cleared after {items}: {progress}"
        assert "_draw_batch_progress" not in _appended_statusbar_draw_names(), \
            f"Status bar draw function left appended after {items}"


def test_the_synchronous_path_does_not_touch_the_progress_display():
    """Requirement: the synchronous path uses no timer, no status bar and no status text."""
    operator = FakeBatchOperator()
    operator.run_batch(bpy.context, ["a", "b"], "Quiet")
    assert operator._batch_timer is None, "The synchronous path should add no timer"
    assert operator._batch_display is False, "The synchronous path should drive no display"
    assert "_draw_batch_progress" not in _appended_statusbar_draw_names(), \
        "The synchronous path should not append the status bar draw function"


def test_a_second_batch_while_one_is_active_is_refused():
    result = bpy.ops.mpfb.batch_nested_test()
    assert result == {'FINISHED'}, "The outer batch should run to the end"
    record = RECORDED["nested"]
    assert record["nested_result"] == {'CANCELLED'}, \
        "A batch started while another one is running should be refused with CANCELLED"
    assert record["processed"] == [(0, "a"), (1, "b")], \
        "The refused inner batch must not disturb the running one"
    assert len(record["finished"]) == 1, "Only the outer batch should report completion"


def test_a_completed_batch_releases_the_guard():
    operator = FakeBatchOperator()
    operator.run_batch(bpy.context, ["a"], "Once")
    assert not batch_is_active(), "A completed synchronous batch should release the guard"


def test_the_refusal_is_reported_as_a_warning():
    inner = FakeBatchOperator()
    _claim_guard()
    try:
        result = inner.run_batch(bpy.context, ["x"], "Inner")
    finally:
        _release_guard()

    assert result == {'CANCELLED'}, "A refused batch should return CANCELLED"
    assert inner.processed == [], "A refused batch must not process anything"
    assert inner.finished == [], "A refused batch must not call batch_finished"
    inner.mock_report.assert_reported('WARNING', "already running")


def _claim_guard():
    """Mark a batch as running without actually running one, to test the refusal."""
    dynamic_import("mpfb.ui.mpfboperator", "_ACTIVE_BATCH")["active"] = True


def _release_guard():
    dynamic_import("mpfb.ui.mpfboperator", "_ACTIVE_BATCH")["active"] = False


def test_cleanup_is_idempotent_and_cancel_afterwards_is_harmless():
    result = bpy.ops.mpfb.batch_cleanup_test()
    assert result == {'FINISHED'}, "Cleaning up repeatedly should not break the batch"
    assert RECORDED["cleanup"]["processed"] == ["survived"], \
        "Calling cleanup twice and then cancel() should not raise"
    assert len(RECORDED["cleanup"]["finished"]) == 1, \
        "batch_finished should still have been called exactly once"


def test_cancel_without_a_batch_does_nothing():
    """Blender calls cancel() when a file browser is dismissed, which is not a cancelled batch."""
    operator = FakeBatchOperator()
    operator.cancel(bpy.context)
    assert operator.finished == [], "cancel() must not report a batch that was never started"
    assert operator.mock_report.reports == [], "cancel() must not report anything either"
    assert not batch_is_active()


def test_cancel_during_a_batch_cleans_up_and_reports_it_as_cancelled():
    operator = FakeBatchOperator()
    operator._reset_batch_state()
    operator._batch_items = ["a", "b"]
    operator._batch_total = 2
    operator._batch_succeeded = 1
    operator._batch_active = True
    _claim_guard()
    try:
        operator.cancel(bpy.context)
    finally:
        _release_guard()
    assert operator.finished == [(True, 1, [])], \
        "A batch Blender ended itself should be reported as cancelled, with what was done so far"
    assert not batch_is_active(), "cancel() should release the guard"


def test_a_non_batch_operator_is_unaffected():
    result = bpy.ops.mpfb.non_batch_test()
    assert result == {'FINISHED'}, "A plain MpfbOperator should still run through hardened_execute"
    assert RECORDED["nonbatch"]["processed"] == ["ran"]
    assert not batch_is_active(), "A non-batch operator should never claim the batch guard"


def test_a_non_batch_operator_still_reports_crashes():
    RECORDED["nonbatch"]["crash"] = True
    set_raise_exceptions_in_mpfboperator(True)
    try:
        with pytest.raises(RuntimeError):
            bpy.ops.mpfb.non_batch_test()
    finally:
        set_raise_exceptions_in_mpfboperator(False)
    assert RECORDED["nonbatch"]["processed"] == ["ran"], "The operator should have been entered"


# ----------------------------------------------------------------------
# The progress display. The bar itself can only be seen interactively, but the text it is given,
# the factor it is given, and the appending and removing of the draw function are all plain
# Python and are checked here.
# ----------------------------------------------------------------------

_ACTIVE_BATCH = dynamic_import("mpfb.ui.mpfboperator", "_ACTIVE_BATCH")
_batch_progress_text = dynamic_import("mpfb.ui.mpfboperator", "_batch_progress_text")
_batch_progress_factor = dynamic_import("mpfb.ui.mpfboperator", "_batch_progress_factor")
_append_batch_draw = dynamic_import("mpfb.ui.mpfboperator", "_append_batch_draw")
_remove_batch_draw = dynamic_import("mpfb.ui.mpfboperator", "_remove_batch_draw")


@pytest.fixture
def progress_state():
    """Set the registry to a known mid-batch state, and put it back afterwards."""
    before = dict(_ACTIVE_BATCH)
    _ACTIVE_BATCH.update({
        "active": True, "drawing": False,
        "title": "Installing asset packs", "index": 1, "total": 5, "label": "some_pack.zip"})
    yield
    _ACTIVE_BATCH.update(before)


def test_the_progress_text_is_the_one_the_user_was_promised(progress_state):
    assert _batch_progress_text() == "Installing asset packs (2/5): some_pack.zip  [ESC to cancel]", \
        "The bar should carry the title, a one-based counter, the item and the ESC hint"


def test_the_progress_counter_never_runs_past_the_total(progress_state):
    _ACTIVE_BATCH["index"] = 5
    assert "(5/5)" in _batch_progress_text(), \
        "While the last of five items is processed the user should be told 5 of 5, not 6 of 5"


def test_the_progress_factor_is_the_fraction_completed(progress_state):
    assert _batch_progress_factor() == pytest.approx(0.2), \
        "One of five items done is a fifth of the way through"
    _ACTIVE_BATCH["index"] = 0
    assert _batch_progress_factor() == pytest.approx(0.0)
    _ACTIVE_BATCH["index"] = 5
    assert _batch_progress_factor() == pytest.approx(1.0)


def test_the_progress_factor_is_clamped(progress_state):
    _ACTIVE_BATCH["index"] = 99
    assert _batch_progress_factor() == pytest.approx(1.0), "The bar must not overfill"
    _ACTIVE_BATCH["total"] = 0
    _ACTIVE_BATCH["index"] = 0
    assert _batch_progress_factor() == pytest.approx(0.0), "An empty total must not divide by zero"


def test_the_draw_function_is_appended_once_and_removed_cleanly():
    """bpy.types.Menu.append() does not de-duplicate, so a second append would leave one behind."""
    assert "_draw_batch_progress" not in _appended_statusbar_draw_names(), \
        "This test needs to start from a clean status bar"
    try:
        _append_batch_draw()
        _append_batch_draw()
        names = _appended_statusbar_draw_names()
        assert names.count("_draw_batch_progress") == 1, \
            f"The draw function should be appended exactly once, got: {names}"
    finally:
        _remove_batch_draw()
    assert "_draw_batch_progress" not in _appended_statusbar_draw_names(), \
        "The draw function should be gone again"
    _remove_batch_draw()  # removing twice must not raise
