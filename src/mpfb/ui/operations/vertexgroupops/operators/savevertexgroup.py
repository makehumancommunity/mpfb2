"""Operator for saving a vertex group of the active mesh to a new file."""

import os

from .....services import LogService
from ..... import ClassManager
from ....pollstrategy import pollstrategy, PollStrategy
from ....mpfboperator import MpfbOperator
from .. import vertexgroupio
from ._savecommon import NO_UUID_MESSAGE, context_for, resolve_source_group, save_group_to_file

_LOG = LogService.get_logger("vertexgroupops.savevertexgroup")


@pollstrategy(PollStrategy.ANY_MESH_OBJECT_ACTIVE)
class MPFB_OT_Save_Vertex_Group_Operator(MpfbOperator):
    """Save the selected vertex group of this mesh to a new file under the given name, so that it
    can be recreated on another mesh of the same kind later. Only the membership of the group is
    saved, not the weights"""

    bl_idname = "mpfb.save_vertex_group"
    bl_label = "Save group"
    bl_options = {'REGISTER'}

    def get_logger(self):
        return _LOG

    def hardened_execute(self, context):
        _LOG.enter()

        blender_object = context.active_object
        ctx = context_for(context)

        group_name = resolve_source_group(self, blender_object, ctx.available_groups)
        if group_name is None:
            return {'FINISHED'}

        name_error = vertexgroupio.validate_name(ctx.name)
        if name_error:
            self.report({'ERROR'}, name_error)
            return {'FINISHED'}

        file_path = vertexgroupio.get_file_path(blender_object, str(ctx.name).strip())
        if file_path is None:
            self.report({'ERROR'}, NO_UUID_MESSAGE)
            return {'FINISHED'}

        if os.path.exists(file_path):
            self.report({'ERROR'}, "A vertex group file with that name already exists. "
                        "Use \"Overwrite selected\" to replace it.")
            return {'FINISHED'}

        save_group_to_file(self, blender_object, group_name, file_path)

        return {'FINISHED'}


ClassManager.add_class(MPFB_OT_Save_Vertex_Group_Operator)
