"""Build the MakeHuman 2 asset pack fixtures used by the asset service tests.

The fixtures are committed as zips beside this script, so that no test depends on downloading a
published pack. This script is how they are rebuilt: run it with any Python 3 and it rewrites every
mh2_*.zip in its own directory.

    python3 make_mh2_fixtures.py

Each fixture is deliberately tiny and hand built. The payload files hold just enough to be the
right kind of file; nothing in the conversion parses them.
"""

import base64, json, os, zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))

# A 1x1 transparent PNG, for the .thumb and image entries.
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    )

_MHCLO = "# Test clothes\nname TestShirt\nobj_file testshirt.obj\nmaterial testshirt.mhmat\nverts 0\n"
_OBJ = "# Test mesh\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
_MHMAT = "# Test material\nname TestShirt\nmetallicFactor 1.0\nroughnessFactor 0.3\nshader pbr\n"
_ALT_MHMAT = "# Test alternative material\nname TestShirtAlternative\ndiffuseColor 0.1 0.2 0.3\n"
_TARGET = "0 0.1 0.0 0.0\n1 0.0 0.1 0.0\n"
_BVH = "HIERARCHY\nROOT root\n{\n  OFFSET 0 0 0\n  CHANNELS 3 Xrotation Yrotation Zrotation\n  End Site\n  {\n    OFFSET 0 1 0\n  }\n}\nMOTION\nFrames: 1\nFrame Time: 0.04\n0 0 0\n"
_MHM = "version v1.2.0\nmodifier macrodetails/Gender 0.5\n"
_MHPOSE = '{"name": "Test expression", "unit_poses": {"JawDrop": 0.5}}\n'
_README = "This is a hand built MakeHuman 2 asset pack fixture. It is not a real asset pack.\n"


def _write(path, entries):
    """Write one fixture zip. entries is a list of (arcname, bytes or str)."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for arcname, payload in entries:
            if isinstance(payload, str):
                payload = payload.encode("utf-8")
            zip_file.writestr(arcname, payload)
    print("Wrote", os.path.basename(path))


def _manifest(assets):
    return json.dumps({"assets": assets}, indent=2)


def build_mh2_pack():
    """The main fixture: every mapped type the tests need, plus one which is skipped.

    Note that the manifest "type" disagrees with the directory on purpose for two of the assets:
    "skin" against assets/skins/ and "animations" against assets/poses/, which is exactly what the
    published packs do. The conversion has to key off the directory regardless.
    """
    clothes_dir = "assets/clothes/testshirt"
    entries = [
        ("manifest.json", _manifest([
            {
                "id": "testshirt",
                "name": "Test Shirt",
                "type": "clothes",
                "license": "CC0",
                "description": "A hand built test shirt.",
                "author": "testauthor",
                "files": [
                    clothes_dir + "/testshirt.mhclo",
                    clothes_dir + "/testshirt.obj",
                    clothes_dir + "/testshirt.mhmat",
                    clothes_dir + "/testshirt.png",
                    clothes_dir + "/testshirt.thumb",
                    clothes_dir + "/materials/alternative.mhmat",
                    clothes_dir + "/materials/alternative.thumb",
                    ],
                },
            {
                "id": "fantasy01",
                "name": "Fantasy 01",
                "type": "target",
                "license": "CC0",
                "description": "A hand built test target.",
                "author": "testauthor",
                "files": ["assets/target/body_shape_fantasy/fantasy01.target"],
                },
            {
                "id": "testskin",
                "name": "Test Skin",
                "type": "skin",
                "license": "CC-BY",
                "description": "A hand built test skin, whose manifest type disagrees with its directory.",
                "author": "skinauthor",
                "files": [
                    "assets/skins/testskin/testskin.mhmat",
                    "assets/skins/testskin/testskin.thumb",
                    ],
                },
            {
                "id": "testpose",
                "name": "Test Pose",
                "type": "animations",
                "license": "CC0",
                "description": "A hand built test pose, whose manifest type disagrees with its directory.",
                "author": "poseauthor",
                "files": [
                    "assets/poses/testpose/testpose.bvh",
                    "assets/poses/testpose/testpose.thumb",
                    ],
                },
            {
                "id": "testmodel",
                "name": "Test Model",
                "type": "models",
                "license": "CC0",
                "description": "A saved MakeHuman 2 character, which MPFB has no destination for.",
                "author": "modelauthor",
                "files": ["assets/models/testmodel/testmodel.mhm"],
                },
            ])),
        ("README", _README),
        ("testpack_demo.png", _PNG),
        (clothes_dir + "/testshirt.mhclo", _MHCLO),
        (clothes_dir + "/testshirt.obj", _OBJ),
        (clothes_dir + "/testshirt.mhmat", _MHMAT),
        (clothes_dir + "/testshirt.png", _PNG),
        (clothes_dir + "/testshirt.thumb", _PNG),
        (clothes_dir + "/materials/alternative.mhmat", _ALT_MHMAT),
        (clothes_dir + "/materials/alternative.thumb", _PNG),
        ("assets/target/body_shape_fantasy/fantasy01.target", _TARGET),
        ("assets/skins/testskin/testskin.mhmat", _MHMAT),
        ("assets/skins/testskin/testskin.thumb", _PNG),
        ("assets/poses/testpose/testpose.bvh", _BVH),
        ("assets/poses/testpose/testpose.thumb", _PNG),
        ("assets/models/testmodel/testmodel.mhm", _MHM),
        ]
    _write(os.path.join(_HERE, "mh2_pack.zip"), entries)


def build_mh2_unmappable():
    """A pack holding only types MPFB has no destination for, so nothing can be installed."""
    entries = [
        ("manifest.json", _manifest([
            {
                "id": "testexpression",
                "name": "Test Expression",
                "type": "expressions",
                "license": "CC0",
                "description": "An MH2 expression, keyed by bone pose units rather than ARKit face units.",
                "author": "testauthor",
                "files": ["assets/expressions/testexpression/testexpression.mhpose"],
                },
            {
                "id": "testmodel",
                "name": "Test Model",
                "type": "models",
                "license": "CC0",
                "description": "A saved MakeHuman 2 character.",
                "author": "testauthor",
                "files": ["assets/models/testmodel/testmodel.mhm"],
                },
            ])),
        ("README", _README),
        ("assets/expressions/testexpression/testexpression.mhpose", _MHPOSE),
        ("assets/models/testmodel/testmodel.mhm", _MHM),
        ]
    _write(os.path.join(_HERE, "mh2_unmappable.zip"), entries)


def build_mh2_bad_manifest():
    """An otherwise valid MH2 pack whose manifest.json is not JSON at all."""
    entries = [
        ("manifest.json", "{ this is not json, it is a truncated file"),
        ("README", _README),
        ("assets/clothes/testshirt/testshirt.mhclo", _MHCLO),
        ("assets/clothes/testshirt/testshirt.obj", _OBJ),
        ]
    _write(os.path.join(_HERE, "mh2_bad_manifest.zip"), entries)


def build_mh2_traversal():
    """An MH2 pack with an entry name which would be written outside the target directory."""
    entries = [
        ("manifest.json", _manifest([
            {
                "id": "testshirt",
                "name": "Test Shirt",
                "type": "clothes",
                "license": "CC0",
                "description": "A hand built test shirt.",
                "author": "testauthor",
                "files": ["assets/clothes/testshirt/testshirt.mhclo"],
                },
            ])),
        ("assets/clothes/testshirt/testshirt.mhclo", _MHCLO),
        ("assets/clothes/../../escaped.mhclo", _MHCLO),
        ]
    _write(os.path.join(_HERE, "mh2_traversal.zip"), entries)


def build_mh2_duplicate():
    """An MH2 pack whose every asset id is already provided by makehuman_system_assets."""
    entries = [
        ("manifest.json", _manifest([
            {
                "id": "afro01",
                "name": "Afro 01",
                "type": "hair",
                "license": "CC0",
                "description": "The MakeHuman 2 edition of a system asset.",
                "author": "makehuman_system",
                "files": [
                    "assets/hair/afro01/afro01.mhclo",
                    "assets/hair/afro01/afro01.thumb",
                    ],
                },
            {
                "id": "eyebrow001",
                "name": "Eyebrow 001",
                "type": "eyebrows",
                "license": "CC0",
                "description": "The MakeHuman 2 edition of a system asset.",
                "author": "makehuman_system",
                "files": ["assets/eyebrows/eyebrow001/eyebrow001.mhclo"],
                },
            ])),
        ("assets/hair/afro01/afro01.mhclo", _MHCLO),
        ("assets/hair/afro01/afro01.thumb", _PNG),
        ("assets/eyebrows/eyebrow001/eyebrow001.mhclo", _MHCLO),
        ]
    _write(os.path.join(_HERE, "mh2_duplicate.zip"), entries)


def build_mh2_partial_duplicate():
    """An MH2 pack sharing one asset id with an installed pack, and holding one of its own."""
    entries = [
        ("manifest.json", _manifest([
            {
                "id": "afro01",
                "name": "Afro 01",
                "type": "hair",
                "license": "CC0",
                "description": "The MakeHuman 2 edition of a system asset.",
                "author": "makehuman_system",
                "files": ["assets/hair/afro01/afro01.mhclo"],
                },
            {
                "id": "no_installed_pack_holds_this_asset",
                "name": "Unique Asset",
                "type": "hair",
                "license": "CC0",
                "description": "An asset which no installed pack provides.",
                "author": "testauthor",
                "files": ["assets/hair/no_installed_pack_holds_this_asset/unique.mhclo"],
                },
            ])),
        ("assets/hair/afro01/afro01.mhclo", _MHCLO),
        ("assets/hair/no_installed_pack_holds_this_asset/unique.mhclo", _MHCLO),
        ]
    _write(os.path.join(_HERE, "mh2_partial_duplicate.zip"), entries)


def build_mh2_duplicate_with_skipped():
    """A duplicating MH2 pack which also ships an asset of a type MPFB cannot use.

    This is the shape every published MH2 pack that duplicates a system pack actually has: the
    assets MPFB can use are all provided by an installed pack, and alongside them sits a models/
    entry which the conversion drops. The dropped asset must not stop the duplication warning,
    since it never reaches the generated pack json either.
    """
    entries = [
        ("manifest.json", _manifest([
            {
                "id": "afro01",
                "name": "Afro 01",
                "type": "hair",
                "license": "CC0",
                "description": "The MakeHuman 2 edition of a system asset.",
                "author": "makehuman_system",
                "files": ["assets/hair/afro01/afro01.mhclo"],
                },
            {
                "id": "eyebrow001",
                "name": "Eyebrow 001",
                "type": "eyebrows",
                "license": "CC0",
                "description": "The MakeHuman 2 edition of a system asset.",
                "author": "makehuman_system",
                "files": ["assets/eyebrows/eyebrow001/eyebrow001.mhclo"],
                },
            {
                "id": "a_saved_model_mpfb_cannot_read",
                "name": "Saved Model",
                "type": "models",
                "license": "CC0",
                "description": "A saved MakeHuman 2 model, in a format MPFB does not share.",
                "author": "makehuman_system",
                "files": ["assets/models/a_saved_model/a_saved_model.mhm"],
                },
            ])),
        ("assets/hair/afro01/afro01.mhclo", _MHCLO),
        ("assets/eyebrows/eyebrow001/eyebrow001.mhclo", _MHCLO),
        ("assets/models/a_saved_model/a_saved_model.mhm", "# a saved model\n"),
        ]
    _write(os.path.join(_HERE, "mh2_duplicate_with_skipped.zip"), entries)


if __name__ == "__main__":
    build_mh2_pack()
    build_mh2_unmappable()
    build_mh2_bad_manifest()
    build_mh2_traversal()
    build_mh2_duplicate()
    build_mh2_partial_duplicate()
    build_mh2_duplicate_with_skipped()
