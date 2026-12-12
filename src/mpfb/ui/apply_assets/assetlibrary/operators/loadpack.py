"""Operator for importing one or more asset packs."""

import bpy, os
from bpy_extras.io_utils import ImportHelper
from bpy.props import StringProperty, CollectionProperty
from .....services import LogService
from .....services import LocationService
from .....services import AssetService
from ..... import ClassManager
from ....mpfboperator import MpfbOperator
from ....mpfbcontext import MpfbContext

_LOG = LogService.get_logger("assetlibrary.loadpack")

# The status AssetService.install_asset_pack_zip() returns for a path that is not there at all.
# It is reported separately from a genuinely broken zip, since "broken zip file" would be
# misleading for a file that simply no longer exists.
_MISSING_FILE_STATUS = "INVALID_ZIP: File does not exist"


def _new_mh2_tally():
    """Return an empty tally of what the MakeHuman 2 conversions in a batch amounted to.

    The three counts live in one dict rather than as three attributes of the operator because they
    are read and reported together, and because nothing else about a batch is MH2-specific. It is a
    module-level function rather than a method so that the unit tests, which borrow the operator's
    methods onto a plain stand-in for "self", do not have to borrow this one as well.
    """
    return {"converted": 0, "skipped_types": [], "duplicates": []}


class MPFB_OT_Load_Pack_Operator(MpfbOperator, ImportHelper):
    """Install one or more asset packs from ZIP files. You can find more asset packs to download
    by clicking the asset packs button under "system and resources" -> "web resources"
    """
    bl_idname = "mpfb.load_pack"
    bl_label = "Load pack from zip file"
    bl_options = {'REGISTER'}

    filter_glob: StringProperty(default='*.zip', options={'HIDDEN'})
    files: CollectionProperty(name="File Path", type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._data_dir = ""
        self._check_zip_mode = "BLOCK"
        self._asset_pack_status = None
        self._fixed_count = 0
        self._pack_count = 0
        self._mh2 = _new_mh2_tally()

    def get_logger(self):
        return _LOG

    def _resolve_filepaths(self) -> list[str]:
        """Resolve selected file paths from multi-file selection or single filepath."""
        if self.files and self.filepath:
            base_dir = self.filepath if os.path.isdir(self.filepath) else os.path.dirname(self.filepath)
            paths = [os.path.join(base_dir, f.name) for f in self.files if f.name]
            if paths:
                return paths
        if self.filepath:
            return [self.filepath]
        return []

    def hardened_execute(self, context):
        """Resolve the selected zips and hand them to the batch facility.

        The batch is started from here rather than from invoke(), because ImportHelper owns
        invoke() and Blender calls exec only once the file browser has closed.
        """
        _LOG.enter()

        from ...assetlibrary.assetsettingspanel import ASSET_SETTINGS_PROPERTIES, ASSET_PACK_STATUS  # pylint: disable=C0415
        ctx = MpfbContext(context=context, scene_properties=ASSET_SETTINGS_PROPERTIES)

        filepaths = self._resolve_filepaths()
        if not filepaths:
            self.report({'ERROR'}, "Must select a file")
            return {'FINISHED'}

        # A file that is not there is one failed item like any other, so there is deliberately no
        # pre-check loop here: one bad path must not stop the other packs from installing.
        self._data_dir = LocationService.get_user_data()
        self._check_zip_mode = ctx.check_zip
        self._asset_pack_status = ASSET_PACK_STATUS
        self._asset_pack_status["status"] = None
        self._asset_pack_status["mh2_duplicate_of"] = None
        self._asset_pack_status["mh2_skipped_types"] = []
        self._fixed_count = 0
        self._pack_count = len(filepaths)
        self._mh2 = _new_mh2_tally()

        return self.run_batch(context, filepaths, "Installing asset packs")

    def batch_item_label(self, item):
        """Show the zip's base name in the progress bar rather than its full path."""
        return os.path.basename(item)

    def process_batch_item(self, context, index, item):
        """Install one asset pack zip, returning its status code if it could not be installed."""
        filename = os.path.basename(item)
        _LOG.info(f"Installing asset pack ({index + 1}/{self._pack_count}): {filename}")

        installed, error_status, was_fixed, details = AssetService.install_asset_pack_zip(item, self._data_dir, self._check_zip_mode)
        if not installed:
            status = error_status or "UNKNOWN"
            # Library Settings explains one status at a time, so a mixed batch leaves the last
            # failure there. Every failed file is named in the summary report instead.
            self._asset_pack_status["status"] = status
            return status

        if was_fixed:
            self._fixed_count = self._fixed_count + 1

        if details["converted"]:
            self._mh2["converted"] = self._mh2["converted"] + 1
            for skipped in details["skipped_types"]:
                if skipped not in self._mh2["skipped_types"]:
                    self._mh2["skipped_types"].append(skipped)
            if details["duplicate_of"]:
                self._mh2["duplicates"].append((filename, details["duplicate_of"]))

            # Converting a pack is not a failure, so these go into their own keys rather than into
            # "status", which Library Settings draws under a "FOUND ERROR" heading. As with a
            # failure, the panel has room for one pack's worth, and a mixed batch leaves the last
            # one there.
            if self._mh2["skipped_types"]:
                self._asset_pack_status["mh2_skipped_types"] = list(self._mh2["skipped_types"])
            if self._mh2["duplicates"]:
                self._asset_pack_status["mh2_duplicate_of"] = self._mh2["duplicates"][-1][1]

        return None

    def batch_finished(self, context, cancelled, succeeded, failures):
        """Refresh the asset lists once for the whole batch, then report the summary."""
        if succeeded > 0:
            # Once per batch rather than once per pack: rescanning the asset roots is expensive
            # and the result is the same.
            AssetService.update_all_asset_lists()

        total = succeeded + len(failures)

        if cancelled:
            self.report({'WARNING'}, f"Asset pack installation cancelled ({succeeded} of {total} installed).")
            return

        if total == 1:
            self._report_single(failures)
            return

        if not failures:
            self.report({'INFO'}, f"Installed {succeeded} asset pack(s).{self._conversion_note()} If they are not visible, then restart Blender.")
        elif succeeded > 0:
            failed_names = ", ".join(os.path.basename(item) for item, _ in failures)
            self.report(
                {'WARNING'},
                f"Installed {succeeded} of {total} asset pack(s).{self._conversion_note()}"
                f" Failed ({len(failures)}): {failed_names}. See Library Settings."
            )
        else:
            self.report({'WARNING'}, f"Failed to install all {total} asset pack(s). See Library Settings.")

    def _conversion_note(self):
        """Describe what the MakeHuman 2 conversion did, as a fragment to append to a batch summary.

        Empty when no pack in the batch was an MH2 one, so the wording for a selection of ordinary
        MPFB packs is exactly what it was before MH2 packs could be installed at all.
        """
        if self._mh2["converted"] < 1:
            return ""
        note = f" Converted {self._mh2['converted']} from the MakeHuman 2 layout."
        if self._mh2["skipped_types"]:
            note = note + f" Skipped asset types MPFB cannot use: {', '.join(self._mh2['skipped_types'])}."
        if self._mh2["duplicates"]:
            duplicated = ", ".join(sorted({pack for _, pack in self._mh2["duplicates"]}))
            note = note + f" Warning: already provided by the installed pack(s) {duplicated}, so the library now holds near-duplicate entries."
        return note

    def _report_single(self, failures):
        """Report a single-file selection, whose messages predate multi-file support."""
        if failures:
            item, status = failures[0]
            if status == _MISSING_FILE_STATUS:
                self.report({'ERROR'}, f"File does not exist: {os.path.basename(item)}")
            elif status.startswith("FIX_ERROR") or status == "FIX_FAILED":
                self.report({'WARNING'}, "Failed to fix zip, see text")
            elif status == "MH2_NOTHING_USABLE":
                self.report({'WARNING'}, "MakeHuman 2 pack holds nothing MPFB can use, see text")
            elif status.startswith("MH2_"):
                self.report({'WARNING'}, "Failed to convert MakeHuman 2 pack, see text")
            else:
                self.report({'WARNING'}, "Bad zip file, see text")
        elif self._mh2["converted"] > 0:
            message = "MakeHuman 2 pack converted and installed."
            if self._mh2["skipped_types"]:
                message = message + f" Skipped asset types MPFB cannot use: {', '.join(self._mh2['skipped_types'])}."
            if self._mh2["duplicates"]:
                # A duplicate pack is installed rather than refused, since the user may have a
                # reason to want it, but what it costs them has to be said rather than implied.
                pack = self._mh2["duplicates"][0][1]
                self.report(
                    {'WARNING'},
                    message + f" But every asset in it is already provided by '{pack}',"
                    " so the library will now hold near-duplicate entries. See Library Settings."
                )
            else:
                self.report({'INFO'}, message + " If not visible, restart Blender.")
        elif self._fixed_count > 0:
            self.report({'INFO'}, "Assets fixed and installed. If not visible, restart Blender.")
        else:
            self.report({'INFO'}, "Assets should now be available. If they are not visible, then restart Blender.")


ClassManager.add_class(MPFB_OT_Load_Pack_Operator)
