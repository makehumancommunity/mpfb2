# HumanService

## Overview

HumanService is the highest-level orchestrator in MPFB's service layer. It coordinates the full lifecycle of a human character: creating the basemesh, applying macro and micro targets, adding rigs, equipping body-part and clothing assets, setting skin and eye materials, and serializing/deserializing the entire character definition to and from JSON or MHM files.

The **serialization** path collects information from a fully assembled character (targets, rig type, equipped assets, material settings, ink layers, alternative materials, and color adjustments) into a `human_info` dictionary that is written as JSON. The **deserialization** path reads that dictionary back and recreates the character from scratch, respecting override settings for rig, skin model, clothes material model, subdivision levels, and more. MHM files (MakeHuman's native save format) are also supported as an import source, with target and asset lines parsed and mapped to MPFB equivalents.

The service also manages a **preset system**: character definitions stored as `human.*.json` files in the user config directory can be listed, cached, and loaded. A **refit** operation allows the character to be updated after target changes by re-fitting all equipped clothes and re-positioning the rig.

Characters with **custom rigs** (user-defined rigs saved to the `rigs/` directory in user data) are fully supported: they can be added via `add_custom_rig()`, serialized with the `"custom.<name>"` identifier, and reloaded from a preset with a descriptive error message if the rig file is no longer available.

A finished character's rig can also be **replaced** after the fact with `change_rig()`, which removes the old rig together with the vertex groups that carried its weights and then re-rigs the character and every asset on it against the new rig, as if that rig had been chosen before the assets were equipped. All methods are static; the class should never be instantiated.

## Source

`src/mpfb/services/humanservice.py`

## Module-Level Types

`HumanService` declares one alias of its own, `ChangeRigReport`. The other shapes that cross its
signatures are declared elsewhere and imported, and the Type columns below use those names.

| Name | Declared in | Definition | Notes |
|------|-------------|------------|-------|
| `ChangeRigReport` | `services/humanservice.py` | `dict[str, Any]` | What `change_rig()` returns: what it did, or why it did nothing. An alias rather than a `TypedDict` to match the other service reports in MPFB, and because the calling operator renders it by looping over the list-valued keys rather than naming each one. The keys are listed under `change_rig()` below |
| `HumanInfo` | `src/mpfb/types.py` | `dict[str, Any]` | The character definition dictionary: what is written as `human.<name>.json`, read back, and what an MHM file is parsed into. An alias rather than a `TypedDict` because a preset written by an older MPFB carries only a subset of the keys, because the values arrive from `json.load()` as `Any`, and because the loading path writes `material_instances` and `name` into the dict it was handed |
| `DeserializationSettings` | `src/mpfb/types.py` | `dict[str, Any]` | The settings dict controlling how a `HumanInfo` is turned back into a character. An alias rather than a `TypedDict` because the mandatory key set differs between the three entry points — see `get_default_deserialization_settings()` and `deserialize_from_mhm()` below |
| `MacroInfo` | `services/targetservice.py` | `dict[str, Any]` | The macro phenotype dictionary, as stored under `human_info["phenotype"]` |
| `ColorAdjustment` | `services/materialservice.py` | `dict[str, Any]` | One socket-name to default-value mapping, as stored under `human_info["color_adjustments"][uuid]` |

`src/mpfb/types.py` is the shared-types module described in
`docs/type-checking.md`; it imports nothing from MPFB, so importing it cannot disturb the
deferred-import rule in `__init__.py`.

## Dependencies

| Dependency | Usage |
|------------|-------|
| `LogService` | Logging via `LogService.get_logger("services.humanservice")` |
| `ObjectService` | Basemesh loading, object discovery, parenting, deselection |
| `TargetService` | Macro/micro target loading, shape key management |
| `AssetService` | Locating asset files (clothes, skins, body parts) |
| `ClothesService` | Fitting clothes, delete groups, weight interpolation, rigging |
| `RigService` | Rig identification, weight loading, armature management, refitting |
| `NodeService` | Shader node queries and value manipulation |
| `MaterialService` | Material creation, deletion, identification, ink layers, color adjustment |
| `LocationService` | Resolving paths to config, data, and settings directories |
| `SystemService` | Checking for Rigify addon availability |
| `HumanObjectProperties` | Reading/writing human-specific custom properties (phenotype values, material source) |
| `GeneralObjectProperties` | Reading/writing general custom properties (asset source, UUID, scale factor) |
| `Mhclo` | MHCLO entity for loading clothes/body-part assets |
| `Rig` | Rig entity for creating armatures from JSON definitions |
| `MakeSkinMaterial` | MakeSkin material node tree generation |
| `MhMaterial` | MHMAT file parsing |
| `EnhancedSkinMaterial` | Enhanced skin material node tree generation |
| `PrimitiveProfiler` | Performance profiling |
| `ArmHelpers`, `LegHelpers`, `FingerHelpers`, `EyeHelpers` | Rebuilding rig helpers after `change_rig()` (imported at call time) |
| `RigHelpersProperties`, `SETUP_HELPERS_PROPERTIES` | Reading the helper type recorded on an armature and the current scene helper settings, to decide whether helpers can be rebuilt (imported at call time) |

## Public API

### Character Creation

#### create_human(mask_helpers=True, detailed_helpers=True, extra_vertex_groups=True, feet_on_ground=True, scale=0.1, macro_detail_dict=None)

Create a new human basemesh with the specified settings. Loads the basemesh via `ObjectService`, applies macro details (gender, age, weight, etc.) from the provided dictionary, optionally masks helper geometry, and positions the feet on the ground plane.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `mask_helpers` | `bool` | `True` | Add a MASK modifier to hide helper vertex groups |
| `detailed_helpers` | `bool` | `True` | Include detailed helper and joint vertex groups |
| `extra_vertex_groups` | `bool` | `True` | Include extra vertex groups (Mid, Right, Left, basemesh extras) |
| `feet_on_ground` | `bool` | `True` | Translate the mesh so the lowest point sits at Z=0 |
| `scale` | `float` | `0.1` | Scale factor for the basemesh (0.1 = decimeters) |
| `macro_detail_dict` | `MacroInfo \| None` | `None` | Macro detail settings; uses `TargetService.get_default_macro_info_dict()` if `None` |

**Returns:** `bpy.types.Object` — The created basemesh object.

---

#### add_builtin_rig(basemesh, rig_name, *, import_weights=True, operator=None)

Add a built-in rig to the basemesh. Supports both standard rigs and Rigify meta-rigs (names starting with `"rigify."`). The rig is loaded from a JSON definition file in the `data/rigs/` directory, fitted to the basemesh, and the basemesh is parented to the armature. Weights are loaded from a sidecar weight file if available.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `basemesh` | `bpy.types.Object` | — | The basemesh to attach the rig to |
| `rig_name` | `str` | — | Rig identifier (e.g., `"default"`, `"rigify.human_toes"`) |
| `import_weights` | `bool` | `True` | Whether to load bone weights from the weight file |
| `operator` | `bpy.types.Operator \| None` | `None` | Optional operator for error reporting via `operator.report` |

**Returns:** `bpy.types.Object | None` — The created armature object, or `None` if the rig file was not found.

**Raises:** `NotImplementedError` if a Rigify rig is requested but Rigify is not enabled. `IOError` if the rig file is missing and no operator is provided.

---

#### add_custom_rig(basemesh, rig_name, *, import_weights=True, operator=None)

Load a custom rig from user data and attach it to the given basemesh. The rig is looked up via `AssetService.get_custom_rigs()` using the short name (the part after `"custom."`). The rig JSON file is loaded and fitted to the basemesh, the basemesh is parented to the armature, rotation modes are normalized, and the armature is moved to the basemesh's original world location. If `import_weights` is `True`, the corresponding weights file (`weights.<name>.json` in the same directory as the rig JSON) is loaded if it exists.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `basemesh` | `bpy.types.Object` | — | The basemesh to attach the rig to |
| `rig_name` | `str` | — | Full rig name including prefix (e.g., `"custom.my_rig"`) |
| `import_weights` | `bool` | `True` | Whether to load weights and create an armature modifier |
| `operator` | `bpy.types.Operator \| None` | `None` | Optional operator for error/warning reporting via `operator.report` |

**Returns:** `bpy.types.Object | None` — The created armature object, or `None` if the custom rig was not found in user data.

**Raises:** `ValueError` if the rig is not found and no operator is provided (when an operator is provided, an `ERROR` report is issued and `None` is returned instead).

---

#### change_rig(blender_object, rig_name, *, import_weights=True, generate_rigify=True, meta_rig_action="hide", generated_rig_name="", operator=None)

Replace the rig of an existing character with another rig. The result is meant to be equivalent to having chosen the new rig before equipping the character's assets: the old rig and the vertex groups which carried its weights are removed, the new rig is fitted to the current shape of the base mesh, and every child mesh is rigged the same way it would have been at load time, including sub-rig import and custom weights.

The character is resolved from any object belonging to it, so the base mesh, the body proxy and the rig are all valid entry points. The target rig is spelled the way the rig panels spell it, so `"default"`, `"rigify.human"` or `"custom.my_rig"`, and the same three paths are used to build it: `add_builtin_rig()`, `add_builtin_rig()` with a Rigify meta rig, or `add_custom_rig()`.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `blender_object` | `bpy.types.Object \| None` | — | Any object of the character: the base mesh, the body proxy or the rig |
| `rig_name` | `str` | — | The target rig (e.g., `"default"`, `"rigify.human"`, `"custom.my_rig"`) |
| `import_weights` | `bool` | `True` | Keyword-only. Whether to load weights for the new rig |
| `generate_rigify` | `bool` | `True` | Keyword-only. For a Rigify target, whether to also generate the full rig in the same operation |
| `meta_rig_action` | `str` | `"hide"` | Keyword-only. What to do with the meta rig after generation: `"keep"`, `"hide"` or `"delete"` |
| `generated_rig_name` | `str` | `""` | Keyword-only. Name to give a generated Rigify rig. Empty means the name the old rig had, unless that was an un-generated meta rig |
| `operator` | `bpy.types.Operator \| None` | `None` | Keyword-only. Optional operator used to report failures as `ERROR` and partial results as `WARNING` |

**Returns:** `ChangeRigReport` — what was done, or why nothing was done. Check `"performed"` first.

| Key | Type | Description |
|-----|------|-------------|
| `performed` | `bool` | `True` exactly when the rig was replaced |
| `error` | `str \| None` | The reason nothing was done, or `None` |
| `new_rig` | `bpy.types.Object \| None` | The deforming armature the character ended up with |
| `removed_objects` | `list[str]` | Names of the armatures and widget objects that were deleted |
| `removed_vertex_groups` | `int` | How many rig-owned vertex groups were removed, across all meshes |
| `unresolved_assets` | `list[str]` | Child meshes whose MHCLO could not be found; these are left parented but unweighted |
| `reapplied_helpers` | `list[str]` | Helper property names that were rebuilt on the new rig |
| `dropped_helpers` | `list[str]` | Helper property names that could not be reproduced and were dropped |

**Raises:** nothing for anything it checks. Each checked failure becomes a report with `performed` set to `False` and `error` describing why, logged, and reported through `operator` when one was given — `ValueError`, `IOError` and `NotImplementedError` from the target-rig resolution included, which are caught and turned into a report rather than propagated. All preconditions — the object not belonging to a character, the character having no rig, an unknown rig name, a custom rig that is no longer in user data, a Rigify target with Rigify not enabled — are checked *before* anything is removed, so a target rig which cannot be built leaves the character untouched. The one case where a failure is reported *after* the old rig is gone is the new rig failing to be created anyway; the report then says so and tells the user to undo.

**What is preserved:** the character's world location, the rig object's name (except when the old rig was an un-generated Rigify meta rig, whose name would be misleading on anything else), every vertex group which does not belong to a rig (`body`, `helper-*`, `joint-*`, `HelperGeometry`, `JointCubes`, `Left`/`Mid`/`Right`, the extra base mesh groups and anything the user added), and the `Delete.*` mask modifiers backing equipped assets' delete groups.

**What is lost:** the pose, which is reset; hand-painted weights, which are discarded without confirmation because the rig-owned groups are removed wholesale and rebuilt from the new rig's weight files; and manual changes to the old armature, which is deleted. Child meshes without a resolvable MHCLO are skipped rather than weighted by proximity, and are named in `unresolved_assets`. Rig helpers are rebuilt only when both the old and the new rig type are `"default"` or `"default_no_toes"` **and** the helper type recorded on the old armature still equals the current scene setting; everything else is dropped and listed in `dropped_helpers`.

Rigify generation is the one part that is not reversible, exactly as in `mpfb.add_rigify_rig`. Changing *away* from a generated Rigify rig does clean up fully: the generated rig, its meta rig, every `WGT_` widget object and the `WGTS_` widget collection are removed, along with the `DEF-` vertex groups the generated rig left on the meshes.

---

### Asset Management

#### add_mhclo_asset(mhclo_file, basemesh, asset_type="Clothes", subdiv_levels=1, material_type="MAKESKIN", alternative_materials=None, color_adjustments=None, set_up_rigging=True, interpolate_weights=True, import_subrig=True, import_weights=True, *, operator=None)

Load an MHCLO asset (clothes, body part, proxy, etc.) and fully integrate it with the basemesh: import the mesh, assign materials, fit to the character, set up delete groups, configure rigging, and add a subdivision modifier. Material setup supports MAKESKIN, GAMEENGINE, and PROCEDURAL_EYES types, with optional alternative material and color adjustment overrides.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `mhclo_file` | `str` | — | Absolute path to the MHCLO file |
| `basemesh` | `bpy.types.Object` | — | The basemesh to equip the asset onto |
| `asset_type` | `str` | `"Clothes"` | Asset category (e.g., `"Clothes"`, `"Eyes"`, `"Hair"`, `"Proxymeshes"`) |
| `subdiv_levels` | `int` | `1` | Render subdivision levels; set to `0` to skip |
| `material_type` | `str` | `"MAKESKIN"` | Material type: `"MAKESKIN"`, `"GAMEENGINE"`, `"PROCEDURAL_EYES"`, or `"NONE"` |
| `alternative_materials` | `dict[str, str] \| None` | `None` | UUID-keyed dictionary of alternative material path fragments |
| `color_adjustments` | `dict[str, ColorAdjustment] \| None` | `None` | UUID-keyed dictionary of color adjustment settings |
| `set_up_rigging` | `bool` | `True` | Whether to rig the asset to the character's armature |
| `interpolate_weights` | `bool` | `True` | Whether to interpolate bone weights from basemesh |
| `import_subrig` | `bool` | `True` | Whether to import a custom sub-rig |
| `import_weights` | `bool` | `True` | Whether to load custom weight files |
| `operator` | `bpy.types.Operator \| None` | `None` | Keyword-only. Optional operator used to report a missing material file as a `WARNING` |

**Returns:** `bpy.types.Object` — The imported clothes/asset mesh object.

**Raises:** `IOError` if the mesh fails to import.

---

#### set_character_skin(mhmat_file, basemesh, bodyproxy=None, skin_type="ENHANCED_SSS", material_instances=True, slot_overrides=None, *, operator=None)

Set the skin material for a character. Supports multiple skin material types: MAKESKIN (simple node-based), GAMEENGINE (optimized for game export), LAYERED (multi-group v2 skin), and ENHANCED/ENHANCED_SSS (procedural skin with optional subsurface scattering). When `material_instances` is enabled for enhanced skins, separate material slots are created for different body zones with per-slot settings from the default or overridden configuration.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `mhmat_file` | `str \| None` | — | Absolute path to the MHMAT skin material file. `None` is only valid together with `skin_type="LAYERED"`, which then builds the material with no mhmat values; every other skin type reaches a loader which requires a path |
| `basemesh` | `bpy.types.Object` | — | The basemesh to apply the skin to |
| `bodyproxy` | `bpy.types.Object \| None` | `None` | Optional body proxy; auto-discovered if `None` |
| `skin_type` | `str` | `"ENHANCED_SSS"` | Skin material type: `"MAKESKIN"`, `"GAMEENGINE"`, `"LAYERED"`, `"ENHANCED"`, or `"ENHANCED_SSS"` |
| `material_instances` | `bool` | `True` | Create separate material slots per body zone |
| `slot_overrides` | `dict[str, dict[str, Any]] \| None` | `None` | Per-slot material settings keyed by zone name (e.g., `"body"`, `"face"`) |
| `operator` | `bpy.types.Operator \| None` | `None` | Keyword-only. Optional operator used to report a missing mhmat file as a `WARNING` |

**Returns:** `None`

A path which does not exist is handled rather than passed on: a warning is logged, the `operator` is
asked to report it if one was given, the argument is dropped, and the method returns without creating
anything unless `skin_type` is `"LAYERED"`. A `mhmat_file` of `None` does not go through that check, so
it reaches the per-type material builders directly.

---

#### unload_mhclo_asset(basemesh, asset)

Unload and remove an equipped MHCLO asset. Removes the associated delete-group MASK modifiers from the basemesh and proxy, deletes the sub-rig if one exists, and removes the asset object from the scene.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `basemesh` | `bpy.types.Object \| None` | — | The basemesh the asset belongs to. A `None` basemesh only means its delete-group modifier is not removed |
| `asset` | `bpy.types.Object \| None` | — | The asset object to remove. The method returns without doing anything for `None` |

**Returns:** `None`

---

#### get_asset_sources_of_equipped_mesh_assets(basemesh)

Retrieve the `asset_source` property values of all mesh assets currently equipped on the basemesh (clothes, body parts, proxies).

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `basemesh` | `bpy.types.Object \| None` | — | The basemesh to query |

**Returns:** `list[str]` — List of asset source path fragments, or an empty list for a `None` basemesh.

---

### Serialization

#### serialize_to_json_string(basemesh, save_clothes=False)

Serialize a fully assembled character to a JSON string. Collects phenotype (macro) details, rig type, body parts (eyes, hair, teeth, etc.), clothes, proxy, skin settings, eye material settings, ink layers, alternative materials, and color adjustments. Custom rigs are serialized using a `"custom.<name>"` identifier, including those which add bones to a standard rig and which `RigService.identify_rig()` reports as the standard rig.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `basemesh` | `bpy.types.Object \| None` | — | The basemesh of the character to serialize. `None` raises |
| `save_clothes` | `bool` | `False` | Accepted for compatibility and currently without effect: clothes are always included, whatever this is set to |

**Returns:** `str` — JSON string representation of the character.

**Raises:** `ValueError` if basemesh is `None`, is not an MPFB human project, or has an attached rig that cannot be identified (including rigs not in user data).

---

#### serialize_to_json_file(basemesh, filename, save_clothes=False)

Serialize a character to a JSON file. Calls `serialize_to_json_string` and writes the result to disk. Automatically refreshes the preset list after writing.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `basemesh` | `bpy.types.Object \| None` | — | The basemesh to serialize. `None` raises |
| `filename` | `str` | — | Output file path |
| `save_clothes` | `bool` | `False` | Forwarded to `serialize_to_json_string()`, which ignores it |

**Returns:** `None`

**Raises:** `ValueError` if filename is empty, or anything `serialize_to_json_string()` raises.

---

### Deserialization

#### deserialize_from_dict(human_info, deserialization_settings)

Reconstruct a full character from a `human_info` dictionary and deserialization settings. Creates the basemesh, loads targets, adds the rig, equips body parts and clothes, sets up the proxy, applies skin and eye materials, loads ink layers, and enables shape key edit mode. If the `"rig"` key starts with `"custom."`, the rig is loaded via `add_custom_rig()` instead of `add_builtin_rig()`. If the named custom rig is not available in user data, deserialization fails with a descriptive error message.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `human_info` | `HumanInfo` | — | Character definition dictionary (phenotype, rig, assets, materials, etc.). The method writes `material_instances` into the dict it is handed |
| `deserialization_settings` | `DeserializationSettings` | — | Settings controlling the deserialization process (see `get_default_deserialization_settings`). `mask_helpers`, `detailed_helpers`, `extra_vertex_groups`, `feet_on_ground`, `scale`, `subdiv_levels`, `load_clothes` and `material_instances` are read directly and must be present |

**Returns:** `bpy.types.Object` — The created basemesh object.

**Raises:** `ValueError` if a referenced custom rig is not found in user data, `NotImplementedError` if the preset names a Rigify rig but Rigify is not enabled, and `IOError` if a built-in rig's definition file is missing. The method also carries guards which would raise `ValueError` for a `None` or empty `human_info`, but both sit below a write to `human_info` and so cannot be reached: a `None` argument raises `TypeError` at that write instead, and an empty dict is no longer empty by the time it is tested.

---

#### deserialize_from_json_file(filename, deserialization_settings)

Load a character definition from a JSON file and deserialize it. The preset name is extracted from the filename pattern `human.<name>.json`.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to the JSON file. The base name must follow the `human.<name>.json` pattern the preset writer uses; one that does not raises `AttributeError` when the name is extracted |
| `deserialization_settings` | `DeserializationSettings` | — | Deserialization settings dictionary |

**Returns:** `bpy.types.Object` — The created basemesh object.

**Raises:** `IOError` if the file does not exist.

---

#### deserialize_from_mhm(filename, deserialization_settings)

Import a character from a MakeHuman Model (.mhm) file. Parses modifier lines (macro targets and micro targets), body-part references, clothes references, skeleton type, and skin material. Asset matching supports both UUID-based and filename-based lookups, with optional deep search for harder-to-find assets.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `filename` | `str` | — | Path to the MHM file |
| `deserialization_settings` | `DeserializationSettings` | — | Settings dictionary; must include `clothes_deep_search` and `bodypart_deep_search` booleans, which `get_default_deserialization_settings()` does not supply, in addition to everything `deserialize_from_dict()` reads |

**Returns:** `bpy.types.Object` — The created basemesh object.

**Raises:** `IOError` if the file does not exist.

---

#### get_default_deserialization_settings()

Return a dictionary with default values for all deserialization options.

**Returns:** `DeserializationSettings` — Default settings:

| Key | Default | Description |
|-----|---------|-------------|
| `mask_helpers` | `True` | Mask helper geometry |
| `detailed_helpers` | `True` | Include detailed helper groups |
| `extra_vertex_groups` | `True` | Include extra vertex groups |
| `feet_on_ground` | `True` | Place feet at Z=0 |
| `scale` | `0.1` | Basemesh scale factor |
| `subdiv_levels` | `1` | Subdivision render levels |
| `load_clothes` | `True` | Equip clothes from the preset |
| `override_skin_model` | `"PRESET"` | Skin material override (`"PRESET"` uses the saved value) |
| `override_rig` | `"PRESET"` | Rig override (`"PRESET"` uses the saved value, `"NONE"` skips rig) |
| `material_instances` | `"NEVER"` | Material instance mode for enhanced skins |

The dict does not carry `clothes_deep_search` or `bodypart_deep_search`, so it cannot be passed to
`deserialize_from_mhm()` unchanged; the MHM operator adds both before calling it.

---

### Presets

#### update_list_of_human_presets()

Scan the user config directory for files matching `human.*.json` and refresh the cached preset list.

**Returns:** `None`

---

#### get_list_of_human_presets(as_list_enum=True, use_cache=True)

Return the list of available human presets.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `as_list_enum` | `bool` | `True` | Return as Blender EnumProperty-compatible list of `(id, name, description)` tuples |
| `use_cache` | `bool` | `True` | Use the cached list if available |

**Returns:** `list[str] | list[tuple[str, str, str]]` — A list of `(id, name, description)` tuples if `as_list_enum` is `True`, otherwise a list of preset names. The second form is the cached list itself rather than a copy.

---

### Refitting

#### refit(blender_object, *, operator=None)

Refit a character after target changes. Finds the basemesh from the given object's relatives, re-fits all equipped clothes and proxy meshes via `ClothesService.fit_clothes_to_human`, and re-positions the rig and any sub-rigs.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `blender_object` | `bpy.types.Object \| None` | — | Any object belonging to the character (basemesh, rig, clothes, etc.) |
| `operator` | `bpy.types.Operator \| None` | `None` | Keyword-only. Optional operator used to report, as an `ERROR`, that the rig is a generated rigify rig with no meta rig in the scene |

**Returns:** `None`

**Raises:** `ValueError` if the basemesh cannot be found as a relative of the given object, which includes the case where `blender_object` is `None`. A generated rigify rig with no meta rig in the scene is caught rather than propagated: it is logged as a warning, reported as an `ERROR` if an `operator` was given, and the method returns without refitting the sub-rigs. Any other `ValueError` from `RigService.refit_existing_armature()` is re-raised.

---

## Examples

### Creating a Character from Scratch

```python
from mpfb.services.humanservice import HumanService
from mpfb.services.targetservice import TargetService

# Create a basemesh with default settings
basemesh = HumanService.create_human(scale=0.1, feet_on_ground=True)

# Customize macro details
macro = TargetService.get_default_macro_info_dict()
macro["gender"] = 1.0  # female
macro["age"] = 0.5
basemesh = HumanService.create_human(macro_detail_dict=macro)

# Add a built-in rig
rig = HumanService.add_builtin_rig(basemesh, "default")

# Add a custom rig from user data
rig = HumanService.add_custom_rig(basemesh, "custom.my_rig", import_weights=True)
```

### Changing the Rig of a Finished Character

```python
from mpfb.services.humanservice import HumanService

# Swap a finished, dressed character over to another rig. Any object of the
# character will do as the entry point: basemesh, body proxy or the rig itself.
report = HumanService.change_rig(basemesh, "game_engine")

if not report["performed"]:
    print("Nothing was changed: " + str(report["error"]))
else:
    print("Now rigged with " + report["new_rig"].name)
    print("Removed " + str(report["removed_vertex_groups"]) + " vertex groups")
    for asset_name in report["unresolved_assets"]:
        print("Left unweighted, no mhclo found: " + asset_name)
    for helper in report["dropped_helpers"]:
        print("Helper dropped, cannot be reproduced: " + helper)

# Change to rigify and generate the control rig in the same operation
report = HumanService.change_rig(
    basemesh, "rigify.human_toes",
    generate_rigify=True, meta_rig_action="hide"
)
```

### Equipping Assets

```python
from mpfb.services.humanservice import HumanService

# Add a clothing item
HumanService.add_mhclo_asset("/path/to/jeans.mhclo", basemesh)

# Add eyes with procedural material
HumanService.add_mhclo_asset(
    "/path/to/high-poly-eyes.mhclo", basemesh,
    asset_type="Eyes", material_type="PROCEDURAL_EYES"
)

# Set the skin material
HumanService.set_character_skin(
    "/path/to/young_caucasian_female.mhmat", basemesh,
    skin_type="ENHANCED_SSS", material_instances=True
)
```

### Serialization and Deserialization

```python
from mpfb.services.humanservice import HumanService

# Save a character to a preset file
HumanService.serialize_to_json_file(basemesh, "/path/to/human.my_character.json")

# Load a character from a preset
settings = HumanService.get_default_deserialization_settings()
settings["subdiv_levels"] = 2
basemesh = HumanService.deserialize_from_json_file(
    "/path/to/human.my_character.json", settings
)

# Import from a MakeHuman save file
settings["clothes_deep_search"] = False
settings["bodypart_deep_search"] = True
basemesh = HumanService.deserialize_from_mhm("/path/to/character.mhm", settings)
```

### Managing Equipped Assets

```python
from mpfb.services.humanservice import HumanService

# List all equipped asset sources
sources = HumanService.get_asset_sources_of_equipped_mesh_assets(basemesh)
for source in sources:
    print(f"Equipped: {source}")

# Unload an asset
HumanService.unload_mhclo_asset(basemesh, jeans_object)

# Refit all assets after changing targets
HumanService.refit(basemesh)
```
