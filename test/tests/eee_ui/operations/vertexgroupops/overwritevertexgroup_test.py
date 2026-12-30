"""Tests for the Overwrite selected operator."""

import os

import bpy

from .... import ObjectService
from .vertexgroup_fixtures import (
    vertexgroupio, temp_root, MPFB_OT_Overwrite_Vertex_Group_Operator,
    create_plain_mesh, add_group, select_group, select_saved_group, set_name,
    run_save, run_overwrite, group_file,
)


def test_overwrite_vertex_group_is_registered():
    assert bpy.ops.mpfb.overwrite_vertex_group is not None
    assert MPFB_OT_Overwrite_Vertex_Group_Operator is not None


def test_overwrite_vertex_group_poll_false_without_a_mesh():
    ObjectService.deselect_and_deactivate_all()
    assert not MPFB_OT_Overwrite_Vertex_Group_Operator.poll(bpy.context)


def test_overwrite_replaces_the_contents_of_the_selected_file(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "first", [1, 2])
    add_group(blender_object, "second", [5, 6, 7])

    select_group("first")
    set_name("the_file")
    result, mock = run_save()
    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()

    select_group("second")
    select_saved_group("the_file")
    result, mock = run_overwrite()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    assert vertexgroupio.read_vertex_group_file(group_file(temp_root, "asset-uuid", "the_file")) == [5, 6, 7]

    # No second file was made from the name field
    directory = os.path.join(str(temp_root), "asset-uuid")
    assert sorted(os.listdir(directory)) == ["the_file.json"]


def test_overwrite_without_a_selected_file_is_refused(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "first", [1, 2])
    select_group("first")

    result, mock = run_overwrite()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "saved vertex group must be chosen")
    assert not os.path.exists(str(temp_root))


def test_overwrite_with_an_empty_group_is_refused_and_leaves_the_file_alone(temp_root):
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "first", [1, 2])
    blender_object.vertex_groups.new(name="empty_group")

    select_group("first")
    set_name("the_file")
    result, mock = run_save()
    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()

    select_group("empty_group")
    select_saved_group("the_file")
    result, mock = run_overwrite()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "no vertices")
    assert vertexgroupio.read_vertex_group_file(group_file(temp_root, "asset-uuid", "the_file")) == [1, 2]
