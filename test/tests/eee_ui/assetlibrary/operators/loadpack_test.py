"""Tests for MPFB_OT_Load_Pack_Operator.

With the per-zip install logic in AssetService.install_asset_pack_zip (covered in
tests/bbb_services/assetservice_test.py), what is left here is genuinely the operator's own
behaviour: resolving the selected paths, driving the batch, refreshing the asset lists once, and
reporting.

The operator is driven through a plain stand-in for "self" rather than through bpy.ops, because
Blender resolves an operator's RNA report() ahead of any Python override and the report messages
are half of what is being tested. The batch therefore takes run_batch()'s synchronous path, which
is the path a headless Blender takes anyway.
"""

import os
import shutil
import tempfile

import pytest

from .... import AssetService
from .... import LocationService
from .... import dynamic_import
from ..._helpers import BatchOperatorStub, borrow_operator_methods

MPFB_OT_Load_Pack_Operator = dynamic_import(
    "mpfb.ui.apply_assets.assetlibrary.operators.loadpack",
    "MPFB_OT_Load_Pack_Operator"
)
ASSET_PACK_STATUS = dynamic_import("mpfb.ui.apply_assets.assetlibrary.assetsettingspanel", "ASSET_PACK_STATUS")
ASSET_SETTINGS_PROPERTIES = dynamic_import("mpfb.ui.apply_assets.assetlibrary.assetsettingspanel", "ASSET_SETTINGS_PROPERTIES")

_OPERATOR_METHODS = [
    "hardened_execute",
    "_resolve_filepaths",
    "batch_item_label",
    "process_batch_item",
    "batch_finished",
    "_conversion_note",
    "_report_single",
    ]


class _FileListEntry:
    """Stands in for one bpy.types.OperatorFileListElement in the operator's "files" collection."""

    def __init__(self, name):
        self.name = name


class LoadPackStub(BatchOperatorStub):
    """The load pack operator's own methods, on a plain object whose reports can be read."""

    def __init__(self, filepath="", filenames=None):
        super().__init__()
        self.filepath = filepath
        self.files = [_FileListEntry(name) for name in (filenames or [])]


borrow_operator_methods(LoadPackStub, MPFB_OT_Load_Pack_Operator, _OPERATOR_METHODS)


@pytest.fixture
def pack_env():
    """A temporary user data directory, a temporary zip directory and a stubbed asset refresh.

    LocationService.get_user_data() and AssetService.update_all_asset_lists() are both patched,
    and both are put back afterwards so that the rest of the suite is unaffected.
    """
    testdata = LocationService.get_mpfb_test("testdata")
    fixtures = os.path.abspath(os.path.join(testdata, "packs"))

    original_get_user_data = LocationService.get_user_data
    original_refresh = AssetService.update_all_asset_lists
    original_status = ASSET_PACK_STATUS["status"]
    original_duplicate = ASSET_PACK_STATUS.get("mh2_duplicate_of")
    original_skipped = ASSET_PACK_STATUS.get("mh2_skipped_types")
    original_check_zip = ASSET_SETTINGS_PROPERTIES.get_value("check_zip", entity_reference=_scene())

    with tempfile.TemporaryDirectory() as user_data, tempfile.TemporaryDirectory() as zip_dir:
        refresh_calls = []
        LocationService.get_user_data = lambda sub_path=None: (
            user_data if sub_path is None else os.path.join(user_data, sub_path))
        AssetService.update_all_asset_lists = staticmethod(lambda *args, **kwargs: refresh_calls.append(1))

        class Env:
            """Everything a test needs to drive the operator against the temporary directories."""

            def __init__(self):
                self.user_data = user_data
                self.zip_dir = zip_dir
                self.refresh_calls = refresh_calls

            def place(self, fixture_name, as_name=None):
                """Copy one of the zip fixtures into the temporary zip directory, and name it."""
                target_name = as_name or fixture_name
                shutil.copy2(os.path.join(fixtures, fixture_name), os.path.join(zip_dir, target_name))
                return target_name

            def run(self, filenames, check_zip="BLOCK"):
                """Run the operator over the named files in the zip directory, as a selection."""
                _set_check_zip(check_zip)
                stub = LoadPackStub(filepath=os.path.join(zip_dir, filenames[0]), filenames=filenames)
                stub.result = stub.hardened_execute(_context())
                return stub

            def run_single_filepath(self, filename, check_zip="BLOCK"):
                """Run the operator with only "filepath" set, as a script would."""
                _set_check_zip(check_zip)
                stub = LoadPackStub(filepath=os.path.join(zip_dir, filename))
                stub.result = stub.hardened_execute(_context())
                return stub

            def installed_packs(self):
                return sorted(os.listdir(os.path.join(user_data, "packs"))) \
                    if os.path.isdir(os.path.join(user_data, "packs")) else []

            def pretend_pack_is_installed(self, pack_name, asset_names):
                """Write a pack json into the temporary user data, as if that pack were installed.

                The duplicate check reads the installed packs through
                AssetService.get_pack_names(), which caches, so the cache has to be dropped
                here as well as on the way out of the fixture.
                """
                import json  # pylint: disable=import-outside-toplevel
                packs_dir = os.path.join(user_data, "packs")
                os.makedirs(packs_dir, exist_ok=True)
                contents = {name: {"type": "hair"} for name in asset_names}
                with open(os.path.join(packs_dir, pack_name + ".json"), "w", encoding="utf-8") as json_file:
                    json.dump(contents, json_file)
                AssetService.invalidate_pack_metadata_cache()

        yield Env()

    LocationService.get_user_data = original_get_user_data
    AssetService.update_all_asset_lists = original_refresh
    ASSET_PACK_STATUS["status"] = original_status
    ASSET_PACK_STATUS["mh2_duplicate_of"] = original_duplicate
    ASSET_PACK_STATUS["mh2_skipped_types"] = original_skipped
    _set_check_zip(original_check_zip)
    # The temporary user data dir is gone, so anything the duplicate check cached about it has to
    # go too, or the rest of the suite sees packs which are not there.
    AssetService.invalidate_pack_metadata_cache()


def _scene():
    import bpy  # pylint: disable=import-outside-toplevel
    return bpy.context.scene


def _context():
    import bpy  # pylint: disable=import-outside-toplevel
    return bpy.context


def _set_check_zip(value):
    ASSET_SETTINGS_PROPERTIES.set_value("check_zip", value, entity_reference=_scene())


def test_operator_is_registered():
    import bpy  # pylint: disable=import-outside-toplevel
    assert bpy.ops.mpfb.load_pack is not None
    assert MPFB_OT_Load_Pack_Operator is not None


def test_no_selection_is_an_error():
    stub = LoadPackStub()
    stub.hardened_execute(_context())
    stub.mock_report.assert_reported('ERROR', "Must select a file")


def test_several_good_zips_all_install_and_the_lists_refresh_once(pack_env):
    names = [pack_env.place("valid.zip", f"pack_{index}.zip") for index in range(3)]
    stub = pack_env.run(names)

    assert stub.result == {'FINISHED'}
    assert pack_env.refresh_calls == [1], \
        f"The asset lists should be refreshed exactly once per batch, got {len(pack_env.refresh_calls)} refreshes"
    stub.mock_report.assert_no_errors()
    stub.mock_report.assert_reported('INFO', "Installed 3 asset pack(s)")


def test_a_mixed_batch_installs_the_good_zips_and_reports_the_bad_ones(pack_env):
    good_one = pack_env.place("valid.zip", "a_good.zip")
    bad = pack_env.place("broken.zip", "m_broken.zip")
    good_two = pack_env.place("valid.zip", "z_good.zip")

    stub = pack_env.run([good_one, bad, good_two])

    assert stub.result == {'FINISHED'}, "A failed zip must not end the batch"
    assert pack_env.refresh_calls == [1]
    stub.mock_report.assert_reported('WARNING', "Installed 2 of 3 asset pack(s)")
    stub.mock_report.assert_reported('WARNING', "m_broken.zip")


def test_a_missing_file_among_several_does_not_stop_the_others(pack_env):
    good_one = pack_env.place("valid.zip", "a_good.zip")
    good_two = pack_env.place("valid.zip", "b_good.zip")

    stub = pack_env.run([good_one, "zz_missing.zip", good_two])

    assert stub.result == {'FINISHED'}
    assert pack_env.refresh_calls == [1], "The two good packs should still have been installed"
    stub.mock_report.assert_reported('WARNING', "Installed 2 of 3 asset pack(s)")
    stub.mock_report.assert_reported('WARNING', "zz_missing.zip")


def test_all_bad_zips_are_reported_and_the_lists_are_not_refreshed(pack_env):
    first = pack_env.place("broken.zip", "a_broken.zip")
    second = pack_env.place("broken.zip", "b_broken.zip")

    stub = pack_env.run([first, second])

    assert pack_env.refresh_calls == [], \
        "Nothing was installed, so the asset lists should not be refreshed"
    stub.mock_report.assert_reported('WARNING', "Failed to install all 2 asset pack(s)")


def test_a_single_bad_zip_sets_the_status_and_does_not_refresh(pack_env):
    broken = pack_env.place("broken.zip")
    stub = pack_env.run([broken])

    assert pack_env.refresh_calls == [], "A failed install should not refresh the asset lists"
    assert ASSET_PACK_STATUS["status"] is not None, "Library Settings should be told what went wrong"
    assert ASSET_PACK_STATUS["status"].startswith("INVALID_ZIP")
    stub.mock_report.assert_reported('WARNING', "Bad zip file, see text")


def test_the_status_is_cleared_at_the_start_of_a_run(pack_env):
    ASSET_PACK_STATUS["status"] = "LEFTOVER_FROM_LAST_TIME"
    good = pack_env.place("valid.zip")
    pack_env.run([good])
    assert ASSET_PACK_STATUS["status"] is None, \
        "A successful run should not leave an earlier failure showing in Library Settings"


def test_the_status_holds_the_last_failure_of_a_mixed_batch(pack_env):
    """ASSET_PACK_STATUS holds a single value, so a mixed batch leaves the last failure there."""
    first = pack_env.place("broken.zip", "a_broken.zip")
    second = pack_env.place("too_deep_cc0.zip", "b_too_deep.zip")

    pack_env.run([first, second], check_zip="BLOCK")

    assert ASSET_PACK_STATUS["status"] == "STRUCTURE", \
        f"The last failure's status should be the one left behind, got: {ASSET_PACK_STATUS['status']}"


def test_single_file_reports_the_plain_success_message(pack_env):
    good = pack_env.place("valid.zip")
    stub = pack_env.run([good], check_zip="BLOCK")
    stub.mock_report.assert_reported(
        'INFO', "Assets should now be available. If they are not visible, then restart Blender.")


def test_single_file_reports_the_fixed_message(pack_env):
    too_deep = pack_env.place("too_deep_cc0.zip")
    stub = pack_env.run([too_deep], check_zip="FIX")
    stub.mock_report.assert_reported('INFO', "Assets fixed and installed. If not visible, restart Blender.")


def test_single_file_reports_the_bad_zip_message(pack_env):
    too_deep = pack_env.place("too_deep_cc0.zip")
    stub = pack_env.run([too_deep], check_zip="BLOCK")
    stub.mock_report.assert_reported('WARNING', "Bad zip file, see text")


def test_single_file_reports_the_failed_fix_message(pack_env):
    no_packs = pack_env.place("no_packs.zip")
    stub = pack_env.run([no_packs], check_zip="FIX")
    stub.mock_report.assert_reported('WARNING', "Failed to fix zip, see text")


def test_a_single_missing_file_says_so(pack_env):
    stub = pack_env.run(["not_there_at_all.zip"])
    stub.mock_report.assert_reported('ERROR', "File does not exist: not_there_at_all.zip")


def test_an_encrypted_zip_is_one_failed_item_rather_than_a_dead_batch(pack_env):
    """Regression test for the encrypted zip: RuntimeError from extractall used to escape."""
    good = pack_env.place("valid.zip", "a_good.zip")
    encrypted = pack_env.place("encrypted.zip", "m_encrypted.zip")

    stub = pack_env.run([good, encrypted], check_zip="BLOCK")

    assert stub.result == {'FINISHED'}, "An encrypted zip must not take the batch with it"
    stub.mock_report.assert_reported('WARNING', "Installed 1 of 2 asset pack(s)")
    stub.mock_report.assert_reported('WARNING', "m_encrypted.zip")


def test_a_filepath_only_call_still_installs(pack_env):
    """Script-level backward compatibility: no "files" collection, just a filepath."""
    good = pack_env.place("valid.zip")
    stub = pack_env.run_single_filepath(good)

    assert stub.result == {'FINISHED'}
    assert pack_env.refresh_calls == [1]
    stub.mock_report.assert_reported('INFO', "Assets should now be available")


def test_the_batch_title_and_item_labels_are_the_zip_base_names():
    stub = LoadPackStub()
    assert stub.batch_item_label(os.path.join("some", "dir", "a_pack.zip")) == "a_pack.zip", \
        "The progress bar should name the zip, not its whole path"


# ----------------------------------------------------------------------
# MakeHuman 2 packs
#
# The conversion itself is AssetService's and is covered in
# tests/bbb_services/assetservice_test.py. What is tested here is the operator's half: that the
# user is told the pack was converted, which types were skipped and which installed pack it
# duplicates, and that a mixed selection of MPFB and MH2 zips still installs.
# ----------------------------------------------------------------------


def test_a_single_mh2_pack_is_converted_and_reported_as_such(pack_env):
    """BLOCK is the default mode, and an MH2 pack is converted in it rather than refused."""
    mh2 = pack_env.place("mh2_pack.zip")
    stub = pack_env.run([mh2], check_zip="BLOCK")

    assert stub.result == {'FINISHED'}
    assert pack_env.refresh_calls == [1], "A converted pack is an installed pack, so the lists refresh"
    assert ASSET_PACK_STATUS["status"] is None, "Converting a pack is not a failure"
    assert pack_env.installed_packs() == ["mh2_pack.json"], \
        f"A pack json named after the zip stem should have been generated, got: {pack_env.installed_packs()}"
    assert os.path.isfile(os.path.join(pack_env.user_data, "clothes", "testshirt", "testshirt.mhclo"))

    stub.mock_report.assert_no_errors()
    stub.mock_report.assert_reported('INFO', "MakeHuman 2 pack converted and installed.")


def test_a_single_mh2_pack_names_the_skipped_types(pack_env):
    """A dropped models/ is information: the install succeeded, and the user is told what went."""
    mh2 = pack_env.place("mh2_pack.zip")
    stub = pack_env.run([mh2], check_zip="BLOCK")

    stub.mock_report.assert_reported('INFO', "Skipped asset types MPFB cannot use: models.")
    assert ASSET_PACK_STATUS["mh2_skipped_types"] == ["models"], \
        f"Library Settings should be able to name the skipped types, got: {ASSET_PACK_STATUS['mh2_skipped_types']}"


def test_an_mh2_pack_is_converted_in_fix_mode_too(pack_env):
    mh2 = pack_env.place("mh2_pack.zip")
    stub = pack_env.run([mh2], check_zip="FIX")

    assert pack_env.installed_packs() == ["mh2_pack.json"]
    stub.mock_report.assert_reported('INFO', "MakeHuman 2 pack converted and installed.")
    stub.mock_report.assert_no_errors()


def test_an_mh2_pack_is_extracted_verbatim_in_install_mode(pack_env):
    """INSTALL means "extract this as it stands", which leaves the MH2 layout in place."""
    mh2 = pack_env.place("mh2_pack.zip")
    stub = pack_env.run([mh2], check_zip="INSTALL")

    assert pack_env.installed_packs() == [], "No pack json is generated for a verbatim extraction"
    assert os.path.isdir(os.path.join(pack_env.user_data, "assets", "clothes", "testshirt")), \
        "The MH2 layout should have been left exactly as it stands"
    stub.mock_report.assert_reported('INFO', "Assets should now be available")


def test_an_mh2_pack_with_nothing_usable_fails_cleanly(pack_env):
    """Nothing was installed, so it is a failure -- and it must not leave a pack json behind."""
    mh2 = pack_env.place("mh2_unmappable.zip")
    stub = pack_env.run([mh2], check_zip="BLOCK")

    assert pack_env.refresh_calls == [], "Nothing was installed, so the asset lists should not be refreshed"
    assert ASSET_PACK_STATUS["status"] == "MH2_NOTHING_USABLE", \
        f"Library Settings should be told what was wrong, got: {ASSET_PACK_STATUS['status']}"
    assert pack_env.installed_packs() == [], "A failed conversion must not leave a pack json behind"
    stub.mock_report.assert_reported('WARNING', "MakeHuman 2 pack holds nothing MPFB can use, see text")


def test_an_mh2_pack_with_a_corrupt_manifest_says_so(pack_env):
    mh2 = pack_env.place("mh2_bad_manifest.zip")
    stub = pack_env.run([mh2], check_zip="BLOCK")

    assert ASSET_PACK_STATUS["status"] == "MH2_BAD_MANIFEST"
    assert pack_env.installed_packs() == []
    stub.mock_report.assert_reported('WARNING', "Failed to convert MakeHuman 2 pack, see text")


def test_a_duplicate_mh2_pack_installs_and_warns_about_the_duplication(pack_env):
    """It installs, because the user may want it -- but the near-duplicate entries are named."""
    pack_env.pretend_pack_is_installed("makehuman_system_assets", ["afro01", "eyebrow001", "braid01"])
    mh2 = pack_env.place("mh2_duplicate.zip")
    stub = pack_env.run([mh2], check_zip="BLOCK")

    assert "mh2_duplicate.json" in pack_env.installed_packs(), "A duplicate pack still installs"
    assert os.path.isfile(os.path.join(pack_env.user_data, "hair", "afro01", "afro01.mhclo"))
    assert ASSET_PACK_STATUS["mh2_duplicate_of"] == "makehuman_system_assets", \
        f"Library Settings should name the duplicated pack, got: {ASSET_PACK_STATUS['mh2_duplicate_of']}"

    stub.mock_report.assert_reported('WARNING', "makehuman_system_assets")
    stub.mock_report.assert_reported('WARNING', "near-duplicate entries")


def test_a_partially_overlapping_mh2_pack_is_not_a_duplicate(pack_env):
    pack_env.pretend_pack_is_installed("makehuman_system_assets", ["afro01", "eyebrow001", "braid01"])
    mh2 = pack_env.place("mh2_partial_duplicate.zip")
    stub = pack_env.run([mh2], check_zip="BLOCK")

    assert ASSET_PACK_STATUS["mh2_duplicate_of"] is None, \
        "A pack which brings something of its own is not a duplicate"
    stub.mock_report.assert_reported('INFO', "MakeHuman 2 pack converted and installed.")
    stub.mock_report.assert_no_errors()


def test_a_batch_of_mpfb_and_mh2_zips_installs_both(pack_env):
    """Requirement from the ticket: a mixed selection has to keep working."""
    mpfb = pack_env.place("valid.zip", "a_mpfb.zip")
    mh2 = pack_env.place("mh2_pack.zip", "b_mh2.zip")

    stub = pack_env.run([mpfb, mh2], check_zip="BLOCK")

    assert stub.result == {'FINISHED'}
    assert pack_env.refresh_calls == [1]
    assert "b_mh2.json" in pack_env.installed_packs(), \
        f"The MH2 pack should have been converted and installed, got: {pack_env.installed_packs()}"
    assert os.path.isdir(os.path.join(pack_env.user_data, "clothes", "testshirt"))

    stub.mock_report.assert_no_errors()
    stub.mock_report.assert_reported('INFO', "Installed 2 asset pack(s).")
    stub.mock_report.assert_reported('INFO', "Converted 1 from the MakeHuman 2 layout.")


def test_a_failing_mh2_pack_does_not_stop_the_others(pack_env):
    good = pack_env.place("valid.zip", "a_mpfb.zip")
    bad = pack_env.place("mh2_unmappable.zip", "m_mh2_bad.zip")
    converted = pack_env.place("mh2_pack.zip", "z_mh2.zip")

    stub = pack_env.run([good, bad, converted], check_zip="BLOCK")

    assert stub.result == {'FINISHED'}, "A failing pack must not end the batch"
    assert "z_mh2.json" in pack_env.installed_packs()
    stub.mock_report.assert_reported('WARNING', "Installed 2 of 3 asset pack(s).")
    stub.mock_report.assert_reported('WARNING', "m_mh2_bad.zip")
    stub.mock_report.assert_reported('WARNING', "Converted 1 from the MakeHuman 2 layout.")


def test_the_mh2_notices_are_cleared_at_the_start_of_a_run(pack_env):
    ASSET_PACK_STATUS["mh2_duplicate_of"] = "left_over_from_last_time"
    ASSET_PACK_STATUS["mh2_skipped_types"] = ["left_over"]

    good = pack_env.place("valid.zip")
    pack_env.run([good], check_zip="BLOCK")

    assert ASSET_PACK_STATUS["mh2_duplicate_of"] is None, \
        "An ordinary MPFB pack should not leave an earlier MH2 notice showing"
    assert ASSET_PACK_STATUS["mh2_skipped_types"] == []
