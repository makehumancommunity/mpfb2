# Rigging — "Change rig"

**Source:** `src/mpfb/ui/rigging/changerig/`

**Parent panel:** `MPFB_PT_Rig_Panel` ("Rigging")

## Overview

The "Change rig" panel replaces the rig on a character which already has one.
Where the "Standard rig", "Rigify rig" and "Custom rig" panels only apply to a
character that is not yet rigged, this panel is the other half of the workflow:
it undoes the old rigging and redoes it with a different rig, in one action.

The result is meant to be equivalent to having picked the new rig *before*
equipping the character's assets. The old armature and its sub-rigs are deleted,
the vertex groups which carried the old rig's weights are removed from the base
mesh and from every child mesh, the new rig is fitted to the character's current
shape, and each asset is re-rigged exactly as it would have been at load time —
sub-rig `.mpfbskel` import, interpolated weights and asset-specific weight files
included.

Some things cannot be carried over, and the panel says so in a box under the
button:

- **The pose is reset.** The character ends up on the new rig at rest.
- **Hand-painted weights are discarded.** The rig-owned vertex groups are
  removed wholesale and rebuilt from the new rig's weight files; there is no
  proximity transfer. Undo is the safety net.
- **Manual changes to the old rig are discarded**, since the old armature itself
  is deleted.
- **Rig helpers survive only when the new rig can reproduce them** — see
  [standardrig.md](standardrig.md) for what the helpers are. They are rebuilt
  only when both the old and the new rig are `default` or `default_no_toes`
  *and* the helper type recorded on the old armature still matches the current
  scene setting. Anything else is dropped with a warning.

Vertex groups that do not belong to the rig are kept: `body`, `helper-*`,
`joint-*`, `HelperGeometry`, `JointCubes`, `Left`/`Mid`/`Right`, the extra base
mesh groups, any `Delete.*` group backing a mask modifier, and any group the
user added themselves.

The panel is collapsed by default. Its draw content depends on the active
object:

- **No armature amongst the active object's nearest relatives** — a single label
  reading "The character has no rig yet.", pointing the user at the three "add
  rig" panels instead.
- **Otherwise** — the `target_rig` dropdown, the `change_import_weights`
  checkbox, the two rigify-only properties when the chosen target is a
  `rigify.` rig, the **Change rig** button, and the warning box.

## Panel

### MPFB_PT_Change_Rig_Panel ("Change rig")

| Attribute | Value |
|---|---|
| `bl_label` | "Change rig" |
| `bl_category` | `MODELCATEGORY` |
| `bl_parent_id` | `MPFB_PT_Rig_Panel` |
| `bl_options` | `{'DEFAULT_CLOSED'}` |
| Base class | `Abstract_Panel` |
| Properties prefix | `"CHR_"` |

## Operators

### MPFB_OT_ChangeRigOperator

| Attribute | Value |
|---|---|
| `bl_idname` | `mpfb.change_rig` |
| `bl_label` | "Change rig" |
| `bl_options` | `{'REGISTER', 'UNDO'}` |
| Poll | `BASEMESH_OR_BODY_PROXY_OR_SKELETON_ACTIVE` |

Resolves the character from whatever is active — base mesh, body proxy or rig —
and calls `HumanService.change_rig()` with the four panel properties. The
operator itself only checks the three things it can report more clearly than the
service can (no base mesh found, no rig to change, no target rig selected);
every other precondition, such as an unavailable custom rig or Rigify not being
enabled, is checked inside the service before anything is removed, and reported
through this operator. On success an `INFO` report names the rig that was
applied.

The whole operation happens inside one operator call, and the operator declares
`{'REGISTER', 'UNDO'}`, so blender pushes it as a single undo step. The
exception is rigify generation, which carries the same caveat as
`mpfb.add_rigify_rig`: generating a rigify rig is not cleanly undoable.

## Properties

### JSON-defined properties (prefix `"CHR_"`)

| Property | Type | Default | Description |
|---|---|---|---|
| `change_import_weights` | boolean | `True` | Also import weights for the new rig and set up the corresponding vertex groups. Without this the character is parented to the new rig but not deformed by it. |
| `change_auto_generate` | boolean | `True` | For a rigify target, also generate the full rigify rig in the same operation. Disable it to get only the meta rig and generate it yourself afterwards. Drawn only when the chosen target starts with `rigify.`. |
| `change_meta_rig_action` | enum | `"hide"` | What to do with the meta rig once the full rigify rig has been generated: `keep` (visible in the scene), `hide` (in the scene but hidden from viewport and renders, recommended, so Rigify's in-place re-generation keeps working) or `delete`. Drawn only when the chosen target starts with `rigify.`. |

### Dynamic properties (defined in code, prefix `"CHR_"`)

| Property | Type | Description |
|---|---|---|
| `target_rig` | enum (dynamic) | Which rig the character should be changed to. Built by `_populate_target_rigs()` every time the enum is drawn: the eight standard rigs first, then the two rigify meta rigs when `SystemService.check_for_rigify()` is true, then one `custom.<name>` entry per rig `AssetService.get_custom_rigs()` reports. |

`target_rig` is added in code rather than from a JSON file because its items
callback has to be a Python function. The identifiers it produces carry the
`"rigify."` and `"custom."` prefixes that `HumanService.change_rig()` expects,
which is why the standard and rigify entries are a deliberate copy of the lists
in the sibling panels rather than a read of their enums.

## Related

- [standardrig.md](standardrig.md) — adding a standard rig, and the rig helpers this panel may have to drop
- [rigifyrig.md](rigifyrig.md) — the rigify workflow, including standalone generation
- [customrig.md](customrig.md) — adding a custom rig from the user library
- [HumanService](../../services/humanservice.md) — `change_rig()`, which does the work
- [RigService](../../services/rigservice.md) — rig identification, weight fallbacks and rigify generation
