"""Operator for changing the rig on a character which already has one."""

from .....services import HumanService
from .....services import LogService
from .....services import ObjectService
from ..... import ClassManager
from ....pollstrategy import pollstrategy, PollStrategy
from ....mpfboperator import MpfbOperator
from ....mpfbcontext import MpfbContext

_LOG = LogService.get_logger("changerig.change_rig")


@pollstrategy(PollStrategy.BASEMESH_OR_BODY_PROXY_OR_SKELETON_ACTIVE)
class MPFB_OT_ChangeRigOperator(MpfbOperator):
    """Replace the rig with another one and re-rig every asset on the character. The current pose,
    any hand-painted weights and any manual changes to the old rig are discarded. Rig helpers are
    only rebuilt when the new rig can reproduce them"""

    bl_idname = "mpfb.change_rig"
    bl_label = "Change rig"
    bl_options = {'REGISTER', 'UNDO'}

    def get_logger(self):
        return _LOG

    def hardened_execute(self, context):
        from ...changerig.changerigpanel import CHANGE_RIG_PROPERTIES  # pylint: disable=C0415

        ctx = MpfbContext(context=context, scene_properties=CHANGE_RIG_PROPERTIES)

        if ctx.basemesh is None:
            self.report({'ERROR'}, "Could not find the base mesh of the character")
            return {'FINISHED'}

        if ObjectService.find_object_of_type_amongst_nearest_relatives(ctx.active_object, "Skeleton") is None:
            self.report({'ERROR'}, "The character has no rig, so there is no rig to change")
            return {'FINISHED'}

        if not ctx.target_rig or ctx.target_rig == "NONE":
            self.report({'ERROR'}, "No target rig was selected")
            return {'FINISHED'}

        report = HumanService.change_rig(
            ctx.active_object,
            ctx.target_rig,
            import_weights=ctx.change_import_weights,
            generate_rigify=ctx.change_auto_generate,
            meta_rig_action=ctx.change_meta_rig_action,
            operator=self)

        if not report["performed"]:
            # change_rig() has already reported the reason through this operator
            return {'FINISHED'}

        self.report({'INFO'}, "The rig was changed to " + str(ctx.target_rig))
        return {'FINISHED'}


ClassManager.add_class(MPFB_OT_ChangeRigOperator)
