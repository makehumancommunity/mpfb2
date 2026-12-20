"""Tests for the tag filter gating in the root "Apply assets" panel."""

import bpy
import pytest
from .. import dynamic_import

FILTER_PROPERTIES = dynamic_import("mpfb.ui.apply_assets.assetspanel", "FILTER_PROPERTIES")
tag_filtering_enabled = dynamic_import("mpfb.ui.apply_assets.assetspanel", "tag_filtering_enabled")
asset_tags_visible = dynamic_import("mpfb.ui.apply_assets.assetspanel", "asset_tags_visible")


@pytest.fixture
def scene():
    """Hand out the scene, and restore both toggles afterwards so the test does not leak."""
    scene = bpy.context.scene
    before = {
        name: FILTER_PROPERTIES.get_value(name, entity_reference=scene)
        for name in ["enable_tag_filter", "show_asset_tags"]
        }
    yield scene
    for name, value in before.items():
        FILTER_PROPERTIES.set_value(name, value, entity_reference=scene)


def test_both_toggles_are_registered():
    assert hasattr(bpy.types.Scene, 'MPFB_APAS_enable_tag_filter')
    assert hasattr(bpy.types.Scene, 'MPFB_APAS_show_asset_tags')


def test_tag_filtering_is_off_by_default_and_the_display_is_on():
    """The point of the feature toggle is that a user who has not asked for tags never meets them"""
    properties = bpy.types.Scene.bl_rna.properties
    assert properties["MPFB_APAS_enable_tag_filter"].default is False
    assert properties["MPFB_APAS_show_asset_tags"].default is True


def test_nothing_is_enabled_without_a_scene():
    assert tag_filtering_enabled(None) is False
    assert asset_tags_visible(None) is False


def test_the_display_requires_the_filter_to_be_enabled(scene):
    FILTER_PROPERTIES.set_value("enable_tag_filter", False, entity_reference=scene)
    FILTER_PROPERTIES.set_value("show_asset_tags", True, entity_reference=scene)
    assert tag_filtering_enabled(scene) is False
    assert asset_tags_visible(scene) is False


def test_both_toggles_on_means_tags_are_visible(scene):
    FILTER_PROPERTIES.set_value("enable_tag_filter", True, entity_reference=scene)
    FILTER_PROPERTIES.set_value("show_asset_tags", True, entity_reference=scene)
    assert tag_filtering_enabled(scene) is True
    assert asset_tags_visible(scene) is True


def test_the_display_can_be_switched_off_on_its_own(scene):
    FILTER_PROPERTIES.set_value("enable_tag_filter", True, entity_reference=scene)
    FILTER_PROPERTIES.set_value("show_asset_tags", False, entity_reference=scene)
    assert tag_filtering_enabled(scene) is True
    assert asset_tags_visible(scene) is False
