"""UI for saving a vertex group to file and loading it back onto a mesh."""

import os, bpy

from .... import ClassManager
from ....services import LogService
from ....services import ObjectService
from ....services import SceneConfigSet
from ....services import UiService
from ...abstractpanel import Abstract_Panel
from . import vertexgroupio

_LOG = LogService.get_logger("vertexgroupops.vertexgroupopspanel")

_LOC = os.path.dirname(__file__)
VERTEX_GROUP_PROPERTIES_DIR = os.path.join(_LOC, "properties")
VERTEX_GROUP_PROPERTIES = SceneConfigSet.from_definitions_in_json_directory(VERTEX_GROUP_PROPERTIES_DIR, prefix="VGO_")

_ENUM_ITEM_CACHE: dict[str, list[tuple[str, str, str]]] = {"available_groups": [], "saved_groups": []}
"""The lists most recently returned from the enum callbacks.

Blender does not take ownership of the strings in the list an enum items callback returns, so a
list which is built and dropped inside the callback can leave the dropdown showing garbage. Keeping
the last list alive here is the usual remedy.
"""


def _active_object(context):
    """The object the panel acts on: whatever is active, as long as it is a mesh."""
    ctx = context if context is not None else bpy.context
    if ctx is None:
        return None
    blender_object = ctx.active_object
    if not ObjectService.object_is_any_mesh(blender_object):
        return None
    return blender_object


def _populate_available_groups(self, context):
    """The save dropdown: the vertex groups of the active mesh which are the user's own."""
    _LOG.enter()

    blender_object = _active_object(context)

    show_all = False
    ctx = context if context is not None else bpy.context
    if ctx is not None and ctx.scene is not None:
        show_all = bool(VERTEX_GROUP_PROPERTIES.get_value("show_all_groups", entity_reference=ctx.scene))

    names = vertexgroupio.get_selectable_group_names(blender_object, show_all=show_all)

    items = [(name, name, "Vertex group " + name) for name in names]
    _ENUM_ITEM_CACHE["available_groups"] = items

    return items


def _populate_saved_groups(self, context):
    """The load dropdown: the group files saved for the active mesh.

    No filter is needed here. This lists files, and no group MPFB created was ever saved to one.
    """
    _LOG.enter()

    blender_object = _active_object(context)

    names = vertexgroupio.get_saved_group_names(blender_object)

    items = [(name, name, "Saved vertex group " + name) for name in names]
    _ENUM_ITEM_CACHE["saved_groups"] = items

    return items


_AVAILABLE_GROUPS_PROP = {
    "type": "enum",
    "name": "available_groups",
    "description": "Which vertex group of the active mesh should be saved",
    "label": "Group",
    "default": None
    }
VERTEX_GROUP_PROPERTIES.add_property(_AVAILABLE_GROUPS_PROP, _populate_available_groups)

_SAVED_GROUPS_PROP = {
    "type": "enum",
    "name": "saved_groups",
    "description": "Which saved vertex group should be loaded onto the active mesh, or overwritten",
    "label": "Saved group",
    "default": None
    }
VERTEX_GROUP_PROPERTIES.add_property(_SAVED_GROUPS_PROP, _populate_saved_groups)


class MPFB_PT_Vertex_Group_Ops_Panel(Abstract_Panel):
    """Save a vertex group of the active mesh to file, and load a saved group back onto it."""

    bl_label = "Vertex groups"
    bl_category = UiService.get_value("OPERATIONSCATEGORY")
    bl_options = {'DEFAULT_CLOSED'}
    bl_parent_id = "MPFB_PT_Operations_Panel"

    def _save_box(self, scene, layout):
        _LOG.enter()
        VERTEX_GROUP_PROPERTIES.draw_properties(scene, layout, ["show_all_groups", "available_groups", "name"])
        layout.operator("mpfb.save_vertex_group")
        layout.operator("mpfb.overwrite_vertex_group")

    def _load_box(self, scene, layout):
        _LOG.enter()
        VERTEX_GROUP_PROPERTIES.draw_properties(scene, layout, ["saved_groups"])
        layout.operator("mpfb.load_vertex_group")

    def draw(self, context):
        """Draw the save box and the load box, or the reason neither can be used."""
        _LOG.enter()

        layout = self.layout
        scene = context.scene

        blender_object = _active_object(context)
        if blender_object is None:
            return

        if vertexgroupio.get_object_directory_name(blender_object) is None:
            box = self.create_box(layout, "Mesh needs uuid", "ERROR")
            box.label(text="Only a basemesh can be")
            box.label(text="saved from without one.")
            box.label(text="Use \"Generate UUID\" on")
            box.label(text="the MakeClothes panel.")
            return

        self._save_box(scene, self.create_box(layout, "Save group", "EXPORT"))
        self._load_box(scene, self.create_box(layout, "Load group", "IMPORT"))

    @classmethod
    def poll(cls, context):
        """The panel acts on the active object, so it is only shown when that object is a mesh."""
        return bool(ObjectService.object_is_any_mesh(context.active_object))


ClassManager.add_class(MPFB_PT_Vertex_Group_Ops_Panel)
