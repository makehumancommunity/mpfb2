# MakeHuman 2 asset pack

An asset pack published for [MakeHuman 2](https://github.com/Makehuman-2) rather than for MPFB. The
asset payload is largely the same as MPFB's — `.mhclo` and `.obj` files are byte-identical between the
two editions of the same asset — but the directory layout differs, so MPFB cannot extract such a zip as
it stands. It converts one to the MPFB layout on the way in instead.

The reference packs are the release assets of the
[CC0 asset repository](https://github.com/Makehuman-2/MH2_Asset_Repository_CCO/releases/tag/CC0), where
the files named `hm08-*` use this format.

## Layout

```
hm08-Glasses_CC0.zip
├── manifest.json
├── README
├── cc0glasses_demo.png
└── assets/
    └── clothes/
        ├── round_glasses_leopard/
        │   ├── roundglasses_leopard.mhclo
        │   ├── roundglasses_leopard.obj
        │   ├── roundglasses_leopard.mhmat
        │   ├── roundglasses_leopard.thumb
        │   ├── Glasses-leopard.png
        │   └── materials/
        │       ├── roundglasses_zebra.mhmat
        │       ├── roundglasses_zebra.thumb
        │       └── ...
        └── ...
```

Three things at the zip's root — `manifest.json`, a `README` and a demo image — describe the pack, and
everything else sits below `assets/<type>/<asset_id>/`.

Compare the MPFB layout, which has `packs/<pack_name>.json` at the root and the assets directly below it,
one directory per asset type:

```
glasses01.zip
├── packs/
│   └── glasses01.json
└── clothes/
    └── round_glasses_leopard/
        └── ...
```

So the conversion is a directory move plus a generated pack json. Nothing inside an asset file is
rewritten.

## manifest.json

The manifest's only top-level key is `assets`, a list of entries. There is **no pack-level metadata at
all** — no pack name, no version, no date.

```json
{
  "assets": [
    {
      "id": "round_glasses_leopard",
      "name": "Round Glasses - Leopard",
      "type": "clothes",
      "license": "CC0",
      "description": "This is a pair of round glasses with gradient tint lenses...",
      "author": "MargaretToigo",
      "files": [
        "assets/clothes/round_glasses_leopard/roundglasses_leopard.mhclo",
        "assets/clothes/round_glasses_leopard/roundglasses_leopard.thumb",
        "assets/clothes/round_glasses_leopard/materials/roundglasses_zebra.mhmat"
      ]
    }
  ]
}
```

| Key | Description |
|-----|-------------|
| `id` | The asset's identifier, which is also its directory name. Becomes the key in the generated pack json |
| `name` | Display name |
| `type` | The asset type **as the manifest claims it**. Unreliable — see below |
| `license` | Licence string, e.g. `CC0` |
| `description` | Free text |
| `author` | Author name |
| `files` | Every file belonging to the asset, as a path relative to the zip's root |

### The `type` field is unreliable; the directory is authoritative

The published packs disagree with themselves. `hm08-anatomically_correct_skins` says `skin` while
`hm08-mh_system` says `skins`; `hm08-mh_system_poses` says `animations` for assets sitting under
`assets/poses/`; `hm08-CC0_targets-fantasy` says `target`. The directory under `assets/` is always right,
so MPFB keys the conversion off it and reads the manifest only for the per-asset metadata.

## Type mapping

| MH2 `assets/<dir>` | MPFB destination | Note |
|---|---|---|
| `clothes` | `clothes` | identical |
| `eyebrows` | `eyebrows` | identical |
| `eyelashes` | `eyelashes` | identical |
| `eyes` | `eyes` | identical |
| `hair` | `hair` | identical |
| `skins` | `skins` | identical |
| `teeth` | `teeth` | identical |
| `tongue` | `tongue` | identical |
| `poses` | `poses` | `.bvh` plus `.thumb`, identical |
| `proxy` | `proxymeshes` | renamed |
| `target` | `targets` | renamed; the grouping subdirectory is preserved, because the model panel uses the containing directory's name as its section label, so `assets/target/body_shape_fantasy/*.target` becomes a "body shape fantasy" section |
| `expressions` | *skipped* | MH2 ships `.mhpose` keyed by MakeHuman bone-pose unit names (`JawDrop`, `NasolabialDeepener`); MPFB expressions are JSON keyed by ARKit face units (`jawOpen`). Translating between the two vocabularies needs a hand-built correspondence table, which is a separate effort rather than a file move |
| `models` | *skipped* | MH2 saved characters; MPFB presets are a different format |
| anything else | *skipped* | unrecognised |

The structure below the type directory is preserved as it stands. Besides the target grouping directory
above, this is what keeps an asset's `materials/` directory where MPFB looks for its alternative
materials.

A pack holding types MPFB cannot use installs the ones it can and names the skipped ones in its report.
A pack consisting *only* of unmappable types is a failure of its own, since nothing was installed.

## Generated pack json

A `packs/<pack_name>.json` is generated so that the pack appears in MPFB's pack listing and its assets
can be filtered by pack. `<pack_name>` is the sanitised zip file stem: `hm08-Glasses_CC0.zip` becomes
`hm08_glasses_cc0`. The manifest offers nothing better, and the `hm08_` prefix is what records that the
pack came from MakeHuman 2; stripping prefix and suffix down to `glasses` would collide with the
differently laid out `legacy-` pack of the same name.

The file is a flat dict keyed by asset id, in the same shape as MPFB's own pack jsons:

| Pack json key | Filled from |
|---|---|
| *(the key)* | manifest `id` |
| `author` | manifest `author` |
| `license` | manifest `license` |
| `description` | manifest `description` |
| `type` | manifest `type`, falling back to the mapped MPFB type. The field is descriptive only; nothing in MPFB reads it, and MPFB's own packs are no more consistent in it (`skin` and `skins`, `proxy` and `proxymeshes` both occur). Where an asset is *installed* always comes from the directory |
| `thumbnail` | the `.thumb`, or failing that the image, among that asset's `files`. A file in the asset's own directory is preferred over one in a subdirectory, so an asset shipping a `materials/` directory full of per-material thumbs is still represented by its own |
| `created`, `changed` | a fixed date, since an MH2 manifest carries no dates. A fixed value rather than the install date, so that converting the same pack twice gives the same file |
| `category`, `original_author`, `original_source`, `source` | left empty — no MH2 equivalent |

Only assets whose type directory was actually installed are described, so the pack filter never offers an
asset which was skipped.

No MH2-origin marker is written into the file. The format is a flat dict keyed by asset name with nowhere
to put pack-level metadata, and the `hm08_` name prefix already records the provenance.

## Materials

`.mhmat` is the one payload file which differs systematically. MH2 writes the scalar PBR keys and a
`pbr` shader line:

```
metallicFactor 1.0
roughnessFactor 0.3
shader pbr
```

MPFB's canonical names are `metallic` and `roughness`, so `metallicFactor` and `roughnessFactor` are
[aliased](mhmat.md#key-aliases) to them. The file itself is not rewritten during conversion; the aliases
are applied when it is parsed. `shader` lines are not read by MPFB at all.

## What is not covered

The 44 files in the CC0 archive hold three layouts, and only `hm08-*` is this one:

- **`legacy-*`** (24 files) put asset directories at the zip's root, sometimes below a bare type
  directory, plus a `manifest.json`. These are not installable in MPFB either, for a different reason,
  and are not handled here: with no type directory the destination would have to come from the
  unreliable manifest `type` field or be guessed from file extensions, and `.mhclo` is used by clothes,
  hair and eyes alike.
- **`common-*`** (3 files) hold floors, skyboxes and litspheres, which are MakeHuman 2 viewport concepts
  with no MPFB equivalent.

## See also

- [`AssetService`](../services/assetservice.md) — `is_mh2_asset_pack_zip()`,
  `convert_and_extract_mh2_asset_pack_zip()`, `find_pack_duplicated_by_mh2_zip()` and the
  `MH2_ASSET_TYPE_MAP` constant
- [The asset library UI](../ui/apply_assets/assetlibrary.md) — the `mpfb.load_pack` operator, the
  `check_zip` setting and what the user is told after an install
- [MHMAT](mhmat.md) — the material format and its key aliases
