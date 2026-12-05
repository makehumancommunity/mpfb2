"""Abstract wrapper for UI operators"""

import bpy, platform, sys, traceback
from datetime import date
from ..services import LogService
from ..services import LocationService
from ..services import ObjectService
from .. import VERSION, BUILD_INFO

_LOG = LogService.get_logger("MpfbOperator")

_RAISE_EXCEPTIONS = False

# The timer interval (seconds) between items in a modal batch. One item is processed per tick;
# between ticks Blender processes its event loop, so the UI redraws and stays responsive. Every
# batch in MPFB shares this value: a shorter interval only shortens the idle gap between items,
# since the per-item work dominates either way.
BATCH_TIMER_INTERVAL = 0.05

# The user-visible progress text, kept as one whole format string with named placeholders rather
# than assembled from fragments, so that it can be localized later without being rebuilt.
BATCH_PROGRESS_TEXT = "{title} ({index}/{total}): {label}  [ESC to cancel]"

# The single module-level batch registry.
#
# Two things force this to be module level rather than operator state. Blender calls a header draw
# function with the header class as "self", so the function cannot reach the operator instance
# without a hand-off; and an operator instance is not guaranteed to outlive its own modal run, so
# the fact that a draw function is currently appended has to be recorded somewhere that does.
#
# "active" doubles as the addon-wide one-batch-at-a-time guard: at most one batch runs at a time,
# because the status bar is a single shared resource that two concurrent batches could not both
# report honestly. The remaining keys hold only what the progress bar and the workspace status
# text need; items, failures and counters live on the operator instance.
_ACTIVE_BATCH = {
    "active": False,
    "drawing": False,
    "title": "",
    "index": 0,
    "total": 0,
    "label": "",
    }


def set_raise_exceptions_in_mpfboperator(raise_exceptions):
    """Set whether exceptions should be raised or not. This is used for testing purposes."""
    global _RAISE_EXCEPTIONS
    _RAISE_EXCEPTIONS = raise_exceptions


def batch_is_active() -> bool:
    """Return True if a batch operation is currently running anywhere in the addon."""
    return bool(_ACTIVE_BATCH["active"])


def get_batch_progress() -> dict:
    """Return a copy of the current batch progress state. Intended for tests and debugging."""
    return dict(_ACTIVE_BATCH)


def _batch_progress_factor() -> float:
    """Return the fraction of the current batch that has been completed, clamped to 0.0 - 1.0."""
    total = max(1, int(_ACTIVE_BATCH["total"]))
    return min(1.0, max(0.0, int(_ACTIVE_BATCH["index"]) / total))


def _batch_progress_text() -> str:
    """Compose the progress text shown both in the status bar and in the workspace status text."""
    total = max(1, int(_ACTIVE_BATCH["total"]))
    # The counter is one-based in user-visible text: while item 0 is being processed, the user is
    # told "1 of n".
    index = min(int(_ACTIVE_BATCH["index"]) + 1, total)
    return BATCH_PROGRESS_TEXT.format(
        title=_ACTIVE_BATCH["title"],
        index=index,
        total=total,
        label=_ACTIVE_BATCH["label"])


def _draw_batch_progress(self, _context):
    """Draw the current batch's progress bar into Blender's bottom status bar."""
    if not _ACTIVE_BATCH["active"]:
        return
    row = self.layout.row(align=True)
    row.progress(factor=_batch_progress_factor(), type='BAR', text=_batch_progress_text())


def _append_batch_draw() -> None:
    """Append the status bar draw function, at most once.

    bpy.types.Menu.append() does not de-duplicate, so appending twice would draw two progress
    bars and leave one behind after a single remove.
    """
    if _ACTIVE_BATCH["drawing"]:
        return
    bpy.types.STATUSBAR_HT_header.append(_draw_batch_progress)
    _ACTIVE_BATCH["drawing"] = True


def _remove_batch_draw() -> None:
    """Remove the status bar draw function if it is currently appended."""
    if not _ACTIVE_BATCH["drawing"]:
        return
    try:
        bpy.types.STATUSBAR_HT_header.remove(_draw_batch_progress)
    except ValueError:
        pass
    _ACTIVE_BATCH["drawing"] = False


def _tag_statusbar_redraw(context) -> None:
    """Request an immediate redraw of the bottom status bar area."""
    if not context or not getattr(context, "window", None) or not context.window.screen:
        return
    for area in context.window.screen.areas:
        if area.type == 'STATUSBAR':
            area.tag_redraw()


class MpfbOperator(bpy.types.Operator):  # pylint: disable=too-many-instance-attributes
    """Abstract wrapper for UI operators, providing help for writing error summaries and a
    reusable facility for running a long operation over many items (see run_batch).

    The instance attribute count is above the default limit on purpose: a batch has state, and
    keeping it here is what spares every batch operator from carrying its own copy of it.
    """

    def __init__(self, *args, **kwargs):
        """Initialize the operator. You will normally not need to call this manually."""

        super().__init__(*args, **kwargs)
        self.LOG = self.get_logger()

        # Batch state, initialized here so that a stateful batch operator does not define
        # attributes outside __init__. All of it stays untouched unless run_batch() is called.
        self._reset_batch_state()

    def _reset_batch_state(self):
        """Set every piece of per-batch state to its "no batch here" value.

        Called from __init__ and again at the start of run_batch(), so that the two cannot drift
        apart.
        """
        self._batch_items = []
        self._batch_title = ""
        self._batch_index = 0
        self._batch_total = 0
        self._batch_succeeded = 0
        self._batch_failures = []
        self._batch_timer = None
        self._batch_busy = False
        self._batch_active = False
        self._batch_display = False
        self._batch_progress_begun = False
        self._batch_status_text_set = False
        self._batch_finished_called = False

    def get_logger(self):
        """Return the logger associated with this operator. This should be overriden by subclasses."""

        # Use module level logger here since the problem is that the child class did not have a logger assigned
        _LOG.warn("Subclass of MpfbOperator did not override the get_logger() method.", self.__class__.__name__)

        return _LOG

    def _generate_error_information(self, context, error, tb=""):
        """Generate an error information hash, providing information about the error and the state of the context."""

        out = "\n\nAn unhandled error was encountered. Please provide this info in an error report:\n\n"

        out = out + "CONTEXT\n"
        out = out + "-------\n"
        out = out + "context .............. : %s\n" % str(context)
        if context:
            out = out + "scene ................ : %s\n" % str(context.scene)
            out = out + "active_object ........ : %s\n" % str(context.active_object)
            if context.active_object:
                out = out + "active_object_mode ... : %s\n" % str(context.active_object.mode)
                out = out + "active_object_type ... : %s\n" % str(ObjectService.get_object_type(context.active_object))

        out = out + "\nOPERATOR\n"
        out = out + "--------\n"
        out = out + "name ................. : %s\n" % str(self.bl_idname)
        out = out + "label...... .......... : %s\n" % str(self.bl_label)

        out = out + "\nSYSTEM\n"
        out = out + "------\n"
        out = out + "blender_version ...... : %s\n" % str(bpy.app.version)
        out = out + "blender_version_string : %s\n" % str(bpy.app.version_string)
        out = out + "python_version ....... : %s\n" % str(sys.version)
        out = out + "platform ............. : %s\n" % str(platform.platform())
        out = out + "platform system....... : %s\n" % str(platform.system())
        out = out + "platform release...... : %s\n" % str(platform.release())

        out = out + "\nMPFB\n"
        out = out + "----\n"
        out = out + "version .............. : %s\n" % str(VERSION)
        out = out + "build ................ : %s\n" % str(BUILD_INFO)
        out = out + "data dir ............. : %s\n" % str(LocationService.get_mpfb_data())
        out = out + "mpfb dir ............. : %s\n" % str(LocationService.get_mpfb_root())
        out = out + "user dir ............. : %s\n" % str(LocationService.get_user_home())

        out = out + "\nERROR\n"
        out = out + "-----\n"
        out = out + "type ................. : %s\n" % str(type(error).__name__)
        out = out + "message .............. : %s\n" % str(error)

        out = out + "\nSTACK TRACE\n"
        out = out + "-----------\n"
        out = out + tb

        dt = date.today()
        fn = LocationService.get_log_dir("error_report_" + dt.strftime('%Y%m%d') + ".txt")

        with open(fn, "w") as f:
            f.write(out)

        out = out + "\n\nThe above error summary has also been written to: %s\n" % fn

        out = out + "\nInformation on how to report errors can be found here: "
        out = out + "http://static.makehumancommunity.org/mpfb/faq/how_do_i_report_a_bug.html\n\n"

        return out

    def execute(self, context):
        """The execute method called by blender. This will wrap the actual execute method in a try/except block. If an exception is raised, it will be logged
        and a summary of the error will be written to a log file. In the default behaviour, the exception will then be silently swallowed.

        For unit testing, it is possible to override the default behavior by setting _RAISE_EXCEPTIONS to True. The exception
        will then be re-raised after logging.
        """
        self.LOG.enter()
        global _RAISE_EXCEPTIONS

        # Use module level logger here since the purpose of this log entry is to be able to track uses of the MpfbOperator base class
        _LOG.debug("In execute method of MpfbOperator child", self.__class__.__name__)

        caught_exception = None
        try:
            return self.hardened_execute(context)
        except Exception as e:
            self.LOG.crash("Execution caused an exception", self._generate_error_information(context, e, traceback.format_exc()))
            # print(traceback.format_exc())
            self.report({'ERROR'}, "An unhandled exception was encountered: %s. See console or log for information to provide in error report." % e)
            if not _RAISE_EXCEPTIONS:
                return {'CANCELLED'}
            caught_exception = e
        if caught_exception is not None:
            raise caught_exception
        return {'CANCELLED'}

    def hardened_execute(self, context):
        """Abstract method for the actual execute method. This will be called by the blender execute method. This method should be
        overridden by subclasses."""
        self.LOG.error("Hardened execution is not supported (subclass should override this method)")
        raise NotImplementedError("Hardened execution is not supported (subclass should override this method)")

    # ------------------------------------------------------------------
    # The batch facility
    #
    # An operator that has to work through many items, and takes long enough while doing so that
    # Blender would look frozen, calls run_batch() once it knows what its items are. It then only
    # has to say how to process one item (process_batch_item), optionally how to name one
    # (batch_item_label) and what to report at the end (batch_finished).
    #
    # Everything else -- running modally when there is a UI and synchronously when there is not,
    # the progress bar, the workspace status text, the cursor progress, ESC cancellation,
    # per-item failure isolation and cleanup on every exit path -- is handled here.
    #
    # The facility is opt-in: an operator that never calls run_batch() is completely unaffected.
    # ------------------------------------------------------------------

    def run_batch(self, context, items, title):
        """Run a long operation over a sequence of items, modally when there is a UI.

        This can be called either from invoke() or from hardened_execute(). The latter is
        necessary for file browser operators, since ImportHelper owns invoke() and Blender calls
        exec after the file browser has closed.

        Each item is handed to process_batch_item(). A per-item failure, whether reported as a
        string or raised as an exception, is recorded and the batch continues with the next item.
        When every item has been processed, or the user pressed ESC, batch_finished() is called
        exactly once.

        Only one batch runs at a time across the whole addon, because the progress display is a
        single shared resource. A call made while another batch is running is refused.

        Args:
            context (bpy.types.Context): The current Blender context.
            items (Sequence): The items to process. Any sequence of anything.
            title (str): The batch's name, shown in the progress bar, e.g. "Installing asset packs".

        Returns:
            set: The operator return value to hand straight back to Blender, that is
            {'RUNNING_MODAL'} when the batch runs modally, or {'FINISHED'} when it has already
            run synchronously. {'CANCELLED'} if the batch was refused.
        """
        self.LOG.enter()

        if _ACTIVE_BATCH["active"]:
            self.LOG.warn("Refusing to start a batch while another batch is running", title)
            self.report({'WARNING'}, "A batch operation is already running. Wait for it to finish before starting another.")
            return {'CANCELLED'}

        self._reset_batch_state()
        self._batch_items = list(items)
        self._batch_title = str(title)
        self._batch_total = len(self._batch_items)

        if self._batch_total < 1:
            # Nothing to process. Complete without claiming the guard or touching the display.
            self.LOG.debug("Batch has no items", title)
            self._call_batch_finished(context, False)
            return {'FINISHED'}

        _ACTIVE_BATCH["active"] = True
        _ACTIVE_BATCH["title"] = self._batch_title
        _ACTIVE_BATCH["total"] = self._batch_total
        _ACTIVE_BATCH["index"] = 0
        _ACTIVE_BATCH["label"] = ""
        self._batch_active = True

        # Background and headless mode have no interactive event loop to drive modal timers.
        if bpy.app.background or getattr(context, "window", None) is None:
            return self._run_batch_synchronously(context)

        return self._run_batch_modally(context)

    def process_batch_item(self, context, index, item):  # pylint: disable=unused-argument
        """Process one item of a batch. Subclasses running a batch must override this.

        An item that cannot be processed must not end the batch: return a short string describing
        the failure instead, and it is recorded against that item. An exception raised out of this
        method is recorded the same way, but it is cheaper to clean up after a partial failure here
        than to let it escape.

        Args:
            context (bpy.types.Context): The current Blender context.
            index (int): The item's zero-based position in the sequence given to run_batch().
            item: The item to process.

        Returns:
            str | None: None when the item was processed successfully, otherwise a short string
            describing why it was not.
        """
        self.LOG.error("Batch item processing is not supported (subclass should override this method)")
        raise NotImplementedError("Batch item processing is not supported (subclass should override this method)")

    def batch_item_label(self, item):
        """Return the text identifying one item in the progress bar. Defaults to str(item)."""
        return str(item)

    def batch_finished(self, context, cancelled, succeeded, failures):
        """Called exactly once when a batch ends, so the operator can report and tidy up.

        This runs on every exit path: after the last item, after ESC, and when Blender ends the
        operator itself. The progress display has already been taken down by the time it is
        called, so it is safe to report here.

        Args:
            context (bpy.types.Context): The current Blender context.
            cancelled (bool): True if the batch did not process every item.
            succeeded (int): The number of items processed without a failure.
            failures (list): The ordered list of (item, reason) pairs for the items that failed.
        """

    def modal(self, context, event):
        """Drive a modal batch, one item per timer tick. Do not override this in a batch operator.

        The body is wrapped in the same style of try/except as execute(), so that an unexpected
        exception takes the progress display down rather than leaving it stuck in the status bar
        until Blender is restarted.
        """
        try:
            return self._batch_modal(context, event)
        except Exception as problem:  # pylint: disable=broad-except
            self._batch_cleanup(context)
            self.LOG.crash("Modal batch execution caused an exception",
                           self._generate_error_information(context, problem, traceback.format_exc()))
            self.report({'ERROR'}, f"An unhandled exception was encountered: {problem}. See console or log for information to provide in error report.")
            if _RAISE_EXCEPTIONS:
                raise
            return {'CANCELLED'}

    def cancel(self, context):
        """Called by Blender when it ends this operator itself rather than letting it finish.

        This happens for example when another .blend is loaded with Ctrl+O during a batch, which
        the driver's PASS_THROUGH lets through, or when the window closes. Without it the progress
        bar would be left in the status bar for the rest of the session.

        It does nothing at all unless this operator instance has a batch running, since Blender
        also calls cancel() when a file browser is dismissed.
        """
        if not self._batch_active:
            return
        self.LOG.debug("Blender cancelled a running batch", self._batch_title)
        self._batch_cleanup(context)
        self._call_batch_finished(context, True)

    def _run_batch_modally(self, context):
        """Set up the progress display and the timer, and hand control back to Blender.

        The setup is itself wrapped, because a batch that fails to start must not leave the
        progress bar and the guard behind: at this point Blender has not been handed the modal
        handler yet, so neither modal() nor cancel() would ever be called to clean up.
        """
        window_manager = context.window_manager

        try:
            self._batch_display = True
            _append_batch_draw()
            window_manager.progress_begin(0, self._batch_total)
            self._batch_progress_begun = True
            self._update_batch_display(context, 0, self.batch_item_label(self._batch_items[0]))

            self._batch_timer = window_manager.event_timer_add(BATCH_TIMER_INTERVAL, window=context.window)
            window_manager.modal_handler_add(self)
        except Exception:
            self._batch_cleanup(context)
            raise

        return {'RUNNING_MODAL'}

    def _batch_modal(self, context, event):
        """The unwrapped modal body: ESC cancels between items, TIMER processes one item."""
        if not self._batch_active:
            # Blender only dispatches modal() to an operator that returned {'RUNNING_MODAL'} and
            # registered a modal handler, so reaching this without a running batch means an
            # operator returned {'RUNNING_MODAL'} without either calling run_batch() or
            # overriding modal(). End it rather than looping forever.
            self.LOG.error("modal() was called without a running batch", self.__class__.__name__)
            return {'CANCELLED'}

        if event.type == 'ESC':
            return self._finish_batch(context, True)

        if event.type == 'TIMER':
            # The timer keeps firing while an item is being processed, so guard against
            # re-entering the per-item work.
            if self._batch_busy:
                return {'RUNNING_MODAL'}
            self._batch_busy = True
            try:
                self._process_one_batch_item(context)
            finally:
                self._batch_busy = False

            if self._batch_index >= self._batch_total:
                return self._finish_batch(context, False)

            self._update_batch_display(context, self._batch_index, self.batch_item_label(self._batch_items[self._batch_index]))
            return {'RUNNING_MODAL'}

        # Everything else is passed on, so the rest of the UI stays usable during a batch.
        return {'PASS_THROUGH'}

    def _run_batch_synchronously(self, context):
        """Process every item in a plain loop, touching no timer, status bar or status text.

        This is the path taken in background mode, and therefore the path the unit tests exercise.
        """
        try:
            while self._batch_index < self._batch_total:
                self._process_one_batch_item(context)
        except Exception:
            self._batch_cleanup(context)
            raise
        return self._finish_batch(context, False)

    def _process_one_batch_item(self, context):
        """Process the item at self._batch_index, record its outcome and advance the index.

        Neither a failure string nor an exception ends the batch; both are recorded against the
        item so that the remaining items are still processed.
        """
        index = self._batch_index
        item = self._batch_items[index]
        label = self.batch_item_label(item)

        reason = None
        try:
            # The base implementation raises rather than returning, which is why pylint thinks
            # this call has no return value. An overriding subclass is the only caller that
            # matters here.
            reason = self.process_batch_item(context, index, item)  # pylint: disable=assignment-from-no-return
        except Exception as problem:  # pylint: disable=broad-except
            reason = f"{type(problem).__name__}: {problem}"
            self.LOG.error("A batch item raised an exception and was skipped: " + str(label), traceback.format_exc())

        if reason is None:
            self._batch_succeeded = self._batch_succeeded + 1
        else:
            self._batch_failures.append((item, reason))
            self.LOG.warn("A batch item failed: " + str(label), reason)

        self._batch_index = index + 1
        if self._batch_display:
            context.window_manager.progress_update(self._batch_index)

    def _update_batch_display(self, context, index, label):
        """Point the status bar progress bar and the workspace status text at the next item.

        Both are composed from the same registry state, so that the two cannot disagree. The
        third display, the cursor progress, is advanced per completed item in
        _process_one_batch_item() instead.
        """
        if not self._batch_display:
            return
        _ACTIVE_BATCH["index"] = index
        _ACTIVE_BATCH["label"] = label
        _tag_statusbar_redraw(context)

        workspace = getattr(context, "workspace", None)
        if workspace is not None:
            try:
                workspace.status_text_set(_batch_progress_text())
                self._batch_status_text_set = True
            except (AttributeError, RuntimeError):
                pass

    def _finish_batch(self, context, cancelled):
        """Take the display down, call batch_finished(), and return the operator result."""
        self._batch_cleanup(context)
        self._call_batch_finished(context, cancelled)
        return {'CANCELLED'} if cancelled else {'FINISHED'}

    def _call_batch_finished(self, context, cancelled):
        """Call the completion hook, at most once per batch."""
        if self._batch_finished_called:
            return
        self._batch_finished_called = True
        self.batch_finished(context, cancelled, self._batch_succeeded, list(self._batch_failures))

    def _batch_cleanup(self, context):
        """Take down everything a batch set up. Idempotent, and safe to call on any exit path.

        This removes the timer, ends the cursor progress, clears the workspace status text,
        removes the status bar draw function, releases the one-batch-at-a-time guard and requests
        a redraw. It is called on completion, on ESC, from cancel() and from modal()'s exception
        handler.
        """
        if not self._batch_active:
            return
        self._batch_active = False

        window_manager = getattr(context, "window_manager", None)

        if self._batch_timer is not None:
            if window_manager is not None:
                try:
                    window_manager.event_timer_remove(self._batch_timer)
                except (RuntimeError, TypeError):
                    pass
            self._batch_timer = None

        if self._batch_progress_begun:
            self._batch_progress_begun = False
            if window_manager is not None:
                try:
                    window_manager.progress_end()
                except RuntimeError:
                    pass

        if self._batch_status_text_set:
            self._batch_status_text_set = False
            workspace = getattr(context, "workspace", None)
            if workspace is not None:
                try:
                    workspace.status_text_set(None)
                except (AttributeError, RuntimeError):
                    pass

        _remove_batch_draw()

        _ACTIVE_BATCH["active"] = False
        _ACTIVE_BATCH["title"] = ""
        _ACTIVE_BATCH["index"] = 0
        _ACTIVE_BATCH["total"] = 0
        _ACTIVE_BATCH["label"] = ""

        self._batch_display = False
        _tag_statusbar_redraw(context)
