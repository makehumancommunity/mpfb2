"""This module contains utility functions scanning asset repositories."""

import os, bpy, json, zipfile, shutil, tempfile, typing, re
from pathlib import Path
from typing import Any, TypedDict
from bpy.utils.previews import ImagePreviewCollection
from .. import get_preference
from .logservice import LogService
from .locationservice import LocationService
from .systemservice import SystemService

_LOG = LogService.get_logger("services.assetservice")

# Asset subdir -> asset label -> the item dict described by update_asset_list().
_ASSETS: dict[str, dict[str, dict[str, Any]]] = dict()

# The one preview collection all asset thumbnails are loaded into. None until the first load.
_ASSET_THUMBS: ImagePreviewCollection | None = None

# (asset source, asset subdir) -> absolute paths of the asset's alternative material files.
_ALTERNATIVE_MATERIALS: dict[tuple[str, str], list[str]] = dict()

# (asset source, asset subdir) -> the UI tile dicts built by alternative_material_tiles_for_asset().
_ALTERNATIVE_MATERIAL_TILES: dict[tuple[str, str], list[dict[str, Any]]] = dict()

# Pack name -> the pack's JSON contents, which map asset name to that asset's metadata. None means
# "not yet scanned", which is what _ensure_pack_metadata() tests; an empty dict means "scanned, no packs".
_PACKS: dict[str, dict[str, Any]] | None = None

# The list built by get_custom_rigs(). None means "not yet scanned".
_CUSTOM_RIGS_CACHE: list[dict[str, Any]] | None = None

# Sorted unique tags across all scanned asset library sections. None means "not yet computed".
_ALL_TAGS_CACHE: list[str] | None = None

# Persistent user-defined tags keyed by "<asset_subdir>/<fragment>". None means "not yet loaded".
_USER_TAGS: dict[str, list[str]] | None = None

# Tags which are kept out of the tag filter's autocomplete suggestions when the user has not set
# the mpfb_boilerplate_tags preference. This must be kept in sync with the default of that
# preference in _preferences.py, which cannot be read from here since it has to be a literal at
# class definition time. The unit tests assert that the two agree.
_DEFAULT_BOILERPLATE_TAGS = "makehuman™"

MH2_ASSET_TYPE_MAP: dict[str, str] = {
    "clothes": "clothes",
    "eyebrows": "eyebrows",
    "eyelashes": "eyelashes",
    "eyes": "eyes",
    "hair": "hair",
    "poses": "poses",
    "proxy": "proxymeshes",
    "skins": "skins",
    "target": "targets",
    "teeth": "teeth",
    "tongue": "tongue",
    }
"""The directory under a MakeHuman 2 pack's assets/ to the MPFB user data subdirectory it becomes.

Derived from the complete inventory of the published hm08-* packs. The key is the directory name,
which is the authoritative source for an asset's type: the manifest's own "type" field is
demonstrably inconsistent across published packs ("skin" against assets/skins/, "animations"
against assets/poses/), so nothing keys off it. Everything not in this table is skipped, which
includes the two types MH2 ships that MPFB has no destination for -- see MH2_KNOWN_SKIPPED_TYPES."""

MH2_KNOWN_SKIPPED_TYPES: list[str] = ["expressions", "models"]
"""The MakeHuman 2 asset types which are skipped knowingly rather than for being unrecognised.

MH2 expressions are .mhpose files keyed by MakeHuman bone-pose unit names, where MPFB expressions
are JSON keyed by ARKit face units: translating between the two vocabularies needs a hand built
correspondence table rather than a file move. MH2 models are saved characters in a format which is
not MPFB's human preset. Neither is in MH2_ASSET_TYPE_MAP, so this list changes nothing about what
is installed -- it only lets the UI say "MPFB cannot use these" rather than "unrecognised"."""

MH2_PACK_METADATA_DATE = "2020-01-01"
"""The date written into "created" and "changed" of a generated pack json.

An MH2 manifest carries no dates, and the pack json format has both fields. A fixed value is used
rather than the install date, so that converting the same pack twice gives the same file."""

ASSET_LIBRARY_SECTIONS = [
        {
            "bl_label": "Topologies library",
            "asset_subdir": "proxymeshes",
            "asset_type": "proxy",
            "object_type": "Proxymeshes",
            "eye_overrides": False,
            "skin_overrides": True
            },
        {
            "bl_label": "Skins library",
            "asset_subdir": "skins",
            "asset_type": "mhmat",
            "object_type": "Material",
            "eye_overrides": False,
            "skin_overrides": True
            },
        {
            "bl_label": "Ink layers",
            "asset_subdir": "ink_layers",
            "asset_type": "json",
            "object_type": "Other",
            "eye_overrides": False,
            "skin_overrides": False,
            "ink_overrides": True
            },
        {
            "bl_label": "Eyes library",
            "asset_subdir": "eyes",
            "asset_type": "mhclo",
            "object_type": "Eyes",
            "eye_overrides": True,
            "skin_overrides": False
            },
        {
            "bl_label": "Eyebrows library",
            "asset_subdir": "eyebrows",
            "asset_type": "mhclo",
            "object_type": "Eyebrows",
            "eye_overrides": False,
            "skin_overrides": False
            },
        {
            "bl_label": "Eyelashes library",
            "asset_subdir": "eyelashes",
            "asset_type": "mhclo",
            "object_type": "Eyelashes",
            "eye_overrides": False,
            "skin_overrides": False
            },
        {
            "bl_label": "Hair library",
            "asset_subdir": "hair",
            "asset_type": "mhclo",
            "object_type": "Hair",
            "eye_overrides": False,
            "skin_overrides": False
            },
        {
            "bl_label": "Teeth library",
            "asset_subdir": "teeth",
            "asset_type": "mhclo",
            "object_type": "Teeth",
            "eye_overrides": False,
            "skin_overrides": False
            },
        {
            "bl_label": "Tongue library",
            "asset_subdir": "tongue",
            "asset_type": "mhclo",
            "object_type": "Tongue",
            "eye_overrides": False,
            "skin_overrides": False
            },
        {
            "bl_label": "Clothes library",
            "asset_subdir": "clothes",
            "asset_type": "mhclo",
            "object_type": "Clothes",
            "eye_overrides": False,
            "skin_overrides": False
            },
        {
            "bl_label": "Poses library",
            "asset_subdir": "poses",
            "asset_type": "bvh",
            "object_type": "Pose",
            "eye_overrides": False,
            "skin_overrides": False
            }

    ]


def parse_tag_line(line: str) -> list[str]:
    """Parse a single "tag" line from an asset file into a list of tags.

    This is the one place where the shape of a tag line is decided. Both AssetService's extraction
    during the library scan and the Mhclo entity's own parsing go through it, so that an asset's
    tags do not depend on which of the two happened to read the file.

    The value after the keyword is kept whole rather than truncated at the first word, so
    ``tag ankle bracelet`` gives ``["ankle bracelet"]``. It is also split on commas, so
    ``tag casual, winter`` gives two tags. The comma splitting is an MPFB extension which MakeHuman
    does not share; it is done because that is what an author writing such a line means. Tags are
    lowercased and stripped of surrounding whitespace, and empty entries are dropped.

    A line which is not a tag line gives an empty list, so a caller does not have to test for the
    keyword itself.

    Args:
        line: One line from an asset file, with or without its trailing newline.

    Returns:
        The line's tags, in the order they were written, without duplicates.
    """
    stripped = line.strip().lower()
    if not (stripped.startswith("tag ") or stripped.startswith("tag\t")):
        return []
    tags: list[str] = []
    for part in stripped[3:].split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in tags:
            tags.append(cleaned)
    return tags


class AssetPackInstallDetails(TypedDict):
    """The fourth element of install_asset_pack_zip()'s return value.

    Everything the caller needs in order to tell the user what happened beyond "it installed" or
    "it did not". Every key is always present: a plain MPFB pack gets the all-quiet values from
    new_asset_pack_install_details()."""

    converted: bool
    """True when the zip was a MakeHuman 2 pack which was converted to the MPFB layout on the way in."""

    pack_name: str | None
    """The name the generated packs/<name>.json was written under, or None if nothing was generated."""

    skipped_types: list[str]
    """The MH2 asset type directories which were left out, because MPFB has no destination for them."""

    duplicate_of: str | None
    """The installed pack which already provides every asset in this one, or None if there is none."""


def new_asset_pack_install_details() -> AssetPackInstallDetails:
    """Return the details dict for an install which converted nothing and skipped nothing."""
    return AssetPackInstallDetails(converted=False, pack_name=None, skipped_types=[], duplicate_of=None)


def _mh2_normalize_entry_name(name: str) -> str:
    """Return a zip entry or manifest file name with its separators normalized to forward slashes."""
    return str(name).replace("\\", "/")


def _mh2_entry_name_is_safe(name: str) -> bool:
    """Check that a zip entry or manifest file name cannot escape the directory it is extracted into.

    An absolute path, a Windows drive letter and a ".." segment are all refused. This is checked for
    the manifest's "files" entries as well as for the zip's own entry names, since both are read
    while converting and neither is under MPFB's control.

    Args:
        name (str): The entry name to check.

    Returns:
        bool: True when the name is safe to join onto a target directory.
    """
    normalized = _mh2_normalize_entry_name(name)
    if not normalized:
        return True
    if normalized.startswith("/"):
        return False
    if len(normalized) > 1 and normalized[1] == ":":
        return False
    return ".." not in normalized.split("/")


def _mh2_namelist_is_mh2_pack(namelist: list[str]) -> bool:
    """Decide whether a zip's entry names are those of a MakeHuman 2 asset pack.

    The signature is a root level manifest.json together with at least one entry below a root level
    assets/ directory, and no packs/ directory at all. The last condition matters: a zip carrying
    packs/ is an MPFB pack and must be installed as one even if it happens to hold a manifest.
    """
    has_manifest = False
    has_assets = False
    for name in namelist:
        normalized = _mh2_normalize_entry_name(name)
        if normalized.startswith("packs/"):
            return False
        if normalized == "manifest.json":
            has_manifest = True
        elif normalized.startswith("assets/") and len(normalized) > len("assets/"):
            has_assets = True
    return has_manifest and has_assets


def _mh2_read_manifest(zip_file: zipfile.ZipFile) -> list[dict[str, Any]] | None:
    """Read and validate the asset list out of an MH2 pack's manifest.json.

    Args:
        zip_file (zipfile.ZipFile): The open zip to read manifest.json from.

    Returns:
        list | None: The manifest's "assets" list with only its dict entries kept, or None when the
        manifest is missing, is not JSON, is not an object or has no "assets" list. An empty list is
        a valid answer: a manifest can legitimately describe no assets, and that is not a read error.
    """
    try:
        raw = zip_file.read("manifest.json")
    except KeyError:
        _LOG.warn("MH2 pack has no manifest.json")
        return None
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exception:
        _LOG.warn("MH2 manifest.json could not be parsed", str(exception))
        return None
    if not isinstance(manifest, dict):
        _LOG.warn("MH2 manifest.json is not an object")
        return None
    assets = manifest.get("assets")
    if not isinstance(assets, list):
        _LOG.warn("MH2 manifest.json has no assets list")
        return None
    return [entry for entry in assets if isinstance(entry, dict)]


def _mh2_type_dir_of_entry_name(name: str) -> str | None:
    """Return the type directory of an "assets/<type>/..." name, or None if the name is not one."""
    parts = _mh2_normalize_entry_name(name).split("/")
    if len(parts) < 3 or parts[0] != "assets" or not parts[1]:
        return None
    return parts[1]


def _mh2_type_dir_of_manifest_entry(entry: dict[str, Any]) -> str | None:
    """Work out which assets/<type> directory a manifest entry's files live in.

    The directory is the authoritative type, so it is taken from the files rather than from the
    entry's own "type" field. An entry with no usable files falls back to that field, which at least
    gives the published packs whose manifest and directories do agree a chance of being listed.
    """
    files = entry.get("files")
    if isinstance(files, list):
        for name in files:
            type_dir = _mh2_type_dir_of_entry_name(str(name))
            if type_dir:
                return type_dir
    declared = entry.get("type")
    if isinstance(declared, str) and declared in MH2_ASSET_TYPE_MAP:
        return declared
    return None


def _mh2_thumbnail_of_manifest_entry(entry: dict[str, Any]) -> str:
    """Pick the thumbnail file name for a manifest entry, as the pack json wants it.

    A .thumb is preferred over an ordinary image, and a file in the asset's own directory over one
    in a subdirectory, so that an asset shipping a materials/ directory full of per-material thumbs
    is still represented by its own. The pack json holds a bare file name, so only the basename is
    returned; an entry with no candidate at all gets an empty string, which is what an MPFB pack
    json carries for an asset without a thumbnail.
    """
    thumbs: list[tuple[int, str]] = []
    images: list[tuple[int, str]] = []
    files = entry.get("files")
    if not isinstance(files, list):
        return ""
    for name in files:
        parts = _mh2_normalize_entry_name(str(name)).split("/")
        basename = parts[-1]
        lowered = basename.lower()
        if lowered.endswith(".thumb"):
            thumbs.append((len(parts), basename))
        elif lowered.endswith((".png", ".jpg", ".jpeg")):
            images.append((len(parts), basename))
    for candidates in (thumbs, images):
        if candidates:
            candidates.sort()
            return candidates[0][1]
    return ""


def _mh2_pack_json_from_manifest(assets: list[dict[str, Any]], installed_types: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Build the contents of a generated packs/<name>.json from an MH2 manifest's asset list.

    Only assets whose type directory was actually installed are described, so that the pack filter
    never offers an asset which was skipped.

    Args:
        assets (list): The manifest's asset entries, as _mh2_read_manifest() returns them.
        installed_types (dict): MH2 type directory to MPFB subdirectory, for the types installed.

    Returns:
        dict: Asset id to the metadata dict the MPFB pack json format holds.
    """
    pack: dict[str, dict[str, Any]] = dict()
    for entry in assets:
        asset_id = entry.get("id")
        if not isinstance(asset_id, str) or not asset_id:
            continue
        type_dir = _mh2_type_dir_of_manifest_entry(entry)
        if type_dir is None or type_dir not in installed_types:
            continue
        declared_type = entry.get("type")
        pack[asset_id] = {
            "author": str(entry.get("author") or ""),
            "category": "",
            "changed": MH2_PACK_METADATA_DATE,
            "created": MH2_PACK_METADATA_DATE,
            "description": str(entry.get("description") or ""),
            "license": str(entry.get("license") or ""),
            "original_author": "",
            "original_source": "",
            "source": "",
            "thumbnail": _mh2_thumbnail_of_manifest_entry(entry),
            "type": str(declared_type) if declared_type else installed_types[type_dir],
            }
    return pack


class AssetService:
    """
    The AssetService class is designed to manage and facilitate operations related to assets within the MPFB2 project.
    It provides various static methods to:

    - Retrieve and update lists of assets from specified subdirectories.
    - Find absolute paths of assets based on path fragments.
    - List specific types of assets (e.g., .mhclo, .mhmat, .bvh, .proxy) within given subdirectories.
    - Find alternative materials for a given asset.
    - Retrieve available data roots and asset roots.
    - Manage and rescan metadata for asset packs, and retrieve asset names from these packs based on specific patterns.

    Overall, the AssetService class serves as a utility for handling asset-related tasks, ensuring that assets are correctly located,
    listed, and managed within the project. To do this, a few global variables are used:

    _ASSETS: This is a dictionary that stores the list of assets categorized by their subdirectories.
    It acts as a cache to hold the asset data once it has been scanned and processed.

    _ASSET_THUMBS: This variable is used to store thumbnail previews of assets. It is initialized as None and later set to a preview
    collection from Blender's bpy.utils.previews.

    _PACKS: This variable is used to store metadata about asset packs. It is initialized as None and is populated when pack metadata
    is scanned and loaded. None means "not scanned yet", while an empty dict means "scanned, but no packs were found". It is reset
    to None by invalidate_pack_metadata_cache(), which is called from update_all_asset_lists().

    ASSET_LIBRARY_SECTIONS: This is a list of dictionaries, each representing a section of the asset library. Each dictionary contains
    metadata about a specific type of asset, including labels, subdirectory names, asset types, and override flags. This list is used
    to define and manage different categories of assets within the project.
    """

    def __init__(self) -> None:
        raise RuntimeError("You should not instance AssetService. Use its static methods instead.")

    @staticmethod
    def find_asset_files_matching_pattern(asset_roots: list[str], pattern: str = "*.mhclo") -> list[Path]:
        """
        Scan the given asset roots for files matching the specified pattern.

        Args:
            asset_roots (list): A list of root directories to scan for assets.
            pattern (str): The file pattern to match (default is "*.mhclo").

        Returns:
            list: A list of paths to files that match the specified pattern.

        Raises:
            IOError: If the root directory is the root of the filesystem ("/"), to prevent scanning the entire hard drive.
        """
        _LOG.enter()
        found_files = []
        for root in asset_roots:
            _LOG.debug("Will examine asset root with pattern", (root, pattern))
            if root == "/":
                raise IOError("Refusing to scan entire HD for assets")
            count = 0
            for path in Path(root).rglob(pattern):
                if os.path.isfile(path):
                    found_files.append(path)
                    count = count + 1
            _LOG.debug("File matches in root", (count, root))
        _LOG.debug("Total matching files for all roots", len(found_files))
        _LOG.dump("Found files", found_files)
        if len(found_files) < 1 and _LOG.debug_enabled():
            _LOG.warn("Surprisingly few results for find_asset_files_matching_pattern(), investigating...")
            for root in asset_roots:
                _LOG.debug("Root exists", (root, os.path.exists(root)))
        return found_files

    @staticmethod
    def find_asset_absolute_path(asset_path_fragment: str, asset_subdir: str = "clothes") -> str | None:
        """
        Find the absolute path of an asset given a path fragment and an asset subdirectory.

        Args:
            asset_path_fragment (str): The fragment of the asset path to search for.
            asset_subdir (str): The subdirectory under which to search for the asset (default is "clothes").

        Returns:
            str: The absolute path to the asset if found, otherwise None.
        """
        _LOG.enter()
        roots = AssetService.get_asset_roots(asset_subdir)
        filename = asset_path_fragment
        if "/" in asset_path_fragment:
            filename = os.path.basename(filename)
        matches = []
        _LOG.debug("Searching for asset with basename", filename)
        for root in roots:
            for dirpath, subdirs, files in os.walk(root):  # pylint: disable=W0612
                _LOG.trace("Looking in directory", dirpath)
                if filename in files:
                    full_path = os.path.join(root, dirpath, filename)
                    _LOG.debug("Found match", full_path)
                    matches.append(full_path)

        if len(matches) < 1:
            # We couldn't find the asset in question
            _LOG.warn("Tried to locate non-existing asset", asset_path_fragment)
            return None

        if len(matches) < 2:
            # There weren't multiple matches, so we'll assume the only
            # found answer is the best possible
            return os.path.abspath(matches[0])

        for match in matches:
            last_part = os.path.basename(os.path.dirname(match)) + "/" + os.path.basename(match)
            _LOG.debug("Last part of match vs submitted path fragment", (last_part, asset_path_fragment))
            if last_part == asset_path_fragment:
                return os.path.abspath(match)

        # Something is strange. At this point we have multiple matches for the filename, but none of them
        # matched the asset's subdir. We'll return the first match in the hope that this is the most
        # correct answer.

        return os.path.abspath(matches[0])

    @staticmethod
    def list_mhclo_assets(asset_subdir: str = "clothes") -> list[Path]:
        """Convenience wrapper for finding all mhclo assets for a subdir."""
        _LOG.enter()
        roots = AssetService.get_asset_roots(asset_subdir)
        return AssetService.find_asset_files_matching_pattern(roots, "*.mhclo")

    @staticmethod
    def list_mhmat_assets(asset_subdir: str = "skins") -> list[Path]:
        """Convenience wrapper for finding all mhmat assets for a subdir."""
        _LOG.enter()
        roots = AssetService.get_asset_roots(asset_subdir)
        return AssetService.find_asset_files_matching_pattern(roots, "*.mhmat")

    @staticmethod
    def list_bvh_assets(asset_subdir: str = "poses") -> list[Path]:
        """Convenience wrapper for finding all bvh assets for a subdir."""
        _LOG.enter()
        roots = AssetService.get_asset_roots(asset_subdir)
        return AssetService.find_asset_files_matching_pattern(roots, "*.bvh")

    @staticmethod
    def list_ink_layer_assets(asset_subdir: str = "ink_layers") -> list[Path]:
        """Convenience wrapper for finding all ink layers."""
        _LOG.enter()
        roots = AssetService.get_asset_roots(asset_subdir)
        return AssetService.find_asset_files_matching_pattern(roots, "*.json")

    @staticmethod
    def list_proxy_assets(asset_subdir: str = "proxymeshes") -> list[Path]:
        """Convenience wrapper for finding all proxy assets for a subdir."""
        _LOG.enter()
        roots = AssetService.get_asset_roots(asset_subdir)
        return AssetService.find_asset_files_matching_pattern(roots, "*.proxy")

    @staticmethod
    def alternative_materials_for_asset(
        asset_source: str | None,
        asset_subdir: str = "clothes",
        exclude_default: bool = True,
    ) -> list[str]:
        """
        Find alternative materials for a given asset.

        Args:
            asset_source (str | None): The source path fragment of the asset.
            asset_subdir (str): The subdirectory under which to search for the asset (default is "clothes").
            exclude_default (bool): Whether to exclude the default material (default is True).

        Returns:
            list: A sorted list of paths to alternative material files for the asset.
        """
        _LOG.enter()
        _LOG.debug("starting scan for alternative materials for asset source", asset_source)
        if not asset_source:
            return []
        cache_key = (str(asset_source), str(asset_subdir))
        if cache_key in _ALTERNATIVE_MATERIALS:
            _LOG.debug("Returning cached alternative materials for", cache_key)
            return list(_ALTERNATIVE_MATERIALS[cache_key])
        mhclo_path = AssetService.find_asset_absolute_path(asset_source, asset_subdir)
        _LOG.debug("alternative_materials_for_asset, mhclo path", mhclo_path)
        if not mhclo_path:
            _LOG.warn("Could not find asset, so no alternative materials either", asset_source)
            _ALTERNATIVE_MATERIALS[cache_key] = []
            return []
        roots = AssetService.get_asset_roots(asset_subdir)
        parent_dir = os.path.basename(os.path.dirname(os.path.realpath(mhclo_path)))
        _LOG.debug("Parent dir to match against", parent_dir)
        possible_materials = set()
        for mat in AssetService.find_asset_files_matching_pattern(roots, "*.mhmat"):
            # find_asset_files_matching_pattern() yields Path objects, and string_contains_path_segment()
            # wants a str. It stringifies internally anyway, so this is the same call it already made; the
            # conversion is spelled out here to match the str(mat) on the following line.
            mat_path = str(mat)
            if SystemService.string_contains_path_segment(mat_path, parent_dir):
                possible_materials.add(mat_path)
            # If asset_subdir is "eyes", then also match the alternative location for materials
            elif asset_subdir == "eyes" and SystemService.string_contains_path_segment(mat_path, "materials"):
                possible_materials.add(mat_path)
        possible_materials = sorted(possible_materials)
        _LOG.debug("alternative_materials_for_asset, possible materials", possible_materials)
        if len(possible_materials) < 2 and _LOG.debug_enabled():
            _LOG.warn("Debugging alternative materials")
            dir_name = os.path.dirname(mhclo_path)
            _LOG.debug("Dirname", dir_name)
            for file in os.listdir(dir_name):
                _LOG.debug("File/dir in same folder", file)
        _ALTERNATIVE_MATERIALS[cache_key] = possible_materials
        return list(possible_materials)

    @staticmethod
    def get_placeholder_thumbnail() -> Any:
        """
        Get the preview to use for assets which do not have a thumbnail of their own.

        Returns:
            Any: The bpy.types.ImagePreview for the bundled placeholder image, or None if it could not be
            loaded. Annotated Any rather than ImagePreview | None because the value goes straight into a
            UILayout's icon_value, and the preview collection is a dict subclass whose element type the
            stubs only describe loosely.
        """
        global _ASSET_THUMBS

        if _ASSET_THUMBS is None:
            _ASSET_THUMBS = bpy.utils.previews.new()

        thumb = LocationService.get_mpfb_data("textures/notfound.thumb")
        if not os.path.exists(thumb):
            _LOG.warn("The bundled placeholder thumbnail is missing", thumb)
            return None
        if not thumb in _ASSET_THUMBS:
            _ASSET_THUMBS.load(thumb, thumb, 'IMAGE')
        return _ASSET_THUMBS[thumb]

    @staticmethod
    def alternative_material_tiles_for_asset(
        asset_source: str | None,
        asset_subdir: str = "clothes",
    ) -> list[dict[str, Any]]:
        """
        Find alternative materials for an asset, with thumbnails and labels suitable for a UI grid.

        The returned items have the same shape as those in the asset list, see update_asset_list().
        Materials which do not have a thumbnail of their own get the bundled placeholder, so that
        all tiles can be drawn at the same size.

        Args:
            asset_source (str | None): The source path fragment of the asset.
            asset_subdir (str): The subdirectory under which to search for the asset (default is "clothes").

        Returns:
            list: A list of items describing the alternative materials for the asset.
        """
        global _ASSET_THUMBS

        _LOG.enter()

        if not asset_source:
            return []

        cache_key = (str(asset_source), str(asset_subdir))
        if cache_key in _ALTERNATIVE_MATERIAL_TILES:
            _LOG.debug("Returning cached alternative material tiles for", cache_key)
            return _ALTERNATIVE_MATERIAL_TILES[cache_key]

        if _ASSET_THUMBS is None:
            _ASSET_THUMBS = bpy.utils.previews.new()

        tiles = []
        for material in AssetService.alternative_materials_for_asset(asset_source, asset_subdir):
            item = dict()
            item["full_path"] = str(material)
            item["basename"] = os.path.basename(material)
            item["dirname"] = os.path.dirname(material)
            item["fragment"] = AssetService.path_to_fragment(material, asset_subdir=asset_subdir)
            item["name_without_ext"] = str(item["basename"]).replace(".mhmat", "")
            item["thumb"] = None
            item["thumb_path"] = None
            label = str(item["name_without_ext"]).lower().replace("_", " ")
            item["label"] = label.capitalize()

            thumb = os.path.join(item["dirname"], item["name_without_ext"] + ".thumb")
            if os.path.exists(thumb):
                item["thumb_path"] = thumb
                _LOG.debug("Will try to load icon", (item["label"], thumb))
                if not thumb in _ASSET_THUMBS:
                    _ASSET_THUMBS.load(thumb, thumb, 'IMAGE')
                item["thumb"] = _ASSET_THUMBS[thumb]
            else:
                _LOG.debug("Missing thumb, using placeholder", thumb)
                item["thumb"] = AssetService.get_placeholder_thumbnail()

            _LOG.dump("Item", item)
            tiles.append(item)

        _ALTERNATIVE_MATERIAL_TILES[cache_key] = tiles
        return tiles

    @staticmethod
    def get_available_data_roots() -> list[str]:
        """
        Retrieve the available data roots from various locations.

        A data root is a directory that contains asset data used by the application. This method checks multiple
        locations for data roots, including user data, MakeHuman data, MPFB data, and a secondary root. It verifies
        the existence of these directories and returns a list of valid data root paths.

        Returns:
            list: A list of valid data root paths.
        """
        _LOG.enter()
        user_data = LocationService.get_user_data()
        mh_data = LocationService.get_mh_user_data()
        mpfb_data = LocationService.get_mpfb_data()
        second_root = LocationService.get_second_root()

        _LOG.dump("Data roots raw", [mpfb_data, mh_data, user_data, second_root])

        roots = []
        for root in [mpfb_data, mh_data, user_data, second_root]:
            if root:
                if os.path.exists(root):
                    roots.append(root)
                else:
                    _LOG.warn("Data root is set but does not exist", root)

        _LOG.dump("Data roots checked", roots)

        return roots

    @staticmethod
    def get_asset_roots(asset_subdir: str = "clothes") -> list[str]:
        """
        Retrieve the available data roots from various locations.

        This method checks multiple locations for the given asset subdir. These locations include user data, MakeHuman data,
        MPFB data, and a secondary root.

        Returns:
            list: A list of valid data root paths.
        """
        _LOG.enter()
        roots = AssetService.get_available_data_roots()
        asset_roots = []
        for root in roots:
            test_path = os.path.join(root, asset_subdir)
            if os.path.exists(test_path):
                _LOG.debug("Adding asset root", test_path)
                asset_roots.append(test_path)
            else:
                _LOG.debug("Asset root does not exist", test_path)
        return asset_roots

    @staticmethod
    def update_asset_list(asset_subdir: str = "clothes", asset_type: str = "mhclo") -> None:
        """
        Update the list of assets for a given subdirectory and asset type.

        This method scans the specified asset subdirectory for files matching the given asset type,
        and updates the global asset list with the found assets. It also attempts to load thumbnail
        images for the assets if available.

        Args:
            asset_subdir (str): The subdirectory under which to search for assets (default is "clothes").
            asset_type (str): The type of assets to search for (default is "mhclo").
        """
        _LOG.enter()

        global _ASSET_THUMBS

        roots = AssetService.get_asset_roots(asset_subdir)
        assets = AssetService.find_asset_files_matching_pattern(roots, "*." + asset_type)

        asset_list = dict()

        for asset in assets:
            _LOG.debug("Asset", asset)
            item = dict()
            item["full_path"] = str(asset)
            item["basename"] = os.path.basename(asset)
            item["dirname"] = os.path.dirname(asset)
            item["fragment"] = os.path.basename(item["dirname"]) + "/" + item["basename"]
            item["name_without_ext"] = str(item["basename"]).replace("." + asset_type, "")
            item["thumb"] = None
            item["thumb_path"] = None
            label = str(item["name_without_ext"]).lower().replace("_", " ")
            label = label.capitalize()
            item["label"] = label

            if _ASSET_THUMBS is None:
                _ASSET_THUMBS = bpy.utils.previews.new()

            thumb = os.path.join(os.path.dirname(asset), item["name_without_ext"] + ".thumb")
            if os.path.exists(thumb):
                item["thumb_path"] = thumb
                _LOG.debug("Will try to load icon", (label, thumb))
                if not thumb in _ASSET_THUMBS:
                    _ASSET_THUMBS.load(thumb, thumb, 'IMAGE')
                item["thumb"] = _ASSET_THUMBS[thumb]
            else:
                _LOG.debug("Missing thumb", thumb)

            file_tags = AssetService.extract_asset_tags(str(asset), asset_type)
            user_tags = AssetService.get_user_tags_for_asset(asset_subdir, item["fragment"])
            item["file_tags"] = file_tags
            item["user_tags"] = user_tags
            item["tags"] = sorted(set(file_tags) | set(user_tags))

            _LOG.dump("Item", item)
            asset_list[label] = item

        _ASSETS[asset_subdir] = asset_list
        global _ALL_TAGS_CACHE
        _ALL_TAGS_CACHE = None

    @staticmethod
    def invalidate_tag_caches() -> None:
        """Empty the tag caches, so that they are recomputed on next request. This drops the loaded
        user tags (_USER_TAGS), which are then re-read from user_tags.json, and the combined list of
        all known tags (_ALL_TAGS_CACHE). The cached asset lists themselves are left untouched, so
        file tags are not re-extracted. Use update_all_asset_lists() to rescan the asset libraries."""
        global _USER_TAGS
        _USER_TAGS = None
        global _ALL_TAGS_CACHE
        _ALL_TAGS_CACHE = None

    @staticmethod
    def extract_asset_tags(asset_path: str, asset_type: str) -> list[str]:
        """Extract sorted unique lowercase tags from an asset file without full mesh/material parsing."""
        tags: set[str] = set()
        if asset_type in ("mhclo", "mhmat", "proxy"):
            try:
                with open(asset_path, "r", encoding="utf-8", errors="ignore") as f:
                    for raw_line in f:
                        line = raw_line.strip()
                        if not line or line.startswith("#"):
                            continue
                        lower = line.lower()
                        if asset_type in ("mhclo", "proxy") and lower.startswith("verts "):
                            break
                        tags.update(parse_tag_line(line))
            except OSError as exc:
                _LOG.debug("Failed to read tags from asset", (asset_path, exc))
        elif asset_type == "json":
            try:
                with open(asset_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                raw_tags = data.get("tags") if isinstance(data, dict) else None
                if isinstance(raw_tags, list):
                    for part in raw_tags:
                        cleaned = str(part).strip().lower()
                        if cleaned:
                            tags.add(cleaned)
                elif isinstance(raw_tags, str):
                    for part in raw_tags.split(","):
                        cleaned = part.strip().lower()
                        if cleaned:
                            tags.add(cleaned)
            except (OSError, ValueError) as exc:
                _LOG.debug("Failed to read JSON tags from asset", (asset_path, exc))
        return sorted(tags)

    @staticmethod
    def get_all_asset_tags() -> list[str]:
        """Return sorted unique tags across all asset library sections (cached)."""
        global _ALL_TAGS_CACHE
        if _ALL_TAGS_CACHE is not None:
            return _ALL_TAGS_CACHE
        tags: set[str] = set()
        for section in ASSET_LIBRARY_SECTIONS:
            items = AssetService.get_asset_list(section["asset_subdir"], section["asset_type"])
            for item in items.values():
                tags.update(item.get("tags", ()))
        _ALL_TAGS_CACHE = sorted(tags)
        return _ALL_TAGS_CACHE

    @staticmethod
    def get_cooccurring_tags(selected_tags: list[str] | tuple[str, ...] | str = "") -> list[str]:
        """Return sorted tags that co-occur on assets matching all of ``selected_tags`` (excluding already selected)."""
        required = set(AssetService.normalize_tags(selected_tags))
        if not required:
            return AssetService.get_all_asset_tags()

        cooccurring: set[str] = set()
        for section in ASSET_LIBRARY_SECTIONS:
            items = AssetService.get_asset_list(section["asset_subdir"], section["asset_type"])
            for item in items.values():
                item_tags = set(item.get("tags", ()))
                if required.issubset(item_tags):
                    cooccurring.update(item_tags)
        return sorted(cooccurring - required)

    @staticmethod
    def get_boilerplate_tags() -> list[str]:
        """Return the tags which should be kept out of the tag filter's autocomplete suggestions.

        These are read from the mpfb_boilerplate_tags preference, which is a comma-separated string.
        A value of None means the preference is not available at all, in which case the default is
        used. An empty string, on the other hand, means the user has deliberately emptied the field,
        and is honored as an empty list so that nothing is withheld from the suggestions."""
        try:
            configured = get_preference("mpfb_boilerplate_tags")
        except ValueError:
            _LOG.debug("Addon preferences are not available, using the default boilerplate tags")
            configured = None
        if configured is None:
            configured = _DEFAULT_BOILERPLATE_TAGS
        return AssetService.normalize_tags(str(configured))

    @staticmethod
    def get_tag_suggestions(selected_tags: list[str] | tuple[str, ...] | str = "") -> list[str]:
        """Return the tags to offer as autocomplete suggestions for the given selection.

        This is get_cooccurring_tags() with the boilerplate tags removed. It governs what is offered,
        never what can be entered: a boilerplate tag typed in full still filters, is still returned
        by get_all_asset_tags() and is still drawn on the assets which carry it."""
        boilerplate = set(AssetService.get_boilerplate_tags())
        suggestions = AssetService.get_cooccurring_tags(selected_tags)
        if not boilerplate:
            return suggestions
        return [tag for tag in suggestions if tag not in boilerplate]

    @staticmethod
    def asset_matches_tags(asset: dict[str, Any], selected_tags: list[str] | tuple[str, ...] | str = "") -> bool:
        """Check whether an asset item contains ALL of the selected tags."""
        required = set(AssetService.normalize_tags(selected_tags))
        if not required:
            return True
        return required.issubset(asset.get("tags", ()))

    @staticmethod
    def normalize_tags(tags: list[str] | str) -> list[str]:
        """Normalize a comma-separated string or iterable of tags into a sorted unique lowercase list."""
        raw_parts = tags.split(",") if isinstance(tags, str) else tags
        cleaned = {str(part).strip().lower() for part in raw_parts if str(part).strip()}
        return sorted(cleaned)

    @staticmethod
    def _user_tags_path() -> str:
        return LocationService.get_user_config("user_tags.json")

    @staticmethod
    def _ensure_user_tags() -> dict[str, list[str]]:
        global _USER_TAGS
        if _USER_TAGS is not None:
            return _USER_TAGS
        path = AssetService._user_tags_path()
        loaded: dict[str, list[str]] = {}
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    for key, val in data.items():
                        if isinstance(val, (list, str)):
                            norm = AssetService.normalize_tags(val)
                            if norm:
                                loaded[str(key)] = norm
            except (OSError, ValueError) as exc:
                _LOG.warn("Failed to load user_tags.json", exc)
        _USER_TAGS = loaded
        return _USER_TAGS

    @staticmethod
    def _save_user_tags(user_tags: dict[str, list[str]]) -> None:
        path = AssetService._user_tags_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(user_tags, f, indent=2, sort_keys=True)

    @staticmethod
    def get_user_tags_for_asset(asset_subdir: str, fragment: str) -> list[str]:
        """Return custom user tags stored for the given asset."""
        user_tags = AssetService._ensure_user_tags()
        return list(user_tags.get(f"{asset_subdir}/{fragment}", ()))

    @staticmethod
    def set_user_tags_for_asset(asset_subdir: str, fragment: str, tags: list[str] | str) -> list[str]:
        """Set and persist custom user tags for an asset, updating the cached asset list immediately."""
        global _ALL_TAGS_CACHE
        user_tags = AssetService._ensure_user_tags()
        key = f"{asset_subdir}/{fragment}"
        normalized = AssetService.normalize_tags(tags)
        if normalized:
            user_tags[key] = normalized
        else:
            user_tags.pop(key, None)
        AssetService._save_user_tags(user_tags)

        if asset_subdir in _ASSETS:
            for item in _ASSETS[asset_subdir].values():
                if item.get("fragment") == fragment:
                    file_tags = item.get("file_tags", [])
                    item["user_tags"] = list(normalized)
                    item["tags"] = sorted(set(file_tags) | set(normalized))
                    break

        _ALL_TAGS_CACHE = None
        return normalized

    @staticmethod
    def invalidate_alternative_materials_cache() -> None:
        """Empty the cache of alternative materials, so that it is rescanned on next request."""
        _LOG.enter()
        _ALTERNATIVE_MATERIALS.clear()
        _ALTERNATIVE_MATERIAL_TILES.clear()

    @staticmethod
    def update_all_asset_lists() -> None:
        """Update the global asset list cache"""
        for section in ASSET_LIBRARY_SECTIONS:
            asset_subdir = section["asset_subdir"]
            asset_type = section["asset_type"]
            AssetService.update_asset_list(asset_subdir, asset_type)
        AssetService.invalidate_alternative_materials_cache()
        AssetService.invalidate_pack_metadata_cache()

    @staticmethod
    def get_asset_list(asset_subdir: str = "clothes", asset_type: str = "mhclo") -> dict[str, dict[str, Any]]:
        """
        Retrieve the list of assets for a given subdirectory and asset type.

        If the asset list for the specified subdirectory is not already cached, this method will update the asset list
        by scanning the subdirectory for files matching the given asset type.

        Args:
            asset_subdir (str): The subdirectory under which to search for assets (default is "clothes").
            asset_type (str): The type of assets to search for (default is "mhclo").

        Returns:
            dict: A dictionary of assets found in the specified subdirectory and of the specified type.
        """
        if asset_subdir not in _ASSETS:
            AssetService.update_asset_list(asset_subdir, asset_type)
        return _ASSETS[asset_subdir]

    @staticmethod
    def path_to_fragment(
        asset_full_path: str,
        relative_to_fragment: str | None = None,
        asset_subdir: str = "clothes",
    ) -> str:
        """Convert an absolute path of an assset to a fragment path."""
        if not relative_to_fragment:
            return os.path.basename(os.path.dirname(asset_full_path)) + "/" + os.path.basename(asset_full_path)

        raise NotImplementedError('Manually specified relative_to_fragment has not been implemented yet.')

    @staticmethod
    def have_any_pack_meta_data() -> bool:
        """Check if any asset pack at all as been installed."""
        packs_dir = LocationService.get_user_data("packs")
        _LOG.debug("Packs dir, exists", (packs_dir, os.path.exists(packs_dir)))

        if not os.path.exists(packs_dir):
            return False

        for filename in os.listdir(packs_dir):
            if ".json" in filename:
                return True

        return False

    @staticmethod
    def check_if_modern_makehuman_system_assets_installed() -> tuple[bool, bool]:
        """Check if the makehuman system assets pack is installed in the user data directory. Also
        check whether the brown.mhmat file is installed. If the latter isn't available, then this is an
        indication that the user has a very old version of the makehuman system assets pack installed.

        Returns:
            tuple(bool,bool): First is true if the system assets pack is installed, False otherwise. Second is True if the brown.mhmat file is installed, False otherwise.
        """

        pack_path = os.path.join(LocationService.get_user_data("packs"), "makehuman_system_assets.json")
        system_assets_pack_installed = os.path.exists(pack_path)
        _LOG.debug("System assets pack installed?", (pack_path, system_assets_pack_installed))

        eyes_path = os.path.join(LocationService.get_user_data("eyes"), "materials", "brown.mhmat")
        brown_mhmat_installed = os.path.exists(eyes_path)
        _LOG.debug("Brown.mhmat installed?", (eyes_path, brown_mhmat_installed))

        return system_assets_pack_installed, brown_mhmat_installed

    @staticmethod
    def invalidate_pack_metadata_cache() -> None:
        """Empty the cache of pack metadata, so that it is rescanned on next request."""
        _LOG.enter()
        global _PACKS
        _PACKS = None

    @staticmethod
    def _ensure_pack_metadata() -> None:
        """Load the pack metadata if it has not been scanned yet. Note that a scan which found no
        packs at all still counts as having been scanned, so this will not hit the file system
        again until the cache has been explicitly invalidated."""
        if _PACKS is None:
            AssetService.rescan_pack_metadata()

    @staticmethod
    def rescan_pack_metadata() -> None:
        """
        Load pack metadata from JSON files in the packs directory.

        The metadata is always reread from disk, also if it has been loaded before. Use
        _ensure_pack_metadata() if you only want to read it when it isn't cached yet.
        """
        global _PACKS
        _PACKS = dict()

        packs_dir = LocationService.get_user_data("packs")
        _LOG.debug("Packs dir, exists", (packs_dir, os.path.exists(packs_dir)))

        if not os.path.exists(packs_dir):
            return

        for filename in os.listdir(packs_dir):
            if ".json" in filename:
                packname = filename.replace(".json", "")
                _LOG.debug("Loading pack metadata", filename)
                with open(os.path.join(packs_dir, filename), "r") as json_file:
                    _PACKS[packname] = json.load(json_file)

    @staticmethod
    def get_pack_names() -> list[str]:
        """
        Retrieve the names of all available asset packs.

        This method rescans the pack metadata if it has not been loaded yet. If no pack metadata is found,
        it returns an empty list. Once the metadata has been read it is cached, so this is cheap enough
        to call from a panel's draw method. The cache is invalidated by update_all_asset_lists().

        Returns:
            list: A sorted list of asset pack names.
        """
        AssetService._ensure_pack_metadata()
        # _ensure_pack_metadata() has just replaced a None _PACKS with a dict, but the checker cannot
        # see that through the call, so the guarantee has to be restated as a cast.
        names = list(typing.cast(dict[str, dict[str, Any]], _PACKS).keys())
        names.sort()
        return names

    @staticmethod
    def system_assets_pack_is_installed() -> bool:
        """
        Scan the list of pack names to determine if there is a pack makehuman_system_assets seems to be installed.
        """
        return "makehuman_system_assets" in AssetService.get_pack_names()

    @staticmethod
    def get_asset_names_in_pack(pack_name: str) -> list[str]:
        """
        Retrieve the names of all assets in a specified pack.

        This method rescans the pack metadata if it has not been loaded yet. If no pack metadata is found,
        or if there is no pack with the given name, it returns an empty list.

        Args:
            pack_name (str): The name of the pack to retrieve asset names from.

        Returns:
            list: A sorted list of asset names in the specified pack.
        """
        AssetService._ensure_pack_metadata()
        # As in get_pack_names(): _ensure_pack_metadata() guarantees a dict, the checker cannot see it.
        pack_data = typing.cast(dict[str, dict[str, Any]], _PACKS).get(pack_name, dict())
        names = list(pack_data.keys())
        names.sort()
        return names

    @staticmethod
    def get_asset_names_in_pack_pattern(pack_pattern: str) -> list[str]:
        """
        Retrieve the names of all assets in packs that match a given pattern.

        This method searches through all available asset packs and returns the names of assets in packs
        whose names contain the specified pattern.

        Args:
            pack_pattern (str): The pattern to match against pack names.

        Returns:
            list: A sorted list of asset names in packs that match the specified pattern.
        """
        pack_names = AssetService.get_pack_names()
        asset_names = []
        for name in pack_names:
            if str(pack_pattern).lower() in name.lower():
                asset_names.extend(AssetService.get_asset_names_in_pack(name))
        asset_names.sort()
        return asset_names

    @staticmethod
    def get_custom_rigs(use_cache: bool = True) -> list[dict[str, Any]]:
        """Scan user asset roots for custom rig JSON files.

        Returns a list of dicts: {name, path, identifying_bones}.
        Only scans user data roots (not the system MPFB data root).

        Args:
            use_cache (bool): If True, return cached results when available.

        Returns:
            list: List of dicts with keys 'name', 'path', 'identifying_bones'.
        """
        global _CUSTOM_RIGS_CACHE  # pylint: disable=W0603
        if use_cache and _CUSTOM_RIGS_CACHE is not None:
            return _CUSTOM_RIGS_CACHE

        found = []
        roots = []

        user_data = LocationService.get_user_data()
        if user_data and os.path.exists(user_data):
            roots.append(user_data)

        second_root = LocationService.get_second_root()
        if second_root and os.path.exists(second_root) and second_root not in roots:
            roots.append(second_root)

        for root in roots:
            rigs_dir = os.path.join(root, "rigs")
            if not os.path.isdir(rigs_dir):
                continue
            for filename in os.listdir(rigs_dir):
                if not filename.endswith(".json"):
                    continue
                name = filename[:-5]  # strip .json
                if not re.match(r'^[a-zA-Z0-9_]+$', name):
                    _LOG.debug("Skipping custom rig file with invalid name", filename)
                    continue
                filepath = os.path.join(rigs_dir, filename)
                try:
                    with open(filepath, "r") as f:
                        data = json.load(f)
                except Exception:  # pylint: disable=W0703
                    _LOG.warn("Could not parse custom rig file", filepath)
                    continue
                if "identifying_bones" not in data:
                    continue
                found.append({
                    "name": name,
                    "path": filepath,
                    "identifying_bones": data["identifying_bones"]
                })

        _CUSTOM_RIGS_CACHE = found
        return found

    @staticmethod
    def invalidate_custom_rig_cache() -> None:
        """Clear the cached custom rig list so the next call to get_custom_rigs() rescans disk."""
        global _CUSTOM_RIGS_CACHE  # pylint: disable=W0603
        _CUSTOM_RIGS_CACHE = None

    @staticmethod
    def get_custom_rigs_enum_items() -> list[tuple[str, str, str]]:
        """Return custom rig names as Blender enum item tuples for use in EnumProperty callbacks.

        Returns:
            list: List of (identifier, label, description) tuples. Returns a single 'NONE' entry if no custom rigs exist.
        """
        custom_rigs = AssetService.get_custom_rigs()
        if not custom_rigs:
            return [("NONE", "No custom rigs found", "")]
        return [(r["name"], "Custom: " + r["name"], "") for r in custom_rigs]

    @staticmethod
    def check_asset_pack_zip(filename: str) -> str | None:
        """Check if a file is a valid zip file containing a makehuman asset pack.

        Args:
            filename (str): The file to check.

        Note that "MH2" is not a complaint about the zip. A MakeHuman 2 pack is a different valid
        format rather than a mis-packaged MPFB one, and install_asset_pack_zip() converts it. It is
        reported here because this method is the one place which knows what a zip holds, and because
        a caller doing its own checking needs to be able to tell it apart from a zip which is not an
        asset pack at all.

        Returns:
            str | None: None if everything is fine, otherwise a string describing what was found.
            Possible strings: "MH2", "MACOS", "STRUCTURE", "NO_PACKS", "INVALID_ZIP: <reason>"
        """
        try:
            with zipfile.ZipFile(filename, "r") as zf:
                namelist = zf.namelist()

            for name in namelist:
                _LOG.debug("Zip entry:", name)
                if name.startswith("packs/"):
                    # A valid zip has packs/ at root level
                    return None

            if _mh2_namelist_is_mh2_pack(namelist):
                return "MH2"

            has_macos = any(name.startswith("__MACOSX") for name in namelist)

            # Collect distinct root-level directory names, ignoring __MACOSX and dotfiles
            root_dirs = set()
            for name in namelist:
                parts = name.split("/")
                if parts[0] and not parts[0].startswith(".") and parts[0] != "__MACOSX":
                    root_dirs.add(parts[0])

            # If there is exactly one root directory and it contains packs/, this is fixable
            if len(root_dirs) == 1:
                root = next(iter(root_dirs))
                if any(n.startswith(f"{root}/packs/") for n in namelist):
                    if has_macos:
                        return "MACOS"
                    return "STRUCTURE"

            return "NO_PACKS"
        except (zipfile.BadZipFile, zipfile.LargeZipFile) as e:
            return f"INVALID_ZIP: {str(e)}"

    @staticmethod
    def fix_and_extract_asset_pack_zip(filename: str, target_dir: str) -> str | None:
        """Extract an asset pack zip to target_dir, stripping one extra root directory if needed.

        Handles the common re-packaging error where the zip has a single extra root directory
        (e.g., from Safari auto-unpacking and the user re-zipping the resulting folder).
        __MACOSX metadata directories are always stripped during extraction.

        Args:
            filename (str): Path to the zip file.
            target_dir (str): Destination directory (user data dir).

        Returns:
            str | None: None on success, or a string describing the error. Possible error strings:
            "FIX_FAILED", "FIX_ERROR: <reason>".
        """
        tmp_dir = tempfile.mkdtemp()
        try:
            with zipfile.ZipFile(filename, "r") as zf:
                for member in zf.infolist():
                    if member.filename.startswith("__MACOSX"):
                        continue
                    zf.extract(member, tmp_dir)

            root_entries = [e for e in os.listdir(tmp_dir) if not e.startswith(".")]

            if "packs" in root_entries:
                source_root = tmp_dir
            else:
                root_dirs = [e for e in root_entries if os.path.isdir(os.path.join(tmp_dir, e))]
                if len(root_dirs) != 1:
                    return "FIX_FAILED"
                candidate = os.path.join(tmp_dir, root_dirs[0])
                if "packs" not in os.listdir(candidate):
                    return "FIX_FAILED"
                source_root = candidate

            for entry in os.listdir(source_root):
                if entry.startswith("."):
                    continue
                src = os.path.join(source_root, entry)
                dst = os.path.join(target_dir, entry)
                if os.path.isdir(src):
                    shutil.copytree(src, dst, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dst)
            return None
        except Exception as e:  # pylint: disable=broad-except
            return f"FIX_ERROR: {str(e)}"
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @staticmethod
    def is_mh2_asset_pack_zip(filename: str) -> bool:
        """Check whether a zip is a MakeHuman 2 asset pack rather than an MPFB one.

        The signature is a root level manifest.json together with entries below a root level
        assets/ directory, and no packs/ directory. A zip holding packs/ is an MPFB pack whatever
        else it holds, so this returns False for one.

        A file which cannot be opened as a zip is not an MH2 pack either, and is reported as False
        rather than raising: deciding what to tell the user about an unreadable file belongs to
        check_asset_pack_zip(), which has a status code for it.

        Args:
            filename (str): Path to the zip file to examine.

        Returns:
            bool: True when the zip looks like a MakeHuman 2 asset pack.
        """
        try:
            with zipfile.ZipFile(filename, "r") as zip_file:
                namelist = zip_file.namelist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError) as exception:
            _LOG.debug("Could not read zip while checking for the MH2 layout", (filename, str(exception)))
            return False
        return _mh2_namelist_is_mh2_pack(namelist)

    @staticmethod
    def mh2_pack_name_from_zip_filename(filename: str) -> str:
        """Derive the name a converted MakeHuman 2 pack is installed under from its zip's file name.

        The name is the zip's stem made safe for use as a file name, so "hm08-Glasses_CC0.zip"
        becomes "hm08_glasses_cc0". The manifest offers nothing better, since it carries no
        pack level metadata at all, and the hm08_ prefix the published packs share is what records
        that the pack came from MakeHuman 2. Stripping prefix and suffix down to "glasses" was
        considered and rejected: it would collide with the differently laid out legacy pack of the
        same name.

        Args:
            filename (str): Path to, or file name of, the MH2 pack zip.

        Returns:
            str: A name safe to use as the stem of packs/<name>.json. Never empty: a zip whose name
            holds no usable character at all falls back to "mh2_asset_pack".
        """
        stem = os.path.splitext(os.path.basename(str(filename)))[0]
        sanitized = re.sub(r'[^a-zA-Z0-9]+', '_', stem).strip('_').lower()
        return sanitized or "mh2_asset_pack"

    @staticmethod
    def find_pack_duplicated_by_mh2_zip(filename: str) -> str | None:
        """Find the installed pack, if any, which already provides every asset in an MH2 pack zip.

        The test is asset id overlap rather than the file name, so it survives the user renaming the
        zip. The verdict is read out of the manifest, which means it is available before anything is
        extracted -- the published MH2 edition of the system assets is 405 MB, and a duplication
        warning which arrives after that extraction has finished is worth much less than one which
        arrives before it starts.

        A pack already installed under the name this zip would be installed under is not a duplicate
        of itself, so reinstalling the same MH2 pack does not raise the warning.

        Args:
            filename (str): Path to the MH2 pack zip.

        Only the assets the conversion would actually install are counted. An asset of a type MPFB
        has no destination for is dropped and never reaches the generated pack json, so counting it
        here would make a pack which duplicates an installed one in full look like a partial
        overlap. Every published MH2 pack that duplicates a system pack also ships a models/ asset,
        so that is the normal case rather than a corner one.

        Returns:
            str | None: The name of an installed pack which provides every installable asset id in
            the manifest, or None when there is no such pack, when the manifest cannot be read, or
            when it describes no installable assets at all.
        """
        try:
            with zipfile.ZipFile(filename, "r") as zip_file:
                assets = _mh2_read_manifest(zip_file)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError) as exception:
            _LOG.debug("Could not read zip while looking for a duplicated pack", (filename, str(exception)))
            return None
        if not assets:
            return None

        asset_ids = set()
        for entry in assets:
            asset_id = entry.get("id")
            if not isinstance(asset_id, str) or not asset_id:
                continue
            type_dir = _mh2_type_dir_of_manifest_entry(entry)
            if type_dir is None or type_dir not in MH2_ASSET_TYPE_MAP:
                continue
            asset_ids.add(asset_id)
        if not asset_ids:
            return None

        own_name = AssetService.mh2_pack_name_from_zip_filename(filename)
        for pack_name in AssetService.get_pack_names():
            if pack_name == own_name:
                continue
            installed_ids = set(AssetService.get_asset_names_in_pack(pack_name))
            if installed_ids and asset_ids.issubset(installed_ids):
                _LOG.debug("MH2 pack duplicates an installed pack", (filename, pack_name))
                return pack_name
        return None

    @staticmethod
    def convert_and_extract_mh2_asset_pack_zip(filename: str, target_dir: str) -> tuple[str | None, list[str]]:
        """Convert a MakeHuman 2 asset pack zip to the MPFB layout and install it into target_dir.

        Each "assets/<type>/..." subtree is extracted to "<target_dir>/<mapped type>/...", per
        MH2_ASSET_TYPE_MAP, and a packs/<name>.json generated from manifest.json so that the pack
        appears in MPFB's pack listing and its assets can be filtered by pack. The subdirectory
        structure below the type directory is preserved as it stands, which matters for more than
        tidiness: a target's grouping directory becomes the section label in the model panel, and an
        asset's materials/ directory is where MPFB looks for its alternative materials.

        manifest.json, README and the demo image at the zip's root are read but not installed. They
        describe the pack rather than belonging to it, and MPFB has nowhere to put them.

        The conversion is non-destructive. The source zip is only ever read, extraction goes via a
        temporary directory which is removed on every exit path, and the generated pack json is
        written last and atomically, so a failure part way through cannot leave behind a pack json
        which makes the pack look installed.

        Args:
            filename (str): Path to the MH2 pack zip.
            target_dir (str): Destination directory, normally LocationService.get_user_data().

        Returns:
            tuple: (error_status, skipped_types). error_status is None on success and otherwise one
            of "MH2_BAD_MANIFEST" (manifest.json is missing or could not be read),
            "MH2_UNSAFE_PATH" (an entry name or manifest file name would escape target_dir),
            "MH2_NOTHING_USABLE" (the pack holds no asset type MPFB has a destination for, so
            nothing was installed) or "MH2_ERROR: <reason>". skipped_types lists the asset type
            directories left out because MPFB has no destination for them, which is information
            rather than a failure: a pack yielding clothes, hair and skins has succeeded even though
            its models/ was dropped.
        """
        pack_name = AssetService.mh2_pack_name_from_zip_filename(filename)
        skipped_types: list[str] = []
        tmp_dir = tempfile.mkdtemp()
        try:
            with zipfile.ZipFile(filename, "r") as zip_file:
                namelist = zip_file.namelist()

                for name in namelist:
                    if not _mh2_entry_name_is_safe(name):
                        _LOG.warn("Refusing MH2 pack with an unsafe zip entry name", (filename, name))
                        return "MH2_UNSAFE_PATH", []

                assets = _mh2_read_manifest(zip_file)
                if assets is None:
                    return "MH2_BAD_MANIFEST", []

                for entry in assets:
                    files = entry.get("files")
                    if not isinstance(files, list):
                        continue
                    for name in files:
                        if not _mh2_entry_name_is_safe(str(name)):
                            _LOG.warn("Refusing MH2 pack with an unsafe manifest file name", (filename, name))
                            return "MH2_UNSAFE_PATH", []

                present_types: list[str] = []
                for name in namelist:
                    type_dir = _mh2_type_dir_of_entry_name(name)
                    if type_dir and type_dir not in present_types:
                        present_types.append(type_dir)

                installed_types = {t: MH2_ASSET_TYPE_MAP[t] for t in present_types if t in MH2_ASSET_TYPE_MAP}
                skipped_types = sorted(t for t in present_types if t not in MH2_ASSET_TYPE_MAP)

                if not installed_types:
                    _LOG.warn("MH2 pack holds no asset type MPFB can use", (filename, skipped_types))
                    return "MH2_NOTHING_USABLE", skipped_types

                _LOG.debug("Converting MH2 pack", (pack_name, installed_types, skipped_types))

                for member in zip_file.infolist():
                    parts = _mh2_normalize_entry_name(member.filename).split("/")
                    if len(parts) < 3 or parts[0] != "assets" or parts[1] not in installed_types:
                        continue
                    destination = os.path.join(tmp_dir, installed_types[parts[1]], *parts[2:])
                    if member.is_dir():
                        os.makedirs(destination, exist_ok=True)
                        continue
                    os.makedirs(os.path.dirname(destination), exist_ok=True)
                    with zip_file.open(member) as source, open(destination, "wb") as sink:
                        shutil.copyfileobj(source, sink)

            pack_data = _mh2_pack_json_from_manifest(assets, installed_types)

            # The assets go in first and the pack json last, so that a failure while copying cannot
            # leave a pack json behind which makes a pack that is not there look installed.
            for entry_name in sorted(os.listdir(tmp_dir)):
                shutil.copytree(os.path.join(tmp_dir, entry_name), os.path.join(target_dir, entry_name), dirs_exist_ok=True)

            packs_dir = os.path.join(target_dir, "packs")
            os.makedirs(packs_dir, exist_ok=True)
            pack_path = os.path.join(packs_dir, pack_name + ".json")
            partial_path = pack_path + ".partial"
            with open(partial_path, "w", encoding="utf-8") as json_file:
                json.dump(pack_data, json_file, indent=4, sort_keys=True)
            os.replace(partial_path, pack_path)

            return None, skipped_types
        except Exception as exception:  # pylint: disable=broad-except
            _LOG.error("Could not convert MH2 asset pack", (filename, str(exception)))
            return f"MH2_ERROR: {str(exception)}", skipped_types
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @staticmethod
    def install_asset_pack_zip(filename: str, target_dir: str, check_zip_mode: str) -> tuple[bool, str | None, bool, AssetPackInstallDetails]:
        """Validate, optionally fix, and extract one asset pack zip into the user data directory.

        This is the single-pack install step: it puts check_asset_pack_zip() and
        fix_and_extract_asset_pack_zip() together with a plain extraction, according to the user's
        chosen check mode.

        The three check modes are:

        - "BLOCK": a zip that does not look like an asset pack is refused, and nothing is extracted.
        - "FIX": a zip that does not look like an asset pack is repaired on the way in, if it can be.
        - "INSTALL": the zip is extracted as it is, whatever the check says.

        A MakeHuman 2 asset pack is converted to the MPFB layout in "BLOCK" and "FIX" mode alike,
        before the mode is looked at. An MH2 pack is a different valid format rather than a
        mis-packaged MPFB one, so refusing it in the default "BLOCK" mode would be wrong. "INSTALL"
        keeps meaning "extract this verbatim", so no conversion happens there either.

        No user-visible reporting, logging on the caller's behalf or asset list refreshing happens
        here. A status code is returned and it is the caller's business to decide what the user is
        told and when AssetService.update_all_asset_lists() is called -- refreshing the asset lists
        once per installed pack rather than once per batch would be needlessly expensive.

        Any exception zipfile can raise for a file that passed the check is turned into a failure
        status rather than propagating. A password-protected zip raises RuntimeError from
        extractall() and one using an unsupported compression method raises NotImplementedError,
        neither of which is a BadZipFile.

        Args:
            filename (str): Path to the zip file to install.
            target_dir (str): Destination directory, normally LocationService.get_user_data().
            check_zip_mode (str): One of "BLOCK", "FIX" or "INSTALL".

        Returns:
            tuple: (success, error_status, was_fixed, details), where error_status is None on
            success and otherwise one of the codes from check_asset_pack_zip() ("MACOS",
            "STRUCTURE", "NO_PACKS", "INVALID_ZIP: <reason>"), from
            fix_and_extract_asset_pack_zip() ("FIX_FAILED", "FIX_ERROR: <reason>"), from
            convert_and_extract_mh2_asset_pack_zip() ("MH2_BAD_MANIFEST", "MH2_UNSAFE_PATH",
            "MH2_NOTHING_USABLE", "MH2_ERROR: <reason>"), or "EXTRACT_ERROR: <reason>" when the zip
            itself was readable but could not be extracted into target_dir. was_fixed is True
            when the zip had to be repaired on the way in. details is an AssetPackInstallDetails
            saying whether the pack was converted from the MakeHuman 2 layout, which asset types
            were skipped, and which installed pack it duplicates -- see that class. Note that
            "MH2" is never returned as an error_status: an MH2 pack is converted rather than
            refused.
        """
        details = new_asset_pack_install_details()

        if not os.path.isfile(filename):
            return False, "INVALID_ZIP: File does not exist", False, details

        # The MH2 check comes before the mode branch deliberately, so that the default "BLOCK" mode
        # converts an MH2 pack rather than refusing it. "INSTALL" is left alone, because its whole
        # contract is that the zip goes in exactly as it stands.
        if check_zip_mode != "INSTALL" and AssetService.is_mh2_asset_pack_zip(filename):
            # Read out of the manifest before extracting, so the verdict does not wait for a
            # several hundred megabyte extraction to finish.
            duplicate_of = AssetService.find_pack_duplicated_by_mh2_zip(filename)
            error_status, skipped_types = AssetService.convert_and_extract_mh2_asset_pack_zip(filename, target_dir)
            details["skipped_types"] = skipped_types
            if error_status is not None:
                return False, error_status, False, details
            details["converted"] = True
            details["pack_name"] = AssetService.mh2_pack_name_from_zip_filename(filename)
            details["duplicate_of"] = duplicate_of
            return True, None, False, details

        if check_zip_mode == "BLOCK":
            check = AssetService.check_asset_pack_zip(filename)
            if check is not None:
                return False, check, False, details
        elif check_zip_mode == "FIX":
            check = AssetService.check_asset_pack_zip(filename)
            if check is not None:
                result = AssetService.fix_and_extract_asset_pack_zip(filename, target_dir)
                if result is not None:
                    return False, result, False, details
                return True, None, True, details

        try:
            with zipfile.ZipFile(filename, "r") as zip_ref:
                zip_ref.extractall(target_dir)
        except (zipfile.BadZipFile, zipfile.LargeZipFile) as e:
            return False, f"INVALID_ZIP: {str(e)}", False, details
        except Exception as e:  # pylint: disable=broad-except
            # The zip opened but could not be extracted: an unwritable or full target directory
            # (OSError), a password-protected zip (RuntimeError) or an unsupported compression
            # method (NotImplementedError). None of these is a failure to *fix* the zip, so they
            # must not be reported as one.
            return False, f"EXTRACT_ERROR: {str(e)}", False, details

        return True, None, False, details
