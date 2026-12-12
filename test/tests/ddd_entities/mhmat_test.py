import bpy, os
from pytest import approx
from .. import dynamic_import
from .. import LocationService


def test_mhmat_texture_keys():
    """MHMAT texture keys"""
    MHMAT_KEYS = dynamic_import("mpfb.entities.material.mhmatkeys", "MHMAT_KEYS")
    MHMAT_NAME_TO_KEY = dynamic_import("mpfb.entities.material.mhmatkeys", "MHMAT_NAME_TO_KEY")
    assert MHMAT_KEYS

    texture_keys = [
        "diffuseTexture",
        "bumpmapTexture",
        "normalmapTexture",
        "displacementmapTexture",
        "specularmapTexture",
        "transmissionmapTexture",
        "opacitymapTexture",
        "roughnessmapTexture",
        "metallicmapTexture",
        "aomapTexture",
        "emissionColorMapTexture",
        "emissionStrengthMapTexture",
        "subsurfaceColorMapTexture",
        "subsurfaceStrengthMapTexture"
        ]

    known_keys = []

    for key in MHMAT_KEYS:
        known_keys.append(key.key_name)

    for key in texture_keys:
        assert key in known_keys
        assert key.lower() in MHMAT_NAME_TO_KEY


def test_load_mhmat_file():
    td = LocationService.get_mpfb_test("testdata")
    matfile = os.path.join(td, "materials", "notextures.mhmat")
    assert os.path.exists(matfile)
    MhMaterial = dynamic_import("mpfb.entities.material.mhmaterial", "MhMaterial")
    mhmat = MhMaterial()
    assert mhmat
    mhmat.populate_from_mhmat(matfile)
    col = mhmat.get_value("diffusecolor", True)
    assert col
    assert col[0] > 0.4
    assert col[0] < 0.6



def test_mhmat_pbr_factor_aliases():
    """MakeHuman 2 writes metallicFactor and roughnessFactor, where MPFB's keys are metallic and roughness.

    Without the aliases these two lines are dropped with a "Not a valid key" warning, and a
    converted MH2 asset renders non-metallic at the wrong roughness however its author set it up.
    """
    parse_alias = dynamic_import("mpfb.entities.material.mhmatkeys", "parse_alias")
    assert parse_alias("metallicFactor") == "metallic"
    assert parse_alias("roughnessFactor") == "roughness"
    assert parse_alias("metallic") == "metallic", "A canonical name must come back unchanged"
    assert parse_alias("roughness") == "roughness", "A canonical name must come back unchanged"


def test_load_mhmat_file_with_pbr_factor_keys(tmp_path):
    """An MH2 style material parses its PBR scalars into the metallic and roughness settings."""
    matfile = os.path.join(str(tmp_path), "mh2style.mhmat")
    with open(matfile, "w", encoding="utf-8") as mat:
        mat.write("name MH2Style\n")
        mat.write("diffuseColor 0.5 0.5 0.5\n")
        mat.write("metallicFactor 1.0\n")
        mat.write("roughnessFactor 0.3\n")
        mat.write("shader pbr\n")

    MhMaterial = dynamic_import("mpfb.entities.material.mhmaterial", "MhMaterial")
    mhmat = MhMaterial()
    mhmat.populate_from_mhmat(matfile)

    assert mhmat.get_value("metallic") == approx(1.0), "metallicFactor should have become metallic"
    assert mhmat.get_value("roughness") == approx(0.3), "roughnessFactor should have become roughness"
    assert mhmat.get_value("metallicFactor") is None, "The alias itself should not be kept as a key"
    assert mhmat.get_value("roughnessFactor") is None, "The alias itself should not be kept as a key"


def test_get_numeric_value_counts_zero_as_a_value(tmp_path):
    """get_value() reports a falsy value as absent, which is wrong for a number.

    "roughness 0" is a thing a material says about itself. A caller filling in a default for
    silence has to be able to tell the two apart, which is what get_numeric_value() is for.
    """
    matfile = os.path.join(str(tmp_path), "zero.mhmat")
    with open(matfile, "w", encoding="utf-8") as mat:
        mat.write("name Zero\n")
        mat.write("roughness 0.0\n")

    MhMaterial = dynamic_import("mpfb.entities.material.mhmaterial", "MhMaterial")
    mhmat = MhMaterial()
    mhmat.populate_from_mhmat(matfile)

    assert mhmat.get_value("roughness") is None, "get_value still reads 0.0 as absent"
    assert mhmat.get_numeric_value("roughness", 0.7) == approx(0.0), \
        "A roughness of zero must come back as zero rather than as the default"
    assert mhmat.get_numeric_value("ROUGHNESS", 0.7) == approx(0.0), "The lookup is case insensitive"
    assert mhmat.get_numeric_value("metallic", 0.25) == approx(0.25), \
        "A key the material does not mention falls back to the default"
    assert mhmat.get_numeric_value("name", 0.5) == approx(0.5), \
        "A key holding something which is not a number falls back to the default"
