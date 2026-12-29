"""Change rig sub-panel: replace the rig on a character which already has one."""

import os
from .... import ClassManager
from ....services import LogService
from ....services import UiService
from ....services import ObjectService
from ....services import SceneConfigSet
from ....services import SystemService
from ...abstractpanel import Abstract_Panel

_LOG = LogService.get_logger("changerig.changerigpanel")

_LOC = os.path.dirname(__file__)
CHANGE_RIG_PROPERTIES_DIR = os.path.join(_LOC, "properties")
CHANGE_RIG_PROPERTIES = SceneConfigSet.from_definitions_in_json_directory(CHANGE_RIG_PROPERTIES_DIR, prefix="CHR_")

_STANDARD_RIGS = [
    ("default", "Default", "The default makehuman rig"),
    ("default_no_toes", "Default (no toes)", "The default makehuman rig, but without toe bones"),
    ("game_engine", "Game engine", "The game engine rig"),
    ("game_engine_with_breast", "Game engine (with breast)", "The game engine rig with breast"),
    ("cmu_mb", "CMU MB", "The CMU MB rig"),
    ("mixamo", "Mixamo", "The Mixamo rig"),
    ("mixamo_unity", "Mixamo (unity extensions)", "The Mixamo rig with extra bones for unity"),
    ("openpose", "OpenPose", "OpenPose BODY_25 rig (without hands)"),
    ]
"""The standard rigs, in the same order and with the same labels as the standard rig sub-panel.

Deliberately a copy rather than a read of that panel's enum: this list has to be interleaved with
the rigify and custom rigs into one enum, and the identifiers used here carry the "rigify." and
"custom." prefixes that HumanService.change_rig() expects, which the per-kind panels do not."""

_RIGIFY_RIGS = [
    ("rigify.human_toes", "Rigify: Default", "The default makehuman rigify rig"),
    ("rigify.human", "Rigify: Default (no toes)", "The default makehuman rigify rig, but without toe bones"),
    ]
"""The rigify meta rigs, labelled as in the rigify rig sub-panel but with the rig name prefixed."""


def _populate_target_rigs(self, context):
    """Build the enum of every rig a character can be changed to.

    Rigify entries are left out when the addon is not enabled, since the operator would only refuse
    them, and the custom rigs are read from the user library every time the enum is drawn.
    """
    from ....services import AssetService  # pylint: disable=C0415

    items = []

    for index, (identifier, label, description) in enumerate(_STANDARD_RIGS):
        items.append((identifier, label, description, index))

    if SystemService.check_for_rigify():
        for index, (identifier, label, description) in enumerate(_RIGIFY_RIGS):
            items.append((identifier, label, description, len(_STANDARD_RIGS) + index))

    for index, rig_info in enumerate(AssetService.get_custom_rigs()):
        name = str(rig_info["name"])
        items.append(("custom." + name, "Custom: " + name, "A custom rig from the user library",
                      len(_STANDARD_RIGS) + len(_RIGIFY_RIGS) + index))

    return items


_TARGET_RIG_PROP = {
    "type": "enum",
    "name": "target_rig",
    "description": "Which rig should the character be changed to?",
    "label": "Change to",
    "default": None
    }

CHANGE_RIG_PROPERTIES.add_property(_TARGET_RIG_PROP, _populate_target_rigs)


class MPFB_PT_Change_Rig_Panel(Abstract_Panel):
    """Replace the rig of a finished character with another rig, keeping the assets rigged."""

    bl_label = "Change rig"
    bl_category = UiService.get_value("MODELCATEGORY")
    bl_parent_id = "MPFB_PT_Rig_Panel"
    bl_options = {'DEFAULT_CLOSED'}

    def _change_rig(self, scene, layout, is_rigify_target):
        props = ["target_rig", "change_import_weights"]

        if is_rigify_target:
            props.append("change_auto_generate")
            props.append("change_meta_rig_action")

        CHANGE_RIG_PROPERTIES.draw_properties(scene, layout, props)
        layout.operator("mpfb.change_rig")

    def _warnings(self, layout):
        box = self.create_box(layout, "This will discard")
        box.label(text="The current pose,")
        box.label(text="hand-painted weights and")
        box.label(text="manual rig changes.")

    def draw(self, context):
        _LOG.enter()
        layout = self.layout
        scene = context.scene

        if context.active_object is None:
            _LOG.debug("There is no active object")
            return

        armature_object = ObjectService.find_object_of_type_amongst_nearest_relatives(context.active_object, "Skeleton")
        _LOG.debug("Armature object", armature_object)

        if not armature_object:
            layout.label(text="The character has no rig yet.")
            return

        target_rig = CHANGE_RIG_PROPERTIES.get_value("target_rig", entity_reference=scene)
        self._change_rig(scene, layout, bool(target_rig) and str(target_rig).startswith("rigify."))
        self._warnings(layout)


ClassManager.add_class(MPFB_PT_Change_Rig_Panel)
