# MakeSkinMaterial

## Overview

`MakeSkinMaterial` extends [`MhMaterial`](mhmaterial.md) and bridges the MHMAT format with Blender's node-based material system for the **MakeSkin workflow**.

See the [MHMAT file format reference](../../fileformats/mhmat.md) and [Material settings](../../fileformats/material_settings.md) for related format documentation.

### Import direction (MHMAT → Blender)

`apply_node_tree` loads the `makeskin.json` node-tree template from the MPFB data directory, substitutes `$variable` placeholders with texture paths, colour values and the two scalar PBR values derived from the current MHMAT settings, and applies the resulting node tree to a Blender material using `NodeService`.

### Export direction (Blender → MHMAT)

`populate_from_object` reads texture nodes and Principled BSDF socket values from an existing Blender object's node tree, populating `_settings` so that `as_mhmat` (inherited from `MhMaterial`) can serialise them. `export_to_disk` then writes the MHMAT file and optionally copies all referenced textures into the target directory with normalised names.

> **Displacement map intensity is never exported.** The module-level `_NODE_SOCKET_VALUES` table reads the displacement node's `Scale` socket into the settings key `displacementmapIntensity`, with a lowercase *m*, while the MHMAT key in `MHMAT_KEYS` is `displacementMapIntensity`. `as_mhmat` only writes keys whose exact name is in `_settings`, so the value lands in an entry nothing reads and the real key stays at its `None` default — which `as_mhmat` then lists among the commented-out "would also have been valid" lines. The import direction is unaffected: `_template` reaches the key through `get_value`, which is case-insensitive.

## Source

`src/mpfb/entities/material/makeskinmaterial.py`

## Dependencies

| Dependency | Usage |
|------------|-------|
| `bpy` | Node tree access, image creation |
| `MhMaterial` | Base class |
| `MHMAT_KEYS` | Full key catalog for default values during `populate_from_object` |
| `LogService` | Logging via `LogService.get_logger("material.makeskinmaterial")` |
| `LocationService` | Locating the `makeskin.json` node-tree template and data directories |
| `NodeService` | Node tree application, node lookup, UV map node creation |
| `MaterialService` | Empty material creation |

## Public API

### `__init__(importer_presets=None)`

Initialise `MakeSkinMaterial` with optional importer preset values.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `importer_presets` | `dict[str, Any] \| None` | `None` | Preset dictionary from the importer UI; stored in `self.presets` |

**Returns:** `None`.

Unlike [`EnhancedSkinMaterial`](enhancedskinmaterial.md), this class never reads `self.presets`, so the `None` default is harmless here.

### Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `presets` | `dict[str, Any] \| None` | Whatever was handed to the constructor. Stored and not read |

Inherited from [`MhMaterial`](mhmaterial.md): `_settings`, `_shader_config`, `lit_sphere`, `shader_config`, `location`.

### Module-Level Types

| Name | Definition | What it is |
|------|------------|------------|
| `TemplateValues` | `dict[str, str]` | The substitution dict for `makeskin.json`. Every value is a string, because each one is spliced into the JSON source in place of a `"$key"` placeholder before the document is parsed — so a boolean is the text `"true"` or `"false"`, a colour is the text of a JSON array, a number is the text of a JSON number, and a file name carries its own quotes |
| `_SCALAR_KEYS` | `dict[str, float]` | The scalar MHMAT keys the template leaves as placeholders, each with the value to use when the material is silent about it: `metallic` 0.0 and `roughness` 0.7. Each default is the literal the template carried before the placeholder replaced it, which is also MHMAT's own default for that key, so a material which says nothing builds exactly the node tree it did before. `ior` is of the same family and is still a literal `1.45` in the template |

---

### `apply_node_tree(blender_material, template_values=None)`

Apply the `makeskin.json` node-tree template to a Blender material.

If `template_values` is `None`, the method builds the dict automatically by scanning `self._settings` for each texture type (diffuse, normal map, bump map, AO, roughness map, metallic map, etc.). Placeholders of the form `"$key"` in the JSON template are replaced with the computed values before the JSON is parsed.

`diffuseColor` and the `_SCALAR_KEYS` entries are filled in **outside** that branch, for any key the
caller's own dict does not already carry. That is deliberate:
`create_makeskin_template_material()` passes a `template_values` of its own holding only the
`has_<part>` flags and `<part>_filename` entries, and every placeholder in the template has to be
substituted or the JSON does not parse. The scalars are read with
[`get_numeric_value()`](mhmaterial.md) rather than `get_value()`, so that a material asking for
`roughness 0` gets 0 instead of the 0.7 default.

Where a `metallicmapTexture` or `roughnessmapTexture` is supplied, the template creates that texture
node and links it to the matching Principled BSDF socket. The scalar is still substituted, but a
linked socket's default value is not what renders.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `blender_material` | `bpy.types.Material` | — | The Blender material whose node tree will be replaced. Its `use_nodes` must already be set, since the node tree is read off it |
| `template_values` | `TemplateValues \| None` | `None` | Pre-built substitution dict; if `None`, built automatically from `self._settings` |

**Returns:** `None`.

**Raises:** `ValueError` if the JSON template cannot be parsed after variable substitution (indicates a malformed template value).

---

### `ensure_uvmap_node_for_texture_nodes(blender_object)`

Add a `ShaderNodeUVMap` node upstream of any texture node in the material that does not already have a UV input connected.

The new UV Map node is positioned 300 units to the left and 200 units below the texture node and linked to the object's first UV layer.

Only the thirteen node names built from the module's `_TEXTURE_NAMES` list are looked at, which is every image texture node the `makeskin.json` template creates. The object must have a material in its first slot and a UV layer on its mesh; neither is checked.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `blender_object` | `bpy.types.Object` | — | Object whose first material slot provides the node tree |

**Returns:** `None`.

---

### `populate_from_object(blender_object)`

Extract material settings from an existing Blender object's node tree and populate `self._settings`.

Scans all recognised texture node names to set file paths. Reads socket values from `Principled BSDF` (base colour, metallic, IOR, roughness) and from the `diffuseIntensity` mix node if present. Reads SSS radius from `Principled BSDF` and `sss_enable` from `MakeSkinObjectProperties`. Metadata and miscellaneous settings are read from `MakeSkinObjectProperties` on the object.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `blender_object` | `bpy.types.Object` | — | Object whose first material slot is the source |

**Returns:** `None`.

---

### `check_that_all_textures_are_saved(blender_object, mhmat_dir=None, mhmat_bn=None)`

Validate that every texture node in the material has a saved image on disk.

If a texture node has an unsaved image and both `mhmat_dir` and `mhmat_bn` are provided, the image is automatically saved to `<mhmat_dir>/<mhmat_bn>_<type>.png` and the corresponding `_settings` entry is updated.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `blender_object` | `bpy.types.Object` | — | Object whose first material slot is checked |
| `mhmat_dir` | `str \| None` | `None` | Target directory for auto-saving unsaved images |
| `mhmat_bn` | `str \| None` | `None` | Base name prefix for auto-saved images |

**Returns:** `str | None` — `None` if all textures are saved; otherwise a message describing the first problem found.

Scans the same thirteen node names as `ensure_uvmap_node_for_texture_nodes`.

---

### `export_to_disk(mhmat_path, normalize_textures=True)`

Write the material to disk as an MHMAT file, optionally normalising and copying all texture files.

When `normalize_textures=True`, each texture referenced in `_settings` is copied to the same directory as `mhmat_path` with a name derived from the MHMAT base name and texture type (e.g. `myshirt_diffuse.png`). The `_settings` entries are updated to the new basenames before serialisation.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `mhmat_path` | `str` | — | Full path of the output `.mhmat` file |
| `normalize_textures` | `bool` | `True` | If `True`, copy and rename textures alongside the MHMAT file |

**Returns:** `None`.

---

### `create_makeskin_template_material(blender_object, scene, name="MakeSkinMaterial")` *(static)*

Create a new Blender material from the MakeSkin template, driven by `MAKESKIN_PROPERTIES` scene settings.

Scene properties control which texture slots are included (`create_<type>` flags) and the image resolution for new texture images. New blank images are created and assigned to the appropriate texture nodes for each enabled slot.

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `blender_object` | `bpy.types.Object` | — | Object that will receive the new material |
| `scene` | `bpy.types.Scene` | — | Scene providing `MAKESKIN_PROPERTIES` configuration |
| `name` | `str` | `"MakeSkinMaterial"` | Name for the new Blender material |

**Returns:** `None`.

**Raises:** `ValueError` if `blender_object` or `scene` is `None`.

The second pass looks each enabled part's node up by `<part>Texture`, which is safe because the template was given the same `create_<part>` flags in the first pass. Four of the thirteen textures are keyed in `makeskin.json` under an abbreviated name — `aoTexture`, `emcTexture`, `emsTexture`, `subsTexture` — but each carries the full `<part>Texture` name in its own `name` entry, and `NodeService.update_node_with_settings_from_dict` applies that, so the node ends up under the name this method searches for.

---

## Examples

### Import: apply MHMAT to a Blender material

```python
import bpy
from mpfb.entities.material.makeskinmaterial import MakeSkinMaterial

mat = MakeSkinMaterial()
mat.populate_from_mhmat("/path/to/skin.mhmat")

blender_material = bpy.data.materials.new(name="SkinMaterial")
blender_material.use_nodes = True

mat.apply_node_tree(blender_material)
```

### Export: write a Blender material to an MHMAT file

```python
import bpy
from mpfb.entities.material.makeskinmaterial import MakeSkinMaterial

obj = bpy.context.active_object
mat = MakeSkinMaterial()
mat.populate_from_object(obj)

error = mat.check_that_all_textures_are_saved(
    obj,
    mhmat_dir="/path/to/output",
    mhmat_bn="myshirt"
)
if error:
    print("Problem:", error)
else:
    mat.export_to_disk("/path/to/output/myshirt.mhmat")
```
