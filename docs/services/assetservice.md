# AssetService

## Overview

AssetService manages the discovery, cataloging, and caching of MPFB asset files across multiple data root directories. It provides the primary interface for locating assets (clothes, skins, eyes, hair, poses, etc.) stored on disk and for managing asset pack metadata.

MPFB assets are organized in a hierarchy of data roots: the built-in MPFB data directory, the MakeHuman user directory, the MPFB user directory, and an optional secondary root. Within each root, assets are grouped by subdirectory (e.g., `clothes`, `skins`, `eyes`, `poses`). AssetService scans these locations, resolves file paths, and maintains a cached dictionary of discovered assets with their metadata and thumbnail previews.

The service also manages **asset packs** — bundles of assets distributed as downloadable packages. Pack metadata is stored as JSON files in the user's `packs` directory and can be queried to determine which assets are installed and available.

Two pack formats are installable. An MPFB pack has `packs/<name>.json` at the root of its zip and its assets directly below the root, one directory per asset type, and is extracted as it stands. A [MakeHuman 2 pack](../fileformats/mh2_asset_pack.md) has `assets/<type>/<asset>/...` plus a `manifest.json`, and is converted to the MPFB layout on the way in — see `is_mh2_asset_pack_zip()` and `convert_and_extract_mh2_asset_pack_zip()` under Asset Pack Installation.

AssetService also owns the **asset tags** the library panels filter on. Tags are extracted from the asset files themselves during the library scan and merged with any custom tags the user has added, which are persisted in `user_tags.json` in the user config directory. Matching, normalisation, co-occurrence and persistence all live here; the panels and operators only call in. See [Asset Tags](#asset-tags).

In addition, AssetService is responsible for discovering **custom rigs** stored in the `rigs/` subdirectory of user data roots. Custom rigs are JSON files whose names consist only of alphanumeric characters and underscores and which contain an `"identifying_bones"` key. The results are cached in a module-level variable and can be invalidated when a new rig is saved to the library. All methods are static; the class should never be instantiated.

## Source

`src/mpfb/services/assetservice.py`

## Dependencies

| Dependency | Usage |
|------------|-------|
| `LogService` | Logging via `LogService.get_logger("services.assetservice")` |
| `LocationService` | Resolving data roots (user data, MakeHuman data, MPFB data, secondary root) |
| `SystemService` | Path segment matching for alternative material discovery |
| `mpfb.get_preference` | Reading the `mpfb_boilerplate_tags` preference in `get_boilerplate_tags()` |

## Module-Level State

In addition to `ASSET_LIBRARY_SECTIONS` and the asset list cache, the module maintains:

- `_ASSETS: dict[str, dict[str, dict[str, Any]]]` — The asset list cache, keyed on asset subdir and then on asset label. Populated by `update_asset_list()` and read by `get_asset_list()`.
- `_ASSET_THUMBS: ImagePreviewCollection | None` — The single `bpy.utils.previews` collection every asset and material thumbnail is loaded into. `None` until the first thumbnail is loaded.
- `_CUSTOM_RIGS_CACHE: list[dict[str, Any]] | None` — A cached list of custom rig dictionaries discovered in user data roots. Initially `None`; populated on the first call to `get_custom_rigs()` and cleared by `invalidate_custom_rig_cache()`.
- `_ALTERNATIVE_MATERIALS: dict[tuple[str, str], list[str]]` — Alternative material paths, keyed on `(asset_source, asset_subdir)`. Populated on the first call to `alternative_materials_for_asset()` for a given asset and cleared by `invalidate_alternative_materials_cache()`.
- `_ALTERNATIVE_MATERIAL_TILES: dict[tuple[str, str], list[dict[str, Any]]]` — The same, but for the UI items produced by `alternative_material_tiles_for_asset()`.
- `_PACKS: dict[str, dict[str, Any]] | None` — Pack name to that pack's JSON contents, which map asset name to the asset's metadata. `None` means "not yet scanned", which is the state `_ensure_pack_metadata()` tests; an empty dict means "scanned, and there are no packs".
- `_ALL_TAGS_CACHE: list[str] | None` — The sorted list of every tag known across all asset library sections. Initially `None`; populated on the first call to `get_all_asset_tags()` and dropped by `update_asset_list()`, `set_user_tags_for_asset()` and `invalidate_tag_caches()`.
- `_USER_TAGS: dict[str, list[str]] | None` — Custom user tags loaded from `user_tags.json`, keyed on `<asset_subdir>/<fragment>`. `None` means "not yet loaded from disk", which is the state `_ensure_user_tags()` tests; an empty dict means "loaded, and there are no user tags".
- `_DEFAULT_BOILERPLATE_TAGS: str` — The fallback for an unavailable `mpfb_boilerplate_tags` preference, `"makehuman™"`. Not a cache: it is a constant, duplicating the default declared on the preference itself in `_preferences.py`, since a `bpy.props` default has to be a literal at class definition time. A unit test asserts that the two are the same string.

## Constants

### ASSET_LIBRARY_SECTIONS

A module-level list of 11 dictionaries, each defining an asset library section. Each dictionary contains:

| Key | Type | Description |
|-----|------|-------------|
| `bl_label` | `str` | Display name for the library section |
| `asset_subdir` | `str` | Subdirectory name within data roots |
| `asset_type` | `str` | File extension to scan for (e.g., `"mhclo"`, `"mhmat"`, `"bvh"`) |
| `object_type` | `str` | MPFB object type for loaded assets |
| `eye_overrides` | `bool` | Whether the section supports eye material overrides |
| `skin_overrides` | `bool` | Whether the section supports skin material overrides |
| `ink_overrides` | `bool` | Whether the section supports ink layer overrides. Present on the Ink layers section only, so callers must use `section.get("ink_overrides", False)` rather than subscripting |

The sections cover: Topologies, Skins, Ink layers, Eyes, Eyebrows, Eyelashes, Hair, Teeth, Tongue, Clothes, and Poses.

### MH2_ASSET_TYPE_MAP

The directory under a MakeHuman 2 pack's `assets/` to the MPFB user data subdirectory it becomes, used by
`convert_and_extract_mh2_asset_pack_zip()`. Derived from the complete inventory of the published `hm08-*`
packs.

| MH2 `assets/<dir>` | MPFB destination | Note |
|---|---|---|
| `clothes` | `clothes` | identical |
| `eyebrows` | `eyebrows` | identical |
| `eyelashes` | `eyelashes` | identical |
| `eyes` | `eyes` | identical |
| `hair` | `hair` | identical |
| `poses` | `poses` | identical |
| `proxy` | `proxymeshes` | renamed |
| `skins` | `skins` | identical |
| `target` | `targets` | renamed; the grouping subdirectory below it is preserved, because the model panel uses its name as the section label |
| `teeth` | `teeth` | identical |
| `tongue` | `tongue` | identical |

The key is the **directory name**, which is the authoritative source for an asset's type. The manifest's
own `type` field is demonstrably inconsistent across published packs — `hm08-anatomically_correct_skins`
says `skin` while `hm08-mh_system` says `skins`, and `hm08-mh_system_poses` says `animations` for assets
sitting under `assets/poses/` — so nothing keys off it.

Anything not in the table is skipped. `MH2_KNOWN_SKIPPED_TYPES` names the two MH2 ships which MPFB has no
destination for, `expressions` and `models`, which changes nothing about what is installed: it only lets
the UI say "MPFB cannot use these" rather than "unrecognised". MH2 expressions are `.mhpose` files keyed
by MakeHuman bone-pose unit names where MPFB expressions are JSON keyed by ARKit face units, and MH2
models are saved characters in a format which is not MPFB's human preset.

`MH2_PACK_METADATA_DATE` is the fixed date written into `created` and `changed` of a generated pack json.
An MH2 manifest carries no dates and the pack json format has both fields; a fixed value is used rather
than the install date, so that converting the same pack twice gives the same file.

## Public API

### Asset Discovery

#### find_asset_files_matching_pattern(asset_roots, pattern="*.mhclo")

Recursively scan the given asset root directories for files matching the specified glob pattern.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_roots` | `list[str]` | — | A list of root directories to scan |
| `pattern` | `str` | `"*.mhclo"` | The glob pattern to match files against |

**Returns:** `list[Path]` — A list of `Path` objects for matching files.

**Raises:** `IOError` if any root directory is `"/"` (prevents scanning entire filesystem).

---

#### find_asset_absolute_path(asset_path_fragment, asset_subdir="clothes")

Find the absolute path of an asset given a relative path fragment. The fragment can be a bare filename or a `parent_dir/filename` pair. When multiple matches exist, the method prefers the one whose parent directory matches the fragment.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_path_fragment` | `str` | — | The relative path fragment to search for |
| `asset_subdir` | `str` | `"clothes"` | The asset subdirectory to search within |

**Returns:** `str | None` — The absolute path to the asset, or `None` if not found.

---

#### list_mhclo_assets(asset_subdir="clothes")

Find all `.mhclo` asset files in the specified subdirectory.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"clothes"` | The asset subdirectory to search |

**Returns:** `list[Path]` — List of matching `.mhclo` files.

---

#### list_mhmat_assets(asset_subdir="skins")

Find all `.mhmat` asset files in the specified subdirectory.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"skins"` | The asset subdirectory to search |

**Returns:** `list[Path]` — List of matching `.mhmat` files.

---

#### list_bvh_assets(asset_subdir="poses")

Find all `.bvh` asset files in the specified subdirectory.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"poses"` | The asset subdirectory to search |

**Returns:** `list[Path]` — List of matching `.bvh` files.

---

#### list_ink_layer_assets(asset_subdir="ink_layers")

Find all ink layer JSON files in the specified subdirectory.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"ink_layers"` | The asset subdirectory to search |

**Returns:** `list[Path]` — List of matching `.json` files.

---

#### list_proxy_assets(asset_subdir="proxymeshes")

Find all `.proxy` asset files in the specified subdirectory.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"proxymeshes"` | The asset subdirectory to search |

**Returns:** `list[Path]` — List of matching `.proxy` files.

---

#### alternative_materials_for_asset(asset_source, asset_subdir="clothes", exclude_default=True)

Find alternative `.mhmat` material files for a given asset. Searches for materials in the same parent directory as the asset. For eye assets, also searches the `materials` subdirectory.

The result is deduplicated and sorted, and is cached per asset source. An asset source which cannot be resolved gives an empty list. Note that `exclude_default` is not currently implemented, and the default material is thus always included if it resides in the searched directories.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_source` | `str \| None` | — | The source path fragment of the asset |
| `asset_subdir` | `str` | `"clothes"` | The asset subdirectory to search within |
| `exclude_default` | `bool` | `True` | Not implemented |

**Returns:** `list[str]` — Sorted list of absolute paths to alternative material files.

---

#### alternative_material_tiles_for_asset(asset_source, asset_subdir="clothes")

Find alternative materials for an asset, with thumbnails and labels suitable for drawing a UI grid. Builds on `alternative_materials_for_asset()`, and is likewise cached per asset source.

The returned items have the same shape as those in the asset list, see `update_asset_list()`. Thumbnails are read from a `<basename>.thumb` file next to the `.mhmat` file, and are loaded into the same preview collection as the asset list uses. Materials without a thumbnail of their own get the bundled placeholder, so that all tiles can be drawn at the same size.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_source` | `str \| None` | — | The source path fragment of the asset |
| `asset_subdir` | `str` | `"clothes"` | The asset subdirectory to search within |

**Returns:** `list[dict[str, Any]]` — List of items describing the alternative materials.

---

#### get_placeholder_thumbnail()

Get the preview for the bundled placeholder image (`data/textures/notfound.thumb`), to be used for assets which do not have a thumbnail of their own.

**Returns:** `Any` — The `bpy.types.ImagePreview` for the placeholder, or `None` if the bundled image is
missing. Annotated `Any` rather than `ImagePreview | None` because the value is handed straight to a
`UILayout`'s `icon_value`, and the preview collection is a `dict` subclass whose element type the stubs
only describe loosely.

---

#### invalidate_alternative_materials_cache()

Empty the cache of alternative materials, so that it is rescanned on next request. Called by `update_all_asset_lists()`.

---

### Data Root Management

#### get_available_data_roots()

Retrieve all available data root directories. Checks four locations in order: MPFB built-in data, MakeHuman user data, MPFB user data, and the secondary root. Only directories that exist on disk are included.

**Returns:** `list[str]` — List of valid data root paths.

---

#### get_asset_roots(asset_subdir="clothes")

Retrieve asset root directories for a specific subdirectory by appending the subdirectory name to each available data root and filtering to those that exist.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"clothes"` | The subdirectory to look for within each data root |

**Returns:** `list[str]` — List of existing asset root paths.

---

### Asset List Caching

#### update_asset_list(asset_subdir="clothes", asset_type="mhclo")

Scan an asset subdirectory for files of the given type and update the global asset list cache. Each cached entry contains `full_path`, `basename`, `dirname`, `fragment`, `name_without_ext`, `label`, `file_tags`, `user_tags`, `tags`, and optional `thumb`/`thumb_path` for thumbnail previews. See [Asset Tags](#asset-tags) for the three tag keys. Scanning a subdirectory also drops `_ALL_TAGS_CACHE`, since the set of known tags may have changed.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"clothes"` | The subdirectory to scan |
| `asset_type` | `str` | `"mhclo"` | The file extension to scan for |

**Returns:** None

---

#### update_all_asset_lists()

Update the global asset list cache for all sections defined in `ASSET_LIBRARY_SECTIONS`. Also invalidates both the alternative materials cache and the pack metadata cache.

**Returns:** None

---

#### get_asset_list(asset_subdir="clothes", asset_type="mhclo")

Retrieve the cached asset list for a subdirectory and type. If the list is not yet cached, it is built automatically by calling `update_asset_list`.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | `"clothes"` | The subdirectory to retrieve |
| `asset_type` | `str` | `"mhclo"` | The file extension type |

**Returns:** `dict[str, dict[str, Any]]` — Dictionary mapping asset labels to asset info dictionaries.

---

#### path_to_fragment(asset_full_path, relative_to_fragment=None, asset_subdir="clothes")

Convert an absolute asset path to a relative fragment of the form `parent_dir/filename`.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_full_path` | `str` | — | The absolute path to convert |
| `relative_to_fragment` | `str \| None` | `None` | Reserved for future use |
| `asset_subdir` | `str` | `"clothes"` | The asset subdirectory |

**Returns:** `str` — The fragment path.

**Raises:** `NotImplementedError` if `relative_to_fragment` is provided.

---

### Asset Tags

Assets can be filtered by tag in the "Apply assets" panels. Tags come from two places and are merged during the library scan, so every entry in the asset list cache carries three keys, all of them sorted lists of unique lowercase strings:

- `file_tags` — tags read out of the asset file itself by `extract_asset_tags()`.
- `user_tags` — tags the user has added through the `mpfb.edit_asset_tags` dialog, loaded from `user_tags.json`.
- `tags` — the union of the two. This is the key that `asset_matches_tags()`, `get_all_asset_tags()` and the UI read; the other two are kept separate so that editing user tags does not have to re-read the file.

Tags are always normalised to lowercase, which makes matching case-insensitive but also means a tag's original capitalisation is not preserved anywhere.

#### parse_tag_line(line)

**A module-level function rather than a method on AssetService**, since it is also called from outside the service. `from ...services.assetservice import parse_tag_line`.

Parse one `tag` line from an asset file into a list of tags. This is the single place where the shape of a tag line is decided, and both `extract_asset_tags()` and [Mhclo](../entities/clothes/mhclo.md)`.load()` go through it, so an asset's tags cannot depend on which of the two read the file.

The value after the keyword is kept whole rather than truncated at the first word, so `tag ankle bracelet` gives the single tag `ankle bracelet`. It is also split on commas, so `tag casual, winter` gives two tags — an MPFB extension which MakeHuman does not share, documented in [mhclo.md](../fileformats/mhclo.md) and [mhmat.md](../fileformats/mhmat.md). Tags are lowercased and stripped, and empty entries are dropped.

A line which is not a tag line gives an empty list, so a caller does not have to test for the keyword itself.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `line` | `str` | — | One line from an asset file, with or without its trailing newline |

**Returns:** `list[str]` — The line's tags, in the order they were written, without duplicates.

---

#### extract_asset_tags(asset_path, asset_type)

Extract tags from a single asset file, without parsing the full mesh or material.

For `mhclo`, `mhmat` and `proxy` the file is read line by line and each line is passed to `parse_tag_line()`. For `mhclo` and `proxy` the read stops at the first `verts` line, so only the header is scanned and a `tag` line appearing after the vertex data is ignored. For `json` (ink layers) the file is parsed and its `tags` key is used, accepting either a list or a comma-separated string.

A file that cannot be read or parsed yields an empty list rather than raising.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_path` | `str` | — | Absolute path to the asset file |
| `asset_type` | `str` | — | One of `mhclo`, `mhmat`, `proxy` or `json`. Any other value gives an empty list |

**Returns:** `list[str]` — Sorted unique lowercase tags.

---

#### normalize_tags(tags)

Normalise a comma-separated string or an iterable of tags into the canonical form the rest of the tag API expects: stripped of surrounding whitespace, lowercased, deduplicated, sorted, with empty entries dropped.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `tags` | `list[str] \| str` | — | A comma-separated string, or any iterable of strings |

**Returns:** `list[str]` — Sorted unique lowercase tags.

---

#### get_all_asset_tags()

Return every tag known across all sections in `ASSET_LIBRARY_SECTIONS`. The result is cached in `_ALL_TAGS_CACHE`.

Note that this walks every section, so the first call builds the asset list for each of them if it is not cached already. The caller pays for a full library scan, poses and ink layers included.

**Returns:** `list[str]` — Sorted unique lowercase tags.

---

#### get_cooccurring_tags(selected_tags="")

Return the tags which appear on assets carrying *all* of `selected_tags`, with the selected tags themselves removed. This is what drives the autocompletion in the tag filter field: it narrows the offered tags to those that can still produce a non-empty result. An empty selection gives `get_all_asset_tags()`.

Co-occurrence is computed across all sections rather than the section being browsed.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `selected_tags` | `list[str] \| tuple[str, ...] \| str` | `""` | The currently selected tags, as a comma-separated string or an iterable |

**Returns:** `list[str]` — Sorted unique lowercase tags, excluding those selected.

---

#### get_boilerplate_tags()

Return the tags which are kept out of the tag filter's autocomplete suggestions. These are read from the **`mpfb_boilerplate_tags` preference**, a comma-separated string in the MPFB add-on preferences whose default is `makehuman™` — by far the most common tag in the community asset packs, and one which tells the user nothing.

The preference is read on every call rather than cached, so editing it takes effect without a restart and there is nothing to invalidate.

Two values mean different things, and the difference matters:

| Preference value | Meaning | Result |
|---|---|---|
| `None` | The preference is not available at all, for instance when the add-on preferences are not initialised | The default, `_DEFAULT_BOILERPLATE_TAGS` |
| `""` | The user has deliberately emptied the field | An empty list, so nothing is withheld from the suggestions |
| anything else | The user's list | The string, run through `normalize_tags()` |

A `ValueError` from `get_preference()`, which is what it raises when the add-on itself is not registered, is treated as `None`.

**Returns:** `list[str]` — Sorted unique lowercase tags.

---

#### get_tag_suggestions(selected_tags="")

Return the tags to offer as autocomplete suggestions: `get_cooccurring_tags()` with the boilerplate tags removed. This is what `_search_tags()` in the root panel calls.

It governs what is *offered*, never what can be *entered*. A boilerplate tag typed in full still filters, is still returned by `get_all_asset_tags()`, still matches through `asset_matches_tags()`, and is still drawn on the assets which carry it. Nothing becomes unfindable by being left out of the suggestions.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `selected_tags` | `list[str] \| tuple[str, ...] \| str` | `""` | The currently selected tags, as a comma-separated string or an iterable |

**Returns:** `list[str]` — Sorted unique lowercase tags, excluding those selected and those on the stop-list.

---

#### asset_matches_tags(asset, selected_tags="")

Check whether an asset list entry carries **all** of the selected tags. The tags combine with AND, not OR, so each tag added to the filter can only narrow the result. An empty selection matches everything.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset` | `dict[str, Any]` | — | An asset list entry, as returned by `get_asset_list()`. Its `tags` key is the one tested |
| `selected_tags` | `list[str] \| tuple[str, ...] \| str` | `""` | The tags to require, as a comma-separated string or an iterable |

**Returns:** `bool` — `True` if the asset carries every selected tag.

---

#### get_user_tags_for_asset(asset_subdir, fragment)

Return the custom user tags stored for one asset, loading `user_tags.json` from the user config directory on first use.

The store is keyed on `<asset_subdir>/<fragment>`, that is, a path rather than the asset's `uuid`. Keying on uuid was considered and rejected: `.mhmat` files carry no `uuid` line at all and ink layers have no uuid concept, so materials and ink layers could only ever fall back to a path key, and uuids are in practice not unique either, since forks and re-uploads keep the original author's.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | — | The asset subdirectory, for example `clothes` |
| `fragment` | `str` | — | The asset's fragment, as produced by `path_to_fragment()` |

**Returns:** `list[str]` — Sorted unique lowercase tags, empty if the asset has none.

---

#### set_user_tags_for_asset(asset_subdir, fragment, tags)

Set the custom user tags for one asset, write `user_tags.json` back to disk, and update the cached asset list entry in place so that the change shows in the UI without a rescan. Passing an empty value removes the asset's key from the store rather than leaving it as an empty list.

`_ALL_TAGS_CACHE` is dropped, so a newly added tag becomes filterable immediately.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `asset_subdir` | `str` | — | The asset subdirectory, for example `clothes` |
| `fragment` | `str` | — | The asset's fragment, as produced by `path_to_fragment()` |
| `tags` | `list[str] \| str` | — | The tags to store, as a comma-separated string or an iterable. Empty removes the entry |

**Returns:** `list[str]` — The normalised tags as stored.

---

#### invalidate_tag_caches()

Empty the tag caches, so that they are recomputed on the next request. This drops the loaded user tags (`_USER_TAGS`), which are then re-read from `user_tags.json`, and the combined list of all known tags (`_ALL_TAGS_CACHE`).

The cached asset lists themselves are **left untouched**, so file tags are not re-extracted and the asset lists are not rescanned. Use `update_all_asset_lists()` for that.

**Returns:** None

---

### Asset Pack Metadata

#### have_any_pack_meta_data()

Check if any asset pack metadata JSON files exist in the user's `packs` directory.

**Returns:** `bool` — `True` if at least one `.json` file exists in the packs directory.

---

#### check_if_modern_makehuman_system_assets_installed()

Check whether the MakeHuman system assets pack is installed and whether it includes the `brown.mhmat` eye material (which indicates a modern version of the pack).

**Returns:** `tuple[bool, bool]` — `(system_assets_installed, brown_mhmat_installed)`.

---

#### invalidate_pack_metadata_cache()

Empty the cache of pack metadata, so that it is rescanned on the next request. Called by `update_all_asset_lists()`.

**Returns:** None

---

#### rescan_pack_metadata()

Reload all asset pack metadata from JSON files in the user's `packs` directory. This always performs a fresh scan, replacing any previously cached metadata.

**Returns:** None

Note that a scan which finds no packs at all still counts as having been scanned, so neither this method nor `get_pack_names()` will hit the file system again until `invalidate_pack_metadata_cache()` has been called.

---

#### get_pack_names()

Retrieve a sorted list of all available asset pack names. Triggers a rescan if metadata has not been loaded yet.

**Returns:** `list[str]` — Sorted list of pack names.

---

#### system_assets_pack_is_installed()

Check if the `makehuman_system_assets` pack is present in the list of installed packs.

**Returns:** `bool` — `True` if the system assets pack is installed.

---

#### get_asset_names_in_pack(pack_name)

Retrieve a sorted list of all asset names within a specified pack.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `pack_name` | `str` | — | The name of the pack to query |

**Returns:** `list[str]` — Sorted list of asset names.

---

#### get_asset_names_in_pack_pattern(pack_pattern)

Retrieve asset names from all packs whose names contain the given pattern (case-insensitive substring match).

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `pack_pattern` | `str` | — | Pattern to match against pack names |

**Returns:** `list[str]` — Sorted list of asset names from all matching packs.

---

### Custom Rig Discovery

#### get_custom_rigs(use_cache=True)

Scan the `rigs/` subdirectory of all user data roots for custom rig JSON files. A file is included only if its name (without the `.json` extension) consists entirely of alphanumeric characters and underscores (`[a-zA-Z0-9_]+`) and if the JSON contains an `"identifying_bones"` key. The system asset root is intentionally excluded from this scan.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `use_cache` | `bool` | `True` | If `True`, return the cached list when available instead of rescanning disk |

**Returns:** `list[dict[str, Any]]` — Each dict has keys `"name"` (str, bare filename without extension), `"path"` (str, absolute path to the JSON file), and `"identifying_bones"` (list of bone name strings).

---

#### invalidate_custom_rig_cache()

Clear the cached custom rig list so that the next call to `get_custom_rigs()` performs a fresh scan of disk. Should be called whenever a new custom rig is saved to the user library.

**Returns:** None

---

#### get_custom_rigs_enum_items()

Return the list of discovered custom rigs as Blender `EnumProperty` item tuples, suitable for use in a dynamic enum callback. If no custom rigs are found, returns a single placeholder entry.

**Returns:** `list[tuple[str, str, str]]` — List of `(identifier, label, description)` tuples. When no rigs exist, returns `[("NONE", "No custom rigs found", "")]`. Otherwise each entry is `(name, "Custom: " + name, "")`.

---

### Asset Pack Installation

#### check_asset_pack_zip(filename)

Check whether a file is a valid zip containing a MakeHuman asset pack. A valid pack has `packs/` at the
root of the archive. When it does not, the method tries to tell a fixable re-packaging mistake (a single
extra root directory, typically from Safari auto-unpacking an archive the user then re-zipped) from a zip
which is simply not an asset pack.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | The file to check |

**Returns:** `str | None` — `None` if the zip is a valid asset pack, otherwise a short code describing
what is wrong:

| Code | Meaning |
|------|---------|
| `"MH2"` | A MakeHuman 2 asset pack: a root-level `manifest.json` plus a root-level `assets/` directory. Converted by `convert_and_extract_mh2_asset_pack_zip()` |
| `"MACOS"` | One extra root directory, plus `__MACOSX` metadata. Fixable by `fix_and_extract_asset_pack_zip()` |
| `"STRUCTURE"` | One extra root directory, no `__MACOSX`. Also fixable |
| `"NO_PACKS"` | No `packs/` directory anywhere the method looks. Not an asset pack |
| `"INVALID_ZIP: <reason>"` | The file could not be read as a zip at all |

Note that the codes are returned, not raised, and that `None` is the success value — the sense is inverted
relative to a predicate, so test `is None` rather than truthiness.

`"MH2"` is the one code which is not a complaint. A MakeHuman 2 pack is a different valid format rather
than a mis-packaged MPFB one, and `install_asset_pack_zip()` converts it in every mode but `"INSTALL"`.
It is reported here because this method is the one place which knows what a zip holds, and because a
caller doing its own checking needs to tell it apart from a zip which is not an asset pack at all. The
`packs/` test still comes first, so a zip holding both `packs/` and a manifest is an MPFB pack.

---

#### fix_and_extract_asset_pack_zip(filename, target_dir)

Extract an asset pack zip into `target_dir`, stripping one extra root directory when the archive has one
and always stripping `__MACOSX` metadata. This is the repair path for the `"MACOS"` and `"STRUCTURE"` codes
returned by `check_asset_pack_zip()`.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to the zip file |
| `target_dir` | `str` | — | Destination directory, normally the user data dir |

**Returns:** `str | None` — `None` on success, otherwise an error code: `"FIX_FAILED"` when the archive
still does not yield a `packs/` directory after stripping one root level, or `"FIX_ERROR: <reason>"` when
extraction or copying raised. As with `check_asset_pack_zip()`, `None` means success.

Extraction goes via a temporary directory, which is removed again whether or not the method succeeds.
Existing directories in `target_dir` are merged into rather than replaced (`dirs_exist_ok=True`), so
installing a pack over an older copy of itself overwrites file by file.

---

#### is_mh2_asset_pack_zip(filename)

Check whether a zip is a MakeHuman 2 asset pack rather than an MPFB one. The signature is a root-level
`manifest.json` together with at least one entry below a root-level `assets/` directory, and no `packs/`
directory at all. The last condition matters: a zip carrying `packs/` is an MPFB pack whatever else it
holds.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to the zip file to examine |

**Returns:** `bool` — `True` when the zip looks like a MakeHuman 2 asset pack.

A file which cannot be opened as a zip is reported as `False` rather than raising. Deciding what to tell
the user about an unreadable file belongs to `check_asset_pack_zip()`, which has `"INVALID_ZIP"` for it.

---

#### mh2_pack_name_from_zip_filename(filename)

Derive the name a converted MakeHuman 2 pack is installed under from its zip's file name: the stem, made
safe for use as a file name. `hm08-Glasses_CC0.zip` becomes `hm08_glasses_cc0`.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to, or file name of, the MH2 pack zip |

**Returns:** `str` — a name safe to use as the stem of `packs/<name>.json`. Never empty: a zip whose name
holds no usable character at all falls back to `"mh2_asset_pack"`.

The file name is used because an MH2 manifest carries no pack-level metadata at all — its only top-level
key is `assets`. Stripping the shared `hm08-` prefix and `_CC0` suffix down to `glasses` was considered
and rejected: it would collide with the differently laid out `legacy-` pack of the same name, and the
`hm08_` prefix is what records that the pack came from MakeHuman 2.

---

#### find_pack_duplicated_by_mh2_zip(filename)

Find the installed pack, if any, which already provides every asset in an MH2 pack zip. The MH2 edition
of the system assets is a republished copy of what MPFB already ships as `makehuman_system_assets`, and
installing it leaves the library full of near-duplicate entries.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to the MH2 pack zip |

**Returns:** `str | None` — the name of an installed pack which provides every *installable* asset id in
the manifest, or `None` when there is no such pack, when the manifest cannot be read, or when it
describes no installable assets.

The test is **asset id overlap, not the file name**, so it survives the user renaming the zip and extends
to any future duplicate pack. It is also an exact discriminator on the published archive: all 85 ids in
`hm08-mh_system_CC0.zip` are in `makehuman_system_assets` with none unique to the MH2 edition, while
`hm08-Glasses_CC0`, `hm08-jewelery_pack_CC0` and `hm08-crude_kit_CC0` share nothing with it at all.

The verdict comes out of the manifest, so it is available **before** anything is extracted. That is the
point of reading it there: `hm08-mh_system_CC0.zip` is 405 MB, and a warning which arrives after that
extraction has finished is worth much less than one which arrives before it starts.

Only the assets the conversion would actually install are counted, which is the same filter
`_mh2_pack_json_from_manifest()` applies. An asset of a type MPFB has no destination for is dropped and
never reaches the generated pack json, so counting it would make a pack that duplicates an installed one
in full look like a partial overlap. That is not a corner case: `hm08-RP_Viking_set_CC0.zip` names ten
assets of which nine are installable and the tenth is a `models/` entry, and before this filter existed
a second copy of that pack under another name was not recognised as a duplicate at all.

A pack already installed under the name this zip would be installed under is not a duplicate of itself,
so reinstalling the same MH2 pack does not raise the warning.

---

#### convert_and_extract_mh2_asset_pack_zip(filename, target_dir)

Convert a MakeHuman 2 asset pack zip to the MPFB layout and install it into `target_dir`. This is the MH2
counterpart of `fix_and_extract_asset_pack_zip()`, and the same shape: extract to a temporary directory,
rearrange, copy into place.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to the MH2 pack zip |
| `target_dir` | `str` | — | Destination directory, normally the user data dir |

**Returns:** `tuple[str | None, list[str]]` — `(error_status, skipped_types)`. `error_status` is `None` on
success and otherwise:

| Code | Meaning |
|------|---------|
| `"MH2_BAD_MANIFEST"` | `manifest.json` is missing, is not JSON, is not an object, or has no `assets` list |
| `"MH2_UNSAFE_PATH"` | A zip entry name or a manifest `files` name would be written outside `target_dir` |
| `"MH2_NOTHING_USABLE"` | The pack holds no asset type MPFB has a destination for, so nothing was installed |
| `"MH2_ERROR: <reason>"` | Anything else which went wrong while converting |

`skipped_types` lists the `assets/<type>` directories left out because MPFB has no destination for them.
It is information rather than a failure: a Viking set which yields clothes, hair, eyes, eyebrows and
skins has succeeded even though its `models/` was dropped. It is filled in on `"MH2_NOTHING_USABLE"` too,
which is the case where *every* type was skipped.

Each `assets/<type>/...` subtree is extracted to `<target_dir>/<mapped type>/...` per
[`MH2_ASSET_TYPE_MAP`](#mh2_asset_type_map), and a `packs/<name>.json` is generated from `manifest.json`
so that the pack appears in MPFB's pack listing and its assets can be filtered by pack. The structure
below the type directory is preserved as it stands, which matters for more than tidiness: a target's
grouping directory becomes the section label in the model panel, and an asset's `materials/` directory is
where MPFB looks for its alternative materials.

`manifest.json`, `README` and the demo image at the zip's root are read but not installed. They describe
the pack rather than belonging to it, and MPFB has nowhere to put them.

The conversion is non-destructive: the source zip is only ever read, extraction goes via a temporary
directory which is removed on every exit path, and the generated pack json is written **last** and
atomically (to a `.partial` file which is then renamed), so a failure part way through cannot leave
behind a pack json which makes a pack that is not there look installed.

See [the MH2 asset pack format](../fileformats/mh2_asset_pack.md) for the layout, the manifest and the
full type mapping.

---

#### install_asset_pack_zip(filename, target_dir, check_zip_mode)

Install one asset pack zip into `target_dir`. This is the whole single-pack install step: it puts
`check_asset_pack_zip()`, `fix_and_extract_asset_pack_zip()` and
`convert_and_extract_mh2_asset_pack_zip()` together with a plain extraction, according to the check mode
the user has chosen in Library Settings. It is the method to call to install a pack; the ones above it
are the halves it is built from.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to the zip file to install |
| `target_dir` | `str` | — | Destination directory, normally `LocationService.get_user_data()` |
| `check_zip_mode` | `str` | — | `"BLOCK"`, `"FIX"` or `"INSTALL"` |

The three check modes are:

| Mode | Behaviour for a zip that does not look like an MPFB asset pack | Behaviour for a MakeHuman 2 pack |
|------|-----------|------|
| `"BLOCK"` | Refused, and nothing is extracted | Converted to the MPFB layout and installed |
| `"FIX"` | Repaired on the way in, if it can be | Converted to the MPFB layout and installed |
| `"INSTALL"` | Extracted as it is, whatever the check says | Extracted as it is, MH2 layout and all |

The MH2 check happens **before** the mode is looked at, which is why `"BLOCK"` converts rather than
refusing: an MH2 pack is a different valid format rather than a mis-packaged MPFB one, so refusing it in
the default mode would be wrong. `"INSTALL"` keeps meaning "extract this verbatim", so no conversion
happens there and no pack json is generated.

**Returns:** `tuple[bool, str | None, bool, AssetPackInstallDetails]` —
`(success, error_status, was_fixed, details)`. `error_status` is `None` on success, and otherwise one of:

| Code | Meaning |
|------|---------|
| `"MACOS"`, `"STRUCTURE"`, `"NO_PACKS"`, `"INVALID_ZIP: <reason>"` | From `check_asset_pack_zip()`, including `"INVALID_ZIP: File does not exist"` for a path that is not there |
| `"FIX_FAILED"`, `"FIX_ERROR: <reason>"` | From `fix_and_extract_asset_pack_zip()`, in `"FIX"` mode only |
| `"MH2_BAD_MANIFEST"`, `"MH2_UNSAFE_PATH"`, `"MH2_NOTHING_USABLE"`, `"MH2_ERROR: <reason>"` | From `convert_and_extract_mh2_asset_pack_zip()`, in `"BLOCK"` and `"FIX"` mode |
| `"EXTRACT_ERROR: <reason>"` | The zip opened but could not be extracted into `target_dir` |

`"MH2"` is never returned as an `error_status`: an MH2 pack is converted rather than refused.

`was_fixed` is `True` when the zip had to be repaired on the way in, which lets the caller tell the user
that the pack was installed but was not in the shape it should have been. A converted MH2 pack is **not**
reported as fixed — it was not broken.

`details` is an `AssetPackInstallDetails`, a `TypedDict` whose four keys are always present:

| Key | Type | Description |
|-----|------|-------------|
| `converted` | `bool` | `True` when the zip was an MH2 pack converted to the MPFB layout on the way in |
| `pack_name` | `str \| None` | The name the generated `packs/<name>.json` was written under, or `None` if none was generated |
| `skipped_types` | `list[str]` | The MH2 asset type directories left out, because MPFB has no destination for them |
| `duplicate_of` | `str \| None` | The installed pack which already provides every asset in this one, or `None` |

A plain MPFB pack gets the all-quiet values from the module-level `new_asset_pack_install_details()`:
not converted, no pack name, nothing skipped, duplicating nothing.

Three things it deliberately does **not** do, all of which belong to the caller:

- It does not call `update_all_asset_lists()`. Rescanning the asset roots is expensive and the result is
  the same for a whole batch, so the refresh is once per batch rather than once per pack.
- It does not report to the user or write to `ASSET_PACK_STATUS`. It returns a status code, and mapping
  codes to wording is the UI layer's job — see
  [`assetsettingspanel.py`](../ui/apply_assets/assetlibrary.md).
- It does not log on the caller's behalf at `WARN` or `ERROR`.

No exception escapes for a file that could be opened as a zip. `"EXTRACT_ERROR"` covers the cases a
`BadZipFile` check does not catch: an unwritable or full `target_dir` (`OSError`), a password-protected
zip (`RuntimeError` from `extractall()`) and an unsupported compression method (`NotImplementedError`).
Note in particular that `"EXTRACT_ERROR"` and `"FIX_ERROR"` are different things — an extraction that
failed in `"BLOCK"` or `"INSTALL"` mode never attempted a fix, so reporting it as a fix error would be
telling the user about something that never happened.

---

## Examples

### Discovering and Loading Assets

```python
from mpfb.services.assetservice import AssetService

# Get all available clothes assets (cached)
clothes = AssetService.get_asset_list("clothes", "mhclo")
for label, info in clothes.items():
    print(f"{label}: {info['full_path']}")

# Find the absolute path of a specific asset
jeans_path = AssetService.find_asset_absolute_path(
    "jeans/jeans.mhclo", asset_subdir="clothes"
)
```

### Finding Alternative Materials

```python
from mpfb.services.assetservice import AssetService

# Find alternative materials for a clothing item
alt_materials = AssetService.alternative_materials_for_asset(
    "jeans/jeans.mhclo", asset_subdir="clothes"
)
for mat_path in alt_materials:
    print(f"Alternative material: {mat_path}")
```

### Working with Asset Packs

```python
from mpfb.services.assetservice import AssetService
from mpfb.services.locationservice import LocationService

# Check if system assets are installed
if AssetService.system_assets_pack_is_installed():
    print("System assets are available")

# List all packs and their contents
for pack_name in AssetService.get_pack_names():
    assets = AssetService.get_asset_names_in_pack(pack_name)
    print(f"Pack '{pack_name}': {len(assets)} assets")

# Install several packs, refreshing the asset lists once at the end
target_dir = LocationService.get_user_data()
installed = 0
for zip_path in ["/tmp/pack_one.zip", "/tmp/pack_two.zip"]:
    success, status, was_fixed, details = AssetService.install_asset_pack_zip(zip_path, target_dir, "BLOCK")
    if success:
        installed = installed + 1
        if was_fixed:
            print(f"{zip_path} had to be repaired on the way in")
        if details["converted"]:
            print(f"{zip_path} was converted from the MakeHuman 2 layout as '{details['pack_name']}'")
            if details["skipped_types"]:
                print("  MPFB has no destination for: " + ", ".join(details["skipped_types"]))
            if details["duplicate_of"]:
                print(f"  every asset in it is already provided by '{details['duplicate_of']}'")
    else:
        print(f"{zip_path} could not be installed: {status}")

if installed:
    AssetService.update_all_asset_lists()
```

### Filtering Assets by Tag

```python
from .services import AssetService

# Offer the tags which can still narrow the current selection. get_tag_suggestions()
# is get_cooccurring_tags() minus the boilerplate tags from the preference
selected = ["male", "casual"]
suggestions = AssetService.get_tag_suggestions(selected)

# Apply the filter to a section
assets = AssetService.get_asset_list("clothes", "mhclo")
matching = {label: item for label, item in assets.items()
            if AssetService.asset_matches_tags(item, selected)}

# Add a user tag to one asset. The cached entry and the tag suggestions
# both update immediately; no rescan is needed
AssetService.set_user_tags_for_asset("clothes", "shoes01/shoes01.mhclo", "favorite, winter")

# Drop the tag caches, for example after editing user_tags.json by hand.
# Note that this does NOT rescan the asset libraries
AssetService.invalidate_tag_caches()
```

### Working with Custom Rigs

```python
from mpfb.services.assetservice import AssetService

# List all custom rigs available in user data
for rig in AssetService.get_custom_rigs():
    print(f"Custom rig: {rig['name']}, path: {rig['path']}")
    print(f"  Identifying bones: {rig['identifying_bones']}")

# Get enum items for use in a Blender EnumProperty callback
def rig_enum_items(self, context):
    return AssetService.get_custom_rigs_enum_items()

# Invalidate the cache after saving a new rig
AssetService.invalidate_custom_rig_cache()
```
