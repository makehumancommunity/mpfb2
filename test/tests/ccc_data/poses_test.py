"""Tests for the poses which are bundled with MPFB."""

import bpy, json, math, os, pytest
from .. import HumanService
from .. import LocationService
from .. import ObjectService
from .. import RigService

# The upper and lower arm bones of each standard rig which has a T-pose
_ARM_BONES = {
    "cmu_mb": ["LeftArm", "LeftForeArm", "RightArm", "RightForeArm"],
    "default": ["upperarm01.L", "lowerarm01.L", "upperarm01.R", "lowerarm01.R"],
    "game_engine": ["upperarm_l", "lowerarm_l", "upperarm_r", "lowerarm_r"],
    "game_engine_with_breast": ["upperarm_l", "lowerarm_l", "upperarm_r", "lowerarm_r"],
    "mixamo": ["mixamorig:LeftArm", "mixamorig:LeftForeArm", "mixamorig:RightArm", "mixamorig:RightForeArm"],
    "mixamo_unity": ["mixamorig:LeftArm", "mixamorig:LeftForeArm", "mixamorig:RightArm", "mixamorig:RightForeArm"]
}


@pytest.mark.parametrize("rig_name", sorted(_ARM_BONES))
def test_t_pose_puts_the_arms_straight_out(rig_name):
    """t-pose.json"""
    basemesh = HumanService.create_human()
    rig = HumanService.add_builtin_rig(basemesh, rig_name)
    assert rig is not None

    # The apply pose panel looks for poses in a directory named after the identified rig type
    pose_dir = os.path.join(LocationService.get_mpfb_data("poses"), RigService.identify_rig(rig) + "_fk")
    with open(os.path.join(pose_dir, "t-pose.json"), "r") as json_file:
        pose = json.load(json_file)

    ObjectService.activate_blender_object(rig, deselect_all=True)
    bpy.ops.object.mode_set(mode='POSE', toggle=False)
    RigService.set_pose_from_dict(rig, pose)
    bpy.context.view_layer.update()

    for bone_name in _ARM_BONES[rig_name]:
        bone = rig.pose.bones[bone_name]
        direction = (bone.tail - bone.head).normalized()
        assert abs(math.degrees(math.asin(direction.z))) < 5.0, bone_name + " is not horizontal"
        assert abs(math.degrees(math.asin(direction.y))) < 10.0, bone_name + " does not point to the side"
