"""Draw tests for the randomize panel's attribute boxes.

These do not build a real Blender UI. They call the panel's drawing helpers with a stand-in
layout and a stand-in draw_properties, and record which properties each box would draw. That is
enough to pin the box's mode-sensitivity, which is where issue #486 went wrong: with "Randomize
gender" off, the box offered the discrete settings (which the service ignores) and hid the
neutral value (which the service uses).
"""

import bpy
import pytest
from .. import dynamic_import

RANDOMIZE_PROPERTIES = dynamic_import("mpfb.ui.new_human.randomize.randomizeproperties", "RANDOMIZE_PROPERTIES")
_draw_scalar_box = dynamic_import("mpfb.ui.new_human.randomize.randomizeproperties", "_draw_scalar_box")
draw_race_box = dynamic_import("mpfb.ui.new_human.randomize.randomizeproperties", "draw_race_box")
randomizeproperties = dynamic_import("mpfb.ui.new_human.randomize", "randomizeproperties")


class _FakeLayout:
    """Enough of a UILayout for the box helpers: they only call box() and label()."""

    def box(self):
        return self

    def label(self, **kwargs):
        pass


def _set_props(**values):
    for name, value in values.items():
        RANDOMIZE_PROPERTIES.set_value(name, value, entity_reference=bpy.context.scene)


def _drawn_properties(draw_call):
    """Run a draw helper with draw_properties stubbed out, and return the property names it drew."""
    drawn = []
    original = RANDOMIZE_PROPERTIES.draw_properties
    RANDOMIZE_PROPERTIES.draw_properties = lambda scene, layout, names: drawn.extend(names)
    try:
        draw_call()
    finally:
        RANDOMIZE_PROPERTIES.draw_properties = original
    return drawn


def _scalar_box(attribute_name):
    return _drawn_properties(
        lambda: _draw_scalar_box(bpy.context.scene, _FakeLayout(), attribute_name, attribute_name.capitalize()))


@pytest.mark.parametrize("attribute_name, discrete_toggle", [("gender", "discrete_gender"), ("age", "discrete_age")])
def test_excluded_attribute_box_shows_only_the_neutral(attribute_name, discrete_toggle):
    """With the include toggle off, the neutral is the only setting that has any effect.

    The deviation, the discrete toggle and the per-value "allow" toggles are all ignored by the
    service in this state, so the box must not offer them. See issue #486.
    """
    for discrete in [True, False]:
        _set_props(**{attribute_name + "_include": False, discrete_toggle: discrete})
        drawn = _scalar_box(attribute_name)
        assert drawn == [attribute_name + "_include", attribute_name + "_neutral"], \
            "An excluded " + attribute_name + " box shows its include toggle and its neutral, nothing else"


def test_excluded_continuous_attribute_box_shows_only_the_neutral():
    """A scalar without a discrete mode follows the same rule: no deviation when not randomized."""
    _set_props(muscle_include=False)
    assert _scalar_box("muscle") == ["muscle_include", "muscle_neutral"]


@pytest.mark.parametrize("attribute_name, discrete_toggle, allowed", [
    ("gender", "discrete_gender", ["gender_allow_female", "gender_allow_male"]),
    ("age", "discrete_age", ["age_allow_baby", "age_allow_child", "age_allow_young", "age_allow_middleage", "age_allow_old"]),
    ])
def test_included_discrete_attribute_box_shows_the_allow_toggles(attribute_name, discrete_toggle, allowed):
    """With the include toggle on, discrete mode is unchanged: the allow toggles, no sliders."""
    _set_props(**{attribute_name + "_include": True, discrete_toggle: True})
    assert _scalar_box(attribute_name) == [attribute_name + "_include", discrete_toggle] + allowed


@pytest.mark.parametrize("attribute_name, discrete_toggle", [("gender", "discrete_gender"), ("age", "discrete_age")])
def test_included_continuous_attribute_box_shows_both_sliders(attribute_name, discrete_toggle):
    """With the include toggle on and discrete off, the box is unchanged: neutral and deviation."""
    _set_props(**{attribute_name + "_include": True, discrete_toggle: False})
    assert _scalar_box(attribute_name) == [
        attribute_name + "_include", discrete_toggle, attribute_name + "_neutral", attribute_name + "_deviation"]


def test_hidden_settings_survive_being_hidden():
    """Hiding a control must not clear it: re-enabling the include toggle restores the settings."""
    _set_props(gender_include=True, discrete_gender=True, gender_allow_female=True, gender_allow_male=False)
    _set_props(gender_include=False)
    _scalar_box("gender")
    _set_props(gender_include=True)
    assert RANDOMIZE_PROPERTIES.get_value("discrete_gender", entity_reference=bpy.context.scene) is True
    assert RANDOMIZE_PROPERTIES.get_value("gender_allow_male", entity_reference=bpy.context.scene) is False
    assert _scalar_box("gender") == [
        "gender_include", "discrete_gender", "gender_allow_female", "gender_allow_male"]


def test_race_box_is_not_include_sensitive():
    """Race is deliberately left alone: its box draws the same whether or not race is included.

    Race has no neutral to expose (an excluded race is an even mix of all three), so the issue
    #486 fix does not cover it. This test is here to make that a decision rather than an
    oversight.
    """
    _set_props(race_include=False, discrete_race=True)
    expected = ["race_include", "discrete_race", "race_allow_asian", "race_allow_caucasian", "race_allow_african"]
    assert _drawn_properties(lambda: draw_race_box(bpy.context.scene, _FakeLayout())) == expected
    _set_props(race_include=True)
    assert _drawn_properties(lambda: draw_race_box(bpy.context.scene, _FakeLayout())) == expected
