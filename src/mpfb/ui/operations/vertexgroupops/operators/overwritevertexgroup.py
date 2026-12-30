"""Operator for writing a vertex group over an already saved group file."""

from .....services import LogService
from ..... import ClassManager
from ....pollstrategy import pollstrategy, PollStrategy
from ....mpfboperator import MpfbOperator
from .. import vertexgroupio
from ._savecommon import NO_UUID_MESSAGE, context_for, resolve_source_group, save_group_to_file

_LOG = LogService.get_logger("vertexgroupops.overwritevertexgroup")


@pollstrategy(PollStrategy.ANY_MESH_OBJECT_ACTIVE)
class MPFB_OT_Overwrite_Vertex_Group_Operator(MpfbOperator):
    """Write the selected vertex group of this mesh over the saved group file selected in the load
    list, replacing whatever that file held. The name field is not used"""

    bl_idname = "mpfb.overwrite_vertex_group"
    bl_label = "Overwrite selected"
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

        if not ctx.saved_groups:
            self.report({'ERROR'}, "A saved vertex group must be chosen from the list in order to overwrite it")
            return {'FINISHED'}

        file_path = vertexgroupio.get_file_path(blender_object, str(ctx.saved_groups))
        if file_path is None:
            self.report({'ERROR'}, NO_UUID_MESSAGE)
            return {'FINISHED'}

        save_group_to_file(self, blender_object, group_name, file_path)

        return {'FINISHED'}


ClassManager.add_class(MPFB_OT_Overwrite_Vertex_Group_Operator)
