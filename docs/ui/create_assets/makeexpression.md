# Create Assets — "MakeExpression"

**Source:** `src/mpfb/ui/create_assets/makeexpression/`

**Parent panel:** `MPFB_PT_Create_Panel` ("Create assets")

## Overview

MakeExpression is the authoring half of MPFB's facial expression system. It
presents the 52 ARKit face units as sliders grouped by facial region, applies
each slider live to the character as it is dragged, and saves the resulting
combination as a reusable expression asset — a JSON file in the format
documented in [expression.md](../../fileformats/expression.md).

The sliders do not store anything of their own. Each one drives the matching
`!ex-<name>` shape key on the base mesh through
`FaceService.set_expression()`, loading the face unit's `.target` file on demand
the first time a slider leaves zero. The character itself is therefore the
single source of truth while composing; the scene properties only mirror it so
that the UI has something to draw.

Everything in the panel depends on the **faceunits01 asset pack**, which carries
the 52 target files. When it is not installed, `draw()` replaces the whole panel
with the label "Faceunits01 asset pack is not installed." —
`FaceService.is_faceunits01_installed()` probes for the canonical `cheekPuff`
target and caches the answer for the session.

The counterpart to this panel is the "Expressions" library panel in Apply Assets
(`src/mpfb/ui/apply_assets/useexpression/`), which applies saved expressions to a
character. MakeExpression writes the files that panel reads; saving refreshes
its sliders. That panel is not yet documented.

## Panel

### MPFB_PT_MakeExpression_Panel ("MakeExpression")

| Attribute | Value |
|---|---|
| `bl_label` | "MakeExpression" |
| `bl_category` | `MODELCATEGORY` |
| `bl_parent_id` | `MPFB_PT_Create_Panel` |
| `bl_options` | `{'DEFAULT_CLOSED'}` |
| Base class | `Abstract_Panel` |
| Properties prefix | `"EX_"` |

The panel defines its own `poll()` rather than taking one from a strategy: it is
drawn when the active object has a base mesh amongst its nearest relatives, so
it is available from the base mesh, the body proxy, the rig or an equipped
asset.

`draw()` lays out, in order:

1. a **Refit** box — the `auto_refit` checkbox and a `mpfb.refit_human` button;
2. one box per facial region, in the order `FACEUNIT_REGIONS` declares them:
   **Brow** (5 sliders), **Eye** (14), **Cheek** (3), **Jaw** (4),
   **Mouth** (23), **Nose** (2) and **Tongue** (1) — 52 in total;
3. a **Save expression** box — the eight metadata properties, then the
   **Save expression to library** and **Reset all** buttons;
4. a **Load expression** box — the `available_expression` picker and the
   **Load expression** button.

## Operators

### MPFB_OT_Compose_Expression_Save_Operator

| Attribute | Value |
|---|---|
| `bl_idname` | `mpfb.compose_expression_save` |
| `bl_label` | "Save expression to library" |
| `bl_options` | `{'REGISTER'}` |
| Poll | `BASEMESH_AMONGST_RELATIVES` |

Reads all 52 sliders off the scene, builds the metadata dict from the eight
metadata properties, and hands both to `FaceService.save_expression()`, which
drops zero-valued entries, rounds the rest to four decimals and writes the JSON.
The file goes to `<user_data>/expressions/<name>.json`; the directory is created
if it does not exist. On success an `INFO` report names the absolute path, and
the Apply Assets expression sliders are refreshed so the new file shows up there
without a reload.

It refuses, as an `ERROR` report, an empty name, a name containing `/` or `\`,
a name that is `.` or `..`, an all-zero slider set, and an existing file when
`overwrite` is off. Note that the name is **not** validated beyond that, and
that the operator does not declare `'UNDO'` — it only writes a file, and changes
nothing in the scene.

### MPFB_OT_Compose_Expression_Load_Operator

| Attribute | Value |
|---|---|
| `bl_idname` | `mpfb.compose_expression_load` |
| `bl_label` | "Load expression" |
| `bl_options` | `{'REGISTER', 'UNDO'}` |
| Poll | `BASEMESH_AMONGST_RELATIVES` |

Loads the file selected in `available_expression`, clears the character's
current face units with `FaceService.clear_expression()`, applies the loaded
ones with `FaceService.set_expression()`, writes the values into the 52 sliders,
and fills the metadata fields from the file so the expression can be edited and
saved back.

A composer load is deliberately **transient**: it drives the live `!ex-*` shape
keys directly and does not touch the `mpfb_applied_expressions` stack or the
Apply Assets library sliders. Loading here is for editing an expression, not for
applying one to a finished character — that is what the Apply Assets panel is
for.

Reports an `ERROR` and returns `{'FINISHED'}` for no base mesh, no selection and
a path which is not a file; a parse failure is reported as an `ERROR` and
returns `{'CANCELLED'}`.

### MPFB_OT_Compose_Expression_Reset_Operator

| Attribute | Value |
|---|---|
| `bl_idname` | `mpfb.compose_expression_reset` |
| `bl_label` | "Reset all" |
| `bl_options` | `{'REGISTER', 'UNDO'}` |
| Poll | `BASEMESH_AMONGST_RELATIVES` |

Zeroes every `!ex-*` shape key on the base mesh via
`FaceService.clear_expression()` and then every slider via
`reset_slider_values()`. Modeling shape keys and visemes are not touched. The
metadata fields are left as they are, so the name and description survive a
reset of the composition itself.

> **The hand-written `poll()` methods on all three operators are dead code.**
> Each class defines a `poll()` classmethod in its body which also checks
> `FaceService.is_faceunits01_installed()`, but each is then decorated with
> `@pollstrategy(PollStrategy.BASEMESH_AMONGST_RELATIVES)`, and the decorator
> assigns `klass.poll` unconditionally — it runs after the class body, so it
> wins. Verified at runtime: `poll.__func__` on all three is
> `pollstrategy._strategy_basemesh_amongst_relatives`. The effective poll
> therefore does **not** test for the asset pack. This is invisible in the UI,
> because the panel's own `draw()` checks the pack and never draws the buttons
> without it, but `bpy.ops.mpfb.compose_expression_save()` called from a script
> polls true with the pack missing. The strategy is the right one; it is the
> extra check in the discarded methods that is lost.

## Properties

All properties are `SceneConfigSet` entries with the prefix `"EX_"`, so the
scene-level names are `MPFB_EX_<name>`.

### JSON-defined properties

| Property | Type | Default | Description |
|---|---|---|---|
| `auto_refit` | boolean | `false` | Refit attached assets to the new base mesh shape on every slider change. Off by default because a character with many assets becomes sluggish when every drag triggers a refit; the **Refit assets to basemesh** button in the same box does it once on demand. |
| `expression_name` | string | `""` | Filename to save the expression as, without a path or extension. |
| `description` | string | `""` | One- or two-sentence description, suitable for a tooltip. |
| `tags` | string | `""` | Comma-separated free-form tags for the asset library tag filter. Split into a JSON list on save, and joined back into a comma-separated string on load. |
| `author` | string | `""` | Asset author. |
| `copyright` | string | `""` | Copyright statement. |
| `license` | string | `"CC0"` | License identifier, e.g. `CC0` or `CC-BY-4.0`. |
| `homepage` | string | `""` | URL of the asset's homepage or source page. |
| `overwrite` | boolean | `false` | Allow saving over an existing file of the same name. |

> `expression_name`'s description says the name "will be lowercased and
> dash-separated when saved". It is not: both the operator and
> `FaceService.save_expression()` use the string as given, so
> `My Expression` is written as `My Expression.json`. The description describes
> an intended convention rather than the behaviour.

### Dynamic properties (defined in code)

| Property | Type | Description |
|---|---|---|
| `available_expression` | enum (dynamic) | The saved expression to load. Items come from `FaceService.list_available_expressions()`, which scans `<root>/expressions/*.json` across all four asset roots; the identifier is the absolute path and the label is the library-relative path without its extension. Where the same relative path exists in several roots, the highest-priority root wins, so a user expression shadows a system one of the same name. |
| 52 face unit sliders | float, 0.0–1.0 | One per entry in `ARKIT_FACEUNITS`, named after the bare ARKit face unit (`browInnerUp`, `jawOpen`, …), with the tooltip taken from `FACEUNIT_DESCRIPTIONS`. Each carries an update callback that applies the value to the character immediately. |

`available_expression` is registered in code rather than from its JSON file
because it needs an `items_callback`; the module reads every definition from
`properties/`, holds that one back, and re-adds it with the callback attached.
The 52 sliders have no JSON files at all — writing 52 near-identical ones would
be noise, so they are generated from `ARKIT_FACEUNITS` at import time.

## Module-level helpers

`makeexpression/__init__.py` exports three things besides the panel, all of
which exist to keep the sliders and the character in step:

| Name | Purpose |
|---|---|
| `MakeExpressionProperties` | The `SceneConfigSet` holding all of the above. |
| `reset_slider_values(scene)` | Set all 52 sliders to `0.0`. |
| `write_slider_values(scene, expression_dict)` | Write a `{face_unit: weight}` dict into the sliders, zeroing any face unit the dict does not mention. |

Both writers suppress the per-slider update callbacks while they run, through a
module-level `_SUPPRESS_UPDATE` flag reset in a `finally` block. Without it,
writing 52 values would fire 52 callbacks, each applying one face unit to the
character and — with `auto_refit` on — each triggering a full refit. The
callbacks are redundant in those two cases anyway, since both callers have
already put the character into the state the sliders are being written to
describe.

## Related

- [Expression file format](../../fileformats/expression.md) — the JSON this panel reads and writes
- [FaceService](../../services/faceservice.md) — `set_expression`, `clear_expression`, `save_expression`, `load_expression`, `list_available_expressions`, and the `ARKIT_FACEUNITS` / `FACEUNIT_REGIONS` / `FACEUNIT_DESCRIPTIONS` constants
- [TargetService](../../services/targetservice.md) — loads the face unit targets and owns the `!ex-` shape key naming
- [maketarget.md](maketarget.md) — authoring the `.target` morphs the face units are built from
- [Create Assets overview](index.md)
- [Meta classes](../meta.md) — `Abstract_Panel`, `MpfbOperator`, `pollstrategy`
