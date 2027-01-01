import bpy, os, json, shutil
import pytest
from bpy.props import FloatProperty
from mathutils import Matrix
from pytest import approx
from .. import AssetService
from .. import ClothesService
from .. import FaceService
from .. import ObjectService
from .. import HumanService
from .. import MaterialService
from .. import LocationService
from .. import RigService
from .. import SystemService
from .. import TargetService
from .. import UiService
from .. import dynamic_import

HUMAN_PRESET_DICT = {
        "clothes": [
            "female_casualsuit01/female_casualsuit01.mhclo"
        ],
        "color_adjustments": {},
        "eyebrows": "eyebrow001/eyebrow001.mhclo",
        "eyelashes": "eyelashes01/eyelashes01.mhclo",
        "eyes": "high-poly/high-poly.mhclo",
        "eyes_material_settings": {},
        "eyes_material_type": "PROCEDURAL_EYES",
        "hair": "long01/long01.mhclo",
        "phenotype": {
            "age": 0.5,
            "cupsize": 0.550000011920929,
            "firmness": 0.550000011920929,
            "gender": 0.0,
            "height": 0.5,
            "muscle": 0.5,
            "proportions": 0.5,
            "race": {
                "african": 0.0,
                "asian": 0.0,
                "caucasian": 1.0
            },
            "weight": 0.5
        },
        "proxy": "",
        "rig": "default",
        "skin_material_settings": {},
        "skin_material_type": "ENHANCED_SSS",
        "skin_mhmat": "middleage_caucasian_female/middleage_caucasian_female.mhmat",
        "targets": [
            {
                "target": "head-age-decr",
                "value": 1.0
            }
        ],
        "teeth": "",
        "tongue": ""
    }


class _ReportRecorder:
    """Stands in for an operator, recording what would have been reported to the user."""

    def __init__(self):
        self.reports = []

    def report(self, reporttype, reportmessage):
        self.reports.append((next(iter(reporttype)), reportmessage))

    def warnings_containing(self, substring):
        return [msg for (rtype, msg) in self.reports if rtype == "WARNING" and substring in msg]


def _write_broken_mhclo(dest_dir):
    """Copy the socks fixture into dest_dir, with its material line pointed at a nonexistent file."""
    testdata = LocationService.get_mpfb_test("testdata")
    shutil.copy(os.path.join(testdata, "better_socks_low.obj"), str(dest_dir))
    with open(os.path.join(testdata, "better_socks_low.mhclo"), "r", encoding="utf8") as handle:
        content = handle.read()
    assert "material better_socks_low.mhmat" in content
    content = content.replace("material better_socks_low.mhmat", "material no_such_material.mhmat")
    broken = os.path.join(str(dest_dir), "broken_material.mhclo")
    with open(broken, "w", encoding="utf8") as handle:
        handle.write(content)
    return broken


def test_humanservice_exists():
    """HumanService"""
    assert HumanService is not None, "HumanService can be imported"


def test_create_human_defaults():
    """HumanService.create_human() -- defaults"""
    obj = HumanService.create_human()
    assert obj is not None
    assert getattr(obj, 'MPFB_GEN_object_type') == "Basemesh"
    assert getattr(obj, 'MPFB_GEN_scale_factor') == approx(0.1)
    ObjectService.delete_object(obj)


def test_add_mhclo_asset_without_rig():
    """HumanService.add_mhclo_asset() -- without rig"""
    testdata = LocationService.get_mpfb_test("testdata")
    mhclo_file = os.path.join(testdata, "better_socks_low.mhclo")
    assert os.path.exists(mhclo_file)
    basemesh = HumanService.create_human()
    assert basemesh is not None
    clothes = HumanService.add_mhclo_asset(mhclo_file, basemesh, set_up_rigging=False, interpolate_weights=False, import_subrig=False, import_weights=False)
    assert clothes is not None
    assert clothes.parent == basemesh
    ObjectService.delete_object(clothes)
    ObjectService.delete_object(basemesh)


def test_add_mhclo_asset_with_rig():
    """HumanService.add_mhclo_asset() -- with rig"""
    testdata = LocationService.get_mpfb_test("testdata")
    mhclo_file = os.path.join(testdata, "better_socks_low.mhclo")
    assert os.path.exists(mhclo_file)
    basemesh = HumanService.create_human()
    assert basemesh is not None
    rig = HumanService.add_builtin_rig(basemesh, "default")
    assert rig is not None
    clothes = HumanService.add_mhclo_asset(mhclo_file, basemesh, set_up_rigging=True, interpolate_weights=False, import_subrig=False, import_weights=True)
    assert clothes is not None
    assert clothes.parent == rig
    ObjectService.delete_object(clothes)
    ObjectService.delete_object(basemesh)
    ObjectService.delete_object(rig)


def test_add_mhclo_asset_with_missing_material(tmp_path):
    """HumanService.add_mhclo_asset() -- an asset whose mhmat is missing still loads"""
    mhclo_file = _write_broken_mhclo(tmp_path)
    basemesh = HumanService.create_human()
    assert basemesh is not None
    recorder = _ReportRecorder()
    # Before issue 420 was fixed, this raised FileNotFoundError
    clothes = HumanService.add_mhclo_asset(mhclo_file, basemesh, set_up_rigging=False, interpolate_weights=False,
                                           import_subrig=False, import_weights=False, operator=recorder)
    assert clothes is not None
    assert clothes.parent == basemesh
    # A missing material means no material at all, same as an mhclo without a material line
    assert not MaterialService.has_materials(clothes)
    assert recorder.warnings_containing("no_such_material.mhmat")
    ObjectService.delete_object(clothes)
    ObjectService.delete_object(basemesh)


def test_add_mhclo_asset_with_missing_material_without_operator(tmp_path):
    """HumanService.add_mhclo_asset() -- a missing mhmat is also survivable without an operator"""
    mhclo_file = _write_broken_mhclo(tmp_path)
    basemesh = HumanService.create_human()
    assert basemesh is not None
    clothes = HumanService.add_mhclo_asset(mhclo_file, basemesh, set_up_rigging=False, interpolate_weights=False,
                                           import_subrig=False, import_weights=False)
    assert clothes is not None
    ObjectService.delete_object(clothes)
    ObjectService.delete_object(basemesh)


def test_set_character_skin_with_missing_mhmat():
    """HumanService.set_character_skin() -- a missing mhmat is warned about rather than raising"""
    basemesh = HumanService.create_human()
    assert basemesh is not None
    recorder = _ReportRecorder()
    missing = os.path.join(LocationService.get_mpfb_test("testdata"), "no_such_skin.mhmat")
    assert not os.path.exists(missing)
    HumanService.set_character_skin(missing, basemesh, skin_type="MAKESKIN", operator=recorder)
    assert recorder.warnings_containing("no_such_skin.mhmat")
    ObjectService.delete_object(basemesh)


def test_set_character_skin_with_missing_mhmat_layered():
    """HumanService.set_character_skin() -- LAYERED skins are still built without an mhmat"""
    basemesh = HumanService.create_human()
    assert basemesh is not None
    recorder = _ReportRecorder()
    missing = os.path.join(LocationService.get_mpfb_test("testdata"), "no_such_skin.mhmat")
    assert not os.path.exists(missing)
    HumanService.set_character_skin(missing, basemesh, skin_type="LAYERED", operator=recorder)
    assert recorder.warnings_containing("no_such_skin.mhmat")
    # LAYERED does not need an mhmat, so the v2 skin should have been created anyway
    assert MaterialService.has_materials(basemesh)
    ObjectService.delete_object(basemesh)


def test_add_builtin_rig_standard():
    """HumanService.add_builtin_rig() -- standard rig"""
    basemesh = HumanService.create_human()
    assert basemesh is not None
    rig = HumanService.add_builtin_rig(basemesh, "default")
    assert rig is not None
    assert basemesh.parent == rig
    ObjectService.delete_object(basemesh)
    ObjectService.delete_object(rig)


def test_add_builtin_rig_without_detailed_helpers():
    """HumanService.add_builtin_rig() -- same bone positions with and without the joint vertex groups"""
    macros = TargetService.get_default_macro_info_dict()
    macros["age"] = 0.1
    bones = []
    for detailed_helpers in (True, False):
        basemesh = HumanService.create_human(detailed_helpers=detailed_helpers, macro_detail_dict=macros)
        rig = HumanService.add_builtin_rig(basemesh, "default")
        bones.append({bone.name: (bone.head_local.copy(), bone.tail_local.copy()) for bone in rig.data.bones})
        ObjectService.delete_object(rig)
        ObjectService.delete_object(basemesh)
    for name, (head, tail) in bones[0].items():
        assert (bones[1][name][0] - head).length < 1e-5, f"head of {name}"
        assert (bones[1][name][1] - tail).length < 1e-5, f"tail of {name}"


def test_serialize_v2_skin():
    """HumanService.serialize_to_json_string() -- v2 skin"""
    basemesh = HumanService.create_human()
    assert basemesh is not None
    human_info = HumanService._create_default_human_info_dict()
    assert human_info
    assert human_info["skin_material_type"] == "NONE"
    assert len(human_info["skin_material_settings"].keys()) == 0

    name = ObjectService.random_name()
    MaterialService.create_v2_skin_material(name, basemesh)

    HumanService._populate_human_info_with_skin_info(human_info, basemesh)

    assert human_info["skin_material_type"] == "LAYERED"
    assert len(human_info["skin_material_settings"].keys()) > 0
    assert "color" in human_info["skin_material_settings"]
    assert "DiffuseTextureStrength" in human_info["skin_material_settings"]["color"]

    ObjectService.delete_object(basemesh)


def test_deserialize_from_dict():
    """HumanService.deserialize_from_dict()"""
    name = ObjectService.random_name()

    human_info = HumanService._create_default_human_info_dict()
    human_info["name"] = name

    deser = HumanService.get_default_deserialization_settings()

    basemesh = HumanService.deserialize_from_dict(human_info, deser)
    assert basemesh
    assert basemesh.name == name + ".body"

    ObjectService.delete_object(basemesh)


def test_deserialize_from_mhm():
    """HumanService.deserialize_from_mhm()"""
    deser = HumanService.get_default_deserialization_settings()
    deser["clothes_deep_search"] = False
    deser["bodypart_deep_search"] = False

    testdata = LocationService.get_mpfb_test("testdata")
    mhm_file = os.path.join(testdata, "testchar.mhm")

    assert os.path.exists(mhm_file)

    basemesh = HumanService.deserialize_from_mhm(mhm_file, deser)
    assert basemesh
    assert basemesh.name == "testchar.body"

    ObjectService.delete_object(basemesh)


def test_serialize_to_json_string():
    """HumanService.serialize_to_json_string()"""
    obj = HumanService.create_human()
    assert obj is not None

    name = ObjectService.random_name()
    obj.name = name + ".body"

    jstr = HumanService.serialize_to_json_string(obj)
    assert jstr
    assert "eyebrows" in jstr

    ObjectService.delete_object(obj)


def test_preset_lists():
    """HumanService.get_list_of_human_presets"""
    HumanService.update_list_of_human_presets()  # Mostly to see it does not crash
    presets = HumanService.get_list_of_human_presets()
    assert presets is not None  # It is probably empty though


def test_serialization():
    """HumanService.deserialize_from_json_string()"""
    deserialization_settings = HumanService.get_default_deserialization_settings()
    basemesh = HumanService.deserialize_from_dict(HUMAN_PRESET_DICT, deserialization_settings)
    assert basemesh
    HumanService.refit(basemesh)
    serialization_json = HumanService.serialize_to_json_string(basemesh)
    serilized_dict = json.loads(serialization_json)
    assert serilized_dict["hair"] == HUMAN_PRESET_DICT["hair"]


def _fabricate_ex_shape_keys(basemesh, names):
    """Add ``!ex-<name>`` shape keys to a basemesh without geometric content.

    Mirrors the pattern used in ``faceservice_test._make_basemesh_with_fake_faceunits`` so
    these tests stay pack-independent.
    """
    if not basemesh.data.shape_keys or "Basis" not in basemesh.data.shape_keys.key_blocks:
        TargetService.create_shape_key(basemesh, "Basis", also_create_basis=False)
    for name in names:
        sk_name = TargetService.expression_name_to_shapekey_name(name)
        if sk_name not in basemesh.data.shape_keys.key_blocks:
            TargetService.create_shape_key(basemesh, sk_name, also_create_basis=False)
        basemesh.data.shape_keys.key_blocks[sk_name].value = 0.0


def test_serialize_excludes_ex_from_targets_and_emits_expressions_list():
    """!ex-* shape keys must be excluded from `targets` and listed under `expressions`."""
    basemesh = HumanService.create_human()
    try:
        _fabricate_ex_shape_keys(basemesh, ["jawOpen", "browInnerUp"])
        # Non-zero values to confirm get_target_stack would otherwise include them.
        basemesh.data.shape_keys.key_blocks["!ex-jawOpen"].value = 0.4
        basemesh.data.shape_keys.key_blocks["!ex-browInnerUp"].value = 0.6
        basemesh["mpfb_applied_expressions"] = json.dumps([
            {"asset": "surprise.json", "weight": 0.3},
            {"asset": "smile.json", "weight": 0.7},
        ])

        serialized = json.loads(HumanService.serialize_to_json_string(basemesh))
        assert "expressions" in serialized
        # Sorted by asset for deterministic output.
        assert [r["asset"] for r in serialized["expressions"]] == ["smile.json", "surprise.json"]
        assert serialized["expressions"][0]["weight"] == approx(0.7)
        assert serialized["expressions"][1]["weight"] == approx(0.3)

        # No !ex-* entries leak into the targets stack.
        for entry in serialized["targets"]:
            assert not entry["target"].startswith("!ex-"), entry
    finally:
        ObjectService.delete_object(basemesh)


def test_serialize_populate_with_empty_property_yields_empty_list():
    """A basemesh with no applied-expressions property serializes to an empty list."""
    basemesh = HumanService.create_human()
    try:
        # No property set.
        info = {}
        HumanService._populate_human_info_with_expression_info(info, basemesh)
        assert info["expressions"] == []
    finally:
        ObjectService.delete_object(basemesh)


def test_apply_expressions_from_human_info_no_pack_stores_verbatim(monkeypatch):
    """Without faceunits01 installed, the expressions list is stored on the basemesh but no
    shape-key values are written (and no crash)."""
    monkeypatch.setattr(FaceService, "is_faceunits01_installed", lambda force_recheck=False: False)

    basemesh = HumanService.create_human()
    try:
        human_info = {"expressions": [
            {"asset": "b.json", "weight": 0.4},
            {"asset": "a.json", "weight": 0.6},
        ]}
        HumanService._apply_expressions_from_human_info(human_info, basemesh)

        stored = json.loads(basemesh["mpfb_applied_expressions"])
        # Sorted by asset, weights preserved.
        assert [r["asset"] for r in stored] == ["a.json", "b.json"]
        assert stored[0]["weight"] == approx(0.6)
        # No !ex-* shape keys should have been created.
        if basemesh.data.shape_keys and basemesh.data.shape_keys.key_blocks:
            for block in basemesh.data.shape_keys.key_blocks:
                assert not block.name.startswith("!ex-"), block.name
    finally:
        ObjectService.delete_object(basemesh)


def test_apply_expressions_from_human_info_missing_key_is_noop():
    """A preset without an `expressions` key must load without error and not touch the basemesh."""
    basemesh = HumanService.create_human()
    try:
        HumanService._apply_expressions_from_human_info({}, basemesh)
        assert "mpfb_applied_expressions" not in basemesh
    finally:
        ObjectService.delete_object(basemesh)


def test_apply_expressions_from_human_info_with_pack_applies_aggregated(tmp_path, monkeypatch):
    """With faceunits01 stubbed installed and fabricated !ex-* keys present, the aggregated
    values are written via a single clear_expression + set_expression pass."""
    # Build a fake expressions root and write two files.
    expressions_dir = tmp_path / "user" / "expressions"
    os.makedirs(str(expressions_dir), exist_ok=True)

    def _write(name, face_units):
        with open(os.path.join(str(expressions_dir), name), "w", encoding="utf-8") as f:
            json.dump({
                "format_version": 1,
                "name": name,
                "face_units": face_units,
                "description": "",
                "tags": [],
                "author": "",
                "copyright": "",
                "license": "",
                "homepage": "",
            }, f)

    _write("smile.json", {"jawOpen": 0.4, "mouthSmileLeft": 0.6})
    _write("surprise.json", {"jawOpen": 0.3, "browInnerUp": 0.5})

    monkeypatch.setattr(AssetService, "get_available_data_roots", lambda: [str(tmp_path / "user")])
    monkeypatch.setattr(FaceService, "is_faceunits01_installed", lambda force_recheck=False: True)

    basemesh = HumanService.create_human()
    try:
        _fabricate_ex_shape_keys(basemesh, ["jawOpen", "mouthSmileLeft", "browInnerUp"])
        human_info = {"expressions": [
            {"asset": "smile.json", "weight": 1.0},
            {"asset": "surprise.json", "weight": 1.0},
        ]}
        HumanService._apply_expressions_from_human_info(human_info, basemesh)

        # Live values are the aggregate, clamped.
        assert basemesh.data.shape_keys.key_blocks["!ex-jawOpen"].value == approx(0.7)
        assert basemesh.data.shape_keys.key_blocks["!ex-mouthSmileLeft"].value == approx(0.6)
        assert basemesh.data.shape_keys.key_blocks["!ex-browInnerUp"].value == approx(0.5)
        # And the list is stored verbatim, sorted.
        stored = json.loads(basemesh["mpfb_applied_expressions"])
        assert [r["asset"] for r in stored] == ["smile.json", "surprise.json"]
    finally:
        ObjectService.delete_object(basemesh)


def test_apply_expressions_from_human_info_syncs_library_sliders(tmp_path, monkeypatch):
    """After loading a preset, the expressions-library scene sliders must match the loaded stack.

    The library panel registers one slider per discovered .json at addon load. The
    deserialization flow has to push the loaded weights into those scene props (with the
    panel's update callback suppressed) so the UI reflects the loaded character.
    """
    expressions_dir = tmp_path / "user" / "expressions"
    os.makedirs(str(expressions_dir), exist_ok=True)

    def _write(name, face_units):
        with open(os.path.join(str(expressions_dir), name), "w", encoding="utf-8") as f:
            json.dump({
                "format_version": 1,
                "name": name,
                "face_units": face_units,
                "description": "",
                "tags": [],
                "author": "",
                "copyright": "",
                "license": "",
                "homepage": "",
            }, f)

    _write("smile.json", {"jawOpen": 0.4})
    _write("surprise.json", {"browInnerUp": 0.5})

    monkeypatch.setattr(AssetService, "get_available_data_roots", lambda: [str(tmp_path / "user")])
    monkeypatch.setattr(FaceService, "is_faceunits01_installed", lambda force_recheck=False: True)

    expression_prop_map = dynamic_import(
        "mpfb.ui.apply_assets.useexpression", "_EXPRESSION_PROP_MAP"
    )
    make_slider_update = dynamic_import(
        "mpfb.ui.apply_assets.useexpression", "_make_slider_update"
    )

    smile_id = UiService.as_valid_identifier("expr_smile.json")
    surprise_id = UiService.as_valid_identifier("expr_surprise.json")
    stale_id = UiService.as_valid_identifier("expr_stale.json")
    for asset, identifier in [
        ("smile.json", smile_id),
        ("surprise.json", surprise_id),
        ("stale.json", stale_id),
    ]:
        expression_prop_map[identifier] = {"asset": asset, "label": asset, "absolute_path": ""}
        setattr(bpy.types.Scene, identifier, FloatProperty(
            name=asset, default=0.0, min=0.0, max=1.0, update=make_slider_update(identifier),
        ))

    # Pre-set the stale slider non-zero to verify it gets reset to 0 on load.
    setattr(bpy.context.scene, stale_id, 0.42)

    basemesh = HumanService.create_human()
    try:
        _fabricate_ex_shape_keys(basemesh, ["jawOpen", "browInnerUp"])
        human_info = {"expressions": [
            {"asset": "smile.json", "weight": 0.7},
            {"asset": "surprise.json", "weight": 0.3},
        ]}
        HumanService._apply_expressions_from_human_info(human_info, basemesh)

        assert getattr(bpy.context.scene, smile_id) == approx(0.7)
        assert getattr(bpy.context.scene, surprise_id) == approx(0.3)
        # The slider for an asset not present in the loaded stack must be zeroed.
        assert getattr(bpy.context.scene, stale_id) == approx(0.0)
    finally:
        ObjectService.delete_object(basemesh)
        for identifier in [smile_id, surprise_id, stale_id]:
            expression_prop_map.pop(identifier, None)
            if hasattr(bpy.types.Scene, identifier):
                try:
                    delattr(bpy.types.Scene, identifier)
                except (AttributeError, RuntimeError):
                    pass


def _serialize_rig_after_rigify_generate(basemesh, metarig_type):
    """Add `metarig_type` (e.g. 'rigify.human'), generate with meta_rig_action='delete', serialize, return the 'rig' field."""
    HumanObjectProperties = dynamic_import("mpfb.entities.objectproperties", "HumanObjectProperties")
    HumanObjectProperties.set_value("is_human_project", True, entity_reference=basemesh)
    meta_rig = HumanService.add_builtin_rig(basemesh, metarig_type)
    assert meta_rig is not None
    generated = RigService.generate_rigify_rig(meta_rig, meta_rig_action="delete")
    assert generated is not None
    serialized = json.loads(HumanService.serialize_to_json_string(basemesh))
    return serialized.get("rig")


def _cleanup_named_with_relatives(basemesh_name):
    """Remove the named basemesh plus any objects currently parented to it."""
    for obj in list(bpy.data.objects):
        parent = obj.parent
        if parent is not None and parent.name == basemesh_name:
            bpy.data.objects.remove(obj, do_unlink=True)
    if basemesh_name in bpy.data.objects:
        bpy.data.objects.remove(bpy.data.objects[basemesh_name], do_unlink=True)


def test_serialize_human_with_generated_rigify_human_infers_human():
    """HumanService.serialize_to_json_string() returns 'rigify.human' for a generated rigify rig from rigify.human"""
    if not SystemService.check_for_rigify():
        pytest.skip("Rigify is not enabled in this Blender install")

    basemesh = HumanService.create_human()
    basemesh_name = basemesh.name
    try:
        rig = _serialize_rig_after_rigify_generate(basemesh, "rigify.human")
        assert rig == "rigify.human", f"Expected 'rigify.human', got {rig!r}"
    finally:
        _cleanup_named_with_relatives(basemesh_name)


def test_serialize_human_with_generated_rigify_human_toes_infers_human_toes():
    """HumanService.serialize_to_json_string() returns 'rigify.human_toes' for a generated rigify rig from rigify.human_toes"""
    if not SystemService.check_for_rigify():
        pytest.skip("Rigify is not enabled in this Blender install")

    basemesh = HumanService.create_human()
    basemesh_name = basemesh.name
    try:
        rig = _serialize_rig_after_rigify_generate(basemesh, "rigify.human_toes")
        assert rig == "rigify.human_toes", f"Expected 'rigify.human_toes', got {rig!r}"
    finally:
        _cleanup_named_with_relatives(basemesh_name)


# --- HumanService.change_rig() ----------------------------------------------------------------

SETUP_HELPERS_PROPERTIES = dynamic_import("mpfb.ui.rigging.standardrig.standardrigpanel", "SETUP_HELPERS_PROPERTIES")
RigHelpersProperties = dynamic_import("mpfb.ui.rigging.standardrig", "RigHelpersProperties")

# One bone name which only exists in each of the standard rigs used by the tests below, so that the
# presence of a vertex group with that name says which rig last weighted a mesh.
DEFAULT_RIG_ONLY_BONE = "upperarm01.L"
GAME_ENGINE_RIG_ONLY_BONE = "upperarm_l"

SUBRIG_DEFINITION = {
    "version": 100,
    "is_subrig": True,
    "rigify_ui": None,
    "bones": {
        "socks_helper": {
            "parent": "",
            "head": {"strategy": "MEAN", "vertex_indices": [234], "default_position": [0.0, 0.0, 0.0]},
            "tail": {"strategy": "MEAN", "vertex_indices": [456], "default_position": [0.0, 0.0, 0.1]},
            "roll": 0.0,
            "use_connect": False,
            "use_local_location": True,
            "use_inherit_rotation": True,
            "inherit_scale": "FULL",
            "rigify": {},
            "constraints": []
            }
        }
    }
"""A minimal sub-rig for the socks fixture: one bone spanning two of its own vertices.

Written out beside a copy of the asset so that the sub-rig tests do not depend on an asset pack
which happens to ship an .mpfbskel. The vertex indices are the lowest and highest vertex of
better_socks_low.obj, so the bone has a real length whatever the socks were fitted to."""


def _copy_socks_to(dest_dir):
    """Copy the socks fixture into dest_dir and return the path of the copied mhclo."""
    testdata = LocationService.get_mpfb_test("testdata")
    for name in ["better_socks_low.obj", "better_socks_low.mhclo", "better_socks_low.mhmat"]:
        shutil.copy(os.path.join(testdata, name), str(dest_dir))
    return os.path.join(str(dest_dir), "better_socks_low.mhclo")


def _equip_socks(basemesh, mhclo_file):
    """Equip the socks onto the character, recorded the way the load-from-file operator records it.

    add_mhclo_asset() only writes the asset source fragment, which is enough to find an asset in the
    library but not one in a test directory. The load clothes operator calls record_asset_source()
    for exactly that reason, and change_rig() needs the asset to be findable.
    """
    clothes = HumanService.add_mhclo_asset(mhclo_file, basemesh, asset_type="Clothes", subdiv_levels=0)
    assert clothes is not None
    ClothesService.record_asset_source(clothes, mhclo_file, asset_type="Clothes")
    return clothes


def _group_names(mesh_object):
    return set(str(group.name) for group in mesh_object.vertex_groups)


def _weights_by_group(mesh_object):
    """Every non-empty vertex group of the mesh as {group name: {vertex index: weight}}."""
    index_to_name = {int(group.index): str(group.name) for group in mesh_object.vertex_groups}
    weights = dict()
    for vertex in mesh_object.data.vertices:
        for group in vertex.groups:
            name = index_to_name[int(group.group)]
            if group.weight > 0.0:
                weights.setdefault(name, dict())[vertex.index] = group.weight
    return weights


def _armature_names():
    return set(str(obj.name) for obj in bpy.data.objects if obj.type == "ARMATURE")


def test_change_rig_between_two_standard_rigs():
    """HumanService.change_rig() -- from one standard rig to another"""
    basemesh = HumanService.create_human()
    armatures_before = _armature_names()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None
    assert DEFAULT_RIG_ONLY_BONE in _group_names(basemesh)

    old_rig_name = old_rig.name
    old_rig_uid = old_rig.session_uid
    old_bone_names = set(str(bone.name) for bone in old_rig.data.bones)

    report = HumanService.change_rig(basemesh, "game_engine")

    assert report["performed"], report["error"]
    new_rig = report["new_rig"]
    assert new_rig is not None
    assert new_rig.session_uid != old_rig_uid
    assert basemesh.parent is new_rig
    assert old_rig_name in report["removed_objects"]

    # The old armature is the only one which went, and the new one the only one which came
    assert _armature_names() == armatures_before | {str(new_rig.name)}

    groups = _group_names(basemesh)
    assert GAME_ENGINE_RIG_ONLY_BONE in groups
    assert DEFAULT_RIG_ONLY_BONE not in groups

    # No vertex group named after a bone which only the old rig had
    new_bone_names = set(str(bone.name) for bone in new_rig.data.bones)
    assert not groups & (old_bone_names - new_bone_names)

    modifiers = [modifier for modifier in basemesh.modifiers if modifier.type == "ARMATURE"]
    assert len(modifiers) == 1
    assert modifiers[0].object is new_rig


def test_change_rig_keeps_vertex_groups_which_are_not_the_rigs():
    """HumanService.change_rig() -- body, joint, delete and user made vertex groups survive"""
    basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(basemesh, "default") is not None

    basemesh.vertex_groups.new(name="Delete.something")
    basemesh.vertex_groups.new(name="my own group")

    before = _group_names(basemesh)
    assert "body" in before
    assert "joint-l-ankle" in before

    report = HumanService.change_rig(basemesh, "cmu_mb")
    assert report["performed"], report["error"]

    after = _group_names(basemesh)
    for name in ["body", "joint-l-ankle", "helper-tights", "Delete.something", "my own group"]:
        assert name in after, name + " should have survived the rig change"


def test_change_rig_rigs_child_mesh_as_if_it_had_been_equipped_on_the_new_rig(tmp_path):
    """HumanService.change_rig() -- a child mesh ends up weighted exactly as on a fresh character"""
    mhclo_file = _copy_socks_to(tmp_path)

    changed_basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(changed_basemesh, "default") is not None
    changed_socks = _equip_socks(changed_basemesh, mhclo_file)

    report = HumanService.change_rig(changed_basemesh, "game_engine")
    assert report["performed"], report["error"]
    assert report["unresolved_assets"] == []

    fresh_basemesh = HumanService.create_human()
    fresh_rig = HumanService.add_builtin_rig(fresh_basemesh, "game_engine")
    assert fresh_rig is not None
    fresh_socks = _equip_socks(fresh_basemesh, mhclo_file)

    assert changed_socks.parent is report["new_rig"]
    assert [modifier.object for modifier in changed_socks.modifiers if modifier.type == "ARMATURE"] \
        == [report["new_rig"]]

    changed_weights = _weights_by_group(changed_socks)
    fresh_weights = _weights_by_group(fresh_socks)

    assert set(changed_weights) == set(fresh_weights)

    for name, vertices in fresh_weights.items():
        assert set(changed_weights[name]) == set(vertices), "Differing vertices in group " + name
        for index, weight in vertices.items():
            assert changed_weights[name][index] == approx(weight), \
                "Differing weight in group " + name + " vertex " + str(index)


def test_change_rig_recreates_the_subrig_of_a_child_mesh(tmp_path):
    """HumanService.change_rig() -- an asset with a sub-rig gets a new one, and loses the old"""
    mhclo_file = _copy_socks_to(tmp_path)
    with open(os.path.splitext(mhclo_file)[0] + ".mpfbskel", "w", encoding="utf-8") as handle:
        json.dump(SUBRIG_DEFINITION, handle)

    basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(basemesh, "default") is not None
    socks = _equip_socks(basemesh, mhclo_file)

    old_subrig = socks.parent
    assert old_subrig is not None and old_subrig.type == "ARMATURE", \
        "The socks should have been parented to a sub-rig, but their parent is " + repr(socks.parent)
    assert "socks_helper" in old_subrig.data.bones, \
        "The sub-rig has these bones: " + repr([bone.name for bone in old_subrig.data.bones])
    old_subrig_name = old_subrig.name
    old_subrig_uid = old_subrig.session_uid

    report = HumanService.change_rig(basemesh, "game_engine")
    assert report["performed"], report["error"]

    new_subrig = socks.parent
    assert new_subrig is not None and new_subrig.type == "ARMATURE", \
        "The socks should have been parented to a new sub-rig, but their parent is " + repr(socks.parent)
    # Not as_pointer(): Blender may give the new sub-rig the address which the old one had
    assert new_subrig.session_uid != old_subrig_uid, "The old sub-rig is still the parent"
    assert "socks_helper" in new_subrig.data.bones, \
        "The new sub-rig has these bones: " + repr([bone.name for bone in new_subrig.data.bones])
    assert new_subrig.parent is report["new_rig"]
    assert old_subrig_name in report["removed_objects"]
    assert ObjectService.object_is_subrig(new_subrig)


def test_change_rig_reports_a_child_mesh_it_cannot_resolve():
    """HumanService.change_rig() -- an asset with no findable mhclo is parented but not weighted"""
    testdata = LocationService.get_mpfb_test("testdata")
    mhclo_file = os.path.join(testdata, "better_socks_low.mhclo")

    basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(basemesh, "default") is not None

    # Deliberately loaded without recording a resolvable source, as a library asset whose pack has
    # since been uninstalled would be
    socks = HumanService.add_mhclo_asset(mhclo_file, basemesh, asset_type="Clothes", subdiv_levels=0)
    assert socks is not None
    if ClothesService.find_clothes_absolute_path(socks) is not None:
        pytest.skip("The socks fixture is reachable from the asset library on this machine")

    recorder = _ReportRecorder()
    report = HumanService.change_rig(basemesh, "game_engine", operator=recorder)

    assert report["performed"], report["error"]
    assert report["unresolved_assets"] == [socks.name]
    assert recorder.warnings_containing(socks.name)

    assert socks.parent is report["new_rig"]
    assert GAME_ENGINE_RIG_ONLY_BONE not in _group_names(socks)
    assert DEFAULT_RIG_ONLY_BONE not in _group_names(socks)

    # The rest of the character still converted
    assert GAME_ENGINE_RIG_ONLY_BONE in _group_names(basemesh)


def test_change_rig_preserves_location_and_rig_name():
    """HumanService.change_rig() -- a character away from the origin keeps its place and rig name"""
    basemesh = HumanService.create_human()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None

    old_rig.name = old_rig.data.name = "Someone.rig"
    old_rig.location = (1.5, -2.25, 0.75)

    report = HumanService.change_rig(basemesh, "cmu_mb")
    assert report["performed"], report["error"]

    new_rig = report["new_rig"]
    assert new_rig.name == "Someone.rig"
    assert tuple(new_rig.location) == approx((1.5, -2.25, 0.75))
    assert tuple(basemesh.location) == approx((0.0, 0.0, 0.0))

    bpy.context.view_layer.update()
    assert tuple(basemesh.matrix_world.translation) == approx((1.5, -2.25, 0.75))


def test_change_rig_leaves_the_new_rig_at_rest():
    """HumanService.change_rig() -- a pose on the old rig is discarded"""
    basemesh = HumanService.create_human()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None

    pose_bone = RigService.find_pose_bone_by_name("upperarm02.L", old_rig)
    assert pose_bone is not None
    pose_bone.rotation_mode = "XYZ"
    pose_bone.rotation_euler = (0.5, 0.0, 0.0)

    report = HumanService.change_rig(basemesh, "default_no_toes")
    assert report["performed"], report["error"]

    for bone in report["new_rig"].pose.bones:
        assert bone.matrix_basis == Matrix.Identity(4), "Bone " + bone.name + " is posed"


def test_change_rig_to_an_unknown_rig_leaves_the_character_unchanged():
    """HumanService.change_rig() -- a failed precondition changes nothing"""
    basemesh = HumanService.create_human()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None

    groups_before = _group_names(basemesh)
    recorder = _ReportRecorder()

    report = HumanService.change_rig(basemesh, "no_such_rig", operator=recorder)

    assert not report["performed"]
    assert report["error"]
    assert [rtype for (rtype, _) in recorder.reports] == ["ERROR"]
    assert basemesh.parent is old_rig
    assert _group_names(basemesh) == groups_before
    assert old_rig.name in bpy.data.objects


def test_change_rig_without_a_rig_is_refused():
    """HumanService.change_rig() -- a character with no rig has no rig to change"""
    basemesh = HumanService.create_human()
    recorder = _ReportRecorder()

    report = HumanService.change_rig(basemesh, "default", operator=recorder)

    assert not report["performed"]
    assert "no rig" in str(report["error"])
    assert basemesh.parent is None


def test_change_rig_reapplies_helpers_whose_type_still_matches():
    """HumanService.change_rig() -- recorded helpers are rebuilt when the settings still match"""
    scene = bpy.context.scene
    SETUP_HELPERS_PROPERTIES.set_value("arm_helpers_type", "LOWERUPPER", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("leg_helpers_type", "NONE", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("finger_helpers_type", "NONE", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("eye_ik", False, entity_reference=scene)

    basemesh = HumanService.create_human()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None

    ObjectService.activate_blender_object(old_rig, deselect_all=True)
    bpy.ops.mpfb.add_helpers()
    assert RigHelpersProperties.get_value("arm_mode", entity_reference=old_rig) == "LOWERUPPER"

    report = HumanService.change_rig(basemesh, "default_no_toes")

    assert report["performed"], report["error"]
    assert report["reapplied_helpers"] == ["arm_mode"]
    assert report["dropped_helpers"] == []
    assert RigHelpersProperties.get_value("arm_mode", entity_reference=report["new_rig"]) == "LOWERUPPER"


def test_change_rig_drops_helpers_which_cannot_be_reproduced():
    """HumanService.change_rig() -- helpers are dropped when the settings no longer match"""
    scene = bpy.context.scene
    SETUP_HELPERS_PROPERTIES.set_value("arm_helpers_type", "LOWERUPPER", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("leg_helpers_type", "NONE", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("finger_helpers_type", "NONE", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("eye_ik", False, entity_reference=scene)

    basemesh = HumanService.create_human()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None

    ObjectService.activate_blender_object(old_rig, deselect_all=True)
    bpy.ops.mpfb.add_helpers()

    # The user changed their mind about the helper type between applying and changing the rig
    SETUP_HELPERS_PROPERTIES.set_value("arm_helpers_type", "ARMCHAIN", entity_reference=scene)

    recorder = _ReportRecorder()
    report = HumanService.change_rig(basemesh, "default_no_toes", operator=recorder)

    assert report["performed"], report["error"]
    assert report["reapplied_helpers"] == []
    assert report["dropped_helpers"] == ["arm_mode"]
    assert recorder.warnings_containing("arm_mode")
    assert not RigHelpersProperties.get_value("arm_mode", entity_reference=report["new_rig"])


def test_change_rig_to_a_non_helper_rig_drops_helpers():
    """HumanService.change_rig() -- helpers cannot follow onto a rig which does not support them"""
    scene = bpy.context.scene
    SETUP_HELPERS_PROPERTIES.set_value("arm_helpers_type", "LOWERUPPER", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("leg_helpers_type", "NONE", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("finger_helpers_type", "NONE", entity_reference=scene)
    SETUP_HELPERS_PROPERTIES.set_value("eye_ik", False, entity_reference=scene)

    basemesh = HumanService.create_human()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None

    ObjectService.activate_blender_object(old_rig, deselect_all=True)
    bpy.ops.mpfb.add_helpers()

    report = HumanService.change_rig(basemesh, "game_engine")

    assert report["performed"], report["error"]
    assert report["dropped_helpers"] == ["arm_mode"]
    assert report["reapplied_helpers"] == []


def _install_custom_rig(monkeypatch, tmp_path, name, extra_bones=(), identifying_bones=()):
    """Write a working custom rig into tmp_path and make AssetService report it as installed.

    The rig is the default rig, plus a copy of the left eye bone for each name in extra_bones."""
    rigs_dir = LocationService.get_mpfb_data("rigs")
    rig_file = os.path.join(str(tmp_path), name + ".json")
    with open(os.path.join(rigs_dir, "standard", "rig.default.json"), "r") as json_file:
        bones = json.load(json_file)
    for bone_name in extra_bones:
        bones[bone_name] = bones["eye.L"]
    with open(rig_file, "w") as json_file:
        json.dump(bones, json_file)
    shutil.copy(os.path.join(rigs_dir, "standard", "weights.default.json"),
                os.path.join(str(tmp_path), "weights." + name + ".json"))

    custom_rigs = [{"name": name, "path": rig_file, "identifying_bones": list(identifying_bones)}]
    monkeypatch.setattr(AssetService, "get_custom_rigs", lambda use_cache=True: custom_rigs)
    return rig_file


def test_change_rig_to_and_from_a_custom_rig(monkeypatch, tmp_path):
    """HumanService.change_rig() -- a custom rig works as both target and source"""
    _install_custom_rig(monkeypatch, tmp_path, "unit_test_rig")

    basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(basemesh, "game_engine") is not None

    to_custom = HumanService.change_rig(basemesh, "custom.unit_test_rig")
    assert to_custom["performed"], to_custom["error"]
    assert DEFAULT_RIG_ONLY_BONE in _group_names(basemesh)
    assert GAME_ENGINE_RIG_ONLY_BONE not in _group_names(basemesh)

    from_custom = HumanService.change_rig(basemesh, "game_engine")
    assert from_custom["performed"], from_custom["error"]
    assert GAME_ENGINE_RIG_ONLY_BONE in _group_names(basemesh)
    assert DEFAULT_RIG_ONLY_BONE not in _group_names(basemesh)


def test_preset_keeps_a_custom_rig_which_extends_a_standard_rig(monkeypatch, tmp_path):
    """HumanService.serialize_to_json_string() -- a default rig with added bones is saved as the custom rig"""
    _install_custom_rig(monkeypatch, tmp_path, "unit_test_rig",
                        extra_bones=["unit_test_eyelid.L"], identifying_bones=["unit_test_eyelid.L"])

    basemesh = HumanService.create_human()
    rig = HumanService.add_custom_rig(basemesh, "custom.unit_test_rig")
    assert RigService.identify_rig(rig) == "default", "Poses and helpers rely on this being the standard rig"

    human_info = json.loads(HumanService.serialize_to_json_string(basemesh))
    assert human_info["rig"] == "custom.unit_test_rig"

    loaded = HumanService.deserialize_from_dict(human_info, HumanService.get_default_deserialization_settings())
    loaded_rig = ObjectService.find_object_of_type_amongst_nearest_relatives(loaded, "Skeleton")
    assert "unit_test_eyelid.L" in loaded_rig.data.bones


@pytest.mark.parametrize("identifying_bones", [["unit_test_eyelid.L"], ["root"]])
def test_preset_keeps_the_standard_rig_when_a_custom_rig_is_installed(monkeypatch, tmp_path, identifying_bones):
    """HumanService.serialize_to_json_string() -- an installed custom rig does not take over the default rig"""
    _install_custom_rig(monkeypatch, tmp_path, "unit_test_rig",
                        extra_bones=["unit_test_eyelid.L"], identifying_bones=identifying_bones)

    basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(basemesh, "default") is not None

    human_info = json.loads(HumanService.serialize_to_json_string(basemesh))
    assert human_info["rig"] == "default"


def test_change_rig_to_a_missing_custom_rig_is_refused(monkeypatch):
    """HumanService.change_rig() -- a custom rig which is not installed is a failed precondition"""
    monkeypatch.setattr(AssetService, "get_custom_rigs", lambda use_cache=True: [])

    basemesh = HumanService.create_human()
    old_rig = HumanService.add_builtin_rig(basemesh, "default")
    assert old_rig is not None

    report = HumanService.change_rig(basemesh, "custom.no_such_rig")

    assert not report["performed"]
    assert basemesh.parent is old_rig


def test_change_rig_to_rigify_with_generation():
    """HumanService.change_rig() -- a rigify target can generate the full rig in one operation"""
    if not SystemService.check_for_rigify():
        pytest.skip("Rigify is not enabled in this Blender install")

    basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(basemesh, "default") is not None

    report = HumanService.change_rig(basemesh, "rigify.human", generate_rigify=True, meta_rig_action="hide")

    assert report["performed"], report["error"]
    assert ObjectService.object_is_generated_rigify_rig(report["new_rig"])
    assert basemesh.parent is report["new_rig"]
    assert "DEF-upper_arm.L" in _group_names(basemesh)
    assert DEFAULT_RIG_ONLY_BONE not in _group_names(basemesh)


def test_change_rig_to_rigify_without_generation():
    """HumanService.change_rig() -- with generation off, only the meta rig is created"""
    if not SystemService.check_for_rigify():
        pytest.skip("Rigify is not enabled in this Blender install")

    basemesh = HumanService.create_human()
    assert HumanService.add_builtin_rig(basemesh, "default") is not None

    report = HumanService.change_rig(basemesh, "rigify.human", generate_rigify=False)

    assert report["performed"], report["error"]
    assert not ObjectService.object_is_generated_rigify_rig(report["new_rig"])
    assert ObjectService.object_is_rigify_metarig(report["new_rig"], check_bones=True)
    assert basemesh.parent is report["new_rig"]


def test_change_rig_away_from_generated_rigify_removes_the_leftovers():
    """HumanService.change_rig() -- the generated rig, its meta rig, widgets and DEF groups all go"""
    if not SystemService.check_for_rigify():
        pytest.skip("Rigify is not enabled in this Blender install")

    basemesh = HumanService.create_human()
    armatures_before = _armature_names()
    meta_rig = HumanService.add_builtin_rig(basemesh, "rigify.human")
    assert meta_rig is not None
    generated = RigService.generate_rigify_rig(meta_rig, meta_rig_action="hide")
    assert generated is not None

    widget_collection = ObjectService._get_rigify_property(meta_rig.data, "rigify_widgets_collection")
    assert widget_collection is not None
    widget_names = [obj.name for obj in widget_collection.objects]
    assert widget_names, "Rigify should have created widget objects"

    meta_rig_name = meta_rig.name
    generated_name = generated.name
    generated_uid = generated.session_uid

    report = HumanService.change_rig(basemesh, "default")

    assert report["performed"], report["error"]
    assert meta_rig_name not in bpy.data.objects
    assert meta_rig_name in report["removed_objects"]
    assert generated_name in report["removed_objects"]

    for name in widget_names:
        assert name not in bpy.data.objects, "Widget " + name + " was left behind"

    # The new rig inherits the name the generated rig had, so identity is checked by session_uid
    assert report["new_rig"].session_uid != generated_uid
    assert not ObjectService.object_is_generated_rigify_rig(report["new_rig"])
    assert not [obj for obj in bpy.data.objects if ObjectService.object_is_generated_rigify_rig(obj)]
    assert _armature_names() == armatures_before | {str(report["new_rig"].name)}

    groups = _group_names(basemesh)
    assert not [name for name in groups if name.startswith("DEF-")]
    assert not [name for name in groups if name.startswith("mhmask-")]
    assert DEFAULT_RIG_ONLY_BONE in groups


def test_change_rig_away_from_a_meta_rig_does_not_keep_the_metarig_name():
    """HumanService.change_rig() -- a name saying "metarig" is not carried onto a plain rig"""
    if not SystemService.check_for_rigify():
        pytest.skip("Rigify is not enabled in this Blender install")

    basemesh = HumanService.create_human()
    meta_rig = HumanService.add_builtin_rig(basemesh, "rigify.human")
    assert meta_rig is not None
    assert "metarig" in meta_rig.name

    report = HumanService.change_rig(basemesh, "game_engine")

    assert report["performed"], report["error"]
    new_rig = report["new_rig"]
    assert "metarig" not in new_rig.name, "the meta rig name was carried over: " + new_rig.name
    assert RigService.identify_rig(new_rig) == "game_engine"
    assert basemesh.parent is new_rig
