import bpy, os
import pytest

from .. import AssetService
from .. import LocationService
from .. import dynamic_import


def test_assetservice_exists():
    assert AssetService is not None, "AssetService could not be imported"


def test_system_assets_pack_is_installed():
    assert AssetService.have_any_pack_meta_data() == True, "At least one pack metadata file"
    assert AssetService.system_assets_pack_is_installed() == True, "makehuman_system_assets should be installed in order to run the tests"


def test_get_available_data_roots():
    data_roots = AssetService.get_available_data_roots()
    assert isinstance(data_roots, list), "get_available_data_roots should return a list"

    for root in data_roots:
        assert os.path.exists(root), f"Data root path {root} should exist"
        assert os.path.isdir(root), f"Data root path {root} should be a directory"

    # Additional checks to ensure specific data roots are included
    user_data = LocationService.get_user_data()
    mpfb_data = LocationService.get_mpfb_data()

    expected_roots = [mpfb_data, user_data]
    for expected_root in expected_roots:
        if expected_root and os.path.exists(expected_root):
            assert expected_root in data_roots, f"Expected data root {expected_root} should be in the list of data roots"


def test_get_asset_names_in_pack():

    pack_name = "makehuman_system_assets"
    asset_names = AssetService.get_asset_names_in_pack(pack_name)

    assert isinstance(asset_names, list), "get_asset_names_in_pack should return a list"
    assert len(asset_names) > 0, "The list of asset names should not be empty"

    for name in asset_names:
        assert isinstance(name, str), f"Asset name {name} should be a string"
        assert name, "Asset name should not be an empty string"

    # Additional check to ensure specific assets are included (if known)
    expected_assets = ["afro01", "eyebrow001"]  # Replace with actual expected asset names
    for expected_asset in expected_assets:
        assert expected_asset in asset_names, f"Expected asset {expected_asset} should be in the list of asset names"


def test_get_pack_names_is_stable():
    """The pack names are cached, so repeated calls must keep giving the same answer"""
    first = AssetService.get_pack_names()
    second = AssetService.get_pack_names()

    assert isinstance(first, list), "get_pack_names should return a list"
    assert "makehuman_system_assets" in first
    assert first == second, "Repeated calls to get_pack_names should return the same list"


def test_get_pack_names_survives_cache_invalidation():
    """update_all_asset_lists invalidates the pack cache, so the names have to be rescanned"""
    before = AssetService.get_pack_names()
    AssetService.update_all_asset_lists()
    after = AssetService.get_pack_names()

    assert after, "The list of pack names should not be empty after invalidating the cache"
    assert before == after, "Invalidating the cache should not change which packs are found"


def test_get_asset_names_in_unknown_pack():
    assert AssetService.get_asset_names_in_pack("no_such_pack_exists") == []


def test_list_mhclo_assets():
    mhclo_assets = AssetService.list_mhclo_assets()
    assert mhclo_assets, "The list of mhclo assets should not be empty"
    assert len(mhclo_assets), "The list of mhclo assets should not be empty"


def test_find_asset_absolute_path():
    path_fragment = "shoes01/shoes01.mhclo"
    absolute_path = AssetService.find_asset_absolute_path(path_fragment)

    assert absolute_path is not None, "The absolute path should not be None"
    assert os.path.isabs(absolute_path), "The path should be an absolute path"
    assert os.path.exists(absolute_path), f"The path {absolute_path} should exist"


def test_asset_lists():
    AssetService.update_all_asset_lists()  # Largely to make sure it does not crash
    alist = AssetService.get_asset_list()
    assert alist, "The asset list should not be empty"
    assert len(alist) > 0, "The asset list should not be empty"


def test_alternative_materials_for_asset():
    materials = AssetService.alternative_materials_for_asset("low-poly/low-poly.mhclo", "eyes")

    assert materials, "The eyes should have alternative materials"
    for material in materials:
        assert os.path.isabs(material), f"The path {material} should be an absolute path"
        assert os.path.exists(material), f"The path {material} should exist"

    basenames = [os.path.basename(material) for material in materials]
    assert "brown.mhmat" in basenames, "The bundled brown eyes material should be listed"
    assert len(basenames) == len(set(basenames)), "The same material should not be listed twice"
    assert materials == sorted(materials), "The materials should be sorted"


def test_alternative_materials_for_nonexisting_asset():
    """A fragment which cannot be resolved should give an empty list rather than crash."""
    assert AssetService.alternative_materials_for_asset("no_such_asset/no_such_asset.mhclo", "clothes") == []
    assert AssetService.alternative_materials_for_asset(None, "clothes") == []
    assert AssetService.alternative_materials_for_asset("", "clothes") == []


def test_get_placeholder_thumbnail():
    # Note that icon_id is 0 when running headless, as blender only allocates icon ids when there is a UI
    placeholder = AssetService.get_placeholder_thumbnail()
    assert placeholder is not None, "The bundled placeholder thumbnail should be loadable"
    # There are two alternative placeholder images around. Which one has is dependent on age of system asset pack
    assert tuple(placeholder.image_size) == (128, 128) or tuple(placeholder.image_size) == (256, 256), "The placeholder image should have been loaded"
    assert AssetService.get_placeholder_thumbnail() is placeholder, "The placeholder should only be loaded once"


def test_alternative_material_tiles_have_thumbs():
    """The eyes materials all have a thumb of their own next to the mhmat."""
    tiles = AssetService.alternative_material_tiles_for_asset("low-poly/low-poly.mhclo", "eyes")

    assert tiles, "The eyes should have alternative material tiles"

    by_name = {tile["name_without_ext"]: tile for tile in tiles}
    assert "brown" in by_name, "The bundled brown eyes material should have a tile"

    brown = by_name["brown"]
    assert brown["label"] == "Brown", "The label should be a capitalized version of the name"
    assert brown["fragment"] == "materials/brown.mhmat", "The fragment should be relative to the asset root"
    assert brown["thumb_path"] is not None, "The brown material has a thumb of its own"
    assert os.path.exists(brown["thumb_path"]), "The thumb path should exist"
    assert brown["thumb"] is not None, "The thumb should have been loaded"


def test_alternative_material_tiles_fall_back_to_placeholder():
    """The fedora mhmat has no thumb of its own, as the thumb is named after the mhclo."""
    tiles = AssetService.alternative_material_tiles_for_asset("fedora01/fedora01.mhclo", "clothes")

    assert tiles, "The fedora should have alternative material tiles"

    by_name = {tile["name_without_ext"]: tile for tile in tiles}
    assert "fedora" in by_name, "The fedora material should have a tile"

    fedora = by_name["fedora"]
    assert fedora["thumb_path"] is None, "The fedora material does not have a thumb of its own"
    assert fedora["thumb"] is not None, "A material without a thumb should still get the placeholder"
    assert fedora["thumb"] == AssetService.get_placeholder_thumbnail(), "The placeholder should have been used"


def test_alternative_material_cache_is_invalidated():
    AssetService.alternative_materials_for_asset("low-poly/low-poly.mhclo", "eyes")
    AssetService.alternative_material_tiles_for_asset("low-poly/low-poly.mhclo", "eyes")

    AssetService.invalidate_alternative_materials_cache()  # Largely to make sure it does not crash

    materials = AssetService.alternative_materials_for_asset("low-poly/low-poly.mhclo", "eyes")
    assert materials, "The materials should be rescanned after the cache was invalidated"


def test_bad_mac_pack():
    """Test AssetService.check_asset_pack_zip for detecting zip files corrupted by mac"""
    testdata = LocationService.get_mpfb_test("testdata")
    mac_corrupted_zip = os.path.abspath(os.path.join(testdata, "packs", "mac_corrupted.zip"))
    assert os.path.exists(mac_corrupted_zip), f"The path {mac_corrupted_zip} should exist"
    assert AssetService.check_asset_pack_zip(mac_corrupted_zip) == "MACOS", "A corrupted zip file should be detected"

def test_too_deep_pack():
    """Test AssetService.check_asset_pack_zip for detecting zip files with one dir level too many"""
    testdata = LocationService.get_mpfb_test("testdata")
    too_deep_cc0 = os.path.abspath(os.path.join(testdata, "packs", "too_deep_cc0.zip"))
    assert os.path.exists(too_deep_cc0), f"The path {too_deep_cc0} should exist"
    too_deep_ccby = os.path.abspath(os.path.join(testdata, "packs", "too_deep_ccby.zip"))
    assert os.path.exists(too_deep_ccby), f"The path {too_deep_ccby} should exist"
    assert AssetService.check_asset_pack_zip(too_deep_cc0) == "STRUCTURE", "A zip with too deep structure (cc0) should be detected"
    assert AssetService.check_asset_pack_zip(too_deep_ccby) == "STRUCTURE", "A zip with too deep structure (cc0) should be detected"

def test_no_packs_pack():
    """Test AssetService.check_asset_pack_zip for detecting zip files with no packs directory"""
    testdata = LocationService.get_mpfb_test("testdata")
    no_packs = os.path.abspath(os.path.join(testdata, "packs", "no_packs.zip"))
    assert os.path.exists(no_packs), f"The path {no_packs} should exist"
    assert AssetService.check_asset_pack_zip(no_packs) == "NO_PACKS", "A zip file with no packs dir should be detected"

def test_valid_pack():
    """Test AssetService.check_asset_pack_zip returns None for a valid zip"""
    testdata = LocationService.get_mpfb_test("testdata")
    valid_zip = os.path.abspath(os.path.join(testdata, "packs", "valid.zip"))
    assert os.path.exists(valid_zip), f"The path {valid_zip} should exist"
    assert AssetService.check_asset_pack_zip(valid_zip) is None, "A valid zip should return None"

def test_fix_too_deep_pack():
    """Test AssetService.fix_and_extract_asset_pack_zip handles a one-level-too-deep zip"""
    import tempfile
    testdata = LocationService.get_mpfb_test("testdata")
    too_deep_cc0 = os.path.abspath(os.path.join(testdata, "packs", "too_deep_cc0.zip"))
    with tempfile.TemporaryDirectory() as tmp:
        result = AssetService.fix_and_extract_asset_pack_zip(too_deep_cc0, tmp)
        assert result is None, f"fix_and_extract should succeed, got: {result}"
        assert os.path.isdir(os.path.join(tmp, "packs")), "packs/ should exist in target after fix"

def test_fix_mac_corrupted_pack():
    """Test AssetService.fix_and_extract_asset_pack_zip handles a Safari-repackaged zip"""
    import tempfile
    testdata = LocationService.get_mpfb_test("testdata")
    mac_zip = os.path.abspath(os.path.join(testdata, "packs", "mac_corrupted.zip"))
    with tempfile.TemporaryDirectory() as tmp:
        result = AssetService.fix_and_extract_asset_pack_zip(mac_zip, tmp)
        assert result is None, f"fix_and_extract should succeed on mac zip, got: {result}"
        assert os.path.isdir(os.path.join(tmp, "packs")), "packs/ should exist after fixing mac zip"

def test_fix_no_packs_fails():
    """Test AssetService.fix_and_extract_asset_pack_zip fails gracefully when zip has no packs dir"""
    import tempfile
    testdata = LocationService.get_mpfb_test("testdata")
    no_packs = os.path.abspath(os.path.join(testdata, "packs", "no_packs.zip"))
    with tempfile.TemporaryDirectory() as tmp:
        result = AssetService.fix_and_extract_asset_pack_zip(no_packs, tmp)
        assert result is not None, "fix_and_extract should fail for a zip with no packs dir"


# ----------------------------------------------------------------------
# AssetService.install_asset_pack_zip
#
# The single-pack install step: check_asset_pack_zip() and
# fix_and_extract_asset_pack_zip() put together with a plain extraction, according to the user's
# chosen check mode. It is tested here rather than through the operator because it contains no
# bpy at all, so it can be driven directly against a temporary target directory.
# ----------------------------------------------------------------------

def _pack(name):
    """Return the absolute path to one of the zip fixtures under test/testdata/packs."""
    testdata = LocationService.get_mpfb_test("testdata")
    return os.path.abspath(os.path.join(testdata, "packs", name))


def test_install_valid_pack_in_every_check_mode():
    """A zip that passes the check installs in all three modes, unfixed."""
    import tempfile
    valid = _pack("valid.zip")
    for mode in ("BLOCK", "FIX", "INSTALL"):
        with tempfile.TemporaryDirectory() as tmp:
            installed, status, was_fixed, details = AssetService.install_asset_pack_zip(valid, tmp, mode)
            assert (installed, status, was_fixed) == (True, None, False), \
                f"valid.zip in {mode} mode should install cleanly, got: {(installed, status, was_fixed)}"
            assert details["converted"] is False, "An MPFB pack is not converted from the MakeHuman 2 layout"
            assert details["skipped_types"] == [], "An MPFB pack skips no asset types"
            assert details["duplicate_of"] is None, "valid.zip holds no assets at all, so it duplicates nothing"
            assert os.path.isdir(os.path.join(tmp, "packs")), f"packs/ should exist in target after {mode}"


def test_install_too_deep_pack_is_refused_in_block_mode():
    """In BLOCK mode a suspect zip is refused and nothing at all is extracted."""
    import tempfile
    too_deep = _pack("too_deep_cc0.zip")
    with tempfile.TemporaryDirectory() as tmp:
        installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(too_deep, tmp, "BLOCK")
        assert installed is False, "A zip with one directory level too many should be refused in BLOCK mode"
        assert status == "STRUCTURE", f"The refusal should carry the check's own status, got: {status}"
        assert was_fixed is False, "Nothing was fixed"
        assert os.listdir(tmp) == [], "Nothing should have been extracted into the target directory"


def test_install_too_deep_pack_is_fixed_in_fix_mode():
    """In FIX mode a repairable zip is installed and reported as fixed."""
    import tempfile
    for name in ("too_deep_cc0.zip", "mac_corrupted.zip"):
        with tempfile.TemporaryDirectory() as tmp:
            installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(_pack(name), tmp, "FIX")
            assert installed is True, f"{name} should install in FIX mode, got status: {status}"
            assert status is None, f"A fixed install should carry no error status, got: {status}"
            assert was_fixed is True, f"{name} had to be repaired, so was_fixed should be True"
            assert os.path.isdir(os.path.join(tmp, "packs")), f"packs/ should exist after fixing {name}"


def test_install_no_packs_fails_in_fix_mode():
    """A zip that cannot be repaired fails and leaves the target directory clean."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(_pack("no_packs.zip"), tmp, "FIX")
        assert installed is False, "no_packs.zip cannot be repaired, so it should fail in FIX mode"
        assert status is not None and status.startswith("FIX_"), f"The failure should be a fix status, got: {status}"
        assert was_fixed is False, "A failed fix did not fix anything"
        assert os.listdir(tmp) == [], "A failed fix should leave nothing behind in the target directory"


def test_install_no_packs_is_extracted_anyway_in_install_mode():
    """INSTALL mode is the "install anyway" contract: the check's opinion is ignored."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(_pack("no_packs.zip"), tmp, "INSTALL")
        assert (installed, status, was_fixed) == (True, None, False), \
            f"no_packs.zip should be extracted anyway in INSTALL mode, got: {(installed, status, was_fixed)}"
        assert os.listdir(tmp), "Something should have been extracted"


def test_install_broken_zip_fails_without_raising():
    """A file that is not a zip at all becomes a failure status, not an exception."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(_pack("broken.zip"), tmp, "INSTALL")
        assert installed is False, "broken.zip is not a zip file and cannot be installed"
        assert status.startswith("INVALID_ZIP"), f"A file that is not a zip should report INVALID_ZIP, got: {status}"
        assert was_fixed is False


def test_install_encrypted_zip_fails_without_raising():
    """The direct regression test for the encrypted-zip crash.

    A password-protected zip passes check_asset_pack_zip, because zip entry names are not
    encrypted, and then raises RuntimeError from extractall. That is neither a BadZipFile nor an
    OSError, so it used to escape and take the whole batch with it.
    """
    import tempfile
    encrypted = _pack("encrypted.zip")
    assert AssetService.check_asset_pack_zip(encrypted) is None, \
        "The encrypted fixture is supposed to pass the structure check, so that it fails only at extraction"
    for mode in ("BLOCK", "INSTALL"):
        with tempfile.TemporaryDirectory() as tmp:
            installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(encrypted, tmp, mode)
            assert installed is False, f"An encrypted zip cannot be extracted, but {mode} mode reported success"
            assert status is not None, "A failed install should carry a status"
            assert was_fixed is False


def test_install_non_existent_path_fails():
    """A path that is not there is a failure status like any other, not an exception."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        missing = os.path.join(tmp, "there_is_no_such_pack.zip")
        installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(missing, tmp, "INSTALL")
        assert (installed, status, was_fixed) == (False, "INVALID_ZIP: File does not exist", False), \
            f"A missing file should report that it does not exist, got: {(installed, status, was_fixed)}"


def test_install_into_unwritable_directory_is_not_a_fix_error():
    """An extraction failure must not be reported as a failure to *fix* the zip.

    In BLOCK and INSTALL mode no fixing is even attempted, so "an error occurred while trying to
    fix the zip" would be telling the user about something that never happened.
    """
    import tempfile
    import stat
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "readonly")
        os.mkdir(target)
        os.chmod(target, stat.S_IRUSR | stat.S_IXUSR)
        try:
            installed, status, was_fixed, _details = AssetService.install_asset_pack_zip(_pack("valid.zip"), target, "INSTALL")
        finally:
            os.chmod(target, stat.S_IRWXU)
        assert installed is False, "Extracting into an unwritable directory cannot succeed"
        assert not status.startswith("FIX_"), f"An extraction failure must not be reported as a fix error, got: {status}"
        assert status.startswith("EXTRACT_ERROR"), f"An extraction failure should report EXTRACT_ERROR, got: {status}"
        assert was_fixed is False


def test_install_does_not_refresh_the_asset_lists():
    """Refreshing the asset lists is once per batch, and therefore the caller's business."""
    import tempfile
    calls = []
    original = AssetService.update_all_asset_lists
    AssetService.update_all_asset_lists = staticmethod(lambda *args, **kwargs: calls.append(1))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            AssetService.install_asset_pack_zip(_pack("valid.zip"), tmp, "INSTALL")
    finally:
        AssetService.update_all_asset_lists = original
    assert calls == [], "install_asset_pack_zip should not refresh the asset lists itself"

def test_parse_tag_line():
    """parse_tag_line() -- the single place where the shape of a tag line is decided."""
    parse_tag_line = dynamic_import("mpfb.services.assetservice", "parse_tag_line")

    # The whole value is kept, rather than truncated at the first word. This is the case the old
    # Mhclo parsing got wrong
    assert parse_tag_line("tag ankle bracelet") == ["ankle bracelet"]

    # Commas split, which is an MPFB extension MakeHuman does not share
    assert parse_tag_line("tag casual, winter") == ["casual", "winter"]

    # Case is folded and surrounding whitespace goes
    assert parse_tag_line("  TAG   Casual ,  WINTER  \n") == ["casual", "winter"]

    # Empty entries are dropped, and a repeat within one line is not duplicated
    assert parse_tag_line("tag casual,,  , casual") == ["casual"]

    # A tab after the keyword works the same as a space
    assert parse_tag_line("tag\tcasual") == ["casual"]

    # Order is the order they were written, not sorted
    assert parse_tag_line("tag winter, casual") == ["winter", "casual"]

    # Anything which is not a tag line gives nothing, so callers need not test the keyword
    for line in ("", "\n", "name casual, winter", "tags casual", "tag", "tag   ", "# tag casual"):
        assert parse_tag_line(line) == [], line


def test_extract_asset_tags_and_matching():
    """Test AssetService tag extraction for mhclo, mhmat, and json assets and tag filtering."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        mhclo = os.path.join(tmp, "shirt.mhclo")
        with open(mhclo, "w", encoding="utf-8") as f:
            f.write("name TestShirt\ntag Casual\ntag Shirt\ntag ankle bracelet\nverts 0\ntag ignored_after_verts\n")
        tags = AssetService.extract_asset_tags(mhclo, "mhclo")
        assert tags == ["ankle bracelet", "casual", "shirt"], tags

        mhmat = os.path.join(tmp, "skin.mhmat")
        with open(mhmat, "w", encoding="utf-8") as f:
            f.write("name TestSkin\ntag Female, Realistic\n")
        mat_tags = AssetService.extract_asset_tags(mhmat, "mhmat")
        assert mat_tags == ["female", "realistic"], mat_tags

        ink = os.path.join(tmp, "tattoo.json")
        with open(ink, "w", encoding="utf-8") as f:
            f.write('{"tags": ["Tribal", "Arm"]}')
        ink_tags = AssetService.extract_asset_tags(ink, "json")
        assert ink_tags == ["arm", "tribal"], ink_tags

        asset = {"tags": tags}
        assert AssetService.asset_matches_tags(asset, ["shirt"])
        assert AssetService.asset_matches_tags(asset, ["casual", "ankle bracelet"])
        assert not AssetService.asset_matches_tags(asset, ["pants"])
        assert not AssetService.asset_matches_tags(asset, ["shirt", "shoes"])


def _temporary_user_tags(monkeypatch):
    """The body of the temporary_user_tags fixture, as a plain generator.

    Kept separately callable so that test_temporary_user_tags_leaves_nothing_loaded can drive the
    real setup and teardown and then assert on what they left behind. A @pytest.fixture function
    cannot be called directly, and a test using the fixture cannot see its own teardown.
    """
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        tags_file = os.path.join(tmp, "user_tags.json")
        monkeypatch.setattr(AssetService, "_user_tags_path", staticmethod(lambda: tags_file))
        AssetService.invalidate_tag_caches()
        try:
            yield tags_file
        finally:
            # Drop the temporary file's contents out of _USER_TAGS and _ALL_TAGS_CACHE. Whether
            # monkeypatch has undone the path patch by this point does not matter, since this only
            # nulls the globals and reloads nothing.
            AssetService.invalidate_tag_caches()


@pytest.fixture
def temporary_user_tags(monkeypatch):
    """Point the user tag store at a temporary file, and leave the tag caches clean afterwards.

    Both halves matter, and the second one is the easy one to forget. monkeypatch restores
    AssetService._user_tags_path() when the test ends, but nothing restores AssetService's module
    globals: a test which has read user tags through the patched path leaves _USER_TAGS holding the
    temporary file's contents, so every later test in the same Blender process sees "no user tags"
    rather than re-reading the real user_tags.json. Nothing else in the suite reads user tags today,
    which is the only reason that has not yet turned into a test passing for the wrong reason.

    Any test which needs a throwaway user tag store should take this fixture rather than patching
    the path itself. It yields the path of the temporary user_tags.json, which does not exist on
    disk until something writes to it.
    """
    yield from _temporary_user_tags(monkeypatch)


def test_user_tags_persistence_and_cache_update(temporary_user_tags):
    """Test saving, loading, and clearing custom user tags for an asset."""
    tags_file = temporary_user_tags

    saved = AssetService.set_user_tags_for_asset("clothes", "shoes01/shoes01.mhclo", "Favorite, Winter, favorite")
    assert saved == ["favorite", "winter"], saved
    assert os.path.isfile(tags_file)

    # Force reload from disk
    AssetService.invalidate_tag_caches()
    loaded = AssetService.get_user_tags_for_asset("clothes", "shoes01/shoes01.mhclo")
    assert loaded == ["favorite", "winter"], loaded

    cleared = AssetService.set_user_tags_for_asset("clothes", "shoes01/shoes01.mhclo", "")
    assert cleared == []
    assert AssetService.get_user_tags_for_asset("clothes", "shoes01/shoes01.mhclo") == []


def test_temporary_user_tags_leaves_nothing_loaded():
    """The fixture must not leak its temporary tags into the tests that follow it.

    This drives _temporary_user_tags() by hand so that the module globals can be inspected after the
    teardown has run, which is the one thing a test taking the fixture cannot check about itself.
    Without the reset in the teardown, _USER_TAGS would still hold the temporary file's contents
    here, and every later test reading user tags would see an empty store rather than the real
    user_tags.json.
    """
    import sys
    assetservice_module = sys.modules[AssetService.__module__]

    with pytest.MonkeyPatch.context() as monkeypatch:
        fixture = _temporary_user_tags(monkeypatch)
        tags_file = next(fixture)

        AssetService.set_user_tags_for_asset("clothes", "leaktest/leaktest.mhclo", "leaked")
        assert AssetService.get_user_tags_for_asset("clothes", "leaktest/leaktest.mhclo") == ["leaked"]
        assert assetservice_module._USER_TAGS is not None, "Reading user tags should have populated the cache"
        assert os.path.isfile(tags_file), "The tags should have been written to the temporary file"

        # Run the teardown, which is everything after the fixture's yield
        with pytest.raises(StopIteration):
            next(fixture)

    assert assetservice_module._USER_TAGS is None, \
        "The fixture left user tags loaded, so later tests would see the temporary store"
    assert assetservice_module._ALL_TAGS_CACHE is None, \
        "The fixture left the all-tags cache populated, so later tests would see a stale tag list"


def _patch_boilerplate_preference(monkeypatch, value):
    """Make the module level get_preference() in assetservice return the given value.

    The service reads the preference through the name it imported, so this is what a test has to
    patch in order to exercise a value the real addon preferences do not currently hold.
    """
    import sys
    assetservice_module = sys.modules[AssetService.__module__]

    def _fake_get_preference(name):
        if name == "mpfb_boilerplate_tags":
            if isinstance(value, Exception):
                raise value
            return value
        raise AssertionError("Unexpected preference read: " + name)

    monkeypatch.setattr(assetservice_module, "get_preference", _fake_get_preference)


def test_the_boilerplate_default_matches_the_preference_default():
    """The default is a literal in two places, so nothing but a test keeps them the same string."""
    MpfbPreferences = dynamic_import("mpfb._preferences", "MpfbPreferences")
    _DEFAULT_BOILERPLATE_TAGS = dynamic_import("mpfb.services.assetservice", "_DEFAULT_BOILERPLATE_TAGS")

    declared = MpfbPreferences.bl_rna.properties["mpfb_boilerplate_tags"].default
    assert declared == _DEFAULT_BOILERPLATE_TAGS, \
        f"The preference default {declared!r} has drifted from the service default {_DEFAULT_BOILERPLATE_TAGS!r}"


def test_an_unset_boilerplate_preference_falls_back_to_the_default(monkeypatch):
    """None means the preference is not available, which is not the same as an empty one."""
    _patch_boilerplate_preference(monkeypatch, None)
    assert AssetService.get_boilerplate_tags() == ["makehuman™"]


def test_unavailable_preferences_fall_back_to_the_default(monkeypatch):
    """get_preference() raises when the addon preferences are not initialized at all."""
    _patch_boilerplate_preference(monkeypatch, ValueError("Preferences have not been initialized properly"))
    assert AssetService.get_boilerplate_tags() == ["makehuman™"]


def test_an_emptied_boilerplate_preference_withholds_nothing(monkeypatch):
    """An empty string is a deliberate choice and must not be read as "unset"."""
    _patch_boilerplate_preference(monkeypatch, "")
    assert AssetService.get_boilerplate_tags() == []
    assert AssetService.get_tag_suggestions() == AssetService.get_cooccurring_tags()


def test_the_boilerplate_preference_is_parsed_as_a_tag_list(monkeypatch):
    """It is a comma separated string, parsed exactly like the selected tags are."""
    _patch_boilerplate_preference(monkeypatch, "MakeHuman™, Studio Name ,, duplicate, DUPLICATE")
    assert AssetService.get_boilerplate_tags() == ["duplicate", "makehuman™", "studio name"]


def test_get_tag_suggestions_withholds_the_boilerplate_tags(monkeypatch):
    """What is withheld from the suggestions is still filterable, and still known to the service."""
    all_tags = AssetService.get_all_asset_tags()
    assert len(all_tags) > 0, "The installed system assets should carry at least one tag"
    withheld = all_tags[0]

    _patch_boilerplate_preference(monkeypatch, withheld.upper())
    suggestions = AssetService.get_tag_suggestions()

    assert withheld not in suggestions, "The boilerplate tag should not be suggested"
    assert set(suggestions) == set(all_tags) - {withheld}, "Nothing else should have been withheld"
    assert withheld in AssetService.get_all_asset_tags(), "The tag itself must remain known"
    assert AssetService.asset_matches_tags({"tags": [withheld]}, withheld) is True, \
        "A withheld tag must still match when it is typed in full"


# ----------------------------------------------------------------------
# MakeHuman 2 asset packs
#
# MH2 packs use a different directory layout: assets/<type>/<asset>/... with a manifest.json,
# a README and a demo image at the zip's root, and no packs/ directory at all. MPFB converts one
# on the way in rather than refusing it. The fixtures are hand built by
# test/testdata/packs/make_mh2_fixtures.py, so that no test here depends on downloading a
# published pack -- the MH2 edition of the system assets alone is 405 MB.
# ----------------------------------------------------------------------


def test_mh2_pack_is_detected():
    """The MH2 layout is recognised, and is told apart from both an MPFB pack and a random zip."""
    assert AssetService.is_mh2_asset_pack_zip(_pack("mh2_pack.zip")) is True, \
        "A root level manifest.json plus a root level assets/ dir is the MH2 signature"
    assert AssetService.is_mh2_asset_pack_zip(_pack("valid.zip")) is False, \
        "An MPFB pack has a packs/ dir and is not an MH2 pack"
    assert AssetService.is_mh2_asset_pack_zip(_pack("no_packs.zip")) is False, \
        "A zip which is neither is not an MH2 pack"
    assert AssetService.is_mh2_asset_pack_zip(_pack("broken.zip")) is False, \
        "A file which is not a zip at all cannot be an MH2 pack"

    assert AssetService.check_asset_pack_zip(_pack("mh2_pack.zip")) == "MH2", \
        "check_asset_pack_zip should report the MH2 verdict rather than NO_PACKS"
    assert AssetService.check_asset_pack_zip(_pack("valid.zip")) is None, \
        "A normal MPFB pack is still reported as fine"
    assert AssetService.check_asset_pack_zip(_pack("no_packs.zip")) == "NO_PACKS", \
        "A zip which is neither an MPFB nor an MH2 pack is still NO_PACKS"


def test_mh2_pack_name_comes_from_the_zip_file_name():
    """The pack name is the sanitised zip stem, since the manifest carries no pack level metadata."""
    assert AssetService.mh2_pack_name_from_zip_filename("hm08-Glasses_CC0.zip") == "hm08_glasses_cc0"
    assert AssetService.mh2_pack_name_from_zip_filename("/tmp/hm08-RP_Viking_set_CC0.zip") == "hm08_rp_viking_set_cc0"
    assert AssetService.mh2_pack_name_from_zip_filename("---.zip") == "mh2_asset_pack", \
        "A zip whose name holds nothing usable must still yield a usable pack name"


def test_convert_mh2_pack_lays_the_assets_out_the_mpfb_way():
    """Each assets/<type> subtree lands under its mapped MPFB subdirectory, structure intact."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        error, skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_pack.zip"), tmp)
        assert error is None, f"The fixture should convert cleanly, got: {error}"

        assert os.path.isfile(os.path.join(tmp, "clothes", "testshirt", "testshirt.mhclo"))
        assert os.path.isfile(os.path.join(tmp, "clothes", "testshirt", "testshirt.obj"))
        assert os.path.isfile(os.path.join(tmp, "clothes", "testshirt", "testshirt.thumb"))

        # The materials/ subdirectory has to survive, because that is where MPFB looks for an
        # asset's alternative materials.
        assert os.path.isfile(os.path.join(tmp, "clothes", "testshirt", "materials", "alternative.mhmat")), \
            "An asset's materials/ directory must be preserved"

        # The grouping directory above a target has to survive too, because the model panel uses
        # its name as the section label.
        assert os.path.isfile(os.path.join(tmp, "targets", "body_shape_fantasy", "fantasy01.target")), \
            "A target's grouping directory must be preserved, since it becomes the panel section"

        assert skipped == ["models"], f"models/ is the only unmappable type in the fixture, got: {skipped}"


def test_convert_mh2_pack_does_not_install_the_pack_level_files():
    """manifest.json, README and the root demo image describe the pack and do not belong in it."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        error, _skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_pack.zip"), tmp)
        assert error is None, f"The fixture should convert cleanly, got: {error}"

        installed = set()
        for root, _dirs, files in os.walk(tmp):
            for filename in files:
                installed.add(os.path.relpath(os.path.join(root, filename), tmp))

        assert "manifest.json" not in installed, "manifest.json must not be installed"
        assert "README" not in installed, "README must not be installed"
        assert "testpack_demo.png" not in installed, "The root demo image must not be installed"
        for name in installed:
            assert os.path.basename(name) != "manifest.json", f"A manifest was installed as {name}"
            assert os.path.basename(name) != "README", f"A README was installed as {name}"


def test_convert_mh2_pack_generates_the_pack_json():
    """The generated packs/<name>.json is what makes the pack appear in MPFB's pack listing."""
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        error, _skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_pack.zip"), tmp)
        assert error is None, f"The fixture should convert cleanly, got: {error}"

        pack_path = os.path.join(tmp, "packs", "mh2_pack.json")
        assert os.path.isfile(pack_path), "A pack json named after the zip stem should have been generated"

        with open(pack_path, "r", encoding="utf-8") as json_file:
            pack = json.load(json_file)

        assert set(pack.keys()) == {"testshirt", "fantasy01", "testskin", "testpose"}, \
            f"Every installed asset and nothing else should be described, got: {sorted(pack.keys())}"
        assert "testmodel" not in pack, "A skipped asset must not be offered in the pack filter"

        shirt = pack["testshirt"]
        assert set(shirt.keys()) == {
            "author", "category", "changed", "created", "description",
            "license", "original_author", "original_source", "source", "thumbnail", "type"
            }, f"The entry should hold exactly the MPFB pack json keys, got: {sorted(shirt.keys())}"
        assert shirt["author"] == "testauthor"
        assert shirt["license"] == "CC0"
        assert shirt["description"] == "A hand built test shirt."
        assert shirt["thumbnail"] == "testshirt.thumb", \
            "The thumbnail should be the asset's own .thumb rather than one from its materials/ dir"
        assert shirt["created"] == shirt["changed"], "Both dates get the same fixed value"
        assert shirt["created"], "The dates should be filled in rather than left empty"

        for key in ("category", "original_author", "original_source", "source"):
            assert shirt[key] == "", f"{key} has no MH2 equivalent and should be left empty"


def test_convert_mh2_pack_keys_off_the_directory_not_the_manifest_type():
    """The published packs disagree with themselves, so the directory is the authority.

    The fixture says "skin" for an asset under assets/skins/ and "animations" for one under
    assets/poses/, which is exactly what hm08-anatomically_correct_skins and hm08-mh_system_poses
    do. Both have to land by their directory.
    """
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        error, _skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_pack.zip"), tmp)
        assert error is None, f"The fixture should convert cleanly, got: {error}"

        assert os.path.isfile(os.path.join(tmp, "skins", "testskin", "testskin.mhmat")), \
            'An asset under assets/skins/ belongs in skins/ even when its manifest says "skin"'
        assert not os.path.exists(os.path.join(tmp, "skin")), "The manifest type must not create a directory"

        assert os.path.isfile(os.path.join(tmp, "poses", "testpose", "testpose.bvh")), \
            'An asset under assets/poses/ belongs in poses/ even when its manifest says "animations"'
        assert not os.path.exists(os.path.join(tmp, "animations")), "The manifest type must not create a directory"


def test_convert_mh2_pack_skips_unmappable_types_and_installs_the_rest():
    """A dropped models/ is information, not a failure: the rest of the pack has succeeded."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        error, skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_pack.zip"), tmp)
        assert error is None, "Skipping a type MPFB cannot use is not a failure"
        assert "models" in skipped, f"The skipped type should be named in the result, got: {skipped}"
        assert not os.path.exists(os.path.join(tmp, "models")), "A skipped type must not be installed"
        assert os.path.isfile(os.path.join(tmp, "clothes", "testshirt", "testshirt.mhclo")), \
            "The usable part of the pack still installs"


def test_convert_mh2_pack_with_nothing_usable_fails_and_installs_nothing():
    """A pack of only expressions and models has nothing to install, which is a failure of its own."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        error, skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_unmappable.zip"), tmp)
        assert error == "MH2_NOTHING_USABLE", f"A pack with no usable type should say so, got: {error}"
        assert sorted(skipped) == ["expressions", "models"], f"Both types should be named, got: {skipped}"
        assert os.listdir(tmp) == [], "Nothing should have been written, pack json included"


def test_convert_mh2_pack_with_a_corrupt_manifest_fails_and_installs_nothing():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        error, _skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_bad_manifest.zip"), tmp)
        assert error == "MH2_BAD_MANIFEST", f"An unreadable manifest should say so, got: {error}"
        assert os.listdir(tmp) == [], "Nothing should have been written, pack json included"


def test_convert_mh2_pack_with_a_path_traversal_entry_is_refused():
    """No entry name may escape the target directory, and the refusal happens before extraction."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "target")
        os.mkdir(target)
        error, _skipped = AssetService.convert_and_extract_mh2_asset_pack_zip(_pack("mh2_traversal.zip"), target)
        assert error == "MH2_UNSAFE_PATH", f"A traversing entry name should be refused, got: {error}"
        assert os.listdir(target) == [], "Nothing should have been written into the target directory"
        assert os.listdir(tmp) == ["target"], "Nothing should have been written outside it either"


def test_install_mh2_pack_converts_in_block_and_fix_but_not_in_install():
    """BLOCK converts rather than refusing, since an MH2 pack is a valid format of its own."""
    import tempfile
    for mode in ("BLOCK", "FIX"):
        with tempfile.TemporaryDirectory() as tmp:
            installed, status, was_fixed, details = AssetService.install_asset_pack_zip(_pack("mh2_pack.zip"), tmp, mode)
            assert installed is True, f"An MH2 pack should install in {mode} mode, got status: {status}"
            assert status is None, f"A converted install should carry no error status, got: {status}"
            assert was_fixed is False, "A converted pack was not repaired; it was converted"
            assert details["converted"] is True, f"{mode} mode should report the conversion"
            assert details["pack_name"] == "mh2_pack", f"The generated pack should be named, got: {details['pack_name']}"
            assert details["skipped_types"] == ["models"], f"The skipped type should be reported, got: {details['skipped_types']}"
            assert os.path.isfile(os.path.join(tmp, "packs", "mh2_pack.json"))
            assert os.path.isdir(os.path.join(tmp, "clothes", "testshirt"))

    with tempfile.TemporaryDirectory() as tmp:
        installed, status, was_fixed, details = AssetService.install_asset_pack_zip(_pack("mh2_pack.zip"), tmp, "INSTALL")
        assert installed is True, f"INSTALL mode extracts whatever it is given, got status: {status}"
        assert details["converted"] is False, "INSTALL mode means verbatim, so nothing is converted"
        assert os.path.isdir(os.path.join(tmp, "assets", "clothes", "testshirt")), \
            "INSTALL mode should leave the MH2 layout exactly as it stands"
        assert os.path.isfile(os.path.join(tmp, "manifest.json")), "A verbatim extraction keeps the manifest"
        assert not os.path.exists(os.path.join(tmp, "packs")), "No pack json is generated for a verbatim extraction"


def test_install_mh2_pack_twice_is_harmless():
    """As for an MPFB pack, installing the same MH2 pack again just overwrites the files."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        first = AssetService.install_asset_pack_zip(_pack("mh2_pack.zip"), tmp, "BLOCK")
        second = AssetService.install_asset_pack_zip(_pack("mh2_pack.zip"), tmp, "BLOCK")
        assert first[0] is True and second[0] is True, f"Both installs should succeed, got: {first}, {second}"
        assert second[1] is None, f"The second install should carry no error status, got: {second[1]}"
        assert os.path.isfile(os.path.join(tmp, "packs", "mh2_pack.json"))
        assert os.path.isfile(os.path.join(tmp, "clothes", "testshirt", "testshirt.mhclo"))


def test_mh2_pack_duplicating_an_installed_pack_is_recognised():
    """The rule is asset id overlap, so it survives the user renaming the zip."""
    duplicate = AssetService.find_pack_duplicated_by_mh2_zip(_pack("mh2_duplicate.zip"))
    assert duplicate == "makehuman_system_assets", \
        f"A pack whose every id is in makehuman_system_assets should name it, got: {duplicate}"

    assert AssetService.find_pack_duplicated_by_mh2_zip(_pack("mh2_partial_duplicate.zip")) is None, \
        "A partial overlap is not a duplicate: the pack brings something of its own"
    assert AssetService.find_pack_duplicated_by_mh2_zip(_pack("mh2_pack.zip")) is None, \
        "A pack sharing nothing with an installed pack is not a duplicate"
    assert AssetService.find_pack_duplicated_by_mh2_zip(_pack("mh2_bad_manifest.zip")) is None, \
        "A pack whose manifest cannot be read cannot be judged a duplicate"


def test_mh2_duplicate_is_recognised_despite_an_asset_mpfb_cannot_use():
    """An asset the conversion drops must not turn a full duplicate into a partial one.

    This is the shape the published MH2 packs have: the usable assets are all provided by an
    installed pack, and alongside them sits a models/ entry which MPFB has no destination for.
    Since that entry never reaches the generated pack json either, counting it would mean the
    warning never fires for exactly the packs it exists for.
    """
    duplicate = AssetService.find_pack_duplicated_by_mh2_zip(_pack("mh2_duplicate_with_skipped.zip"))
    assert duplicate == "makehuman_system_assets", \
        f"A models/ asset should not stop the duplicate verdict, got: {duplicate}"

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        installed, status, _was_fixed, details = AssetService.install_asset_pack_zip(
            _pack("mh2_duplicate_with_skipped.zip"), tmp, "BLOCK")
        assert installed is True, f"The pack should still install, got status: {status}"
        assert details["duplicate_of"] == "makehuman_system_assets", \
            f"The install should name the duplicated pack, got: {details['duplicate_of']}"
        assert details["skipped_types"] == ["models"], \
            f"The dropped type should still be reported, got: {details['skipped_types']}"


def test_install_mh2_duplicate_pack_installs_it_and_reports_the_duplication():
    """The user may have a reason to want it, so it installs -- but the cost is reported."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        installed, status, _was_fixed, details = AssetService.install_asset_pack_zip(_pack("mh2_duplicate.zip"), tmp, "BLOCK")
        assert installed is True, f"A duplicate pack still installs, got status: {status}"
        assert details["converted"] is True
        assert details["duplicate_of"] == "makehuman_system_assets", \
            f"The install should name the pack it duplicates, got: {details['duplicate_of']}"
        assert os.path.isfile(os.path.join(tmp, "hair", "afro01", "afro01.mhclo"))

    with tempfile.TemporaryDirectory() as tmp:
        _installed, _status, _was_fixed, details = AssetService.install_asset_pack_zip(_pack("mh2_pack.zip"), tmp, "BLOCK")
        assert details["duplicate_of"] is None, "A pack which duplicates nothing should not be reported as one"
