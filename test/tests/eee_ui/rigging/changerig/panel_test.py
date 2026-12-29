"""Tests for the Change Rig panel and its scene-property registration."""

import bpy
from .... import dynamic_import

CHANGE_RIG_PROPERTIES = dynamic_import(
    "mpfb.ui.rigging.changerig.changerigpanel", "CHANGE_RIG_PROPERTIES"
)
MPFB_PT_Change_Rig_Panel = dynamic_import(
    "mpfb.ui.rigging.changerig.changerigpanel", "MPFB_PT_Change_Rig_Panel"
)
_populate_target_rigs = dynamic_import(
    "mpfb.ui.rigging.changerig.changerigpanel", "_populate_target_rigs"
)


def test_change_rig_panel_is_registered():
    assert hasattr(bpy.types, "MPFB_PT_Change_Rig_Panel")
    assert MPFB_PT_Change_Rig_Panel is not None


def test_change_rig_panel_is_a_child_of_the_rig_panel():
    assert MPFB_PT_Change_Rig_Panel.bl_parent_id == "MPFB_PT_Rig_Panel"


def test_change_rig_scene_properties_are_registered():
    assert CHANGE_RIG_PROPERTIES is not None
    for name in ["MPFB_CHR_target_rig", "MPFB_CHR_change_import_weights",
                 "MPFB_CHR_change_auto_generate", "MPFB_CHR_change_meta_rig_action"]:
        assert hasattr(bpy.types.Scene, name), name + " is not a registered scene property"


def test_target_rig_enum_includes_the_standard_rigs():
    identifiers = [item[0] for item in _populate_target_rigs(None, bpy.context)]
    for name in ["default", "default_no_toes", "game_engine", "cmu_mb", "mixamo", "openpose"]:
        assert name in identifiers
