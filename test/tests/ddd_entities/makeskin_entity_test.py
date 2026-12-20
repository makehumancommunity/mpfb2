import bpy, os
from pytest import approx
from .. import dynamic_import
from .. import LocationService
from .. import ObjectService
from .. import MaterialService
from .. import NodeService


def _create_object(with_material=False):
    name = ObjectService.random_name()
    mesh = bpy.data.meshes.new(name + "Mesh")
    obj = bpy.data.objects.new(name, mesh)
    if with_material:
        MaterialService.create_empty_material(name + "Material", obj)
    return obj


def test_load_mhmat_file():
    td = LocationService.get_mpfb_test("testdata")
    matfile = os.path.join(td, "materials", "notextures.mhmat")
    assert os.path.exists(matfile)
    MakeSkinMaterial = dynamic_import("mpfb.entities.material.makeskinmaterial", "MakeSkinMaterial")
    mhmat = MakeSkinMaterial()
    assert mhmat
    mhmat.populate_from_mhmat(matfile)
    col = mhmat.get_value("diffusecolor", True)
    assert col
    assert col[0] > 0.4
    assert col[0] < 0.6


def test_basic_nodetree():
    td = LocationService.get_mpfb_test("testdata")
    matfile = os.path.join(td, "materials", "notextures.mhmat")
    MakeSkinMaterial = dynamic_import("mpfb.entities.material.makeskinmaterial", "MakeSkinMaterial")
    mhmat = MakeSkinMaterial()
    mhmat.populate_from_mhmat(matfile)

    obj = _create_object(True)
    assert obj

    blender_material = MaterialService.get_material(obj)
    assert blender_material

    mhmat.apply_node_tree(blender_material)

    node_tree = blender_material.node_tree
    assert node_tree

    principled = NodeService.find_node_by_name(node_tree, "Principled BSDF")
    assert principled
    col = principled.inputs["Base Color"].default_value
    assert col
    assert col[0] < 0.6
    assert col[1] > 0.4


def _apply(matfile):
    """Build a makeskin material from an mhmat file and return its Principled BSDF node."""
    MakeSkinMaterial = dynamic_import("mpfb.entities.material.makeskinmaterial", "MakeSkinMaterial")
    mhmat = MakeSkinMaterial()
    mhmat.populate_from_mhmat(str(matfile))
    obj = _create_object(True)
    blender_material = MaterialService.get_material(obj)
    mhmat.apply_node_tree(blender_material)
    principled = NodeService.find_node_by_name(blender_material.node_tree, "Principled BSDF")
    assert principled, "A makeskin material always has a Principled BSDF"
    return principled


def test_scalar_metallic_and_roughness_reach_the_shader(tmp_path):
    """A material which asks to be metal must render as metal, not at the template's defaults."""
    matfile = tmp_path / "metal.mhmat"
    matfile.write_text("name Metal\ndiffuseColor 0.5 0.5 0.5\nmetallic 1.0\nroughness 0.3\n", encoding="utf-8")

    principled = _apply(matfile)
    assert principled.inputs["Metallic"].default_value == approx(1.0), \
        f"metallic 1.0 should reach the shader, got: {principled.inputs['Metallic'].default_value}"
    assert principled.inputs["Roughness"].default_value == approx(0.3), \
        f"roughness 0.3 should reach the shader, got: {principled.inputs['Roughness'].default_value}"


def test_pbr_factor_aliases_reach_the_shader(tmp_path):
    """The names MakeHuman 2 writes go the same way, since the alias is applied while parsing."""
    matfile = tmp_path / "mh2.mhmat"
    matfile.write_text("name MH2 Glasses\nmetallicFactor 1.0\nroughnessFactor 0.3\nshader pbr\n", encoding="utf-8")

    principled = _apply(matfile)
    assert principled.inputs["Metallic"].default_value == approx(1.0), "metallicFactor should reach the shader"
    assert principled.inputs["Roughness"].default_value == approx(0.3), "roughnessFactor should reach the shader"


def test_material_silent_about_the_scalars_keeps_the_old_defaults():
    """A material which says nothing must build exactly the node tree it did before."""
    td = LocationService.get_mpfb_test("testdata")
    principled = _apply(os.path.join(td, "materials", "notextures.mhmat"))
    assert principled.inputs["Metallic"].default_value == approx(0.0), "The default metallic is 0.0"
    assert principled.inputs["Roughness"].default_value == approx(0.7), "The default roughness is 0.7"


def test_zero_roughness_is_a_value_rather_than_silence(tmp_path):
    """get_value() reads 0.0 as absent, which would turn a mirror into the 0.7 default."""
    matfile = tmp_path / "mirror.mhmat"
    matfile.write_text("name Mirror\nmetallic 1.0\nroughness 0.0\n", encoding="utf-8")

    principled = _apply(matfile)
    assert principled.inputs["Roughness"].default_value == approx(0.0), \
        f"roughness 0 should stay 0, got: {principled.inputs['Roughness'].default_value}"


def test_a_roughness_map_still_drives_the_socket(tmp_path):
    """Where a map is supplied the socket is linked, and the scalar default is not what shows."""
    td = LocationService.get_mpfb_test("testdata")
    matfile = tmp_path / "mapped.mhmat"
    matfile.write_text(
        "name Mapped\nroughness 0.3\nmetallic 1.0\n"
        f"roughnessmapTexture {os.path.join(td, 'materials', 'roughnessmapTexture.jpg')}\n"
        f"metallicmapTexture {os.path.join(td, 'materials', 'metallicmapTexture.jpg')}\n",
        encoding="utf-8")

    principled = _apply(matfile)
    assert principled.inputs["Roughness"].is_linked, "A roughness map should drive the socket"
    assert principled.inputs["Metallic"].is_linked, "A metallic map should drive the socket"


def test_template_material_substitutes_the_scalars():
    """create_makeskin_template_material() passes its own template_values, with no scalars in it.

    Every placeholder has to be substituted or the JSON does not parse, so this is the path which
    would break if the scalars were only filled in for a material read from a file.
    """
    MakeSkinMaterial = dynamic_import("mpfb.entities.material.makeskinmaterial", "MakeSkinMaterial")
    obj = _create_object(True)
    blender_material = MaterialService.get_material(obj)
    mhmat = MakeSkinMaterial()
    template_values = {"has_" + part: "false" for part in [
        "aomap", "bumpmap", "diffuse", "displacementmap", "emissionColorMap", "emissionStrengthMap",
        "metallicmap", "normalmap", "opacitymap", "roughnessmap", "specularmap",
        "subsurfaceStrengthMap", "transmissionmap"]}
    for key in list(template_values.keys()):
        template_values[key.replace("has_", "") + "_filename"] = "\"\""
    mhmat.apply_node_tree(blender_material, template_values)

    principled = NodeService.find_node_by_name(blender_material.node_tree, "Principled BSDF")
    assert principled, "The template material should build despite carrying no scalar values"
    assert principled.inputs["Metallic"].default_value == approx(0.0)
    assert principled.inputs["Roughness"].default_value == approx(0.7)


def test_most_textures():
    td = LocationService.get_mpfb_test("testdata")
    matfile = os.path.join(td, "materials", "almost_all_textures.mhmat")
    MakeSkinMaterial = dynamic_import("mpfb.entities.material.makeskinmaterial", "MakeSkinMaterial")
    mhmat = MakeSkinMaterial()
    mhmat.populate_from_mhmat(matfile)

    obj = _create_object(True)
    assert obj

    blender_material = MaterialService.get_material(obj)
    assert blender_material

    mhmat.apply_node_tree(blender_material)

    node_tree = blender_material.node_tree
    assert node_tree

    expected_nodes = [
        "Principled BSDF",
        "diffuseTexture",
        "bumpmapTexture",
        "normalmapTexture",
        "displacementmapTexture",
        # "specularmapTexture",
        "transmissionmapTexture",
        "opacitymapTexture",
        "roughnessmapTexture",
        "metallicmapTexture",
        "aomapTexture",
        "emissionColorMapTexture",
        "emissionStrengthMapTexture",
        # "subsurfaceColorMapTexture",
        "subsurfaceStrengthMapTexture",
        "bumpmap",
        "normalmap",
        "opacityMix"
        ]

    for name in expected_nodes:
        node = NodeService.find_node_by_name(node_tree, name)
        if node:
            found_name = node.name
        else:
            found_name = "not found"
        assert name == found_name


def test_specularmap():
    td = LocationService.get_mpfb_test("testdata")
    matfile = os.path.join(td, "materials", "specularmap.mhmat")
    MakeSkinMaterial = dynamic_import("mpfb.entities.material.makeskinmaterial", "MakeSkinMaterial")
    mhmat = MakeSkinMaterial()
    mhmat.populate_from_mhmat(matfile)

    obj = _create_object(True)
    assert obj

    blender_material = MaterialService.get_material(obj)
    assert blender_material

    mhmat.apply_node_tree(blender_material)

    node_tree = blender_material.node_tree
    assert node_tree

    expected_nodes = [
        "Principled BSDF",
        "specularmapTexture",
        "specularInvert"
        ]

    for name in expected_nodes:
        node = NodeService.find_node_by_name(node_tree, name)
        if node:
            found_name = node.name
        else:
            found_name = "not found"
        assert name == found_name

