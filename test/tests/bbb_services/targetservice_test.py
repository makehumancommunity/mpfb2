import bpy, os
import pytest
from .. import ObjectService
from .. import HumanService
from .. import LocationService
from .. import TargetService


def test_targetservice_exists():
    """TargetService"""
    assert TargetService is not None, "TargetService can be imported"


def test_shapekey_is_target_common():
    """HumanService.shapekey_is_target() -- common cases"""
    for name in ["Basis", "", False, None, "yadayada"]:
        assert not TargetService.shapekey_is_target(name)

    for name in ["hip-waist-up", "l-foot-scale-incr", "$md-yadayada"]:
        assert TargetService.shapekey_is_target(name)


def test_shapekey_is_target_human():
    """HumanService.shapekey_is_target() -- loaded targets"""
    obj = HumanService.create_human()
    assert obj is not None
    for shapekey in obj.data.shape_keys.key_blocks:
        if shapekey.name != "Basis":
            assert TargetService.shapekey_is_target(shapekey.name)
        else:
            assert not TargetService.shapekey_is_target(shapekey.name)


def test_prune_shapekeys():
    """HumanService.prune_shapekeys()"""
    obj = HumanService.create_human()
    assert obj is not None

    ObjectService.activate_blender_object(obj, deselect_all=True)

    shapekey_names = []

    for shapekey in obj.data.shape_keys.key_blocks:
        shapekey_names.append(shapekey.name)

    test_shapekey_name = shapekey_names[2]
    TargetService.prune_shapekeys(obj)

    assert test_shapekey_name in obj.data.shape_keys.key_blocks
    assert "Basis" in obj.data.shape_keys.key_blocks

    obj.data.shape_keys.key_blocks[test_shapekey_name].value = 0.0000
    TargetService.prune_shapekeys(obj)

    assert not test_shapekey_name in obj.data.shape_keys.key_blocks
    assert "Basis" in obj.data.shape_keys.key_blocks

    TargetService.create_shape_key(obj, "yadayada")
    obj.data.shape_keys.key_blocks["yadayada"].value = 0.0000

    TargetService.prune_shapekeys(obj)

    assert "yadayada" in obj.data.shape_keys.key_blocks


def test_expression_name_to_shapekey_name():
    """TargetService.expression_name_to_shapekey_name() prepends the !ex- prefix."""
    assert TargetService.expression_name_to_shapekey_name("browDownLeft") == "!ex-browDownLeft"
    assert TargetService.expression_name_to_shapekey_name("jawOpen") == "!ex-jawOpen"


def test_shapekey_name_to_expression_name_strips_prefix():
    """TargetService.shapekey_name_to_expression_name() strips !ex- and returns the bare name."""
    assert TargetService.shapekey_name_to_expression_name("!ex-jawOpen") == "jawOpen"
    assert TargetService.shapekey_name_to_expression_name("!ex-mouthSmileLeft") == "mouthSmileLeft"


def test_shapekey_name_to_expression_name_returns_none_for_non_expression():
    """TargetService.shapekey_name_to_expression_name() returns None for non-expression names."""
    assert TargetService.shapekey_name_to_expression_name("Basis") is None
    assert TargetService.shapekey_name_to_expression_name("$md-foo") is None
    assert TargetService.shapekey_name_to_expression_name("hip-waist-up") is None
    assert TargetService.shapekey_name_to_expression_name("") is None
    assert TargetService.shapekey_name_to_expression_name(None) is None


def test_expression_naming_helpers_round_trip():
    """expression_name_to_shapekey_name/shapekey_name_to_expression_name are inverses."""
    for name in ["browInnerUp", "cheekPuff", "tongueOut", "eyeWideRight"]:
        sk = TargetService.expression_name_to_shapekey_name(name)
        assert TargetService.shapekey_name_to_expression_name(sk) == name


@pytest.mark.parametrize("macro_name, start, end, shared_target", [
    ("age", 0.1874998, 0.1874999, "child"),
    ("age", 0.49998, 0.49999, "young"),
    ("muscle", 0.49998, 0.49999, "averagemuscle"),
    ("weight", 0.49998, 0.49999, "averageweight"),
    ("cupsize", 0.49998, 0.49999, "averagecup"),
    ("firmness", 0.4998, 0.4999, "averagefirmness"),
])
def test_macro_gap_uses_shared_target(macro_name, start, end, shared_target):
    """The common target has full weight throughout the gap, including both endpoints."""
    for value in (start, (start + end) / 2, end):
        assert TargetService._interpolate_macro_components(macro_name, value) == [[shared_target, 1.0]]


def test_macro_gap_preserves_target_stack():
    """The young, average build should have the same targets and weights as the default."""
    expected = TargetService.calculate_target_stack_from_macro_info_dict(None)
    assert expected
    macro_info = TargetService.get_default_macro_info_dict()
    macro_info.update(age=0.499985, muscle=0.499985, weight=0.499985)
    assert TargetService.calculate_target_stack_from_macro_info_dict(macro_info) == expected


@pytest.mark.parametrize("macro_name, start, end", [
    ("height", 0.49, 0.51),
    ("proportions", 0.4999, 0.5),
])
def test_neutral_macro_gap_has_no_components(macro_name, start, end):
    """An empty target name on both sides denotes a neutral range."""
    for value in (start, (start + end) / 2, end):
        assert TargetService._interpolate_macro_components(macro_name, value) == []


def test_macro_target_stack_only_references_existing_targets():
    """calculate_target_stack_from_macro_info_dict never references non-existent target files."""
    # A baby with non-neutral proportions used to produce baby-proportions targets which do
    # not exist on disk, crashing when loaded (there are no baby proportions or breast targets).
    targets_dir = LocationService.get_mpfb_data("targets")
    macro_info = TargetService.get_default_macro_info_dict()
    macro_info["age"] = 0.0          # baby
    macro_info["proportions"] = 1.0  # idealproportions
    macro_info["cupsize"] = 1.0
    macro_info["firmness"] = 1.0
    stack = TargetService.calculate_target_stack_from_macro_info_dict(macro_info)
    assert stack, "The baby macro stack should not be empty"
    for target in stack:
        full_path = os.path.join(targets_dir, target[0] + ".target.gz")
        assert os.path.exists(full_path), full_path + " does not exist"


def test_macro_shapekey_names_stay_within_the_shapekey_limit():
    """Macro targets have long composed names but are encoded down to fit blender's shape key limit.

    They are named through the encoding table in TargetService, not through the property identifiers
    which the model sub panels build from file names, so the identifier length filtering added for
    issue #427 must not affect them.
    """
    targets_dir = LocationService.get_mpfb_data("targets")
    macro_info = TargetService.get_default_macro_info_dict()
    macro_info["race"] = {"african": 1.0, "asian": 0.0, "caucasian": 0.0}
    macro_info["gender"] = 0.0   # female
    macro_info["age"] = 1.0      # old
    macro_info["height"] = 0.0   # dwarf
    macro_info["proportions"] = 0.0
    stack = TargetService.calculate_target_stack_from_macro_info_dict(macro_info)
    assert stack, "The macro stack should not be empty"
    for target in stack:
        full_path = os.path.join(targets_dir, target[0] + ".target.gz")
        assert os.path.exists(full_path), full_path + " does not exist"
        shapekey_name = TargetService.macrodetail_filename_to_shapekey_name(full_path, encode_name=True)
        assert len(shapekey_name) <= 61, "Encoded macro shape key name is too long: " + shapekey_name
