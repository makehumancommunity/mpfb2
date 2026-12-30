# Operations — "Vertex groups"

**Source:** `src/mpfb/ui/operations/vertexgroupops/`

**Parent panel:** `MPFB_PT_Operations_Panel` ("Operations")

## Overview

The "Vertex groups" panel saves a vertex group of the active mesh to a file, and recreates a saved
group on the same kind of mesh later — in the same .blend or another one. It exists because
selecting an area by hand takes several steps and there was previously no way to reuse the result
on another character short of pasting a script into the script editor. The case which prompted it
was a face-only group used to limit a Shrinkwrap modifier
([issue #495](https://github.com/makehumancommunity/mpfb2/issues/495),
[issue #497](https://github.com/makehumancommunity/mpfb2/issues/497)).

Only the *membership* of a group is stored: a bare array of vertex indices, with no weights and no
metadata. See [the file format](../../fileformats/vertex_group.md), which is deliberately not the
richer [weights format](../../fileformats/weights.md) used for rigs.

The panel acts on the active object and is only shown when that object is a mesh. Both saving and
loading work from edit mode as well as object mode, since the selection which produced the group
is usually made in edit mode; the object is left in whatever mode it started in.

## Storage layout

Files live under `LocationService.get_user_config()`, in a `vertex_groups` directory with one
subdirectory per kind of object:

| Active object | Subdirectory |
|---|---|
| Basemesh | `vertex_groups/hm08/` |
| Any other mesh with a uuid | `vertex_groups/<uuid of the object>/` |
| Any other mesh without a uuid | None — the panel refuses to act |

The file name, without `.json`, is the name typed in the panel, and is also the name the group gets
when it is loaded.

`hm08` is a module level constant (`vertexgroupio.BASEMESH_DIR_NAME`) rather than a generic
`basemesh`, so that an alternative basemesh can get a directory of its own without a migration.
[Issue #475](https://github.com/makehumancommunity/mpfb2/issues/475) (the basemesh abstraction
layer) is what should replace the constant with a lookup: as of today nothing in MPFB can report
which basemesh an object is, and the string only exists in hardcoded file names such as
`hm08_config.json` and `hm08.mirror`.

### Meshes without a uuid

A mesh which is not a basemesh and has no uuid cannot be saved from, because there is no directory
to save into. The panel says so in place of its controls, and the operators report an error naming
the **Generate UUID** button on the [MakeClothes panel](../create_assets/makeclothes.md). Nothing
is written to the object and no uuid is invented here.

Clothes, body parts and proxies loaded from the asset library already carry a uuid from their
`.mhclo`, so this only affects hand made meshes and assets still being authored.

## Which groups the save dropdown offers

A basemesh with the default rig carries around 307 vertex groups which MPFB itself put there, none
of them worth saving. The dropdown therefore excludes three sources, each read from data rather
than from a hardcoded list:

| Source | What it excludes | Read from |
|---|---|---|
| Basemesh metadata | `body`, `HelperGeometry`, `JointCubes` and the `Mid*`, `Left*` and `Right*` joint groups — 144 in all | the keys of `ObjectService.get_base_mesh_vertex_group_definition()`, which already merges in `BASEMESH_EXTRA_GROUPS` |
| Rig weights | every group named after a bone of the character's armature — 163 for the default rig, more for rigify | the `Skeleton` among the object's nearest relatives, then its `data.bones` |
| Asset extra groups | the extra groups a fitted asset gets from MPFB's own data | `ALL_EXTRA_GROUPS[uuid]` |

The rig and asset filters apply to clothes, body parts and proxies as well as to the basemesh,
since those carry bone and extra groups too. The bone filter tests names against the armature
rather than against a list of known rigs, so it covers the standard rigs, rigify and custom rigs
alike, including bones added after the group was painted.

The **Show all groups** toggle turns the filter off. Without it, a user group which happens to be
named like a built-in could never be saved, since the filter would hide it from the only dropdown
which can reach it.

The set of basemesh metadata names is computed once and cached at module level.
`get_base_mesh_vertex_group_definition()` expands every range into a full index list (19158 indices
in all) and returns a fresh copy on each call, which is not something to do in an enum callback
that Blender runs on every panel redraw; only its keys are needed here.

The **load** dropdown needs no such filter. It lists files, and no built-in group was ever saved to
one.

## Panel

### MPFB_PT_Vertex_Group_Ops_Panel ("Vertex groups")

| Attribute | Value |
|---|---|
| `bl_label` | "Vertex groups" |
| `bl_category` | `OPERATIONSCATEGORY` |
| `bl_parent_id` | `MPFB_PT_Operations_Panel` |
| `bl_options` | `{'DEFAULT_CLOSED'}` |
| Base class | `Abstract_Panel` |
| Properties prefix | `"VGO_"` |
| Poll | active object is a mesh |

The panel draws two boxes:

- **Save group** — the `show_all_groups` toggle, the `available_groups` dropdown, the `name` field,
  and the **Save group** and **Overwrite selected** buttons.
- **Load group** — the `saved_groups` dropdown and the **Load group** button.

When the active mesh has no directory of its own, a "Mesh needs uuid" box replaces both.

## Operators

### MPFB_OT_Save_Vertex_Group_Operator

| Attribute | Value |
|---|---|
| `bl_idname` | `mpfb.save_vertex_group` |
| `bl_label` | "Save group" |
| `bl_options` | `{'REGISTER'}` |
| Poll | `ANY_MESH_OBJECT_ACTIVE` |

Writes the vertex indices of the group chosen in `available_groups` to `<name>.json` in the active
object's directory, creating the directory if needed. Names are validated as presets names are: an
empty name and a name containing spaces are both refused, as is a name containing a path separator.
An existing file of that name is refused, pointing at **Overwrite selected** instead.

A group whose members are not all at weight 1.0 is saved anyway — every index is written — with a
warning that the falloff was dropped, since weights are not part of the format. An empty group is
refused.

---

### MPFB_OT_Overwrite_Vertex_Group_Operator

| Attribute | Value |
|---|---|
| `bl_idname` | `mpfb.overwrite_vertex_group` |
| `bl_label` | "Overwrite selected" |
| `bl_options` | `{'REGISTER'}` |
| Poll | `ANY_MESH_OBJECT_ACTIVE` |

The same as **Save group**, except that the destination is the file selected in the load dropdown
rather than a new file named in the `name` field, and an existing file is the point rather than an
error. This mirrors the two-operator split of `savenewpresets.py` and `overwritepresets.py` in the
[presets panels](../presets/humanpresets.md).

---

### MPFB_OT_Load_Vertex_Group_Operator

| Attribute | Value |
|---|---|
| `bl_idname` | `mpfb.load_vertex_group` |
| `bl_label` | "Load group" |
| `bl_options` | `{'REGISTER', 'UNDO'}` |
| Poll | `ANY_MESH_OBJECT_ACTIVE` |

Creates the group named after the selected file on the active mesh, with every vertex at weight
1.0, through `MeshService.create_vertex_group(..., nuke_existing_group=True)`. An existing group of
that name is replaced outright: hand-painted membership is discarded without a prompt, as decided
for [issue #496](https://github.com/makehumancommunity/mpfb2/issues/496), and undo is the safety
net.

Indices beyond the end of the mesh are skipped and the number of them is reported; if no index
survives, nothing is created and an error says the group came from a different mesh. An unreadable
or malformed file, and a file with no index at all, give an error and change nothing.

#### Why a range check is enough

No vertex count is stored, so the file stays a bare array and a group is checked against the mesh
it is being loaded onto. For the basemesh that is enough. Its vertex list is a body prefix followed
by a helper tail: in `src/mpfb/data/mesh_metadata/basemesh_vertex_groups.json`, `body` is the
contiguous range 0–13379, while `HelperGeometry` and `JointCubes` together cover 13380–19157 with
no gaps. [Delete helpers](basemeshops.md) therefore truncates the tail and leaves every body vertex
at its original index. A group saved on a full basemesh loads correctly onto a stripped one, and if
the group did contain helper vertices, its indices exceed the stripped mesh's vertex count and the
range check catches them. A stored vertex count would add nothing for this case, and would not
catch an equal-count topology change in any event.

## Scene Properties

Properties are stored with the `VGO_` prefix on the scene.

| Property | Type | Default | Description |
|---|---|---|---|
| `name` | string | `""` | The file name to save a new group as, which is also the name the group gets when loaded |
| `show_all_groups` | boolean | `false` | Also offer the vertex groups MPFB itself created |
| `available_groups` | enum (dynamic) | — | Which vertex group of the active mesh to save |
| `saved_groups` | enum (dynamic) | — | Which saved group to load, or to overwrite |

The two enums are populated by callbacks in `vertexgroupopspanel.py`, in the manner of
[the eye settings panel](../presets/eyesettings.md). The lists they return are kept alive in a
module level cache, because Blender does not take ownership of the strings in the list an enum
items callback returns.

## Implementation notes

Most of the logic lives in `vertexgroupio.py` rather than in the panel, so that the operators do
not have to import the panel for anything but its scene properties:

- `get_object_directory_name()` / `get_object_directory()` / `get_file_path()` — path resolution.
- `get_vertex_groups_root()` — the storage root. Everything resolves it through the module globals
  at call time, which is what lets the tests redirect it away from the user's real config
  directory.
- `get_selectable_group_names()` and the three filters behind it.
- `collect_group_indices()`, `write_vertex_group_file()`, `read_vertex_group_file()`,
  `split_indices_by_range()`, `validate_name()`.
- `object_mode` — a context manager which leaves edit mode and returns to it afterwards. In edit
  mode the mesh data lags behind the edit mesh and `VertexGroup.add()` cannot be used at all, so
  the only workable approach is to leave edit mode first. Leaving it flushes the edit mesh back
  into the mesh data, which is what makes a group painted moments ago readable.

`operators/_savecommon.py` holds what the save and the overwrite operator share.

## Related

- [Operations index](index.md)
- [Vertex group file format](../../fileformats/vertex_group.md)
- [Vertex weights file format](../../fileformats/weights.md) — the richer rig weights format, which
  this one is not
- [Basemesh panel](basemeshops.md) — "Delete helpers", which the range check is designed around
- [MakeClothes panel](../create_assets/makeclothes.md) — where a mesh gets its uuid
- [UI Layer overview](../index.md)
- [Meta classes](../meta.md)
