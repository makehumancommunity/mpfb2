"""Operator for recreating a saved vertex group on the active mesh."""

import os

from .....services import LogService
from .....services import MeshService
from ..... import ClassManager
from ....pollstrategy import pollstrategy, PollStrategy
from ....mpfboperator import MpfbOperator
from .. import vertexgroupio
from ._savecommon import context_for

_LOG = LogService.get_logger("vertexgroupops.loadvertexgroup")


@pollstrategy(PollStrategy.ANY_MESH_OBJECT_ACTIVE)
class MPFB_OT_Load_Vertex_Group_Operator(MpfbOperator):
    """Recreate the selected saved vertex group on this mesh, named after the file it was saved
    as. Every vertex in it gets weight 1.0. An existing group of that name is replaced outright,
    discarding whatever was painted into it"""

    bl_idname = "mpfb.load_vertex_group"
    bl_label = "Load group"
    bl_options = {'REGISTER', 'UNDO'}

    def get_logger(self):
        return _LOG

    def hardened_execute(self, context):
        _LOG.enter()

        blender_object = context.active_object
        ctx = context_for(context)

        saved_name = ctx.saved_groups
        if not saved_name:
            self.report({'ERROR'}, "A saved vertex group must be chosen from the list")
            return {'FINISHED'}

        file_path = vertexgroupio.get_file_path(blender_object, str(saved_name))
        if file_path is None:
            self.report({'ERROR'}, "This mesh has no uuid, so there are no saved groups to load. "
                        "Use the \"Generate UUID\" button on the MakeClothes panel to give it one.")
            return {'FINISHED'}

        if not os.path.exists(file_path):
            self.report({'ERROR'}, "There is no saved vertex group at " + file_path)
            return {'FINISHED'}

        try:
            indices = vertexgroupio.read_vertex_group_file(file_path)
        except (OSError, ValueError) as exception:
            self.report({'ERROR'}, "Could not read " + file_path + ": " + str(exception))
            return {'FINISHED'}

        if not indices:
            self.report({'ERROR'}, "The saved vertex group \"" + str(saved_name) + "\" is empty")
            return {'FINISHED'}

        group_name = str(saved_name)

        with vertexgroupio.object_mode(blender_object):
            in_range, out_of_range = vertexgroupio.split_indices_by_range(blender_object, indices)

            if not in_range:
                self.report({'ERROR'}, "Not one of the " + str(len(out_of_range)) + " vertices in \"" + group_name
                            + "\" exists on this mesh. The group was saved from a different mesh. Nothing was created.")
                return {'FINISHED'}

            MeshService.create_vertex_group(
                blender_object,
                group_name,
                [(index, 1.0) for index in in_range],
                nuke_existing_group=True)

        if out_of_range:
            self.report({'WARNING'}, str(len(out_of_range)) + " vertices in \"" + group_name
                        + "\" do not exist on this mesh and were skipped.")

        self.report({'INFO'}, "Loaded vertex group \"" + group_name + "\" with " + str(len(in_range)) + " vertices")

        return {'FINISHED'}


ClassManager.add_class(MPFB_OT_Load_Vertex_Group_Operator)
