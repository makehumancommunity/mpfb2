"""Tests for the shared vertex group IO helpers: paths, name validation and file reading/writing."""

import json
import os

import bpy

from .vertexgroup_fixtures import (
    vertexgroupio, temp_root, basemesh_dir, create_plain_mesh, add_group,
    PROXY_UUID_WITH_EXTRA_GROUPS,
)
from ..._helpers import HumanFixture, HumanWithRigFixture


def test_basemesh_maps_to_the_hm08_directory(temp_root):
    with HumanFixture() as fixture:
        assert vertexgroupio.get_object_directory_name(fixture.basemesh) == "hm08"
        assert vertexgroupio.get_object_directory(fixture.basemesh) == basemesh_dir(temp_root)


def test_mesh_with_uuid_maps_to_the_uuid_directory(temp_root):
    blender_object = create_plain_mesh(uuid_value="abc-123")
    assert vertexgroupio.get_object_directory_name(blender_object) == "abc-123"
    assert vertexgroupio.get_object_directory(blender_object) == os.path.join(str(temp_root), "abc-123")


def test_mesh_without_uuid_has_no_directory(temp_root):
    blender_object = create_plain_mesh()
    assert vertexgroupio.get_object_directory_name(blender_object) is None
    assert vertexgroupio.get_object_directory(blender_object) is None
    assert vertexgroupio.get_file_path(blender_object, "whatever") is None


def test_uuid_which_is_not_a_safe_path_component_is_refused(temp_root):
    blender_object = create_plain_mesh(uuid_value="../escape")
    assert vertexgroupio.get_object_directory_name(blender_object) is None


def test_non_mesh_object_has_no_directory(temp_root):
    armature = bpy.data.armatures.new("io_test_armature")
    armature_object = bpy.data.objects.new("io_test_armature", armature)
    bpy.context.scene.collection.objects.link(armature_object)
    assert vertexgroupio.get_object_directory_name(armature_object) is None


def test_name_validation_refuses_empty_and_spaced_names():
    assert vertexgroupio.validate_name(None)
    assert vertexgroupio.validate_name("")
    assert vertexgroupio.validate_name("   ")
    assert vertexgroupio.validate_name("two words")
    assert vertexgroupio.validate_name("with/separator")
    assert vertexgroupio.validate_name("good_name") is None


def test_write_and_read_round_trip(tmp_path):
    file_path = str(tmp_path / "round_trip.json")
    vertexgroupio.write_vertex_group_file(file_path, [927, 12, 14, 13])

    with open(file_path, "r", encoding="utf-8") as json_file:
        assert json.load(json_file) == [12, 13, 14, 927]

    assert vertexgroupio.read_vertex_group_file(file_path) == [12, 13, 14, 927]


def test_write_creates_missing_directories(tmp_path):
    file_path = str(tmp_path / "deep" / "deeper" / "group.json")
    vertexgroupio.write_vertex_group_file(file_path, [1, 2])
    assert os.path.exists(file_path)


def test_reading_a_malformed_file_raises_value_error(tmp_path):
    for content in ["not json at all", '{"group": [1, 2]}', '[1, "two", 3]', '[1, true]', '[-5]']:
        file_path = str(tmp_path / "malformed.json")
        with open(file_path, "w", encoding="utf-8") as json_file:
            json_file.write(content)
        try:
            vertexgroupio.read_vertex_group_file(file_path)
            assert False, f"Expected a ValueError for {content!r}"
        except ValueError:
            pass


def test_collect_group_indices_reports_weight_falloff():
    blender_object = create_plain_mesh(vertex_count=6)
    add_group(blender_object, "full", [0, 2, 4], weight=1.0)
    add_group(blender_object, "partial", [1, 3], weight=0.5)

    indices, has_falloff = vertexgroupio.collect_group_indices(blender_object, "full")
    assert indices == [0, 2, 4]
    assert has_falloff is False

    indices, has_falloff = vertexgroupio.collect_group_indices(blender_object, "partial")
    assert indices == [1, 3]
    assert has_falloff is True


def test_split_indices_by_range_against_the_mesh():
    blender_object = create_plain_mesh(vertex_count=5)
    in_range, out_of_range = vertexgroupio.split_indices_by_range(blender_object, [0, 4, 5, 99])
    assert in_range == [0, 4]
    assert out_of_range == [5, 99]


def test_builtin_basemesh_group_names_are_cached_and_cover_the_known_groups():
    names = vertexgroupio.get_builtin_basemesh_group_names()
    assert "body" in names
    assert "HelperGeometry" in names
    assert "JointCubes" in names
    assert "lips" in names   # from BASEMESH_EXTRA_GROUPS
    assert any(name.startswith("Mid") for name in names)
    assert any(name.startswith("Left") for name in names)
    assert any(name.startswith("Right") for name in names)
    # The same frozenset object comes back, rather than a fresh expansion
    assert vertexgroupio.get_builtin_basemesh_group_names() is names


def test_bone_group_names_are_read_from_the_armature():
    with HumanWithRigFixture() as fixture:
        names = vertexgroupio.get_bone_group_names(fixture.basemesh)
        assert names
        assert names == {bone.name for bone in fixture.rig.data.bones}


def test_bone_group_names_empty_without_a_rig():
    blender_object = create_plain_mesh()
    assert vertexgroupio.get_bone_group_names(blender_object) == set()


def test_asset_extra_group_names_come_from_mpfb_data():
    blender_object = create_plain_mesh(uuid_value=PROXY_UUID_WITH_EXTRA_GROUPS)
    names = vertexgroupio.get_asset_extra_group_names(blender_object)
    assert "lips" in names
    assert "fingernails" in names

    other = create_plain_mesh(name="no_extras", uuid_value="not-a-known-uuid")
    assert vertexgroupio.get_asset_extra_group_names(other) == set()
