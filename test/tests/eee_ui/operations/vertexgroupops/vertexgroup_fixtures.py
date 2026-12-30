"""Shared fixtures and helpers for the vertex group save/load tests.

Every test which touches the file system goes through the temp_root fixture, which redirects the
storage root away from the user's real config directory. Nothing here ever writes to
LocationService.get_user_config().
"""

import os
import sys

import bpy
import pytest

from .... import dynamic_import, ObjectService
from ..._helpers import MockOperatorBase, HumanFixture, HumanWithRigFixture, HumanWithRigAndClothesFixture


def mpfb_module(absolute_package_str):
    """The loaded MPFB module whose name ends with the given string."""
    for name, module in list(sys.modules.items()):
        if name.endswith(absolute_package_str):
            return module
    raise ValueError(f"No module found with name ending in {absolute_package_str}")


vertexgroupio = mpfb_module("mpfb.ui.operations.vertexgroupops.vertexgroupio")

VERTEX_GROUP_PROPERTIES = dynamic_import(
    "mpfb.ui.operations.vertexgroupops.vertexgroupopspanel", "VERTEX_GROUP_PROPERTIES"
)
MPFB_PT_Vertex_Group_Ops_Panel = dynamic_import(
    "mpfb.ui.operations.vertexgroupops.vertexgroupopspanel", "MPFB_PT_Vertex_Group_Ops_Panel"
)
MPFB_OT_Save_Vertex_Group_Operator = dynamic_import(
    "mpfb.ui.operations.vertexgroupops.operators.savevertexgroup", "MPFB_OT_Save_Vertex_Group_Operator"
)
MPFB_OT_Overwrite_Vertex_Group_Operator = dynamic_import(
    "mpfb.ui.operations.vertexgroupops.operators.overwritevertexgroup", "MPFB_OT_Overwrite_Vertex_Group_Operator"
)
MPFB_OT_Load_Vertex_Group_Operator = dynamic_import(
    "mpfb.ui.operations.vertexgroupops.operators.loadvertexgroup", "MPFB_OT_Load_Vertex_Group_Operator"
)
MPFB_OT_Delete_Helpers_Operator = dynamic_import(
    "mpfb.ui.operations.basemeshops.operators.deletehelpers", "MPFB_OT_Delete_Helpers_Operator"
)
GeneralObjectProperties = dynamic_import("mpfb.entities.objectproperties", "GeneralObjectProperties")
MeshService = dynamic_import("mpfb.services.meshservice", "MeshService")

# A uuid which MPFB's own data defines extra vertex groups for. Used to check that those groups are
# filtered out of the save dropdown.
PROXY_UUID_WITH_EXTRA_GROUPS = "a68d9183-6abd-4a11-95a9-f082efd5d25b"


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    """Redirect the vertex group storage root into a temp directory, and reset the panel properties.

    The scene survives from one test to the next, so the properties are reset here rather than
    being left as the previous test set them.
    """
    root = tmp_path / "vertex_groups"
    monkeypatch.setattr(vertexgroupio, "get_vertex_groups_root", lambda: str(root))
    scene = bpy.context.scene
    VERTEX_GROUP_PROPERTIES.set_value("show_all_groups", False, entity_reference=scene)
    VERTEX_GROUP_PROPERTIES.set_value("name", "", entity_reference=scene)
    yield root


def basemesh_dir(root):
    """The subdirectory a basemesh's groups are saved in."""
    return os.path.join(str(root), vertexgroupio.BASEMESH_DIR_NAME)


def group_file(root, directory_name, name):
    """The full path of a saved group file."""
    return os.path.join(str(root), directory_name, name + ".json")


def create_plain_mesh(name="plain_mesh", vertex_count=10, uuid_value=None):
    """Create and activate a mesh object which is not a MakeHuman object, with loose vertices."""
    mesh = bpy.data.meshes.new(name + "_data")
    mesh.from_pydata([(float(index), 0.0, 0.0) for index in range(vertex_count)], [], [])
    mesh.update()

    blender_object = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(blender_object)
    ObjectService.activate_blender_object(blender_object)

    if uuid_value:
        GeneralObjectProperties.set_value("uuid", uuid_value, entity_reference=blender_object)

    return blender_object


def add_group(blender_object, name, indices, weight=1.0):
    """Add a vertex group with the given members, all at the same weight."""
    group = blender_object.vertex_groups.new(name=name)
    for index in indices:
        group.add([index], weight, 'REPLACE')
    return group


def group_members(blender_object, name):
    """The sorted vertex indices of a vertex group on the object."""
    return sorted(int(index) for index, _weight in MeshService.find_vertices_in_vertex_group(blender_object, name))


def group_weights(blender_object, name):
    """The weights of a vertex group on the object, in vertex index order."""
    pairs = sorted(MeshService.find_vertices_in_vertex_group(blender_object, name))
    return [float(weight) for _index, weight in pairs]


def select_group(group_name):
    """Set the save dropdown to the given vertex group of the active object."""
    VERTEX_GROUP_PROPERTIES.set_value("available_groups", group_name, entity_reference=bpy.context.scene)


def select_saved_group(name):
    """Set the load dropdown to the given saved group file."""
    VERTEX_GROUP_PROPERTIES.set_value("saved_groups", name, entity_reference=bpy.context.scene)


def set_name(name):
    """Set the name field used when saving a new file."""
    VERTEX_GROUP_PROPERTIES.set_value("name", name, entity_reference=bpy.context.scene)


def set_show_all(show_all):
    """Set the "Show all groups" toggle."""
    VERTEX_GROUP_PROPERTIES.set_value("show_all_groups", bool(show_all), entity_reference=bpy.context.scene)


def run_save():
    """Run the save operator against a mock, and return (result, mock)."""
    mock = MockOperatorBase()
    result = MPFB_OT_Save_Vertex_Group_Operator.hardened_execute(mock, bpy.context)
    return result, mock


def run_overwrite():
    """Run the overwrite operator against a mock, and return (result, mock)."""
    mock = MockOperatorBase()
    result = MPFB_OT_Overwrite_Vertex_Group_Operator.hardened_execute(mock, bpy.context)
    return result, mock


def run_load():
    """Run the load operator against a mock, and return (result, mock)."""
    mock = MockOperatorBase()
    result = MPFB_OT_Load_Vertex_Group_Operator.hardened_execute(mock, bpy.context)
    return result, mock


def available_group_names():
    """The identifiers the save dropdown currently offers."""
    panel_module = mpfb_module("mpfb.ui.operations.vertexgroupops.vertexgroupopspanel")
    return [item[0] for item in panel_module._populate_available_groups(bpy.context.scene, bpy.context)]  # pylint: disable=W0212


def saved_group_names():
    """The identifiers the load dropdown currently offers."""
    panel_module = mpfb_module("mpfb.ui.operations.vertexgroupops.vertexgroupopspanel")
    return [item[0] for item in panel_module._populate_saved_groups(bpy.context.scene, bpy.context)]  # pylint: disable=W0212
