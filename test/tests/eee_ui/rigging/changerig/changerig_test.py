"""Tests for the Change Rig operator."""

import bpy
from .... import dynamic_import, ObjectService, RigService
from ..._helpers import MockOperatorBase, HumanFixture, HumanWithRigFixture

MPFB_OT_ChangeRigOperator = dynamic_import(
    "mpfb.ui.rigging.changerig.operators.changerig", "MPFB_OT_ChangeRigOperator"
)
CHANGE_RIG_PROPERTIES = dynamic_import(
    "mpfb.ui.rigging.changerig.changerigpanel", "CHANGE_RIG_PROPERTIES"
)


def test_change_rig_is_registered():
    assert bpy.ops.mpfb.change_rig is not None
    assert MPFB_OT_ChangeRigOperator is not None


def test_change_rig_poll_false_no_active_object():
    ObjectService.deselect_and_deactivate_all()
    assert not MPFB_OT_ChangeRigOperator.poll(bpy.context)


def test_change_rig_poll_true_with_rig():
    with HumanWithRigFixture():
        assert MPFB_OT_ChangeRigOperator.poll(bpy.context)


def test_change_rig_refuses_a_character_without_a_rig():
    with HumanFixture():
        CHANGE_RIG_PROPERTIES.set_value("target_rig", "game_engine", entity_reference=bpy.context.scene)
        mockself = MockOperatorBase()
        result = MPFB_OT_ChangeRigOperator.hardened_execute(mockself, bpy.context)
        assert result == {"FINISHED"}
        mockself.mock_report.assert_reported("ERROR", "no rig")


def test_change_rig_executes_with_a_rigged_character():
    with HumanWithRigFixture() as fixture:
        CHANGE_RIG_PROPERTIES.set_value("target_rig", "game_engine", entity_reference=bpy.context.scene)
        CHANGE_RIG_PROPERTIES.set_value("change_import_weights", True, entity_reference=bpy.context.scene)
        ObjectService.activate_blender_object(fixture.basemesh, deselect_all=True)

        mockself = MockOperatorBase()
        result = MPFB_OT_ChangeRigOperator.hardened_execute(mockself, bpy.context)

        assert result == {"FINISHED"}
        mockself.mock_report.assert_no_errors()

        new_rig = fixture.basemesh.parent
        assert new_rig is not None and new_rig.type == "ARMATURE"
        assert RigService.identify_rig(new_rig) == "game_engine"
