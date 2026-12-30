"""Tests for the Save group operator."""

import json
import os

import bpy

from .... import ObjectService
from .vertexgroup_fixtures import (
    vertexgroupio, temp_root, GeneralObjectProperties, MPFB_OT_Save_Vertex_Group_Operator,
    create_plain_mesh, add_group, select_group, set_name, run_save, group_file, basemesh_dir,
)
from ..._helpers import HumanFixture


def test_save_vertex_group_is_registered():
    assert bpy.ops.mpfb.save_vertex_group is not None
    assert MPFB_OT_Save_Vertex_Group_Operator is not None


def test_save_vertex_group_poll_false_without_a_mesh():
    ObjectService.deselect_and_deactivate_all()
    assert not MPFB_OT_Save_Vertex_Group_Operator.poll(bpy.context)


def test_save_vertex_group_poll_true_for_any_mesh():
    create_plain_mesh()
    assert MPFB_OT_Save_Vertex_Group_Operator.poll(bpy.context)


def test_saving_from_a_basemesh_writes_sorted_indices_to_the_hm08_directory(temp_root):
    with HumanFixture() as fixture:
        add_group(fixture.basemesh, "face_area", [927, 12, 14, 13])
        select_group("face_area")
        set_name("face")

        result, mock = run_save()

        assert result == {'FINISHED'}
        mock.mock_report.assert_no_errors()

        file_path = group_file(temp_root, "hm08", "face")
        assert os.path.isdir(basemesh_dir(temp_root))
        with open(file_path, "r", encoding="utf-8") as json_file:
            assert json.load(json_file) == [12, 13, 14, 927]

        mock.mock_report.assert_reported('INFO', "face_area")
        mock.mock_report.assert_reported('INFO', "4 vertices")


def test_saving_from_a_mesh_with_a_uuid_writes_to_the_uuid_directory(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "patch", [1, 3, 5])
    select_group("patch")
    set_name("patch_file")

    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    assert vertexgroupio.read_vertex_group_file(group_file(temp_root, "asset-uuid", "patch_file")) == [1, 3, 5]


def test_saving_from_a_mesh_without_a_uuid_is_refused(temp_root):
    blender_object = create_plain_mesh(vertex_count=8)
    add_group(blender_object, "patch", [1, 3, 5])
    select_group("patch")
    set_name("patch_file")

    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "uuid")
    # Nothing was written to disk and no uuid was invented on the object
    assert not os.path.exists(str(temp_root))
    assert not GeneralObjectProperties.get_value("uuid", entity_reference=blender_object)


def test_saving_a_group_with_a_weight_falloff_keeps_every_index_and_warns(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "soft", [0, 1, 2], weight=0.25)
    select_group("soft")
    set_name("soft_file")

    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    mock.mock_report.assert_reported('WARNING', "falloff")
    assert vertexgroupio.read_vertex_group_file(group_file(temp_root, "asset-uuid", "soft_file")) == [0, 1, 2]


def test_saving_under_an_existing_name_is_refused(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "patch", [1, 3])
    select_group("patch")
    set_name("patch_file")

    result, mock = run_save()
    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()

    add_group(blender_object, "other_patch", [5, 6])
    select_group("other_patch")
    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "already exists")
    # The first save is untouched
    assert vertexgroupio.read_vertex_group_file(group_file(temp_root, "asset-uuid", "patch_file")) == [1, 3]


def test_saving_with_an_empty_name_is_refused(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "patch", [1, 3])
    select_group("patch")
    set_name("   ")

    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "valid name")
    assert not os.path.exists(str(temp_root))


def test_saving_with_a_name_containing_spaces_is_refused(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "patch", [1, 3])
    select_group("patch")
    set_name("two words")

    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "spaces")
    assert not os.path.exists(str(temp_root))


def test_saving_an_empty_group_is_refused(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    blender_object.vertex_groups.new(name="empty_group")
    select_group("empty_group")
    set_name("empty_file")

    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "no vertices")
    assert not os.path.exists(group_file(temp_root, "asset-uuid", "empty_file"))


def test_saving_in_edit_mode_writes_the_same_file_and_leaves_edit_mode_intact(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "patch", [1, 3, 5])
    select_group("patch")
    set_name("from_edit_mode")

    bpy.ops.object.mode_set(mode='EDIT')
    assert blender_object.mode == 'EDIT'

    result, mock = run_save()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    assert blender_object.mode == 'EDIT', "the operator did not put the object back in edit mode"
    assert vertexgroupio.read_vertex_group_file(group_file(temp_root, "asset-uuid", "from_edit_mode")) == [1, 3, 5]

    bpy.ops.object.mode_set(mode='OBJECT')
