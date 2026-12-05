"""Shared helpers and fixtures for eee_ui tests."""

from .mock_report import MockReport
from .mock_operator_base import MockOperatorBase
from .batch_operator_stub import BatchOperatorStub, borrow_batch_facility, borrow_operator_methods
from .scene_fixtures import (
    HumanFixture, HumanWithRigFixture, HumanWithRigAndClothesFixture, SceneSnapshot,
    BasemeshWithTargetFixture, TwoHumansWithRigsFixture, BasemeshWithMakeSkinFixture,
    BasemeshWithV2SkinFixture, TwoMixamoArmaturesFixture, OpenPoseRigFixture,
    SceneWithCameraFixture,
)

__all__ = [
    "MockReport",
    "MockOperatorBase",
    "BatchOperatorStub",
    "borrow_batch_facility",
    "borrow_operator_methods",
    "HumanFixture",
    "HumanWithRigFixture",
    "HumanWithRigAndClothesFixture",
    "SceneSnapshot",
    "BasemeshWithTargetFixture",
    "TwoHumansWithRigsFixture",
    "BasemeshWithMakeSkinFixture",
    "BasemeshWithV2SkinFixture",
    "TwoMixamoArmaturesFixture",
    "OpenPoseRigFixture",
    "SceneWithCameraFixture",
]
