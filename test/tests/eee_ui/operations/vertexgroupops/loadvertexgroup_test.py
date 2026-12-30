"""Tests for the Load group operator."""

import os

import bpy

from .... import ObjectService
from .vertexgroup_fixtures import (
    vertexgroupio, temp_root, MPFB_OT_Load_Vertex_Group_Operator, MPFB_OT_Delete_Helpers_Operator,
    create_plain_mesh, add_group, group_members, group_weights, select_group, select_saved_group,
    set_name, run_save, run_load, group_file,
)
from ..._helpers import MockOperatorBase, HumanFixture


def test_load_vertex_group_is_registered():
    assert bpy.ops.mpfb.load_vertex_group is not None
    assert MPFB_OT_Load_Vertex_Group_Operator is not None


def test_load_vertex_group_poll_false_without_a_mesh():
    ObjectService.deselect_and_deactivate_all()
    assert not MPFB_OT_Load_Vertex_Group_Operator.poll(bpy.context)


def test_load_vertex_group_is_undoable():
    assert 'UNDO' in MPFB_OT_Load_Vertex_Group_Operator.bl_options


def test_loading_creates_the_group_with_weight_one(temp_root):
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "patch"), [1, 3, 5])
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")

    select_saved_group("patch")
    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    assert blender_object.vertex_groups.get("patch") is not None
    assert group_members(blender_object, "patch") == [1, 3, 5]
    assert group_weights(blender_object, "patch") == [1.0, 1.0, 1.0]
    mock.mock_report.assert_reported('INFO', "patch")
    mock.mock_report.assert_reported('INFO', "3 vertices")


def test_loading_replaces_an_existing_group_of_the_same_name(temp_root):
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "patch"), [1, 3])
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    add_group(blender_object, "patch", [6, 7], weight=0.5)

    select_saved_group("patch")
    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    assert group_members(blender_object, "patch") == [1, 3], "old members survived the replacement"
    assert group_weights(blender_object, "patch") == [1.0, 1.0]
    assert len([group for group in blender_object.vertex_groups if group.name == "patch"]) == 1


def test_loading_skips_indices_beyond_the_mesh_and_says_how_many(temp_root):
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "patch"), [1, 3, 99, 100])
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")

    select_saved_group("patch")
    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    assert group_members(blender_object, "patch") == [1, 3]
    mock.mock_report.assert_reported('WARNING', "2 vertices")


def test_loading_a_file_with_no_usable_index_creates_nothing(temp_root):
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "patch"), [500, 501])
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")

    select_saved_group("patch")
    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "Nothing was created")
    assert blender_object.vertex_groups.get("patch") is None


def test_loading_a_malformed_file_reports_an_error_and_changes_nothing(temp_root):
    file_path = group_file(temp_root, "asset-uuid", "broken")
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    with open(file_path, "w", encoding="utf-8") as json_file:
        json_file.write("{this is not valid json")

    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")
    group_count_before = len(blender_object.vertex_groups)

    select_saved_group("broken")
    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "Could not read")
    assert len(blender_object.vertex_groups) == group_count_before
    assert blender_object.vertex_groups.get("broken") is None


def test_loading_an_empty_file_reports_an_error(temp_root):
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "nothing"), [])
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")

    select_saved_group("nothing")
    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "empty")
    assert blender_object.vertex_groups.get("nothing") is None


def test_loading_without_a_selected_file_is_refused(temp_root):
    create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")

    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_reported('ERROR', "must be chosen")


def test_loading_in_edit_mode_creates_the_group_and_leaves_edit_mode_intact(temp_root):
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "patch"), [1, 3, 5])
    blender_object = create_plain_mesh(vertex_count=8, uuid_value="asset-uuid")

    select_saved_group("patch")
    bpy.ops.object.mode_set(mode='EDIT')
    assert blender_object.mode == 'EDIT'

    result, mock = run_load()

    assert result == {'FINISHED'}
    mock.mock_report.assert_no_errors()
    assert blender_object.mode == 'EDIT', "the operator did not put the object back in edit mode"

    bpy.ops.object.mode_set(mode='OBJECT')
    assert group_members(blender_object, "patch") == [1, 3, 5]


def test_a_group_saved_on_a_full_basemesh_loads_onto_a_stripped_one(temp_root):
    """The body vertices keep their indices when the helpers are deleted, so a body-only group
    still lands on the same vertices. This is the property the range check relies on."""
    body_indices = [10, 200, 3000, 13379]

    with HumanFixture() as fixture:
        add_group(fixture.basemesh, "body_patch", body_indices)
        select_group("body_patch")
        set_name("body_patch")
        result, mock = run_save()
        assert result == {'FINISHED'}
        mock.mock_report.assert_no_errors()

    with HumanFixture() as fixture:
        vertices_before = len(fixture.basemesh.data.vertices)
        assert bpy.ops.mpfb.delete_helpers() == {'FINISHED'}
        assert len(fixture.basemesh.data.vertices) < vertices_before

        ObjectService.activate_blender_object(fixture.basemesh)
        select_saved_group("body_patch")
        result, mock = run_load()

        assert result == {'FINISHED'}
        mock.mock_report.assert_no_errors()
        assert group_members(fixture.basemesh, "body_patch") == body_indices


def test_a_group_containing_helper_vertices_is_trimmed_on_a_stripped_basemesh(temp_root):
    with HumanFixture() as fixture:
        add_group(fixture.basemesh, "mixed_patch", [10, 200, 13380, 19157])
        select_group("mixed_patch")
        set_name("mixed_patch")
        result, mock = run_save()
        assert result == {'FINISHED'}
        mock.mock_report.assert_no_errors()

    with HumanFixture() as fixture:
        assert bpy.ops.mpfb.delete_helpers() == {'FINISHED'}
        ObjectService.activate_blender_object(fixture.basemesh)

        select_saved_group("mixed_patch")
        result, mock = run_load()

        assert result == {'FINISHED'}
        mock.mock_report.assert_reported('WARNING', "2 vertices")
        assert group_members(fixture.basemesh, "mixed_patch") == [10, 200]
