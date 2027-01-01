"""High-level functionality for human objects"""

import os, json, fnmatch, re, bpy, shutil, typing
from pathlib import Path
from typing import Any
from .logservice import LogService
from .objectservice import ObjectService
from .targetservice import TargetService, MacroInfo
from .assetservice import AssetService
from .clothesservice import ClothesService
from .rigservice import RigService
from .nodeservice import NodeService
from .materialservice import MaterialService, ColorAdjustment
from .locationservice import LocationService
from .systemservice import SystemService
from ..entities.objectproperties import HumanObjectProperties
from ..entities.clothes.mhclo import Mhclo
from ..entities.rig import Rig
from ..entities.material.makeskinmaterial import MakeSkinMaterial
from ..entities.material.mhmaterial import MhMaterial
from ..entities.material.enhancedskinmaterial import EnhancedSkinMaterial
from ..entities.objectproperties import GeneralObjectProperties
from ..entities.socketobject import BASEMESH_EXTRA_GROUPS, ALL_EXTRA_GROUPS
from ..entities.primitiveprofiler import PrimitiveProfiler
from ..types import DeserializationSettings, HumanInfo

_LOG = LogService.get_logger("services.humanservice")

_EXISTING_PRESETS: list[str] | None = None
"""The cached names of the stored character presets, or None until the first scan."""

ChangeRigReport = dict[str, Any]
"""The report ``change_rig()`` returns.

Keys are ``performed`` (bool, true when the rig was actually replaced), ``error`` (``str | None``,
the reason nothing was done), ``new_rig`` (the deforming armature the character ended up with, or
None), ``removed_objects`` (``list[str]``, names of the armatures and widgets that were deleted),
``removed_vertex_groups`` (int), ``unresolved_assets`` (``list[str]``, names of child meshes whose
mhclo could not be found, which were parented but not weighted), ``reapplied_helpers`` and
``dropped_helpers`` (both ``list[str]`` of helper property names).

An alias rather than a ``TypedDict`` to match the other service reports in MPFB, and because the
operator renders it by looping over the list-valued keys rather than naming each one."""

_HELPER_MODE_TO_SETTING: dict[str, str] = {
    "arm_mode": "arm_helpers_type",
    "leg_mode": "leg_helpers_type",
    "finger_mode": "finger_helpers_type",
    "eye_mode": "eye_ik",
    }
"""The helper type recorded on an armature, mapped to the scene setting it was taken from.

``eye_mode`` is the odd one out: ``add_helpers`` stores the literal string ``"IK"`` rather than an
enum value, so it compares against the ``eye_ik`` boolean rather than against an equal string."""

_RIG_TYPES_WITH_HELPERS = ("default", "default_no_toes")
"""The rig types for which rig helpers can be built. ``add_helpers`` refuses all others."""

_RIG_OWNED_EXTRA_VERTEX_GROUPS = ("mhmask-subrig",)
"""Vertex groups which belong to the rig but are named after no bone and appear in no weight file.

``RigService.ensure_armature_modifier()`` creates ``mhmask-subrig`` on a mesh when it gives it a
sub-rig modifier, so it has to be removed with the rig that owned the sub-rig."""


class HumanService:
    """
    The HumanService class provides high-level utility functions for various human-related tasks within the MPFB2 project.
    This class is designed to handle operations such as updating and retrieving human presets, populating human information with
    various attributes, and serializing human data to JSON format.

    The HumanService class is composed of several static methods, each responsible for a specific task related to human models.
    Through these methods, it provides a centralized and efficient way to manage human presets, populate human information,
    and serialize human data.

    As the class only contains static methods, it should not be instantiated.
    """

    def __init__(self) -> None:
        """You should not instance HumanService. Use its static methods instead."""
        raise RuntimeError("You should not instance HumanService. Use its static methods instead.")

    @staticmethod
    def update_list_of_human_presets() -> None:
        """
        Updates the global list of human presets by scanning the user configuration directory for files
        matching the pattern 'human.*.json'. The names of these files are extracted and stored in the
        global variable _EXISTING_PRESETS.

        This method is typically called internally to refresh the list of available human presets.
        """
        _LOG.enter()
        global _EXISTING_PRESETS
        confdir = LocationService.get_user_config()
        _EXISTING_PRESETS = []
        for filename in os.listdir(confdir):
            if fnmatch.fnmatch(filename, "human.*.json"):
                match = re.search(r'^human.(.*).json$', filename)
                if match and match.group(1):
                    _EXISTING_PRESETS.append(match.group(1))
        _EXISTING_PRESETS.sort()

    @staticmethod
    def get_list_of_human_presets(as_list_enum: bool = True, use_cache: bool = True) -> list[str] | list[tuple[str, str, str]]:
        """
        Returns a list of human presets, i.e. all stored definitions which can be used a template.
        If the function is called for the first time or use_cache=False the global variable _EXISTING_PRESETS is updated
        Args:
            as_list_enum: bool, default True,
                if True, the values are returned as a list of tuples which can be used for Blender's EnumProperty
                if False, the values are returned as a list of strings, i.e. only the names
            use_cache: bool, default True,
                if True the list is not updated once it is populated,
                if False, the list is updated every time the function is called

        Returns: list[str] | list[tuple[str, str, str]]
        """
        _LOG.enter()
        global _EXISTING_PRESETS  # pylint: disable=W0602
        if _EXISTING_PRESETS is None or not use_cache:
            HumanService.update_list_of_human_presets()
        # update_list_of_human_presets() always leaves the global holding a list, so the only
        # way it can still be None here is if that method raised, in which case we never arrive.
        presets = typing.cast(list[str], _EXISTING_PRESETS)
        if not as_list_enum:
            return presets
        out: list[tuple[str, str, str]] = []
        for preset in presets:
            out.append((preset, preset, preset))
        return out

    @staticmethod
    def _populate_human_info_with_makeup_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        human_info["makeup"] = []
        material = MaterialService.get_material(basemesh)
        if material is None:
            return
        material_type = MaterialService.identify_material(material)
        _LOG.debug("Material type", material_type)
        if material_type not in ["layered_skin", "makeskin"]:
            return
        if MaterialService.get_number_of_ink_layers(material) < 1:
            return
        for layer in range(MaterialService.get_number_of_ink_layers(material)):
            ink_info = MaterialService.get_ink_layer_info(basemesh, ink_layer=layer + 1)
            image_name = ink_info[1]
            json_name = os.path.splitext(image_name)[0] + ".json"  # Possibly we should have a better way than to infer from image name
            json_path = os.path.join(LocationService.get_user_data("ink_layers"), json_name)
            _LOG.debug("Ink layer", (layer + 1, ink_info, image_name, json_path))
            if os.path.isfile(json_path):
                human_info["makeup"].append(json_name)
            else:
                _LOG.warn("Could not find ink layer info JSON file", json_path)

    @staticmethod
    def _populate_human_info_with_skin_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        proxymesh = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Proxymeshes")

        bodyobject = basemesh
        if proxymesh and proxymesh is not None:
            bodyobject = proxymesh

        skin = HumanObjectProperties.get_value("material_source", entity_reference=bodyobject)
        if skin is None:
            skin = ""
        human_info["skin_mhmat"] = skin

        slots = bodyobject.material_slots
        if not slots or len(slots) < 1:
            return

        material = slots[0].material
        material_type = MaterialService.identify_material(material)

        _LOG.debug("Material type", material_type)

        if not material_type or material_type == "unknown":
            return

        if material_type == "makeskin":
            human_info["skin_material_type"] = "MAKESKIN"
            return

        if material_type == "gameengine":
            human_info["skin_material_type"] = "GAMEENGINE"
            return

        # Neither branch below can be reached for an empty slot: identify_material() answers
        # "empty" when the slot holds no material, and "empty" matches neither test.
        skin_material = typing.cast(bpy.types.Material, material)

        if "enhanced" in material_type:
            # Material.node_tree is None until use_nodes is set, which every material MPFB makes or
            # loads has had set. The seven other reads of a material's node tree in this module carry
            # the same cast for the same reason.
            group_node = NodeService.find_first_node_by_type_name(typing.cast(bpy.types.NodeTree, skin_material.node_tree), "ShaderNodeGroup")
            values = None

            if group_node:
                values = NodeService.get_socket_default_values(group_node)

            human_info["skin_material_type"] = "ENHANCED"
            # The cast records that values is only None when the material carries no group node,
            # which cannot be the case here, since that is what identify_material() keyed on.
            if "SSS Color" in typing.cast(dict[str, Any], values):
                human_info["skin_material_type"] = "ENHANCED_SSS"

            for slot in slots:
                # A material slot added by hand in Blender's UI holds no material, which the
                # reads below do not guard against.
                slot_material = typing.cast(bpy.types.Material, slot.material)
                group_node = NodeService.find_first_node_by_type_name(typing.cast(bpy.types.NodeTree, slot_material.node_tree), "ShaderNodeGroup")
                if group_node:
                    values = NodeService.get_socket_default_values(group_node)
                    if "colorMixIn" in values:
                        # This seems to be an enhanced skin material
                        name = slot_material.name
                        if "." in name:
                            name = str(name).split(".", maxsplit=1)[1]
                        if "." in name:
                            name = str(name).split(".", maxsplit=1)[0]
                        human_info["skin_material_settings"][name] = values

        if "layered" in material_type:
            for group_node in NodeService.find_nodes_by_type_name(typing.cast(bpy.types.NodeTree, skin_material.node_tree), "ShaderNodeGroup"):
                for group in ["color", "body", "face", "ears", "lips", "aureolae", "genitals", "fingernails", "toenails"]:
                    if group_node.name == group + "group":
                        values = NodeService.get_socket_default_values(group_node)
                        _LOG.debug("group, values", (group_node, values))
                        human_info["skin_material_settings"][group] = values
            if len(human_info["skin_material_settings"].keys()) > 0:
                human_info["skin_material_type"] = "LAYERED"

    @staticmethod
    def _populate_human_info_with_eye_material_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        eyes = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Eyes")

        if not eyes:
            return

        if not MaterialService.has_materials(eyes):
            human_info["eyes_material_type"] = "NONE"
            return

        material_settings = dict()

        _LOG.debug("material_slots", eyes.material_slots)

        slot = eyes.material_slots[0]

        material = slot.material
        material_type = MaterialService.identify_material(material)

        _LOG.debug("Material type", material_type)

        if material_type == "makeskin":
            human_info["eyes_material_type"] = "MAKESKIN"
            return

        if material_type == "gameengine":
            human_info["eyes_material_type"] = "GAMEENGINE"
            return

        # has_materials() above counted the slots without looking inside them, so an eyes object
        # whose only slot is empty reaches this read with no material to read from.
        eyes_material = typing.cast(bpy.types.Material, material)
        group_node = NodeService.find_first_node_by_type_name(typing.cast(bpy.types.NodeTree, eyes_material.node_tree), "ShaderNodeGroup")
        if group_node:
            material_settings = NodeService.get_socket_default_values(group_node)
            if "IrisMinorColor" not in material_settings:
                # Material exists, but does not seem procedural. Assume it is a MAKESKIN material
                human_info["eyes_material_type"] = "MAKESKIN"
            else:
                human_info["eyes_material_type"] = "PROCEDURAL_EYES"
                human_info["eyes_material_settings"] = material_settings

    @staticmethod
    def _populate_human_info_with_basemesh_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        human_info["phenotype"] = TargetService.get_macro_info_dict_from_basemesh(basemesh)
        human_info["targets"] = TargetService.get_target_stack(basemesh, exclude_starts_with=("$md-", "!ex-"))

    @staticmethod
    def _populate_human_info_with_expression_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        """Write the applied-expressions stack into ``human_info["expressions"]``.

        Source of truth is ``basemesh[APPLIED_EXPRESSIONS_PROP]`` (a JSON-encoded string).
        Output is a list of ``{"asset": ..., "weight": ...}`` entries sorted by ``asset`` for
        deterministic JSON output. Empty list when the property is absent.
        """
        _LOG.enter()
        from .faceservice import FaceService  # pylint: disable=C0415
        stack = FaceService._read_applied_expressions(basemesh)  # pylint: disable=W0212
        normalized: list[dict[str, Any]] = []
        for row in stack:
            if not isinstance(row, dict):
                continue
            asset = row.get("asset")
            if not asset:
                continue
            try:
                weight = float(row.get("weight", 1.0))
            except (TypeError, ValueError):
                continue
            normalized.append({"asset": str(asset), "weight": weight})
        normalized.sort(key=lambda r: r["asset"])
        human_info["expressions"] = normalized

    @staticmethod
    def _populate_human_info_with_rig_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        armature_object = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Skeleton")
        if not armature_object is None:
            rig_type = RigService.identify_rig(armature_object)
            if rig_type is None or rig_type in ("unknown", "unkown"):
                raise ValueError("Could not identify rig type. Custom rigs cannot be serialized.")
            if rig_type.startswith("rigify_generated"):
                inferred = RigService.infer_metarig_type_from_generated(armature_object)
                if inferred is not None:
                    rig_type = inferred
                else:
                    _LOG.warn("Generated rigify rig signature not recognised; falling back to rigify.human_toes")
                    rig_type = "rigify.human_toes"
            custom_rig_type = RigService.find_custom_rig_extending_standard_rig(armature_object, rig_type)
            if custom_rig_type is not None:
                rig_type = custom_rig_type
            human_info["rig"] = rig_type

    @staticmethod
    def _populate_human_info_with_bodyparts_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        if not "color_adjustments" in human_info:
            human_info["color_adjustments"] = dict()
        for bodypart in ["Eyes", "Eyelashes", "Eyebrows", "Tongue", "Teeth", "Hair"]:
            bodypart_obj = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, bodypart)
            _LOG.debug(bodypart, bodypart_obj)
            if not bodypart_obj is None:
                asset_source = GeneralObjectProperties.get_value("asset_source", entity_reference=bodypart_obj)
                if not asset_source is None:
                    human_info[str(bodypart).lower()] = str(asset_source).strip()
                    HumanService._populate_alternative_material(human_info, bodypart_obj)
                    color_adjust = None
                    if not bodypart == "Eyes":
                        color_adjust = MaterialService.find_color_adjustment(bodypart_obj)
                        uuid = GeneralObjectProperties.get_value("uuid", entity_reference=bodypart_obj)
                        _LOG.debug("Color adjustment", (bodypart_obj, uuid, color_adjust))
                        if color_adjust and uuid:
                            human_info["color_adjustments"][uuid] = color_adjust
                slots = bodypart_obj.material_slots
                _LOG.debug("bodypart_obj slots", (bodypart_obj, slots))
                if slots and len(slots) > 0:
                    material = slots[0].material
                    material_type = MaterialService.identify_material(material)
                    _LOG.debug("material type", material_type)
                    if material_type == "gameengine":
                        # If any bodypart or clothes is of gameengine type, assume this is to be used for all such object
                        human_info["clothes_material_type"] = "GAMEENGINE"

    @staticmethod
    def _populate_human_info_with_clothes_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        if not "color_adjustments" in human_info:
            human_info["color_adjustments"] = dict()
        if not "clothes" in human_info:
            human_info["clothes"] = []

        for clothes_obj in ObjectService.find_all_objects_of_type_amongst_nearest_relatives(basemesh, "Clothes"):
            _LOG.debug("Found clothes", clothes_obj)
            asset_source = GeneralObjectProperties.get_value("asset_source", entity_reference=clothes_obj)
            if not asset_source is None:
                human_info["clothes"].append(str(asset_source).strip())
                HumanService._populate_alternative_material(human_info, clothes_obj)
                color_adjust = MaterialService.find_color_adjustment(clothes_obj)
                uuid = GeneralObjectProperties.get_value("uuid", entity_reference=clothes_obj)
                _LOG.debug("Color adjustment", (clothes_obj, uuid, color_adjust))
                if color_adjust and uuid:
                    human_info["color_adjustments"][uuid] = color_adjust
                slots = clothes_obj.material_slots
                if slots and len(slots) > 0:
                    material = slots[0].material
                    material_type = MaterialService.identify_material(material)
                    if material_type == "gameengine":
                        # If any bodypart or clothes is of gameengine type, assume this is to be used for all such object
                        human_info["clothes_material_type"] = "GAMEENGINE"

    @staticmethod
    def _populate_human_info_with_proxy_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()
        proxy = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Proxymeshes")
        if not proxy:
            return
        asset_source = GeneralObjectProperties.get_value("asset_source", entity_reference=proxy)
        if not asset_source is None:
            human_info["proxy"] = str(asset_source).strip()

    @staticmethod
    def _populate_alternative_material(human_info: HumanInfo, obj: bpy.types.Object | None) -> None:
        _LOG.enter()
        if not obj:
            return
        alternative_material = GeneralObjectProperties.get_value("alternative_material", entity_reference=obj)
        uuid = GeneralObjectProperties.get_value("uuid", entity_reference=obj)
        _LOG.debug("alternative_material, uuid", (alternative_material, uuid))
        if alternative_material and uuid:
            if not "alternative_materials" in human_info:
                human_info["alternative_materials"] = dict()
            human_info["alternative_materials"][uuid] = alternative_material

    @staticmethod
    def _create_default_human_info_dict() -> HumanInfo:
        _LOG.enter()
        human_info: HumanInfo = dict()
        human_info["phenotype"] = TargetService.get_default_macro_info_dict()
        human_info["rig"] = ""
        human_info["eyes"] = ""
        human_info["eyebrows"] = ""
        human_info["eyelashes"] = ""
        human_info["tongue"] = ""
        human_info["teeth"] = ""
        human_info["hair"] = ""
        human_info["proxy"] = ""
        human_info["tongue"] = ""
        human_info["targets"] = []
        human_info["clothes"] = []
        human_info["skin_mhmat"] = ""
        human_info["skin_material_type"] = "NONE"
        human_info["eyes_material_type"] = "MAKESKIN"
        human_info["skin_material_settings"] = dict()
        human_info["eyes_material_settings"] = dict()
        human_info["expressions"] = []
        return human_info

    @staticmethod
    def serialize_to_json_string(basemesh: bpy.types.Object | None, save_clothes: bool = False) -> str:
        """
        Serializes the given human to a JSON string. Clothes, materials etc will be discovered from the given basemesh.

        Args:
            basemesh (bpy.types.Object | None): The base mesh object to serialize.
            save_clothes (bool): Accepted for compatibility and currently without effect. Clothes are always
                included in the serialization, whatever this is set to.

        Returns:
            str: A JSON string representing the serialized basemesh.

        Raises:
            ValueError: If the basemesh is None or if the basemesh is not a human project created within MPFB.
        """
        _LOG.enter()
        if basemesh is None:
            raise ValueError('Cannot serialize none basemesh')

        is_human_project = HumanObjectProperties.get_value('is_human_project', entity_reference=basemesh)

        if not is_human_project:
            raise ValueError('Can only serialize characters created within MPFB (ie not imported characters)')

        human_info = HumanService._create_default_human_info_dict()
        HumanService._populate_human_info_with_basemesh_info(human_info, basemesh)
        HumanService._populate_human_info_with_rig_info(human_info, basemesh)
        HumanService._populate_human_info_with_bodyparts_info(human_info, basemesh)
        HumanService._populate_human_info_with_expression_info(human_info, basemesh)
        HumanService._populate_human_info_with_clothes_info(human_info, basemesh)
        HumanService._populate_human_info_with_proxy_info(human_info, basemesh)
        HumanService._populate_human_info_with_skin_info(human_info, basemesh)
        HumanService._populate_human_info_with_makeup_info(human_info, basemesh)
        HumanService._populate_human_info_with_eye_material_info(human_info, basemesh)

        _LOG.dump("Human info", human_info)
        return json.dumps(human_info, indent=4, sort_keys=True)

    @staticmethod
    def serialize_to_json_file(basemesh: bpy.types.Object | None, filename: str, save_clothes: bool = False) -> None:
        """
        Serializes the given basemesh to a JSON file. Clothes, materials etc will be discovered from the given basemesh.

        Args:
            basemesh (bpy.types.Object | None): The base mesh object to serialize.
            filename (str): The name of the file to write the JSON string to.
            save_clothes (bool): Accepted for compatibility and currently without effect. Clothes are always
                included in the serialization, whatever this is set to.

        Raises:
            ValueError: If the filename is None or an empty string.
        """
        _LOG.enter()
        if filename is None or str(filename).strip() == "":
            raise ValueError('Must supply valid filename')
        json_string = HumanService.serialize_to_json_string(basemesh, save_clothes)
        _LOG.debug("Will try to write file", filename)
        with open(filename, "w", encoding="utf-8") as json_file:
            json_file.write(json_string)
        HumanService.update_list_of_human_presets()

    @staticmethod
    def _proxy_corrective(proxymesh: bpy.types.Object) -> None:
        _LOG.enter()
        uuid = GeneralObjectProperties.get_value("uuid", entity_reference=proxymesh)
        if not uuid:
            _LOG.warn("Tried to do proxy corrective for an object without uuid", proxymesh)
            return

        metadata = LocationService.get_mpfb_data("mesh_metadata")
        corrective_path = os.path.join(metadata, "proxy_corrective.json")

        if not os.path.exists(corrective_path):
            _LOG.warn("File does not exist", corrective_path)
            return

        with open(corrective_path, "r", encoding="utf-8") as json_file:
            corrective = json.load(json_file)

        if uuid in corrective:
            _LOG.debug("There is corrective information for ", uuid)
            bpy.ops.object.mode_set(mode='OBJECT')
            if "fix_leftright_weights_for_groups" in corrective[uuid]:
                _LOG.debug("Will try to fix left/right groups")
                group_names = {}
                for group in proxymesh.vertex_groups:
                    group_names[group.index] = str(group.name).lower()
                for vertex in typing.cast(bpy.types.Mesh, proxymesh.data).vertices:
                    for group in vertex.groups:
                        group_name = group_names[group.group]
                        if (group_name.endswith(".r") or group_name.startswith("r-") or group_name.startswith("r_")) and vertex.co[0] > 0.0001:
                            # Vertex is on right side, but has a group weight for a left side bone. So nuke this weight.
                            group.weight = 0.0
                            _LOG.trace("Nuked weight for vertex", (vertex.index, vertex.co, group_name))
                        if (group_name.endswith(".l") or group_name.startswith("l-") or group_name.startswith("l_")) and vertex.co[0] < -0.0001:
                            # Vertex is on left side, but has a group weight for a right side bone. So nuke this weight.
                            group.weight = 0.0
                            _LOG.trace("Nuked weight for vertex", (vertex.index, vertex.co, group_name))
        else:
            _LOG.debug("There is no corrective information for", uuid)

    @staticmethod
    def add_mhclo_asset(mhclo_file: str, basemesh: bpy.types.Object, asset_type: str = "Clothes", subdiv_levels: int = 1,
                        material_type: str = "MAKESKIN",
                        alternative_materials: dict[str, str] | None = None,
                        color_adjustments: dict[str, ColorAdjustment] | None = None,
                        set_up_rigging: bool = True, interpolate_weights: bool = True, import_subrig: bool = True,
                        import_weights: bool = True,
                        *, operator: bpy.types.Operator | None = None) -> bpy.types.Object:
        """
        Adds an MHCLO asset to the given basemesh.

        Args:
            mhclo_file (str): The path to the MHCLO file to load.
            basemesh: The base mesh object to which the asset will be added.
            asset_type (str): The type of the asset (e.g., "Clothes"). Default is "Clothes".
            subdiv_levels (int): The number of subdivision levels to apply. Default is 1.
            material_type (str): The type of material to use (e.g., "MAKESKIN"). Default is "MAKESKIN".
            alternative_materials (dict[str, str] | None): Alternative material path fragments, keyed by UUID. Default is None.
            color_adjustments (dict[str, ColorAdjustment] | None): Color adjustments to apply, keyed by UUID. Default is None.
            set_up_rigging (bool): Whether to set up rigging for the asset. Default is True.
            interpolate_weights (bool): Whether to interpolate weights for the asset. Default is True.
            import_subrig (bool): Whether to import sub-rigs for the asset. Default is True.
            import_weights (bool): Whether to import weights for the asset. Default is True.
            operator (bpy.types.Operator, optional): The operator calling this function, used for reporting warnings. Default is None.

        Returns:
            The clothes object that was added to the basemesh.

        Raises:
            IOError: If the mhclo obj fails to import.
        """
        _LOG.enter()
        mhclo = Mhclo()
        mhclo.load(mhclo_file)  # pylint: disable=E1101
        clothes = mhclo.load_mesh(bpy.context)
        clothes.location = (0.0, 0.0, 0.0)

        if not clothes or clothes is None:
            raise IOError("failed to import the clothes mesh: object was None after import")

        afn = os.path.abspath(mhclo_file)
        asset_source = os.path.basename(os.path.dirname(afn)) + "/" + os.path.basename(afn)
        GeneralObjectProperties.set_value("asset_source", asset_source, entity_reference=clothes)

        atype = str(asset_type).lower().capitalize()
        GeneralObjectProperties.set_value("object_type", atype, entity_reference=clothes)

        bpy.ops.object.shade_smooth()

        name = basemesh.name

        if "." in name:
            name = str(name).split(".")[0]

        name = name + "." + str(os.path.basename(mhclo_file)).replace(".mhclo", "").replace(".proxy", "")
        clothes.name = name

        _LOG.debug("Given name (basemesh, variable, clothes)", (basemesh.name, name, clothes.name))

        colors = MaterialService.get_diffuse_colors()
        _LOG.dump("Colors, atype, exists, mhclo.material, material_type", (colors, atype, atype in colors, mhclo.material, material_type))

        # Material.diffuse_color is declared bpy_prop_array[float], which no python sequence
        # satisfies, so each of the three assignments below carries a narrow ignore.
        color = (0.8, 0.8, 0.8, 1.0)

        if atype in colors:
            color = colors[atype]

        if mhclo.uuid:
            GeneralObjectProperties.set_value("uuid", mhclo.uuid, entity_reference=clothes)

        if mhclo.missing_material:
            _LOG.warn("The material file the asset points at does not exist, loading the asset without a material",
                      mhclo.missing_material)
            if operator:
                operator.report({'WARNING'}, "The asset's material file is missing, so the asset was loaded without a "
                                "material: " + os.path.basename(mhclo.missing_material))
        elif not mhclo.material:
            _LOG.debug("Material is not set in mhclo")

        if mhclo.material is not None:
            _LOG.debug("Setting up material", (mhclo.material, material_type))
            MaterialService.delete_all_materials(clothes)

            material = mhclo.material

            if material_type == "MAKESKIN":
                makeskin_material = MakeSkinMaterial()
                _LOG.debug("UUID, alternative_materials", (mhclo.uuid, alternative_materials))
                if mhclo.uuid and alternative_materials and mhclo.uuid in alternative_materials:
                    material = AssetService.find_asset_absolute_path(alternative_materials[mhclo.uuid], str(asset_type).lower())
                    if not material or not os.path.exists(material):
                        _LOG.warn("Failed to find full path to alternative material", alternative_materials[mhclo.uuid])
                        material = mhclo.material
                    else:
                        GeneralObjectProperties.set_value("alternative_material", alternative_materials[mhclo.uuid], entity_reference=clothes)
                _LOG.debug("Actual material", material)
                makeskin_material.populate_from_mhmat(material)
                blender_material = MaterialService.create_empty_material(name, clothes)
                makeskin_material.apply_node_tree(blender_material)

                if mhclo.uuid and color_adjustments and mhclo.uuid in color_adjustments:
                    MaterialService.apply_color_adjustment(clothes, color_adjustments[mhclo.uuid])

                blender_material.diffuse_color = color  # pyright: ignore[reportAttributeAccessIssue]

            if material_type == "GAMEENGINE":
                from ..entities.nodemodel.v2.materials.nodewrappergameengine import NodeWrapperGameEngine
                # Resolve an alternative material the same way the MAKESKIN branch does, so the
                # randomize panel's alternative-material toggles also apply to game materials.
                game_material = mhclo.material
                if mhclo.uuid and alternative_materials and mhclo.uuid in alternative_materials:
                    resolved = AssetService.find_asset_absolute_path(alternative_materials[mhclo.uuid], str(asset_type).lower())
                    if not resolved or not os.path.exists(resolved):
                        _LOG.warn("Failed to find full path to alternative material", alternative_materials[mhclo.uuid])
                    else:
                        game_material = resolved
                        GeneralObjectProperties.set_value("alternative_material", alternative_materials[mhclo.uuid], entity_reference=clothes)
                blender_material = MaterialService.create_empty_material(name, clothes)
                mhmat = MhMaterial()
                mhmat.populate_from_mhmat(game_material)
                NodeWrapperGameEngine.create_instance(blender_material.node_tree, mhmat=mhmat)
                blender_material.diffuse_color = color  # pyright: ignore[reportAttributeAccessIssue]

        if material_type == "PROCEDURAL_EYES":
            MaterialService.delete_all_materials(clothes)
            _LOG.debug("Setting up procedural eyes")
            tree_dir = LocationService.get_mpfb_data("node_trees")
            json_file_name = os.path.join(tree_dir, "procedural_eyes.json")
            with open(json_file_name, "r", encoding="utf-8") as json_file:
                node_tree_dict = json.load(json_file)
            _LOG.dump("procedural_eyes", node_tree_dict)
            blender_material = MaterialService.create_empty_material(name, clothes)
            NodeService.apply_node_tree_from_dict(typing.cast(bpy.types.NodeTree, blender_material.node_tree), node_tree_dict, True)
            blender_material.blend_method = "BLEND"
            blender_material.show_transparent_back = True
            blender_material.diffuse_color = color  # pyright: ignore[reportAttributeAccessIssue]

        ClothesService.fit_clothes_to_human(clothes, basemesh, mhclo)
        mhclo.set_scalings(bpy.context, basemesh)

        delete_name = str(os.path.basename(mhclo_file))  # pylint: disable=E1101
        delete_name = delete_name.replace(".mhclo", "")
        delete_name = delete_name.replace(".MHCLO", "")
        delete_name = delete_name.replace(" ", "_")
        delete_name = "Delete." + delete_name
        ClothesService.update_delete_group(mhclo, basemesh, replace_delete_group=False, delete_group_name=delete_name)

        if str(asset_type).lower() == "clothes":
            proxymesh = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, mpfb_type_name="Proxymeshes")
            _LOG.debug("About to interpolate delete group, proxy is", proxymesh)
            if proxymesh:
                ClothesService.interpolate_vertex_group_from_basemesh_to_clothes(basemesh, proxymesh, delete_name, mhclo_full_path=None)
                mask = typing.cast(bpy.types.MaskModifier, proxymesh.modifiers.new(name=delete_name, type="MASK"))
                mask.vertex_group = delete_name
                mask.invert_vertex_group = True

        rig = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Skeleton")

        if rig and set_up_rigging:
            ClothesService.set_up_rigging(
                basemesh, clothes, rig, mhclo, interpolate_weights=interpolate_weights,
                import_subrig=import_subrig, import_weights=import_weights)
        else:
            clothes.parent = basemesh

        ClothesService.set_makeclothes_object_properties_from_mhclo(clothes, mhclo, delete_group_name=delete_name)

        if subdiv_levels > 0:
            subsurf = typing.cast(bpy.types.SubsurfModifier, clothes.modifiers.new("Subdivision", 'SUBSURF'))
            subsurf.levels = 0
            subsurf.render_levels = subdiv_levels

        return clothes

    @staticmethod
    def _check_add_rig(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        rig = None
        if "rig" in human_info and not human_info["rig"] is None and not str(human_info["rig"]).strip() == "":
            rig_name = human_info["rig"]
            _LOG.debug("Adding rig:", rig_name)
            if rig_name.startswith("custom."):
                rig = HumanService.add_custom_rig(basemesh, rig_name, import_weights=True)
            else:
                rig = HumanService.add_builtin_rig(basemesh, rig_name, import_weights=True)
        else:
            _LOG.warn("Not adding a rig, since rig setting is empty")

        if rig and "name" in human_info and human_info["name"]:
            rig.name = human_info["name"]

    @staticmethod
    def _check_add_bodyparts(human_info: HumanInfo, basemesh: bpy.types.Object, subdiv_levels: int = 1,
                             material_model: str | None = None, eyes_material_model: str | None = None) -> None:
        for bodypart in ["eyes", "eyelashes", "eyebrows", "tongue", "teeth", "hair"]:
            if bodypart in human_info and not human_info[bodypart] is None and not str(human_info[bodypart]).strip() == "":
                asset_filename = human_info[bodypart]
                _LOG.debug("A bodypart was specified (bodypart, fn, matmod, eyematmod)", (bodypart, asset_filename, material_model, eyes_material_model))
                asset_absolute_path = AssetService.find_asset_absolute_path(asset_filename, asset_subdir=bodypart)
                _LOG.debug("Asset absolute path", asset_absolute_path)
                material = "MAKESKIN"
                if bodypart == "eyes" and "eyes_material_type" in human_info and human_info["eyes_material_type"]:
                    material = human_info["eyes_material_type"]
                    if eyes_material_model:
                        material = eyes_material_model
                if bodypart != "eyes" and "clothes_material_type" in human_info and human_info["clothes_material_type"]:
                    material = human_info["clothes_material_type"]
                if bodypart != "eyes" and material_model:
                    material = material_model
                if asset_absolute_path is not None:
                    colors = None
                    if "color_adjustments" in human_info:
                        colors = human_info["color_adjustments"]
                    HumanService.add_mhclo_asset(asset_absolute_path, basemesh, asset_type=bodypart, subdiv_levels=subdiv_levels, material_type=material, alternative_materials=human_info["alternative_materials"], color_adjustments=colors)
                else:
                    _LOG.warn("Could not locate bodypart", (bodypart, asset_filename))

    @staticmethod
    def _check_add_clothes(human_info: HumanInfo, basemesh: bpy.types.Object, subdiv_levels: int = 1,
                           material_model: str | None = None) -> None:
        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("_check_add_clothes")
        if not "clothes" in human_info:
            profiler.leave("_check_add_clothes")
            return
        for asset_filename in human_info["clothes"]:
            _LOG.debug("A clothes asset was specified", asset_filename)
            asset_absolute_path = AssetService.find_asset_absolute_path(asset_filename, asset_subdir="clothes")
            _LOG.debug("Asset absolute path", asset_absolute_path)
            material = "MAKESKIN"
            if "clothes_material_type" in human_info and human_info["clothes_material_type"]:
                material = human_info["clothes_material_type"]
            if material_model:
                material = material_model
            if asset_absolute_path is not None:
                colors = None
                if "color_adjustments" in human_info:
                    colors = human_info["color_adjustments"]
                HumanService.add_mhclo_asset(asset_absolute_path, basemesh, asset_type="clothes", subdiv_levels=subdiv_levels, material_type=material, alternative_materials=human_info["alternative_materials"], color_adjustments=colors)
            else:
                _LOG.warn("Could not locate clothes", asset_filename)
        profiler.leave("_check_add_clothes")

    @staticmethod
    def _check_add_proxy(human_info: HumanInfo, basemesh: bpy.types.Object, subdiv_levels: int = 1) -> None:
        if not "proxy" in human_info:
            _LOG.warn("Did not find proxy key in human_info")
            return
        if human_info["proxy"] is None or not human_info["proxy"]:
            _LOG.debug("No proxy was specified")
            return

        _LOG.debug("A proxy was specified", human_info["proxy"])
        asset_absolute_path = AssetService.find_asset_absolute_path(human_info["proxy"], asset_subdir="proxymeshes")
        _LOG.debug("Asset absolute path", asset_absolute_path)

        if not asset_absolute_path is None:
            proxy_object = HumanService.add_mhclo_asset(asset_absolute_path, basemesh, asset_type="Proxymeshes", subdiv_levels=subdiv_levels, material_type="NONE")
            if proxy_object and "name" in human_info and human_info["name"]:
                proxy_object.name = human_info["name"] + "." + proxy_object.name
            mask = typing.cast(bpy.types.MaskModifier, basemesh.modifiers.new("Hide base mesh", 'MASK'))
            mask.vertex_group = "body"
            mask.invert_vertex_group = True

            scale_factor = GeneralObjectProperties.get_value("scale_factor", entity_reference=basemesh)
            GeneralObjectProperties.set_value("scale_factor", scale_factor, entity_reference=proxy_object)

            uuid = GeneralObjectProperties.get_value("uuid", entity_reference=proxy_object)
            if uuid and uuid in ALL_EXTRA_GROUPS:
                for vgroup_name in ALL_EXTRA_GROUPS[uuid].keys():
                    _LOG.debug("Will create proxy vgroup", vgroup_name)
                    vgroup = proxy_object.vertex_groups.new(name=vgroup_name)
                    vgroup.add(ALL_EXTRA_GROUPS[uuid][vgroup_name], 1.0, 'ADD')

            HumanService._proxy_corrective(proxy_object)
        else:
            _LOG.warn("Could not locate proxy", human_info["proxy"])

    @staticmethod
    def set_character_skin(mhmat_file: str | None, basemesh: bpy.types.Object, bodyproxy: bpy.types.Object | None = None,
                           skin_type: str = "ENHANCED_SSS", material_instances: bool = True,
                           slot_overrides: dict[str, dict[str, Any]] | None = None,
                           *, operator: bpy.types.Operator | None = None) -> None:
        """
        Sets the skin material for the given character basemesh and optional bodyproxy.

        Args:
            mhmat_file (str | None): The path to the MHMAT file to load. None is only valid together with
                skin_type="LAYERED", which then builds the material with no mhmat values.
            basemesh (bpy.types.Object): The base mesh object to which the skin material will be applied.
            bodyproxy (bpy.types.Object | None): The body proxy object to which the skin material will be applied. Default is None.
            skin_type (str): The type of skin material to use (e.g., "ENHANCED_SSS", "MAKESKIN", "GAMEENGINE", "LAYERED"). Default is "ENHANCED_SSS".
            material_instances (bool): Whether to create material instances for the skin material. Default is True.
            slot_overrides (dict[str, dict[str, Any]] | None): Slot overrides to apply, keyed by slot name. Default is None.
            operator (bpy.types.Operator, optional): The operator calling this function, used for reporting warnings. Default is None.

        Note:
            If the given mhmat_file does not exist, a warning is logged and no skin material is created. For the LAYERED
            skin type the material is still created, but without any values from an mhmat file.
        """
        if bodyproxy is None:
            bodyproxy = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Proxymeshes")

        if mhmat_file and not os.path.exists(mhmat_file):
            _LOG.warn("The given skin material file does not exist", mhmat_file)
            if operator:
                operator.report({'WARNING'}, "The skin material file is missing: " + os.path.basename(mhmat_file))
            mhmat_file = None
            if skin_type != "LAYERED":
                return

        if mhmat_file:
            material_source = os.path.basename(os.path.dirname(mhmat_file)) + "/" + os.path.basename(mhmat_file)
            _LOG.debug("material_source", material_source)

            HumanObjectProperties.set_value("material_source", material_source, entity_reference=basemesh)
            if not bodyproxy is None:
                HumanObjectProperties.set_value("material_source", material_source, entity_reference=bodyproxy)

        MaterialService.delete_all_materials(basemesh, also_destroy_groups=True)
        if bodyproxy:
            MaterialService.delete_all_materials(bodyproxy, also_destroy_groups=True)

        name = basemesh.name
        if not str(name).endswith(".body"):
            name = name + ".body"

        if skin_type == "MAKESKIN":
            makeskin_material = MakeSkinMaterial()
            # A None mhmat_file is only valid for skin_type="LAYERED", as the docstring says, and the
            # existence check above only nulls the path for that type. The guard does not cover a
            # caller which passes None with another type, so the three casts here, below and in the
            # ENHANCED branch record the contract rather than enforcing it.
            makeskin_material.populate_from_mhmat(typing.cast(str, mhmat_file))
            blender_material = MaterialService.create_empty_material(name, basemesh)
            makeskin_material.apply_node_tree(blender_material)

        if skin_type == "GAMEENGINE":
            _LOG.warn("Creating game engine skin material")
            from ..entities.nodemodel.v2.materials.nodewrappergameengine import NodeWrapperGameEngine
            blender_material = MaterialService.create_empty_material(name, basemesh)
            mhmat = MhMaterial()
            mhmat.populate_from_mhmat(typing.cast(str, mhmat_file))
            NodeWrapperGameEngine.create_instance(blender_material.node_tree, mhmat=mhmat)

        if skin_type == "LAYERED":
            blender_material = MaterialService.create_v2_skin_material(name, basemesh, mhmat_file)
            if slot_overrides:
                for group_node in NodeService.find_nodes_by_type_name(typing.cast(bpy.types.NodeTree, blender_material.node_tree), "ShaderNodeGroup"):
                    for group in ["color", "body", "face", "ears", "lips", "aureolae", "genitals", "fingernails", "toenails"]:
                        if group in slot_overrides and group_node.name == group + "group":
                            NodeService.set_socket_default_values(group_node, slot_overrides[group])

        if skin_type in ["ENHANCED", "ENHANCED_SSS"]:
            presets = dict()
            presets["skin_material_type"] = skin_type

            scale_name = "METER"
            scale_factor = GeneralObjectProperties.get_value("scale_factor", entity_reference=basemesh)
            if scale_factor > 0.9:
                scale_name = "DECIMETER"
            if scale_factor > 9:
                scale_name = "CENTIMETER"

            presets["scale_factor"] = scale_name

            enhanced_material = EnhancedSkinMaterial(presets)
            enhanced_material.populate_from_mhmat(typing.cast(str, mhmat_file))
            blender_material = MaterialService.create_empty_material(name, basemesh)
            enhanced_material.apply_node_tree(blender_material)

        if (not material_instances or skin_type == "GAMEENGINE") and bodyproxy and basemesh:
            material = MaterialService.get_material(basemesh)
            if material:
                typing.cast(bpy.types.Mesh, bodyproxy.data).materials.append(material)

        if material_instances and skin_type != "LAYERED" and skin_type != "GAMEENGINE":
            _LOG.debug("Will now attempt to create material slots for", (basemesh, bodyproxy))
            MaterialService.create_and_assign_material_slots(basemesh, bodyproxy)

            file_name = LocationService.get_user_config("enhanced_settings.default.json")

            if not os.path.exists(file_name):
                sysset = LocationService.get_mpfb_data("settings")
                origloc = os.path.join(sysset, "enhanced_settings.default.json")
                shutil.copy(origloc, file_name)

            settings = dict()
            _LOG.debug("Will attempt to load", file_name)
            with open(file_name, "r", encoding="utf-8") as json_file:
                settings = json.load(json_file)

            _LOG.dump("Settings before overrides", settings)
            _LOG.dump("Overrides", slot_overrides)
            if not slot_overrides is None:
                for slot_name in slot_overrides.keys():
                    _LOG.debug("Reading overrides for slot", slot_name)
                    if not slot_name in settings:
                        settings[slot_name] = dict()
                    for key_name in slot_overrides[slot_name].keys():
                        _LOG.dump("Reading overrides for slot key", (slot_name, key_name, slot_overrides[slot_name][key_name]))
                        settings[slot_name][key_name] = slot_overrides[slot_name][key_name]

            _LOG.dump("Settings after overrides", settings)
            for slot in basemesh.material_slots:
                # The slots were made by create_and_assign_material_slots() above, so each holds a
                # material; a slot the user added by hand in Blender's UI would not.
                slot_material = typing.cast(bpy.types.Material, slot.material)
                group_node = NodeService.find_first_node_by_type_name(typing.cast(bpy.types.NodeTree, slot_material.node_tree), "ShaderNodeGroup")
                if group_node:
                    values = NodeService.get_socket_default_values(group_node)
                    if "colorMixIn" in values:
                        # This seems to be an enhanced skin material
                        name = slot_material.name
                        _LOG.debug("Material name", name)
                        if "." in name:
                            name = str(name).split(".", maxsplit=1)[1]
                        if "." in name:
                            name = str(name).split(".", maxsplit=1)[0]
                        _LOG.debug("final name", name)
                        if name in settings:
                            _LOG.debug("will try to apply settings", settings[name])
                            NodeService.set_socket_default_values(group_node, settings[name])

    @staticmethod
    def _set_skin(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        _LOG.enter()

        mhmat_file = None
        _LOG.debug("Skin mhmat", human_info["skin_mhmat"])
        if not "skin_mhmat" in human_info or not human_info["skin_mhmat"]:
            if human_info["skin_material_type"] != "LAYERED":
                return
        else:
            mhmat_file = AssetService.find_asset_absolute_path(human_info["skin_mhmat"], "skins")
            _LOG.debug("mhmat full path", mhmat_file)
            if mhmat_file is None:
                _LOG.warn("Could not locate skin mhmat")
                return

        skin_type = human_info["skin_material_type"]

        _LOG.debug("Skin type", skin_type)

        if not skin_type or skin_type == "NONE":
            return

        material_instances = False
        if "material_instances" in human_info:
            _LOG.debug("Material instances setting", human_info["material_instances"])
            if "ENHANCED" in human_info["material_instances"] and str(skin_type).startswith("ENHANCED"):
                material_instances = True
            if "MS" in human_info["material_instances"] and str(skin_type) == "MAKESKIN":
                material_instances = True
        else:
            _LOG.debug("No material instances setting specified, going with the default")

        slot_overrides = None
        if "skin_material_settings" in human_info:
            slot_overrides = human_info["skin_material_settings"]
            _LOG.dump("There are slot overrides", slot_overrides)
        else:
            _LOG.debug("There are no slot overrides")

        HumanService.set_character_skin(mhmat_file, basemesh, skin_type=skin_type, material_instances=material_instances, slot_overrides=slot_overrides)
        if mhmat_file:
            HumanObjectProperties.set_value("material_source", human_info["skin_mhmat"], entity_reference=basemesh)

    @staticmethod
    def _set_eyes(human_info: HumanInfo, basemesh: bpy.types.Object, material_model: str | None = None) -> None:
        _LOG.enter()

        eyes = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Eyes")
        if not eyes:
            _LOG.debug("There are no eyes")
            return

        if not "eyes_material_type" in human_info or not human_info["eyes_material_type"]:
            _LOG.debug("Eyes material type not specified")
            return

        if human_info["eyes_material_type"] != "PROCEDURAL_EYES":
            _LOG.debug("Eyes material is not procedural")
            return

        if not "eyes_material_settings" in human_info or not human_info["eyes_material_settings"]:
            _LOG.debug("There are no eye material overrides, going with the default")
            return

        if not MaterialService.has_materials(eyes):
            _LOG.debug("Eyes have not material at all")
            return

        settings = human_info["eyes_material_settings"]
        _LOG.dump("Eye material overrides", settings)

        slot = eyes.material_slots[0]
        # has_materials() above counted the slots without looking inside them, so an eyes object
        # whose only slot is empty reaches this read with no material to read from.
        material = typing.cast(bpy.types.Material, slot.material)
        group_node = NodeService.find_first_node_by_type_name(typing.cast(bpy.types.NodeTree, material.node_tree), "ShaderNodeGroup")
        if group_node:
            material_settings = NodeService.get_socket_default_values(group_node)
            if "IrisMinorColor" in material_settings:
                _LOG.dump("will try to apply settings", settings)
                NodeService.set_socket_default_values(group_node, settings)
            else:
                _LOG.warn("Material group node did not have expected key -> not procedural eyes")
        else:
            _LOG.warn("Material had no group node -> not procedural eyes")

    @staticmethod
    def _load_targets(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("_load_targets")

        if not "targets" in human_info:
            profiler.leave("_load_targets")
            return
        TargetService.bulk_load_targets(basemesh, human_info["targets"])

        profiler.leave("_load_targets")

    @staticmethod
    def _apply_expressions_from_human_info(human_info: HumanInfo, basemesh: bpy.types.Object) -> None:
        """Apply the ``expressions`` field from a human preset to the basemesh.

        Behaviour:
        - If the preset has no ``expressions`` key, this is a no-op (backwards compat).
        - The decoded list is always stored on the basemesh as ``mpfb_applied_expressions``
          (sorted by ``asset``, JSON-encoded). This preserves intent on re-save even if the
          ``faceunits01`` pack is not installed on this machine.
        - If ``faceunits01`` is installed, the stack is aggregated and applied via a single
          ``clear_expression`` + ``set_expression`` pass. Otherwise a warning is logged and
          no shape-key values are written (no ``!ex-*`` keys exist anyway).
        """
        _LOG.enter()
        from .faceservice import FaceService, APPLIED_EXPRESSIONS_PROP  # pylint: disable=C0415
        entries = human_info.get("expressions", None)
        if entries is None:
            return
        if not isinstance(entries, list):
            _LOG.warn("expressions field is not a list, ignoring", entries)
            return

        normalized: list[dict[str, Any]] = []
        for row in entries:
            if not isinstance(row, dict):
                continue
            asset = row.get("asset")
            if not asset:
                continue
            try:
                weight = float(row.get("weight", 1.0))
            except (TypeError, ValueError):
                continue
            normalized.append({"asset": str(asset), "weight": weight})
        normalized.sort(key=lambda r: r["asset"])
        basemesh[APPLIED_EXPRESSIONS_PROP] = json.dumps(normalized)

        # Sync the expressions-library panel sliders with the loaded stack regardless of
        # whether faceunits01 is installed — the stack itself was preserved verbatim, so the
        # sliders should reflect that intent.
        try:
            import bpy as _bpy  # pylint: disable=C0415
            from ..ui.apply_assets.useexpression import write_slider_values  # pylint: disable=C0415
            scene = _bpy.context.scene if _bpy.context else None
            if scene is not None:
                write_slider_values(scene, normalized)
        except Exception as exc:  # pylint: disable=W0703
            _LOG.trace("Could not sync expressions-library sliders", exc)

        if not normalized:
            return

        if not FaceService.is_faceunits01_installed():
            _LOG.warn(
                "Preset contains expressions but the faceunits01 asset pack is not installed; "
                "stack stored verbatim, no shape keys applied",
                normalized,
            )
            return

        aggregated = FaceService.aggregate_expression_stack(normalized)
        FaceService.clear_expression(basemesh)
        if aggregated:
            FaceService.set_expression(basemesh, aggregated)

    @staticmethod
    def deserialize_from_dict(human_info: HumanInfo, deserialization_settings: DeserializationSettings) -> bpy.types.Object:
        """
        Deserializes a human character from a dictionary of human information and deserialization settings.

        Args:
            human_info (HumanInfo): A dictionary containing information about the human character to be deserialized.
            deserialization_settings (DeserializationSettings): A dictionary containing settings for the deserialization process.

        Returns:
            bpy.types.Object: The deserialized human basemesh object.

        Raises:
            ValueError: If a custom rig named in human_info is not present in user data.
            NotImplementedError: If human_info names a rigify rig but rigify is not enabled.
            IOError: If a built-in rig named in human_info has no definition file.

        Note:
            The two guards further down which would raise ValueError for a None or an empty human_info
            both sit below a write to human_info, so neither can be reached. A None argument raises
            TypeError at that write instead, and an empty dict is no longer empty when it is tested.
        """

        _LOG.debug("Deserialization settings", deserialization_settings)

        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("deserialize_from_dict")

        mask_helpers = deserialization_settings["mask_helpers"]
        detailed_helpers = deserialization_settings["detailed_helpers"]
        extra_vertex_groups = deserialization_settings["extra_vertex_groups"]
        feet_on_ground = deserialization_settings["feet_on_ground"]
        scale = deserialization_settings["scale"]
        subdiv_levels = deserialization_settings["subdiv_levels"]
        load_clothes = deserialization_settings["load_clothes"]
        material_instances = deserialization_settings["material_instances"]

        if material_instances:
            human_info["material_instances"] = material_instances
        else:
            human_info["material_instances"] = "NEVER"

        if human_info is None:
            raise ValueError('Cannot use None as human_info')
        if len(human_info.keys()) < 1:
            raise ValueError('The provided dict does not seem to be a valid human_info')

        override_clothes_model = None
        if "override_clothes_model" in deserialization_settings:
            override_clothes_model = deserialization_settings["override_clothes_model"]
        if override_clothes_model == "PRESET":
            if "override_clothes_model" in human_info:
                override_clothes_model = human_info["override_clothes_model"]
            else:
                override_clothes_model = None

        override_eyes_model = None
        if "override_eyes_model" in deserialization_settings:
            override_eyes_model = deserialization_settings["override_eyes_model"]
        if override_eyes_model == "PRESET":
            if "override_eyes_model" in human_info:
                override_eyes_model = human_info["override_eyes_model"]
            else:
                override_eyes_model = None

        _LOG.dump("human_info", human_info)

        if not "alternative_materials" in human_info:
            human_info["alternative_materials"] = dict()

        if "override_rig" in deserialization_settings and deserialization_settings["override_rig"] and deserialization_settings["override_rig"] != "PRESET":
            if deserialization_settings["override_rig"] == "NONE":
                human_info["rig"] = ""
            else:
                human_info["rig"] = deserialization_settings["override_rig"]

        if "override_skin_model" in deserialization_settings and deserialization_settings["override_skin_model"] and deserialization_settings["override_skin_model"] != "PRESET":
            human_info["skin_material_type"] = deserialization_settings["override_skin_model"]

        macro_detail_dict = human_info["phenotype"]
        basemesh = HumanService.create_human(mask_helpers, detailed_helpers, extra_vertex_groups, feet_on_ground, scale, macro_detail_dict)
        if "name" in human_info and human_info["name"]:
            basemesh.name = human_info["name"] + ".body"

        if subdiv_levels > 0:
            subsurf = typing.cast(bpy.types.SubsurfModifier, basemesh.modifiers.new("Subdivision", 'SUBSURF'))
            subsurf.levels = 0
            subsurf.render_levels = subdiv_levels

        HumanService._load_targets(human_info, basemesh)
        # Do an extra feet_on_ground here, since the one in create_human only
        # takes macro details into account
        if feet_on_ground:
            lowest_point = ObjectService.get_lowest_point(basemesh)
            basemesh.location = (0.0, 0.0, abs(lowest_point))
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

        HumanService._check_add_rig(human_info, basemesh)
        HumanService._check_add_bodyparts(human_info, basemesh, subdiv_levels=subdiv_levels, material_model=override_clothes_model, eyes_material_model=override_eyes_model)
        HumanService._apply_expressions_from_human_info(human_info, basemesh)
        if "proxy" in human_info:
            _LOG.debug("Proxy found, adding to basemesh", human_info["proxy"])
        HumanService._check_add_proxy(human_info, basemesh, subdiv_levels=subdiv_levels)
        proxy = ObjectService.find_object_of_type_amongst_nearest_relatives(basemesh, "Proxymeshes")
        _LOG.debug("Proxy found after adding", proxy)
        if load_clothes:
            HumanService._check_add_clothes(human_info, basemesh, subdiv_levels=subdiv_levels, material_model=override_clothes_model)
        HumanService._set_skin(human_info, basemesh)
        HumanService._set_eyes(human_info, basemesh)

        makeup: list[str] = []
        if "makeup" in human_info:
            makeup = human_info["makeup"]
        material = MaterialService.get_material(basemesh)
        if material is not None and len(makeup) > 0:
            material_type = MaterialService.identify_material(material)
            _LOG.debug("Material type", material_type)
            if material_type in ["layered_skin", "makeskin"]:
                for ink_layer in makeup:
                    ink_path = AssetService.find_asset_absolute_path(ink_layer, asset_subdir="ink_layers")                    
                    MaterialService.load_ink_layer(basemesh, typing.cast(str, ink_path))

        # Otherwise all targets will be set to 100% when entering edit mode
        basemesh.use_shape_key_edit_mode = True

        profiler.leave("deserialize_from_dict")

        return basemesh

    @staticmethod
    def get_default_deserialization_settings() -> DeserializationSettings:
        """
        Returns the default settings for deserializing a human character.

        The settings include various options for helpers, vertex groups, scale, subdivision levels, and overrides for skin and rig models.

        Returns:
            DeserializationSettings: A dictionary containing the default deserialization settings.
        """
        return {
            "mask_helpers": True,
            "detailed_helpers": True,
            "extra_vertex_groups": True,
            "feet_on_ground": True,
            "scale": 0.1,
            "subdiv_levels": 1,
            "load_clothes": True,
            "override_skin_model": "PRESET",
            "override_rig": "PRESET",
            "material_instances": "NEVER"
            }

    @staticmethod
    def deserialize_from_json_file(filename: str, deserialization_settings: DeserializationSettings) -> bpy.types.Object:
        """
        Deserializes a human character from a JSON file using the provided deserialization settings.

        Args:
            filename (str): The path to the JSON file containing the human character information. The base name
                must follow the "human.<name>.json" pattern the preset writer uses.
            deserialization_settings (DeserializationSettings): A dictionary containing settings for the deserialization process.

        Returns:
            bpy.types.Object: The deserialized human basemesh object.

        Raises:
            IOError: If the specified file does not exist.
        """
        _LOG.debug("Deserialization settings", deserialization_settings)
        if not os.path.exists(filename):
            raise IOError(str(filename) + " does not exist")
        human_info: HumanInfo = {}
        with open(filename, "r", encoding="utf-8") as json_file:
            human_info = json.load(json_file)
        match = re.search(r'human\.([^/\\]*)\.json$', filename)
        # The cast records the precondition stated above: a file name which does not follow the
        # preset pattern reaches the read below with no match to read a group out of.
        name = typing.cast(re.Match[str], match).group(1)
        human_info["name"] = name
        return HumanService.deserialize_from_dict(human_info, deserialization_settings)

    @staticmethod
    def _parse_mhm_modifier_line(human_info: HumanInfo, line: str) -> None:
        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("_parse_mhm_modifier_line")
        line = str(line).replace("modifier ", "")

        _LOG.debug("parsing modifier line", line)
        for simple_macro in ["Age", "Gender", "Muscle", "Weight", "Height", "BodyProportions", "Asian", "African", "Caucasian", "BreastSize", "BreastFirmness"]:
            macroline = line
            macroline = macroline.replace("breast/", "")
            macroline = macroline.replace("macrodetails/", "")
            macroline = macroline.replace("macrodetails-height/", "")
            macroline = macroline.replace("macrodetails-universal/", "")
            macroline = macroline.replace("macrodetails-proportions/", "")

            if macroline.startswith(simple_macro + " "):
                target, weight = macroline.split(" ", 1)
                weight = float(weight)
                _LOG.debug("Found macro target", (target, weight))
                if simple_macro in ["Asian", "African", "Caucasian"]:
                    human_info["phenotype"]["race"][simple_macro.lower()] = weight
                    profiler.leave("_parse_mhm_modifier_line")
                    return
                if simple_macro in ["Age", "Gender", "Muscle", "Weight", "Height"]:
                    human_info["phenotype"][simple_macro.lower()] = weight
                    profiler.leave("_parse_mhm_modifier_line")
                    return
                if simple_macro == "BodyProportions":
                    human_info["phenotype"]["proportions"] = weight
                    profiler.leave("_parse_mhm_modifier_line")
                    return
                if simple_macro == "BreastSize":
                    human_info["phenotype"]["cupsize"] = weight
                    profiler.leave("_parse_mhm_modifier_line")
                    return
                if simple_macro == "BreastFirmness":
                    human_info["phenotype"]["firmness"] = weight
                    profiler.leave("_parse_mhm_modifier_line")
                    return
        _LOG.debug("modifier was not a macrodetail")
        target = TargetService.translate_mhm_target_line_to_target_fragment(line)
        _LOG.debug("Translated target", target)
        if not "targets" in human_info or not human_info["targets"]:
            human_info["targets"] = []
        human_info["targets"].append(target)
        profiler.leave("_parse_mhm_modifier_line")

    @staticmethod
    def _check_parse_mhm_bodypart_line(human_info: HumanInfo, line: str, perform_deep_search: bool = True) -> bool:
        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("_check_parse_mhm_bodypart_line")

        for bodypart in ["eyes", "eyelashes", "eyebrows", "teeth", "tongue", "hair", "proxy"]:
            if line.startswith(bodypart + " "):
                parts = line.split(" ", 2)
                part = parts[0]
                name = parts[1]
                uuid = None
                if len(parts) > 2:
                    uuid = parts[2]

                _LOG.debug("found bodypart asset", (part, name, uuid))

                root_name = part
                asset_type = "mhclo"
                if bodypart == "proxy":
                    asset_type = "proxy"
                    root_name = "proxymeshes"

                assets = AssetService.get_asset_list(root_name, asset_type)
                _LOG.dump("Potential assets", assets)
                # Find asset which match both filename and UUID
                for asset_name in assets:
                    asset = assets[asset_name]
                    given_name = str(asset_name).lower()
                    mhclo_name = str(name).lower()
                    _LOG.debug("Checking ", (mhclo_name, given_name))
                    if mhclo_name in given_name and uuid:
                        mhclo = Mhclo()
                        mhclo.load(asset["full_path"])
                        if mhclo.uuid == uuid:
                            _LOG.debug("Matching asset", (asset["full_path"], asset["fragment"]))
                            human_info[bodypart] = asset["fragment"]
                            profiler.leave("_check_parse_mhm_bodypart_line")
                            return True

                if not perform_deep_search:
                    _LOG.warn("Giving up because bodypart could not be found", (bodypart, name))
                    return False

                _LOG.warn("About to perform deep search for bodypart, which will take a long time", (bodypart, name))

                # Find asset which match only uuid
                for asset_name in assets:
                    asset = assets[asset_name]
                    mhclo = Mhclo()
                    mhclo.load(asset["full_path"])
                    if uuid and mhclo.uuid == uuid:
                        _LOG.debug("Matching asset", (asset["full_path"], asset["fragment"]))
                        human_info[bodypart] = asset["fragment"]
                        profiler.leave("_check_parse_mhm_bodypart_line")
                        return True
                # Find asset which match only filename
                for asset_name in assets:
                    asset = assets[asset_name]
                    mhclo = Mhclo()
                    mhclo.load(asset["full_path"])
                    given_name = str(asset_name).lower()
                    mhclo_name = str(mhclo.name).lower()
                    label = asset["label"].lower()

                    if given_name == mhclo_name or given_name == label:
                        _LOG.debug("Matching asset", (asset["full_path"], asset["fragment"]))
                        human_info[bodypart] = asset["fragment"]
                        profiler.leave("_check_parse_mhm_bodypart_line")
                        return True
        profiler.leave("_check_parse_mhm_bodypart_line")
        # Give up
        return False

    @staticmethod
    def _check_parse_mhm_clothes_line(human_info: HumanInfo, line: str, perform_deep_search: bool = False) -> bool:
        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("_check_parse_mhm_clothes_line")
        parts = line.split(" ", 2)
        part = parts[0]
        name = parts[1]
        uuid = None
        if len(parts) > 2:
            uuid = parts[2]

        _LOG.debug("found clothes asset", (part, name, uuid))

        root_name = part
        asset_type = "mhclo"

        if not "clothes" in human_info:
            human_info["clothes"] = []

        assets = AssetService.get_asset_list(root_name, asset_type)

        _LOG.dump("Potential assets", assets)
        # Find asset which match both filename and UUID
        for asset_name in assets:
            asset = assets[asset_name]
            given_name = str(asset_name).lower()
            given_name_compact = str(asset_name).lower().replace(" ", "")
            given_name_compact = str(given_name_compact).lower().replace("_", "")

            mhclo_name = str(name).lower()
            mhclo_name_compact = mhclo_name.replace("_", "")
            mhclo_name_compact = mhclo_name_compact.replace(" ", "")

            _LOG.debug("Checking ", (mhclo_name, given_name, given_name_compact))
            if (mhclo_name in given_name or mhclo_name_compact in given_name_compact) and uuid:
                mhclo = Mhclo()
                mhclo.load(asset["full_path"])
                if mhclo.uuid == uuid:
                    _LOG.debug("Matching asset", (asset["full_path"], asset["fragment"]))
                    human_info["clothes"].append(asset["fragment"])
                    profiler.leave("_check_parse_mhm_clothes_line")
                    return True

        if not perform_deep_search:
            _LOG.warn("Giving up since asset could not be found: ", (name, line))
            return False

        _LOG.warn("Asset was not found in assets list, it will take time to find it", name)

        # Find assets that only match UUID
        for asset_name in assets:
            asset = assets[asset_name]
            mhclo = Mhclo()
            try:
                mhclo.load(asset["full_path"])
                if uuid and mhclo.uuid == uuid:
                    _LOG.debug("Matching asset", (asset["full_path"], asset["fragment"]))
                    human_info["clothes"].append(asset["fragment"])
                    profiler.leave("_check_parse_mhm_clothes_line")
                    return True
            except:
                _LOG.error("Failed to load asset ", asset["full_path"])

        # Find assets that only match filename
        for asset_name in assets:
            asset = assets[asset_name]
            mhclo = Mhclo()
            try:
                mhclo.load(asset["full_path"])
                given_name = str(asset_name).lower()
                mhclo_name = str(mhclo.name).lower()
                label = asset["label"].lower()

                if given_name == mhclo_name or given_name == label:
                    _LOG.debug("Matching asset", (asset["full_path"], asset["fragment"]))
                    human_info["clothes"].append(asset["fragment"])
                    profiler.leave("_check_parse_mhm_clothes_line")
                    return True
            except:
                _LOG.error("Failed to load asset ", asset["full_path"])

        profiler.leave("_check_parse_mhm_clothes_line")

        # Give up
        return False

    @staticmethod
    def deserialize_from_mhm(filename: str, deserialization_settings: DeserializationSettings) -> bpy.types.Object:
        """
        Deserializes a human character from an MHM file using the provided deserialization settings.

        Args:
            filename (str): The path to the MHM file containing the human character information.
            deserialization_settings (DeserializationSettings): A dictionary containing settings for the deserialization
                process. It must carry the clothes_deep_search and bodypart_deep_search booleans, which the defaults
                from get_default_deserialization_settings() do not contain.

        Returns:
            bpy.types.Object: The deserialized human basemesh object.

        Raises:
            IOError: If the specified file does not exist.
        """
        clothes_deep_search = deserialization_settings["clothes_deep_search"]
        bodypart_deep_search = deserialization_settings["bodypart_deep_search"]

        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("deserialize_from_mhm")
        _LOG.debug("filename", filename)
        if not os.path.exists(filename):
            raise IOError(str(filename) + " does not exist")
        mhm_string = Path(filename).read_text()
        _LOG.dump("mhm string", mhm_string)

        human_info = HumanService._create_default_human_info_dict()
        name: str | None = None

        for line in mhm_string.splitlines():
            _LOG.debug("line", line)
            if line.startswith("modifier"):
                HumanService._parse_mhm_modifier_line(human_info, line)
            else:
                if not HumanService._check_parse_mhm_bodypart_line(human_info, line, bodypart_deep_search):
                    _LOG.debug("line is neither modifier or bodypart")
                    if line.startswith("skinMaterial"):
                        skin_line = line.replace("skinMaterial skins/", "")
                        skin_line = skin_line.replace("skinMaterial", "")
                        human_info["skin_mhmat"] = skin_line
                        human_info["skin_material_type"] = "ENHANCED_SSS"
                    if line.startswith("name "):
                        name = line.replace("name ", "")
                    if line.startswith("skeleton"):
                        skeleton_line = line.replace("skeleton ", "")
                        skeleton_line = skeleton_line.replace(".mhskel", "").lower()
                        if "default" in skeleton_line:
                            human_info["rig"] = "default"
                        if "toes" in skeleton_line:
                            human_info["rig"] = "default_no_toes"
                        if "game" in skeleton_line:
                            human_info["rig"] = "game_engine"
                        if "cmu" in skeleton_line:
                            human_info["rig"] = "cmu_mb"

        for line in mhm_string.splitlines():
            _LOG.debug("line", line)
            if line.startswith("clothes") and not line.startswith("clothesHideFaces"):
                HumanService._check_parse_mhm_clothes_line(human_info, line, clothes_deep_search)

        if "rig" not in human_info or not human_info["rig"]:
            human_info["rig"] = "default"

        if not name:
            match = re.search(r'.*([^/\\]*)\.(mhm|MHM)$', filename)
            # The cast records that the pattern only fails to match for a file name without an
            # .mhm extension, which the file selector the operators use does not offer.
            name = typing.cast(re.Match[str], match).group(1)

        human_info["name"] = name

        _LOG.dump("human_info", human_info)
        basemesh = HumanService.deserialize_from_dict(human_info, deserialization_settings)

        profiler.leave("deserialize_from_mhm")
        return basemesh

    @staticmethod
    def create_human(mask_helpers: bool = True, detailed_helpers: bool = True, extra_vertex_groups: bool = True,
                     feet_on_ground: bool = True, scale: float = 0.1, macro_detail_dict: MacroInfo | None = None) -> bpy.types.Object:
        """
        Creates a human mesh with specified settings and properties.

        Args:
            mask_helpers (bool): Whether to mask helper vertex groups. Default is True.
            detailed_helpers (bool): Whether to include detailed helper vertex groups. Default is True.
            extra_vertex_groups (bool): Whether to include extra vertex groups. Default is True.
            feet_on_ground (bool): Whether to position the feet on the ground. Default is True.
            scale (float): The scale factor for the basemesh. Default is 0.1.
            macro_detail_dict (MacroInfo | None): A dictionary containing macro detail settings. If None, default settings are used.

        Returns:
            bpy.types.Object: The created human basemesh object.
        """
        profiler = PrimitiveProfiler("HumanService")
        profiler.enter("create_human")

        exclude: list[str] = []

        if not detailed_helpers:
            groups = ObjectService.get_base_mesh_vertex_group_definition()
            for group_name in groups.keys():
                if str(group_name).startswith("helper-") or str(group_name).startswith("joint-"):
                    exclude.append(str(group_name))

        if not extra_vertex_groups:
            # rather than extend in order to explicitly cast to str
            for group_name in BASEMESH_EXTRA_GROUPS.keys():
                exclude.append(str(group_name))
            exclude.extend(["Mid", "Right", "Left"])

        ObjectService.deselect_and_deactivate_all()

        basemesh = ObjectService.load_base_mesh(context=bpy.context, scale_factor=scale, load_vertex_groups=True, exclude_vertex_groups=exclude)

        if macro_detail_dict is None:
            macro_detail_dict = TargetService.get_default_macro_info_dict()

        for key in macro_detail_dict.keys():
            name = str(key)
            if name != "race":
                HumanObjectProperties.set_value(name, macro_detail_dict[key], entity_reference=basemesh)

        for key in macro_detail_dict["race"].keys():
            name = str(key)
            HumanObjectProperties.set_value(name, macro_detail_dict["race"][key], entity_reference=basemesh)

        TargetService.reapply_macro_details(basemesh)

        if mask_helpers:
            mask = typing.cast(bpy.types.MaskModifier, basemesh.modifiers.new("Hide helpers", 'MASK'))
            mask.vertex_group = "body"
            mask.show_in_editmode = True
            mask.show_on_cage = True

        HumanObjectProperties.set_value("is_human_project", True, entity_reference=basemesh)

        if feet_on_ground:
            lowest_point = ObjectService.get_lowest_point(basemesh)
            basemesh.location = (0.0, 0.0, abs(lowest_point))
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

        profiler.leave("create_human")
        return basemesh

    @staticmethod
    def add_builtin_rig(basemesh: bpy.types.Object, rig_name: str, *, import_weights: bool = True,
                        operator: bpy.types.Operator | None = None) -> bpy.types.Object | None:
        """
        Adds a built-in rig to the given basemesh.

        Args:
            basemesh (bpy.types.Object): The basemesh object to which the rig will be added.
            rig_name (str): The name of the rig to be added. If it starts with "rigify.", it will be treated as a Rigify rig.
            import_weights (bool): Whether to import weights for the rig. Default is True.
            operator (bpy.types.Operator | None): The operator calling this function, used for reporting errors. Default is None.

        Returns:
            bpy.types.Object | None: The created armature object, or None if the rig file could not be found.
        """
        is_rigify = rig_name.startswith("rigify.")
        if is_rigify and not SystemService.check_for_rigify():
            raise NotImplementedError("Rigify is not available, please enable it to use rigify rigs")
        rig_name_base = rig_name[7:] if is_rigify else rig_name

        # Determine the rig file name
        rigs_dir = LocationService.get_mpfb_data("rigs")
        rigs_subdir = os.path.join(rigs_dir, "rigify" if is_rigify else "standard")

        rig_file = os.path.join(rigs_subdir, "rig." + rig_name_base + ".json")

        if not os.path.isfile(rig_file):
            if operator is not None:
                operator.report({'ERROR'}, "Could not find the rig file: " + rig_file)
            else:
                raise IOError("Could not find the rig file: " + rig_file)
            return None

        # Load the rig from file
        rig = Rig.from_json_file_and_basemesh(rig_file, basemesh)
        armature_object = rig.create_armature_and_fit_to_basemesh()

        # Assign a name to the armature
        name = basemesh.name + (".metarig" if is_rigify else ".rig")
        armature_data = typing.cast(bpy.types.Armature, armature_object.data)
        armature_object.name = armature_data.name = name

        # Type-specific handling
        if is_rigify:
            # The rigify_* properties are injected into Armature by the Rigify addon at runtime
            # and are absent from the bpy stubs, so they have to be reached through Any.
            rigify_data = typing.cast(typing.Any, armature_data)
            assert len(rigify_data.rigify_colors) > 0

            if hasattr(armature_data, 'rigify_rig_basename'):
                rigify_data.rigify_rig_basename = "Human.rigify"

        else:
            RigService.normalize_rotation_mode(armature_object)

        # Parent the mesh to the rig
        basemesh.parent = armature_object

        armature_object.location = basemesh.location
        basemesh.location = (0.0, 0.0, 0.0)

        # Load weights and create the armature modifier
        if import_weights:
            for try_rig in RigService.get_rig_weight_fallbacks(rig_name):
                if try_rig.startswith("rigify."):
                    try_rig = try_rig[7:]

                weights_file = os.path.join(rigs_subdir, "weights." + try_rig + ".json")

                if os.path.isfile(weights_file):
                    RigService.load_weights(armature_object, basemesh, weights_file)
                    break
            else:
                if operator is not None:
                    operator.report({'ERROR'}, "Could not find the weights file")

            RigService.ensure_armature_modifier(basemesh, armature_object)

        return armature_object

    @staticmethod
    def add_custom_rig(basemesh: bpy.types.Object, rig_name: str, *, import_weights: bool = True,
                       operator: bpy.types.Operator | None = None) -> bpy.types.Object | None:
        """Load a custom rig from user data and attach it to the given basemesh.

        Args:
            basemesh (bpy.types.Object): The basemesh to attach the rig to.
            rig_name (str): Full rig name including 'custom.' prefix, e.g. 'custom.my_rig'.
            import_weights (bool): Whether to load weights and create an armature modifier.
            operator (bpy.types.Operator | None): Operator for reporting errors/warnings.

        Returns:
            bpy.types.Object | None: The created armature object, or None on failure.
        """
        short_name = rig_name[7:]  # strip "custom."
        custom_rigs = {r["name"]: r for r in AssetService.get_custom_rigs()}
        if short_name not in custom_rigs:
            msg = "Custom rig '" + short_name + "' not found in user data. Cannot load character."
            if operator:
                operator.report({'ERROR'}, msg)
            else:
                raise ValueError(msg)
            return None

        rig_info = custom_rigs[short_name]
        rig_file = rig_info["path"]
        rig_dir = os.path.dirname(rig_file)

        rig = Rig.from_json_file_and_basemesh(rig_file, basemesh)
        armature_object = rig.create_armature_and_fit_to_basemesh()
        armature_object.name = typing.cast(bpy.types.Armature, armature_object.data).name = basemesh.name + ".rig"
        RigService.normalize_rotation_mode(armature_object)
        basemesh.parent = armature_object
        armature_object.location = basemesh.location
        basemesh.location = (0.0, 0.0, 0.0)

        if import_weights:
            weights_file = os.path.join(rig_dir, "weights." + short_name + ".json")
            if os.path.isfile(weights_file):
                RigService.load_weights(armature_object, basemesh, weights_file)
            elif operator:
                operator.report({'WARNING'}, "No weights file found for custom rig '" + short_name + "'")
            RigService.ensure_armature_modifier(basemesh, armature_object)

        return armature_object

    @staticmethod
    def _failed_change_rig(report: ChangeRigReport, message: str,
                           operator: bpy.types.Operator | None) -> ChangeRigReport:
        """Record why change_rig() could not do what was asked, and hand the report back."""
        report["error"] = message
        _LOG.warn("Could not change the rig", message)
        if operator is not None:
            operator.report({'ERROR'}, message)
        return report

    @staticmethod
    def _resolve_target_rig(rig_name: str) -> dict[str, Any]:
        """Find the files the given target rig needs, and fail loudly if any of them is missing.

        This is the precondition check change_rig() runs before it removes anything, so that a rig
        which cannot be built does not leave a character stripped of the rig it had.

        Args:
            rig_name (str): A rig name as the rig panels spell it, so "default", "rigify.human" or
                "custom.my_rig".

        Returns:
            dict[str, Any]: Keys "name" (the rig name as given), "short_name" (without the
            "rigify."/"custom." prefix), "is_rigify", "is_custom" and "rig_file".

        Raises:
            ValueError: If no rig name was given, or a custom rig is not in the user library.
            IOError: If the rig definition file does not exist.
            NotImplementedError: If a rigify rig was asked for but Rigify is not enabled.
        """
        _LOG.enter()
        rig_name = str(rig_name or "").strip()

        if not rig_name:
            raise ValueError("No target rig was given")

        if rig_name.startswith("custom."):
            short_name = rig_name[7:]
            custom_rigs = {r["name"]: r for r in AssetService.get_custom_rigs()}
            if short_name not in custom_rigs:
                raise ValueError("Custom rig '" + short_name + "' was not found in the user library")
            rig_file = str(custom_rigs[short_name]["path"])
            if not os.path.isfile(rig_file):
                raise IOError("Could not find the rig file: " + rig_file)
            return {"name": rig_name, "short_name": short_name, "is_rigify": False,
                    "is_custom": True, "rig_file": rig_file}

        is_rigify = rig_name.startswith("rigify.")

        if is_rigify and not SystemService.check_for_rigify():
            raise NotImplementedError("Rigify is not available, please enable it to use rigify rigs")

        short_name = rig_name[7:] if is_rigify else rig_name
        rigs_subdir = os.path.join(LocationService.get_mpfb_data("rigs"), "rigify" if is_rigify else "standard")
        rig_file = os.path.join(rigs_subdir, "rig." + short_name + ".json")

        if not os.path.isfile(rig_file):
            raise IOError("Could not find the rig file: " + rig_file)

        return {"name": rig_name, "short_name": short_name, "is_rigify": is_rigify,
                "is_custom": False, "rig_file": rig_file}

    @staticmethod
    def _rig_weight_files(rig_type: str) -> list[str]:
        """List the weight files a rig of the given type would have loaded onto a base mesh.

        Args:
            rig_type (str): A rig type as RigService.identify_rig() reports it, so including the
                "rigify_generated." form.

        Returns:
            list[str]: Candidate file paths, which may or may not exist.
        """
        _LOG.enter()
        if not rig_type or "unknown" in rig_type:
            return []

        if rig_type.startswith("custom."):
            short_name = rig_type[7:]
            return [os.path.join(os.path.dirname(str(rig_info["path"])), "weights." + short_name + ".json")
                    for rig_info in AssetService.get_custom_rigs()
                    if rig_info["name"] == short_name]

        rigs_dir = LocationService.get_mpfb_data("rigs")
        files: list[str] = []

        # A generated rigify rig carries the weights of the meta rig it was generated from.
        for try_rig in RigService.get_rig_weight_fallbacks(rig_type.replace("rigify_generated", "rigify")):
            is_rigify = try_rig.startswith("rigify.")
            short_name = try_rig[7:] if is_rigify else try_rig
            files.append(os.path.join(rigs_dir, "rigify" if is_rigify else "standard",
                                      "weights." + short_name + ".json"))

        return files

    @staticmethod
    def _add_weight_file_group_names(weights_file: str, names: set[str]) -> None:
        """Add every vertex group name mentioned in the given weights file to the given set.

        A missing or unreadable file is not an error: it only means that the file contributes no
        names to the set of groups to look for.

        Args:
            weights_file (str): Path to an MHW-style json weights file.
            names (set[str]): The set to add the group names to, modified in place.
        """
        if not weights_file or not os.path.isfile(weights_file):
            return

        try:
            with open(weights_file, "r", encoding="utf-8") as json_file:
                weights = json.load(json_file)
        except (OSError, ValueError) as exception:
            _LOG.warn("Could not read a weights file while looking for rig owned vertex groups",
                      (weights_file, exception))
            return

        for name in weights.get("weights", {}):
            names.add(str(name))

    @staticmethod
    def _protected_vertex_group_names() -> set[str]:
        """The vertex groups which belong to the mesh rather than to any rig.

        These are the body, helper and joint groups of the base mesh, plus the extra groups which
        are created for the base mesh and for proxies. They are never removed when a rig is changed,
        even if a rig happens to have a bone with the same name.
        """
        names = set(str(name) for name in ObjectService.get_base_mesh_vertex_group_definition())

        for extra_groups in ALL_EXTRA_GROUPS.values():
            names.update(str(name) for name in extra_groups)

        return names

    @staticmethod
    def _collect_rig_owned_vertex_group_names(rig_objects: list[bpy.types.Object], rig_type: str,
                                              mhclos: list[Mhclo]) -> set[str]:
        """Work out which vertex groups on a character carry the weights of its current rig.

        Matching group names against bone names alone is not enough: a weight file can map several
        groups onto one bone, a generated rigify rig deforms through "DEF-" groups which its meta rig
        does not have, and a mesh asset can ship weights of its own. The answer is therefore built
        from the bones of every armature in the rig, the weight files the rig type would have loaded
        and the weight files of each asset, minus the groups which belong to the mesh itself.

        Args:
            rig_objects (list[bpy.types.Object]): Every armature belonging to the current rig.
            rig_type (str): The rig type as RigService.identify_rig() reports it.
            mhclos (list[Mhclo]): The loaded mhclo of each child mesh asset which could be resolved.

        Returns:
            set[str]: The names of the vertex groups which the rig owns.
        """
        _LOG.enter()
        names: set[str] = set(_RIG_OWNED_EXTRA_VERTEX_GROUPS)

        for rig_object in rig_objects:
            for bone in typing.cast(bpy.types.Armature, rig_object.data).bones:
                names.add(str(bone.name))
            names.update(str(name) for name in RigService.get_extra_bones(rig_object))

        for weights_file in HumanService._rig_weight_files(rig_type):
            HumanService._add_weight_file_group_names(weights_file, names)

        asset_suffixes: list[str | None] = [None, "force"]
        asset_suffixes += list(RigService.get_rig_weight_fallbacks(rig_type.replace("rigify_generated", "rigify")))

        for mhclo in mhclos:
            for suffix in asset_suffixes:
                HumanService._add_weight_file_group_names(mhclo.get_weights_filename(suffix), names)

        names -= HumanService._protected_vertex_group_names()

        _LOG.dump("Vertex groups owned by the current rig", sorted(names))

        return names

    @staticmethod
    def _collect_rig_objects(deform_rig: bpy.types.Object,
                             extra_rig: bpy.types.Object | None = None) -> list[bpy.types.Object]:
        """Collect every armature object which belongs to a character's current rig.

        This is the main rig, its sub-rigs, and -- when rigify is involved -- the counterpart of a
        generated rig or of a meta rig. Rigify leaves the meta rig and the generated rig as two
        separate objects which are not necessarily each other's relatives, so the links Rigify keeps
        between them are followed in both directions.

        Args:
            deform_rig (bpy.types.Object): The armature which actually deforms the meshes.
            extra_rig (bpy.types.Object | None): Another armature known to belong to the character,
                typically the one a search for a "Skeleton" relative turned up.

        Returns:
            list[bpy.types.Object]: The armature objects, with deform_rig first.
        """
        _LOG.enter()
        objects: list[bpy.types.Object] = []

        def add(candidate: bpy.types.Object | None) -> None:
            if candidate is not None and candidate.type == "ARMATURE" and candidate not in objects:
                objects.append(candidate)

        add(deform_rig)
        add(extra_rig)

        for armature_object in ObjectService.find_related_skeletons(deform_rig, only_children=True):
            add(armature_object)

        if extra_rig is not None:
            for armature_object in ObjectService.find_related_skeletons(extra_rig, only_children=True):
                add(armature_object)

        # The list grows while it is walked, so that a meta rig found via a generated rig also gets
        # its own sub-rigs and counterparts collected.
        index = 0
        while index < len(objects):
            armature_object = objects[index]
            index += 1

            if ObjectService.object_is_generated_rigify_rig(armature_object):
                add(ObjectService.find_rigify_metarig_by_rig(armature_object))
            else:
                add(ObjectService.find_rigify_rig_by_metarig(armature_object))

            for child_rig in ObjectService.find_related_skeletons(armature_object, only_children=True):
                add(child_rig)

        _LOG.debug("Armatures belonging to the current rig", objects)

        return objects

    @staticmethod
    def _remove_rig_objects(rig_objects: list[bpy.types.Object], report: ChangeRigReport) -> None:
        """Delete the given armatures, and the widget objects a generated rigify rig left behind.

        Widgets are not found by name. Rigify stores the collection it keeps them in on the meta rig
        as "rigify_widgets_collection", which is read through ObjectService._get_rigify_property()
        because Rigify versions differ in whether it is an RNA property or an ID property.

        Args:
            rig_objects (list[bpy.types.Object]): The armatures to remove.
            report (ChangeRigReport): The report to record the removed object names in.
        """
        _LOG.enter()
        widget_collections: list[bpy.types.Collection] = []

        for armature_object in rig_objects:
            collection = ObjectService._get_rigify_property(armature_object.data, "rigify_widgets_collection")  # pylint: disable=W0212
            if collection is not None and collection not in widget_collections:
                widget_collections.append(collection)

        # Removing an object leaves its data behind with no users, which both clutters the file and
        # keeps the name occupied, so that the replacement rig would be called "Name.rig.001". The
        # data is noted down by name rather than by reference, because several objects can share one
        # datablock and because blender frees some of them along with the last object which used it,
        # either of which makes a kept reference dangle.
        orphaned_data: list[tuple[str, str]] = []

        def note_data(blender_object: bpy.types.Object) -> None:
            data_block = blender_object.data
            if isinstance(data_block, bpy.types.Armature):
                orphaned_data.append(("armatures", str(data_block.name)))
            elif isinstance(data_block, bpy.types.Mesh):
                orphaned_data.append(("meshes", str(data_block.name)))

        for armature_object in rig_objects:
            report["removed_objects"].append(str(armature_object.name))
            note_data(armature_object)
            bpy.data.objects.remove(armature_object, do_unlink=True)

        for collection in widget_collections:
            for widget in list(collection.objects):
                report["removed_objects"].append(str(widget.name))
                note_data(widget)
                bpy.data.objects.remove(widget, do_unlink=True)

            if not collection.objects and not collection.children:
                bpy.data.collections.remove(collection)

        for kind, name in orphaned_data:
            collection_of_kind = getattr(bpy.data, kind)
            data_block = collection_of_kind.get(name)

            # Shared data, for example of a linked duplicate of the rig, still has users and stays
            if data_block is not None and data_block.users == 0:
                collection_of_kind.remove(data_block)

    @staticmethod
    def _remove_rig_vertex_groups(mesh_object: bpy.types.Object, group_names: set[str]) -> int:
        """Remove the named vertex groups from the given mesh, and say how many went away.

        Args:
            mesh_object (bpy.types.Object): The mesh to remove vertex groups from.
            group_names (set[str]): The names to remove, as computed by
                _collect_rig_owned_vertex_group_names().

        Returns:
            int: The number of vertex groups which were actually removed.
        """
        removed = 0

        for name in group_names:
            if name.startswith("Delete."):
                # A delete group describes which part of the body an asset hides, so it survives a
                # rig change even in the unlikely event that a bone shares its name.
                continue

            vertex_group = mesh_object.vertex_groups.get(name)

            if vertex_group is not None:
                mesh_object.vertex_groups.remove(vertex_group)
                removed += 1

        return removed

    @staticmethod
    def _remove_armature_modifiers(mesh_object: bpy.types.Object) -> None:
        """Remove every armature modifier from the given mesh, leaving its other modifiers alone.

        The modifiers are removed rather than retargeted so that the new rig is set up from nothing,
        exactly as it would have been if the asset had been equipped onto this rig in the first
        place. The mask modifiers which hide the body under clothes are not touched.
        """
        for modifier in list(mesh_object.modifiers):
            if modifier.type == 'ARMATURE':
                mesh_object.modifiers.remove(modifier)

    @staticmethod
    def _move_to_same_collections(blender_object: bpy.types.Object, reference_object: bpy.types.Object) -> None:
        """Link the given object into the collections of the reference object, and no others.

        A new armature is created in whichever collection happens to be active, which is not
        necessarily the one the character lives in.
        """
        target_collections = list(reference_object.users_collection)

        if not target_collections or list(blender_object.users_collection) == target_collections:
            return

        for collection in list(blender_object.users_collection):
            collection.objects.unlink(blender_object)

        for collection in target_collections:
            collection.objects.link(blender_object)

    @staticmethod
    def _capture_helper_modes(armature_object: bpy.types.Object) -> dict[str, str]:
        """Read the rig helper types recorded on the given armature.

        Only the helper *type* is recorded. The parenting strategy and the other sub-settings are
        read from the scene when the helpers are applied and never stored, so a recorded type says
        which helpers existed but not exactly how they were built.
        """
        from ..ui.rigging.standardrig import RigHelpersProperties  # pylint: disable=C0415

        return {key: str(RigHelpersProperties.get_value(key, entity_reference=armature_object) or "")
                for key in _HELPER_MODE_TO_SETTING}

    @staticmethod
    def _reapply_helpers(armature_object: bpy.types.Object, helper_modes: dict[str, str],
                         old_rig_type: str, new_rig_type: str, report: ChangeRigReport, *,
                         operator: bpy.types.Operator | None = None) -> None:
        """Rebuild the rig helpers which the new rig can reproduce, and report the ones it cannot.

        A helper group is rebuilt only when both the old and the new rig are rigs which support
        helpers at all, and when the helper type recorded on the old armature still equals the
        corresponding scene setting. Everything else is dropped, because the sub-settings the
        helpers were originally built with were never recorded and cannot be recovered.

        Args:
            armature_object (bpy.types.Object): The new armature to build the helpers on.
            helper_modes (dict[str, str]): The helper types recorded on the old armature.
            old_rig_type (str): The rig type the character had.
            new_rig_type (str): The rig type the character now has.
            report (ChangeRigReport): The report to record rebuilt and dropped helpers in.
            operator (bpy.types.Operator | None): Operator to warn through. Default is None.
        """
        _LOG.enter()
        recorded = {key: value for key, value in helper_modes.items() if value}

        if not recorded:
            return

        if old_rig_type not in _RIG_TYPES_WITH_HELPERS or new_rig_type not in _RIG_TYPES_WITH_HELPERS:
            report["dropped_helpers"].extend(sorted(recorded))
            message = ("Rig helpers were dropped, since they are only supported for the default rigs: "
                       + ", ".join(sorted(recorded)))
            _LOG.warn(message)
            if operator is not None:
                operator.report({'WARNING'}, message)
            return

        from ..ui.rigging.standardrig import RigHelpersProperties  # pylint: disable=C0415
        from ..ui.rigging.standardrig.standardrigpanel import SETUP_HELPERS_PROPERTIES  # pylint: disable=C0415
        from ..entities.rigging.righelpers.armhelpers.armhelpers import ArmHelpers  # pylint: disable=C0415
        from ..entities.rigging.righelpers.leghelpers.leghelpers import LegHelpers  # pylint: disable=C0415
        from ..entities.rigging.righelpers.fingerhelpers.fingerhelpers import FingerHelpers  # pylint: disable=C0415
        from ..entities.rigging.righelpers.eyehelpers.eyehelpers import EyeHelpers  # pylint: disable=C0415

        settings = SETUP_HELPERS_PROPERTIES.as_dict(entity_reference=bpy.context.scene)

        ObjectService.deselect_and_deactivate_all()
        ObjectService.activate_blender_object(armature_object)

        # The helper classes switch modes through operators, which act on the active object.
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT', toggle=False)

        for key in ("arm_mode", "leg_mode", "finger_mode", "eye_mode"):
            recorded_type = recorded.get(key)

            if not recorded_type:
                continue

            setting_name = _HELPER_MODE_TO_SETTING[key]

            if key == "eye_mode":
                # add_helpers records the literal "IK" rather than an enum value here.
                matches = bool(settings.get(setting_name))
            else:
                matches = str(settings.get(setting_name) or "") == recorded_type

            if not matches:
                report["dropped_helpers"].append(key)
                continue

            if key == "arm_mode":
                for side in ("left", "right"):
                    ArmHelpers.get_instance(side, settings).apply_ik(armature_object)
            elif key == "leg_mode":
                for side in ("left", "right"):
                    LegHelpers.get_instance(side, settings).apply_ik(armature_object)
            elif key == "finger_mode":
                for side in ("left", "right"):
                    FingerHelpers.get_instance(side, settings).apply_ik(armature_object)
            else:
                EyeHelpers.get_instance(settings).apply_ik(armature_object)

            RigHelpersProperties.set_value(key, recorded_type, entity_reference=armature_object)
            report["reapplied_helpers"].append(key)

        if report["reapplied_helpers"]:
            RigService.normalize_rotation_mode(armature_object)

        if report["dropped_helpers"]:
            message = ("Rig helpers were dropped, since the current helper settings no longer match "
                       "what they were built with: " + ", ".join(report["dropped_helpers"]))
            _LOG.warn(message)
            if operator is not None:
                operator.report({'WARNING'}, message)

    @staticmethod
    def change_rig(blender_object: bpy.types.Object | None, rig_name: str, *,
                   import_weights: bool = True, generate_rigify: bool = True,
                   meta_rig_action: str = "hide", generated_rig_name: str = "",
                   operator: bpy.types.Operator | None = None) -> ChangeRigReport:
        """Replace the rig of an existing character with another rig.

        The result is meant to be equivalent to having chosen the new rig before equipping the
        character's assets: the old rig and the vertex groups which carried its weights are removed,
        the new rig is fitted to the current shape of the base mesh, and every child mesh is rigged
        the same way it would have been at load time, including sub-rig import and custom weights.

        Things which cannot be carried over are lost: the pose is reset, hand-painted weights and
        manual changes to the old rig are discarded, and rig helpers survive only when the new rig
        can reproduce them. The report says which assets and helpers were affected.

        All preconditions are checked before anything is removed, so a target rig which cannot be
        built leaves the character untouched. The one exception is rigify generation, which is no
        more reversible here than it is in mpfb.add_rigify_rig.

        Args:
            blender_object (bpy.types.Object | None): Any object of the character: the base mesh,
                the body proxy or the rig.
            rig_name (str): The target rig, spelled as the rig panels spell it, so "default",
                "rigify.human" or "custom.my_rig".
            import_weights (bool): Whether to load weights for the new rig. Default is True.
            generate_rigify (bool): For a rigify target, whether to also generate the full rig in
                the same operation. Default is True.
            meta_rig_action (str): What to do with the meta rig after generation, one of "keep",
                "hide" or "delete". Default is "hide".
            generated_rig_name (str): Name to give a generated rigify rig. Defaults to the name the
                old rig had, unless that was an un-generated meta rig.
            operator (bpy.types.Operator | None): The operator calling this, used for reporting.
                Default is None.

        Returns:
            ChangeRigReport: What was done, or why nothing was done. Check "performed" first.
        """
        _LOG.enter()
        report: ChangeRigReport = {
            "performed": False,
            "error": None,
            "new_rig": None,
            "removed_objects": [],
            "removed_vertex_groups": 0,
            "unresolved_assets": [],
            "reapplied_helpers": [],
            "dropped_helpers": [],
            }

        basemesh = ObjectService.find_object_of_type_amongst_nearest_relatives(blender_object, "Basemesh")

        if basemesh is None:
            return HumanService._failed_change_rig(
                report, "Could not find a base mesh amongst the relatives of the given object", operator)

        old_rig = ObjectService.find_object_of_type_amongst_nearest_relatives(blender_object, "Skeleton")

        if old_rig is None:
            return HumanService._failed_change_rig(
                report, "The character has no rig, so there is no rig to change", operator)

        # The meshes hang off whichever armature deforms them, which for a generated rigify rig is
        # not the meta rig that a search for a skeleton relative may have found.
        deform_rig = old_rig
        if basemesh.parent is not None and basemesh.parent.type == "ARMATURE":
            deform_rig = basemesh.parent

        try:
            target = HumanService._resolve_target_rig(rig_name)
        except (ValueError, IOError, NotImplementedError) as exception:
            return HumanService._failed_change_rig(report, str(exception), operator)

        rig_objects = HumanService._collect_rig_objects(deform_rig, old_rig)
        old_rig_type = RigService.identify_rig(deform_rig)

        _LOG.debug("Changing rig (old type, new name)", (old_rig_type, target["name"]))

        # Resolve every asset before anything is removed. An asset which cannot be resolved is not
        # fatal: it ends up parented to the new rig but unweighted, and is named in the report.
        assets: list[tuple[bpy.types.Object, Mhclo | None]] = []

        for child in ObjectService.find_related_mesh_assets(deform_rig, only_children=True):
            mhclo: Mhclo | None = None
            mhclo_path = ClothesService.find_clothes_absolute_path(child)

            if mhclo_path and os.path.isfile(mhclo_path):
                try:
                    mhclo = Mhclo()
                    mhclo.load(mhclo_path)  # pylint: disable=E1101
                except (OSError, ValueError) as exception:
                    _LOG.warn("Could not load the mhclo of a child mesh", (child.name, mhclo_path, exception))
                    mhclo = None

            if mhclo is None:
                report["unresolved_assets"].append(str(child.name))

            assets.append((child, mhclo))

        helper_modes = HumanService._capture_helper_modes(old_rig)
        old_matrix = deform_rig.matrix_basis.copy()

        # The name of the rig the character had is carried over to the rig it ends up with. An
        # un-generated meta rig is the exception: its name says "metarig", which would be a lie on
        # anything but another meta rig, so the new rig is left with the name it is created with.
        old_rig_name: str | None = str(deform_rig.name)
        if (ObjectService.object_is_rigify_metarig(deform_rig, check_bones=True)
                and not ObjectService.object_is_generated_rigify_rig(deform_rig)):
            old_rig_name = None

        group_names = HumanService._collect_rig_owned_vertex_group_names(
            rig_objects, old_rig_type, [mhclo for (_, mhclo) in assets if mhclo is not None])

        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT', toggle=False)

        # --- Remove the old rig -------------------------------------------------------------

        for mesh_object in [basemesh] + [asset for (asset, _) in assets]:
            HumanService._remove_armature_modifiers(mesh_object)
            report["removed_vertex_groups"] += HumanService._remove_rig_vertex_groups(mesh_object, group_names)

        for asset, _ in assets:
            asset.parent = None
            asset.matrix_parent_inverse.identity()
            asset.location = (0.0, 0.0, 0.0)

        basemesh.parent = None
        basemesh.matrix_parent_inverse.identity()
        # Adding a rig moves the base mesh's location onto the armature, so put it back first.
        basemesh.location = old_matrix.to_translation()

        HumanService._remove_rig_objects(rig_objects, report)

        # --- Set up the new rig -------------------------------------------------------------

        ObjectService.deselect_and_deactivate_all()
        ObjectService.activate_blender_object(basemesh)

        if target["is_custom"]:
            new_rig = HumanService.add_custom_rig(basemesh, target["name"],
                                                  import_weights=import_weights, operator=operator)
        else:
            new_rig = HumanService.add_builtin_rig(basemesh, target["name"],
                                                   import_weights=import_weights, operator=operator)

        if new_rig is None:
            return HumanService._failed_change_rig(
                report, "The new rig could not be created, so the character is now left without a rig. "
                        "Undo to get the old rig back.", operator)

        HumanService._move_to_same_collections(new_rig, basemesh)
        new_rig.matrix_basis = old_matrix.copy()

        if not target["is_rigify"] and old_rig_name and new_rig.name != old_rig_name:
            # ensure_unique_name() would count the new rig's own name as taken, so only ask it for a
            # name when the new rig has not already been given the one the old rig had.
            new_name = ObjectService.ensure_unique_name(old_rig_name)
            new_rig.name = typing.cast(bpy.types.Armature, new_rig.data).name = new_name

        for asset, mhclo in assets:
            if mhclo is None:
                asset.parent = new_rig
                asset.matrix_parent_inverse.identity()
                continue

            _LOG.debug("Setting up rigging for child mesh", asset.name)
            ClothesService.set_up_rigging(basemesh, asset, new_rig, mhclo,
                                          interpolate_weights=True, import_subrig=True,
                                          import_weights=import_weights)

            if ObjectService.object_is(asset, "Proxymeshes"):
                HumanService._proxy_corrective(asset)

        final_rig = new_rig

        if target["is_rigify"] and generate_rigify:
            ObjectService.deselect_and_deactivate_all()
            ObjectService.activate_blender_object(new_rig)

            generated_rig = RigService.generate_rigify_rig(
                new_rig, name=str(generated_rig_name or "").strip() or old_rig_name or "",
                meta_rig_action=meta_rig_action)

            if generated_rig is None:
                message = ("The meta rig was created but Rigify considers it invalid, so the full rig "
                           "was not generated.")
                _LOG.warn(message)
                if operator is not None:
                    operator.report({'WARNING'}, message)
            else:
                final_rig = generated_rig

        HumanService._reapply_helpers(final_rig, helper_modes, old_rig_type,
                                      RigService.identify_rig(final_rig), report, operator=operator)

        if report["unresolved_assets"]:
            message = ("These assets could not be found, so they were parented to the new rig without "
                       "weights: " + ", ".join(report["unresolved_assets"]))
            _LOG.warn(message)
            if operator is not None:
                operator.report({'WARNING'}, message)

        ObjectService.deselect_and_deactivate_all()
        ObjectService.activate_blender_object(final_rig)

        report["performed"] = True
        report["new_rig"] = final_rig

        _LOG.debug("Finished changing rig", report)

        return report


    @staticmethod
    def refit(blender_object: bpy.types.Object | None, *, operator: bpy.types.Operator | None = None) -> None:
        """
        Refits the given blender object, adjusting its basemesh and rig, and refitting any related mesh assets.

        Args:
            blender_object (bpy.types.Object | None): The Blender object to be refitted.
            operator (bpy.types.Operator | None): The operator calling this function, used for
                reporting actionable errors (e.g. when the rig is a generated rigify rig with no
                meta rig in the scene). Default is None.

        Raises:
            ValueError: If the basemesh cannot be found as a relative of the given object.
        """
        _LOG.enter()
        basemesh = ObjectService.find_object_of_type_amongst_nearest_relatives(blender_object, "Basemesh")
        rig = ObjectService.find_object_of_type_amongst_nearest_relatives(blender_object, "Skeleton")

        if basemesh is None:
            raise ValueError('Could not find basemesh as relative of given object')

        parent_object = basemesh
        if rig:
            parent_object = rig

        _LOG.dump("basemesh, rig, parent_object", (basemesh, rig, parent_object))

        for child in ObjectService.find_related_mesh_assets(parent_object, only_children=True):
            _LOG.debug("Will try to refit child proxy", child)
            ClothesService.fit_clothes_to_human(child, basemesh, set_parent=False)

        if rig:
            try:
                RigService.refit_existing_armature(rig, basemesh)
            except ValueError as exc:
                if "generated rigify" in str(exc).lower():
                    message = ("Cannot refit: the rig is a generated rigify rig and no meta rig is "
                               "present in the scene. Set 'Meta-rig' to Keep or Hide on the rigify "
                               "sub-panel before generating to allow refitting on the next generate.")
                    _LOG.warn(message)
                    if operator is not None:
                        operator.report({'ERROR'}, message)
                    return
                raise

            subrigs: list[bpy.types.Object] = []

            for child in ObjectService.find_all_objects_of_type_amongst_nearest_relatives(
                    parent_object, "Subrig", only_children=True):
                # Refit metarigs instead of generated rigs
                if ObjectService.object_is_generated_rigify_rig(child):
                    child = ObjectService.find_rigify_metarig_by_rig(child)

                if child and child not in subrigs:
                    subrigs.append(child)

            if subrigs:
                typing.cast(bpy.types.Armature, rig.data).pose_position = "REST"

                try:
                    parent_rig = Rig.from_given_basemesh_and_armature(basemesh, rig, fast_positions=True)

                    for child in subrigs:
                        _LOG.debug("Will try to refit subrig", child)
                        RigService.refit_existing_subrig(child, parent_rig)
                finally:
                    typing.cast(bpy.types.Armature, rig.data).pose_position = "POSE"

    @staticmethod
    def get_asset_sources_of_equipped_mesh_assets(basemesh: bpy.types.Object | None) -> list[str]:
        """
        Retrieves the asset sources of all equipped mesh assets related to the given basemesh.

        Args:
            basemesh (bpy.types.Object | None): The basemesh object whose equipped mesh assets' sources are to be retrieved.

        Returns:
            list[str]: A list of asset sources for the equipped mesh assets. If the basemesh is not provided, an empty list is returned.
        """
        if not basemesh:
            return []
        _LOG.debug("Provided basemesh", basemesh)

        sources: list[str] = []
        for child in ObjectService.find_related_mesh_assets(basemesh, strict_parent=True):
            source = GeneralObjectProperties.get_value("asset_source", entity_reference=child)
            _LOG.debug("Child source", source)
            sources.append(source)
        return sources

    @staticmethod
    def unload_mhclo_asset(basemesh: bpy.types.Object | None, asset: bpy.types.Object | None) -> None:
        """
        Unloads and removes the specified mhclo asset from the given basemesh.

        Args:
            basemesh (bpy.types.Object | None): The basemesh object from which the asset will be unloaded.
            asset (bpy.types.Object | None): The mhclo asset to be unloaded and removed.
        """
        _LOG.debug("basemesh, asset", (basemesh, asset))

        if not asset:
            return

        source = GeneralObjectProperties.get_value("asset_source", entity_reference=asset)

        objs_with_delete: list[bpy.types.Object] = []

        proxy = ObjectService.find_object_of_type_amongst_nearest_relatives(asset, "Proxymeshes")
        if basemesh:
            objs_with_delete.append(basemesh)
        if proxy:
            objs_with_delete.append(proxy)

        delete_name = str(os.path.basename(source))  # pylint: disable=E1101
        delete_name = delete_name.replace(".mhclo", "")
        delete_name = delete_name.replace(".MHCLO", "")
        delete_name = delete_name.replace(" ", "_")
        delete_name = "Delete." + delete_name

        _LOG.debug("Delete name", delete_name)

        for obj in objs_with_delete:
            for modifier in obj.modifiers:
                if modifier.type == 'MASK' and modifier.name == delete_name:
                    obj.modifiers.remove(modifier)

        subrig = ObjectService.find_object_of_type_amongst_nearest_relatives(asset, "Subrig", only_parents=True)

        if subrig and asset in ObjectService.find_deformed_child_meshes(subrig):
            bpy.data.objects.remove(subrig)

        bpy.data.objects.remove(asset)
