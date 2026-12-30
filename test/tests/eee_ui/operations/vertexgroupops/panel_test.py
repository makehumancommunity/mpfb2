"""Tests for the Vertex groups panel: registration, properties and the two dropdowns."""

import bpy

from .... import dynamic_import, ObjectService
from .vertexgroup_fixtures import (
    vertexgroupio, temp_root, VERTEX_GROUP_PROPERTIES, MPFB_PT_Vertex_Group_Ops_Panel,
    create_plain_mesh, add_group, available_group_names, saved_group_names, select_group,
    set_name, set_show_all, run_save, group_file, PROXY_UUID_WITH_EXTRA_GROUPS,
)
from ..._helpers import HumanFixture, HumanWithRigFixture, HumanWithRigAndClothesFixture, borrow_operator_methods

Abstract_Panel = dynamic_import("mpfb.ui.abstractpanel", "Abstract_Panel")


def test_vertex_group_panel_is_registered():
    assert hasattr(bpy.types, "MPFB_PT_Vertex_Group_Ops_Panel")
    assert MPFB_PT_Vertex_Group_Ops_Panel is not None


def test_vertex_group_panel_is_a_child_of_operations():
    assert MPFB_PT_Vertex_Group_Ops_Panel.bl_parent_id == "MPFB_PT_Operations_Panel"
    assert MPFB_PT_Vertex_Group_Ops_Panel.bl_options == {'DEFAULT_CLOSED'}


def test_vertex_group_scene_properties_are_registered():
    assert hasattr(bpy.types.Scene, "MPFB_VGO_name")
    assert hasattr(bpy.types.Scene, "MPFB_VGO_show_all_groups")
    assert hasattr(bpy.types.Scene, "MPFB_VGO_available_groups")
    assert hasattr(bpy.types.Scene, "MPFB_VGO_saved_groups")


def test_panel_poll_false_without_a_mesh():
    ObjectService.deselect_and_deactivate_all()
    assert not MPFB_PT_Vertex_Group_Ops_Panel.poll(bpy.context)


def test_panel_poll_true_for_any_mesh():
    create_plain_mesh()
    assert MPFB_PT_Vertex_Group_Ops_Panel.poll(bpy.context)


def test_panel_poll_false_for_an_armature():
    armature = bpy.data.armatures.new("panel_test_armature")
    armature_object = bpy.data.objects.new("panel_test_armature", armature)
    bpy.context.scene.collection.objects.link(armature_object)
    ObjectService.activate_blender_object(armature_object)
    assert not MPFB_PT_Vertex_Group_Ops_Panel.poll(bpy.context)


def test_save_dropdown_excludes_basemesh_metadata_and_bone_groups(temp_root):
    with HumanWithRigFixture() as fixture:
        ObjectService.activate_blender_object(fixture.basemesh)
        add_group(fixture.basemesh, "my_own_group", [0, 1, 2])

        offered = available_group_names()

        assert "my_own_group" in offered
        assert "body" not in offered
        assert "HelperGeometry" not in offered
        assert "JointCubes" not in offered

        bone_names = {bone.name for bone in fixture.rig.data.bones}
        assert bone_names, "the fixture rig has no bones"
        assert not bone_names.intersection(offered)

        # The filter is doing real work: the basemesh carries hundreds of groups MPFB put there
        assert len(fixture.basemesh.vertex_groups) > len(offered) + 100


def test_save_dropdown_with_show_all_lists_the_builtin_groups_too(temp_root):
    with HumanWithRigFixture() as fixture:
        ObjectService.activate_blender_object(fixture.basemesh)
        add_group(fixture.basemesh, "my_own_group", [0, 1, 2])

        set_show_all(True)
        offered = available_group_names()

        assert "my_own_group" in offered
        assert "body" in offered
        assert "HelperGeometry" in offered
        assert len(offered) == len(fixture.basemesh.vertex_groups)


def test_a_group_named_like_a_builtin_can_be_saved_with_show_all(temp_root):
    with HumanFixture() as fixture:
        # "lips" is one of the extra groups the basemesh comes with, so the filter hides it
        assert "lips" not in available_group_names()

        set_show_all(True)
        assert "lips" in available_group_names()

        select_group("lips")
        set_name("lips_copy")
        result, mock = run_save()

        assert result == {'FINISHED'}
        mock.mock_report.assert_no_errors()
        assert vertexgroupio.read_vertex_group_file(group_file(temp_root, "hm08", "lips_copy"))


def test_save_dropdown_on_a_fitted_asset_excludes_its_bone_groups(temp_root):
    with HumanWithRigAndClothesFixture() as fixture:
        ObjectService.activate_blender_object(fixture.clothes)
        add_group(fixture.clothes, "my_own_group", [0])

        offered = available_group_names()

        assert "my_own_group" in offered
        bone_names = {bone.name for bone in fixture.rig.data.bones}
        assert not bone_names.intersection(offered)


def test_save_dropdown_excludes_the_extra_groups_mpfb_data_defines_for_the_uuid(temp_root):
    blender_object = create_plain_mesh(uuid_value=PROXY_UUID_WITH_EXTRA_GROUPS)
    add_group(blender_object, "lips", [0, 1])
    add_group(blender_object, "fingernails", [2])
    add_group(blender_object, "my_own_group", [3])

    offered = available_group_names()

    assert offered == ["my_own_group"]

    set_show_all(True)
    assert sorted(available_group_names()) == ["fingernails", "lips", "my_own_group"]


def test_save_dropdown_is_empty_without_an_active_mesh(temp_root):
    ObjectService.deselect_and_deactivate_all()
    assert available_group_names() == []


def test_load_dropdown_only_lists_groups_from_the_active_objects_directory(temp_root):
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "hm08", "basemesh_group"), [1, 2])
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "asset_group"), [3, 4])

    with HumanFixture() as fixture:
        assert saved_group_names() == ["basemesh_group"]

    blender_object = create_plain_mesh(uuid_value="asset-uuid")
    assert saved_group_names() == ["asset_group"]

    other = create_plain_mesh(name="other_mesh", uuid_value="unused-uuid")
    assert saved_group_names() == []


def test_load_dropdown_ignores_files_which_are_not_json(temp_root):
    import os
    directory = os.path.join(str(temp_root), "asset-uuid")
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "notes.txt"), "w", encoding="utf-8") as text_file:
        text_file.write("not a group")
    vertexgroupio.write_vertex_group_file(group_file(temp_root, "asset-uuid", "real_group"), [1])

    create_plain_mesh(uuid_value="asset-uuid")
    assert saved_group_names() == ["real_group"]


class FakeLayout:
    """A stand-in for a UILayout, recording what a panel draws on it.

    Blender gives no real UILayout in background mode, so the panel's draw() cannot be exercised
    against one. This records the calls instead, and checks as it goes that every property drawn
    really exists on the entity and that every operator drawn is really registered -- which is what
    a typo in draw() would break, and what no other test here would catch.
    """

    def __init__(self, recorded=None):
        self.recorded = [] if recorded is None else recorded

    def box(self):
        return FakeLayout(self.recorded)

    def label(self, text="", icon=None):
        self.recorded.append(("label", text))

    def prop(self, entity, property_name, **kwargs):
        assert hasattr(entity, property_name), f"draw() asked for a property which does not exist: {property_name}"
        self.recorded.append(("prop", property_name))

    def operator(self, bl_idname, **kwargs):
        module, name = bl_idname.split(".", 1)
        assert hasattr(getattr(bpy.ops, module), name), f"draw() asked for an unregistered operator: {bl_idname}"
        self.recorded.append(("operator", bl_idname))
        return self


class PanelStub:
    """A plain object standing in for "self" in the panel's draw(), with a recording layout.

    A registered Blender panel cannot be instantiated from Python, so its draw methods are borrowed
    onto this class by name, the way the batch operator stub borrows MpfbOperator's. The list is
    explicit so that renaming one of them breaks these tests loudly.
    """

    def __init__(self):
        self.layout = FakeLayout()

    @property
    def recorded(self):
        return self.layout.recorded


borrow_operator_methods(PanelStub, MPFB_PT_Vertex_Group_Ops_Panel, ["draw", "_save_box", "_load_box"])
borrow_operator_methods(PanelStub, Abstract_Panel, ["create_box", "_create_box"])


def test_draw_on_a_basemesh_shows_the_save_and_load_controls(temp_root):
    with HumanFixture() as fixture:
        panel = PanelStub()
        panel.draw(bpy.context)

        assert ("prop", "MPFB_VGO_show_all_groups") in panel.recorded
        assert ("prop", "MPFB_VGO_available_groups") in panel.recorded
        assert ("prop", "MPFB_VGO_name") in panel.recorded
        assert ("prop", "MPFB_VGO_saved_groups") in panel.recorded
        assert ("operator", "mpfb.save_vertex_group") in panel.recorded
        assert ("operator", "mpfb.overwrite_vertex_group") in panel.recorded
        assert ("operator", "mpfb.load_vertex_group") in panel.recorded


def test_draw_on_a_mesh_without_a_uuid_says_so_and_offers_nothing(temp_root):
    create_plain_mesh()

    panel = PanelStub()
    panel.draw(bpy.context)

    labels = " ".join(text for kind, text in panel.recorded if kind == "label")
    assert "uuid" in labels
    assert "Generate UUID" in labels
    assert not [entry for entry in panel.recorded if entry[0] == "operator"]
    assert not [entry for entry in panel.recorded if entry[0] == "prop"]


def test_draw_without_an_active_object_draws_nothing(temp_root):
    ObjectService.deselect_and_deactivate_all()

    panel = PanelStub()
    panel.draw(bpy.context)

    assert panel.recorded == []
