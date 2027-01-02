"""
Module for managing targets and shape keys.

As a brief crash course on the concept:

A "target" is a serialization of a shape key, intended to deform a human base mesh object.
Targets have been around since the dawn of time in MakeHuman, and are used in the same
format in MPFB.

Basically a target is a list of vertex indices paired with an XYZ-vector describing how
the vertex should be moved when the target is applied.

In blender, targets are stored in the object's shape keys. Conceptually, there is a one-to-one
mapping between a target and a shape key.
"""

import os, gzip, bpy, json, random, re, typing
from collections.abc import Iterable
from itertools import count, pairwise
from pathlib import Path
from typing import Any
from .logservice import LogService
from .assetservice import AssetService
from .locationservice import LocationService
from .objectservice import ObjectService
from ..entities.objectproperties import GeneralObjectProperties
from ..entities.objectproperties import HumanObjectProperties
from ..entities.primitiveprofiler import PrimitiveProfiler

_LOG = LogService.get_logger("services.targetservice")

_MACLOG = LogService.get_logger("macrotargets")

_HEADER = """# This is a target file for MakeHuman
#
# It was written by the MakeTarget submodule of MPFB
#
# For more information, see MakeHuman's home page at http://www.makehumancommunity.org
#
# basemesh hm08
"""

MacroComponent = list[Any]
"""One interpolated macro component, as the ``[target name, weight]`` pair
``_interpolate_macro_components()`` produces.

Deliberately ``list[Any]``: the pair is heterogeneous -- a ``str`` name then a ``float`` weight --
while ``list`` is homogeneous, so any element type precise enough for the weight leaves the name
unusable where it is concatenated into a target path, and the other way round."""

MacroTarget = list[Any]
"""One entry in the stack ``calculate_target_stack_from_macro_info_dict()`` returns: the
``[target path, weight]`` pair naming a target file under the macrodetails data directory and the
weight to load it at. Heterogeneous for the same reason as ``MacroComponent`` above."""

MacroInfo = dict[str, Any]
"""The macro phenotype dictionary.

Eight keys -- ``gender``, ``age``, ``muscle``, ``weight``, ``proportions``, ``height``, ``cupsize``
and ``firmness`` -- hold a float in 0..1, and ``race`` holds a nested dict with ``asian``,
``caucasian`` and ``african``. Deliberately an alias rather than a ``TypedDict``, both because the
eight float entries are read with a loop variable as the key, which a ``TypedDict`` cannot model, and
because the values arrive from ``HumanObjectProperties.get_value()`` as ``Any`` anyway."""

ShapeKeyInfo = dict[str, Any]
"""The intermediate form a target takes between file and shape key.

``vertices`` holds a list of ``(index, x, y, z)`` tuples, the offsets to add to the Basis
coordinates. ``name`` holds the shape key name -- but note that ``get_shape_key_as_dict()`` stores
whatever it was handed there, so it is a ``bpy.types.ShapeKey`` rather than a ``str`` when the caller
passed the shape key itself. That is why this is an alias and not a ``TypedDict``."""


class TargetStackEntry(typing.TypedDict):
    """One entry in a target stack: the name of a target and the weight to apply it at.

    A ``TypedDict`` rather than a ``dict[str, Any]`` because both keys are read back into positions
    that require the concrete type -- ``target`` into ``target_full_path()``, which takes a ``str``,
    and ``value`` into ``ShapeKey.value``, which is a ``float`` -- so a ``dict[str, str | float]``
    would have failed at both.
    """

    target: str
    value: float


_MIRROR_LEFT: list[list[int]] | None = None
_MIRROR_RIGHT: list[list[int]] | None = None

_MACRO_CONFIG: dict[str, Any] = dict()
_TARGETS_DIR = LocationService.get_mpfb_data("targets")
_MACRO_FILE = os.path.join(_TARGETS_DIR, "macrodetails", "macro.json")
_MACRO_PATH_PATTERN = "/mpfb/data/targets/macrodetails/"

with open(_MACRO_FILE, "r") as json_file:
    _MACRO_CONFIG = json.load(json_file)

_LOADER = LogService.get_logger("target loader")
# _LOADER.set_level(LogService.DUMP)

# This is very annoying, but the maximum length of a shape key name is 61 characters
# in blender. The combinations used in MH filenames tend to be longer than that.
_SHAPEKEY_ENCODING: list[list[str]] = [
    ["macrodetail", "$md"],
    ["female", "$fe"],
    ["male", "$ma"],
    ["caucasian", "$ca"],
    ["asian", "$as"],
    ["african", "$af"],
    ["average", "$av"],
    ["weight", "$wg"],
    ["height", "$hg"],
    ["muscle", "$mu"],
    ["proportions", "$pr"],
    ["firmness", "$fi"],
    ["ideal", "$id"],
    ["uncommon", "$un"],
    ["young", "$yn"],
    ["child", "$ch"],
    ]

_OPPOSITES: list[str] = [
    "decr-incr",
    "down-up",
    "in-out",
    "backward-forward",
    "concave-convex",
    "compress-uncompress",
    "square-round",
    "pointed-triangle"
    ]

_ODD_TARGET_NAMES: list[str] = []


class TargetService:
    """The TargetService class serves as a utility class for managing and manipulating "targets," which are specialized shape keys used to
    modify and morph MPFB's human models. The class provides a suite of static methods to handle various operations related to targets,
    ensuring that these operations are performed consistently and efficiently across the application.

    Key responsibilities include:

    - Creating, adding, removing, and updating targets
    - Loading and saving targets
    - Manipulating the target stack to (in the longer run) provide final human shape
    - Managing the conversion between target and shape keys

    Note that this class is designed to be used without instantiation. All methods are static methods that can be called directly."""

    def __init__(self) -> None:
        raise RuntimeError("You should not instance TargetService. Use its static methods instead.")

    @staticmethod
    def shapekey_is_target(shapekey_name: str | None) -> bool:
        """Guess if shape key is a target based on its name. This will catch the vast majority of all cases, but
        there are also fringe names and custom target which will not be identified correctly.
        Unfortunately, custom properties cannot be assigned to shapekeys, so there is no practical way to
        store additional metadata about a shapekey."""
        if not shapekey_name:
            return False
        if shapekey_name.lower() == "basis":
            return False
        if shapekey_name.startswith("$md"):
            return True
        for opposite in _OPPOSITES:
            if opposite in shapekey_name:
                return True
            (low, high) = opposite.split("-")
            if "-" + low in shapekey_name or "-" + high in shapekey_name:
                return True
        # Last resort since this array won't be populated if you load a blend file with previously loaded targets
        return shapekey_name in _ODD_TARGET_NAMES

    @staticmethod
    def bake_targets(basemesh: bpy.types.Object) -> None:
        """
        Apply all current shape keys to the mesh and then remove them, effectively "baking" the modifications into the mesh.

        This method creates a temporary shape key that captures the current state of all shape keys combined. It then removes
        all existing shape keys, including the temporary one, leaving the mesh in its final modified state.

        Args:
            basemesh (bpy.types.Object): The Blender object (mesh) whose shape keys are to be baked.
        """
        key_name = "temporary_fitting_key." + str(random.randrange(1000, 9999))
        basemesh.shape_key_add(name=key_name, from_mix=True)
        # The reads have to follow the shape_key_add() that creates the key, and shape_key_remove()
        # below mutates the same collection, so .data is re-read at each site rather than cached.
        shape_key = typing.cast(bpy.types.Key, typing.cast(bpy.types.Mesh, basemesh.data).shape_keys).key_blocks[key_name]

        keys: list[bpy.types.ShapeKey] = []
        for key in typing.cast(bpy.types.Key, typing.cast(bpy.types.Mesh, basemesh.data).shape_keys).key_blocks:
            if key.name != key_name:
                keys.append(key)

        for key in keys:
            basemesh.shape_key_remove(key)

        basemesh.shape_key_remove(shape_key)

    @staticmethod
    def translate_mhm_target_line_to_target_fragment(mhm_line: str) -> TargetStackEntry:
        """
        Translate a line from a MakeHuman Model (MHM) save file into a target fragment reference.

        This method parses a line from an MHM target file, extracting the target name and its associated weight.
        It also handles the translation of opposite terms (e.g., "decr-incr") and directory names within the target name.

        Args:
            mhm_line (str): A line from a MakeHuman save file

        Returns:
            TargetStackEntry: A dictionary containing the target name and its associated weight, in
                  the format { "target": <target_name>, "value": <weight> }
        """
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("translate_mhm_target_line_to_target_fragment")
        _LOG.debug("Will try to parse MHM line", mhm_line)
        if mhm_line.startswith("modifier "):
            mhm_line.replace("modifier ", "")
        name, weight = mhm_line.split(" ", 1)
        _LOG.dump("name, weight", (name, weight))
        weight = float(weight)
        for opposite in _OPPOSITES:
            negative, positive = opposite.split("-", 1)
            mhm_term = negative + "|" + positive
            _LOG.dump("Matching against mhm term", (mhm_term, mhm_line))
            if mhm_term in mhm_line:
                _LOG.debug("Matched mhm_term", mhm_term)
                if weight < 0.0:
                    name = name.replace(mhm_term, negative)
                    weight = -weight
                else:
                    name = name.replace(mhm_term, positive)
        if "/" in name:
            dirname, name = name.split("/", 1)
        _LOG.debug("Translation result", (name, weight))
        profiler.leave("translate_mhm_target_line_to_target_fragment")
        return { "target": name, "value": weight }

    @staticmethod
    def target_full_path(target_name: str) -> str | None:
        """
        Retrieve the full file path of a target by its name.

        This method searches for the target file in several directories, including system targets, custom targets,
        and all potential target directories. It returns the full path to the target file if found.

        Args:
            target_name (str): The name of the target to search for.

        Returns:
            str | None: The full file path of the target if found, otherwise None.
        """
        _LOG.enter()

        # Within a directory an exact basename match is always preferred over a mere prefix
        # match, so that a request for "l-eye-bag-in" resolves to "l-eye-bag-in.target.gz" and not
        # to "l-eye-bag-incr.target.gz" (both start with the requested name). The prefix match is
        # kept as a fallback for the historical callers that pass a partial name.
        lowered = str(target_name).lower()

        def _match_in(paths: Iterable[Any]) -> str | None:
            prefix_match: str | None = None
            for path in paths:
                basename = str(os.path.basename(path)).lower()
                stem = basename[:-len(".target.gz")] if basename.endswith(".target.gz") else basename[:-len(".target")]
                if stem == lowered:
                    return str(path)
                if prefix_match is None and basename.startswith(lowered):
                    prefix_match = str(path)
            return prefix_match

        # Strategy: First scan the system targets. This is the vast majority of cases,
        # so it makes sense to check if the target is there first
        targets_dir = LocationService.get_mpfb_data("targets")
        _LOG.debug("Target dir:", targets_dir)
        found = _match_in(Path(targets_dir).rglob("*.target.gz"))
        if found:
            return found
        _LOG.debug("Did not find matching system target for", target_name)

        # Next scan the custom targets dir. This can be expected to be a small list of targets
        custom_asset_roots = AssetService.get_asset_roots("custom")
        custom_asset_roots.extend(AssetService.get_asset_roots("targets/custom"))
        custom_targets = AssetService.find_asset_files_matching_pattern(custom_asset_roots, "*.target")
        custom_targets.extend(AssetService.find_asset_files_matching_pattern(custom_asset_roots, "*.target.gz"))
        found = _match_in(custom_targets)
        if found:
            return found
        _LOG.debug("Did not find matching custom target for", target_name)

        # Finally scan all potential dirs for targets
        target_asset_roots = AssetService.get_asset_roots("targets")
        targets = AssetService.find_asset_files_matching_pattern(target_asset_roots, "*.target")
        targets.extend(AssetService.find_asset_files_matching_pattern(target_asset_roots, "*.target.gz"))
        found = _match_in(targets)
        if found:
            return found

        _LOG.warn("Did not find matching target for", target_name)
        return None

    @staticmethod
    def create_shape_key(blender_object: bpy.types.Object, shape_key_name: str, also_create_basis: bool = True,
                         create_from_mix: bool = False) -> bpy.types.ShapeKey:
        """
        Create a new shape key for a given Blender object.

        This method adds a new shape key to the specified Blender object. Optionally, it can also create a "Basis" shape key
        if it does not already exist. The new shape key can be created from the current mix of shape keys or as a blank shape key.

        Args:
            blender_object (bpy.types.Object): The Blender object to which the shape key will be added.
            shape_key_name (str): The name of the new shape key.
            also_create_basis (bool, optional): Whether to create a "Basis" shape key if it does not already exist. Defaults to True.
            create_from_mix (bool, optional): Whether to create the new shape key from the current mix of shape keys. Defaults to False.

        Returns:
            bpy.types.ShapeKey: The newly created shape key.
        """
        _LOG.enter()
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("create_shape_key")

        assert blender_object.mode == "OBJECT"

        # Every read of .shape_keys here straddles a shape_key_add() that creates the very collection
        # being tested, so none of them can be cached in a local.
        if also_create_basis:
            object_keys = typing.cast(bpy.types.Mesh, blender_object.data).shape_keys
            if not object_keys or not "Basis" in object_keys.key_blocks:
                blender_object.shape_key_add(name="Basis", from_mix=False)

        shape_key = blender_object.shape_key_add(name=shape_key_name, from_mix=create_from_mix)
        shape_key.value = 1.0

        _LOG.debug("shape key", shape_key)

        shape_key_idx = typing.cast(bpy.types.Key, typing.cast(bpy.types.Mesh, blender_object.data).shape_keys).key_blocks.find(shape_key.name)
        blender_object.active_shape_key_index = shape_key_idx
        profiler.leave("create_shape_key")

        return shape_key

    @staticmethod
    def get_shape_key_as_dict(blender_object: bpy.types.Object | None, shape_key_name: str | bpy.types.ShapeKey, *,
                              smaller_than_counts_as_unmodified: float = 0.0001,
                              only_modified_verts: bool = True) -> ShapeKeyInfo:
        """
        Convert a shape key of a Blender object into a dictionary representation.

        This method extracts the vertex coordinates of a specified shape key and returns them in a dictionary format.
        It can optionally filter out vertices that have not been significantly modified.

        Args:
            blender_object (bpy.types.Object | None): The Blender object containing the shape key. A None
                object raises.
            shape_key_name (str | bpy.types.ShapeKey): The name of the shape key or the shape key object itself.
            smaller_than_counts_as_unmodified (float, optional): Threshold below which vertex modifications are ignored. Defaults to 0.0001.
            only_modified_verts (bool, optional): Whether to include only modified vertices in the output. Defaults to True.

        Returns:
            ShapeKeyInfo: A dictionary containing the shape key name and a list of modified vertices
                with their offsets. Note that the "name" entry holds whatever was passed as
                shape_key_name, so it is a bpy.types.ShapeKey rather than a str when the shape key
                itself was given.
        """
        _LOG.enter()
        _LOG.reset_timer()
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("get_shape_key_as_dict")
        if blender_object is None:
            raise ValueError("A none object cannot have shape keys")
        object_keys = typing.cast(bpy.types.Mesh, blender_object.data).shape_keys
        if not object_keys:
            raise ValueError("Object does not have any shape keys")

        scale_factor = GeneralObjectProperties.get_value("scale_factor", entity_reference=blender_object)
        if not scale_factor or scale_factor < 0.0001:
            scale_factor = 1.0

        target: bpy.types.ShapeKey
        if isinstance(shape_key_name, bpy.types.ShapeKey):
            target = shape_key_name
        else:
            for shape_key in object_keys.key_blocks:
                if str(shape_key.name).lower() == str(shape_key_name).lower():
                    target = shape_key
                    break
            else:
                raise ValueError("Object does not have the " + shape_key_name + " shape key")

        basis = target.relative_key

        if not basis:
            raise ValueError("Object does not have a Basis shape key")

        info: ShapeKeyInfo = dict()
        info["name"] = shape_key_name
        info["vertices"] = vertices = []

        # ShapeKey.data is declared bpy_prop_collection[UnknownType] in the stubs, so the points it
        # yields have no .co as far as the checker is concerned.
        basis_points = typing.cast("bpy.types.bpy_prop_collection[bpy.types.ShapeKeyPoint]", basis.data)
        target_points = typing.cast("bpy.types.bpy_prop_collection[bpy.types.ShapeKeyPoint]", target.data)

        for i, basis_vert, target_vert in zip(count(0), basis_points, target_points):
            offset = (target_vert.co - basis_vert.co) / scale_factor
            size = abs(offset[0]) + abs(offset[1]) + abs(offset[2])

            if not only_modified_verts or size > smaller_than_counts_as_unmodified:
                vertices.append((i, offset[0], offset[1], offset[2]))

        _LOG.time("Extracting shape key took")

        profiler.leave("get_shape_key_as_dict")

        return info

    @staticmethod
    def _set_shape_key_coords_from_dict(blender_object: bpy.types.Object, shape_key: bpy.types.ShapeKey,
                                        info: ShapeKeyInfo, *, scale_factor: float | None = None) -> None:
        if scale_factor is None:
            scale_factor = GeneralObjectProperties.get_value("scale_factor", entity_reference=blender_object)
            if not scale_factor or scale_factor < 0.0001:
                scale_factor = 1.0

        basis = shape_key.relative_key

        if not basis:
            raise ValueError("Object does not have a Basis shape key")

        sk_buffer: list[float] = [0.0] * (len(shape_key.data) * 3)
        basis.data.foreach_get('co', sk_buffer)

        _LOG.debug("Shape key, len(sk_buffer), len(shape_key.data), len(vertices)", (shape_key, len(sk_buffer), len(shape_key.data), len(info["vertices"])))

        for i, x, y, z in info["vertices"]:
            base = i * 3
            if base < len(sk_buffer):  # If we have deleted the helper verts, some coordinates will not exist
                sk_buffer[base] += x * scale_factor
                sk_buffer[base + 1] += y * scale_factor
                sk_buffer[base + 2] += z * scale_factor
        shape_key.data.foreach_set('co', sk_buffer)

    @staticmethod
    def shape_key_info_as_target_string(shape_key_info: ShapeKeyInfo, include_header: bool = True) -> str:
        """
        Convert shape key information into a target string format.

        This method takes a dictionary representation of shape key information and converts it into a string format
        suitable for saving or exporting. The string format includes vertex indices and their corresponding offsets.

        Args:
            shape_key_info (ShapeKeyInfo): A dictionary containing the shape key name and a list of modified vertices with their offsets.
            include_header (bool, optional): Whether to include a header in the output string. Defaults to True.

        Returns:
            str: A string representation of the shape key information in target format.
        """
        out = ""
        if include_header:
            out = _HEADER

        def fmt(value: float) -> str:
            s = ('%.3f' % abs(value)).strip('0')
            if s == '.':
                return '0'
            if s[-1] == '.':
                s = s + '0'
            return '-' + s if value < 0 else s

        for i, x, y, z in shape_key_info["vertices"]:
            # Note XZY order and -Y
            out = out + "{index} {x} {z} {y}\n".format(index=i, x=fmt(x), y=fmt(-y), z=fmt(z))
        return out

    @staticmethod
    def _target_string_to_shape_key_info(target_string: str, shape_key_name: str) -> ShapeKeyInfo:
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("_target_string_to_shape_key_info")

        info: ShapeKeyInfo = dict()
        info["name"] = shape_key_name
        info["vertices"] = vertices = []

        lines = target_string.splitlines()

        profiler.enter("- parse_target_lines")

        for line in lines:
            target_line = str(line.strip())
            if target_line and not target_line.startswith("#") and not target_line.startswith("\""):
                parts = target_line.split(" ", 4)

                index = int(parts[0])
                x = float(parts[1])
                y = -float(parts[3])  # XZY order, -Y
                z = float(parts[2])

                vertices.append((index, x, y, z))

        profiler.leave("- parse_target_lines")

        profiler.leave("_target_string_to_shape_key_info")
        return info

    @staticmethod
    def target_string_to_shape_key(target_string: str, shape_key_name: str, blender_object: bpy.types.Object, *,
                                   reuse_existing: bool = False) -> bpy.types.ShapeKey:
        """
        Convert a target string into a shape key and apply it to a Blender object.

        This method takes a string representation of a target and applies it to a specified Blender object.
        It can optionally reuse an existing shape key if one with the same name already exists.

        Args:
            target_string (str): The string representation of the shape key information.
            shape_key_name (str): The name of the shape key to create or reuse.
            blender_object (bpy.types.Object): The Blender object to which the shape key will be applied.
            reuse_existing (bool, optional): Whether to reuse an existing shape key with the same name. Defaults to False.

        Returns:
            bpy.types.ShapeKey: The created or reused shape key.
        """
        _LOG.enter()
        _LOG.reset_timer()
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("target_string_to_shape_key_info")

        object_keys = typing.cast(bpy.types.Key, typing.cast(bpy.types.Mesh, blender_object.data).shape_keys)

        if reuse_existing and shape_key_name in object_keys.key_blocks:
            shape_key = object_keys.key_blocks[shape_key_name]
        else:
            shape_key = TargetService.create_shape_key(blender_object, shape_key_name)

        shape_key_info = TargetService._target_string_to_shape_key_info(target_string, shape_key_name)

        profiler.enter("- apply_shape_key_info")

        TargetService._set_shape_key_coords_from_dict(blender_object, shape_key, shape_key_info)

        profiler.leave("- apply_shape_key_info")

        _LOG.time("Target was loaded in")
        profiler.leave("target_string_to_shape_key_info")

        return shape_key

    @staticmethod
    def _load_mirror_table() -> None:
        global _MIRROR_LEFT
        global _MIRROR_RIGHT

        if not _MIRROR_LEFT is None and not _MIRROR_RIGHT is None:
            return

        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("_load_mirror_table")

        _MIRROR_LEFT = []
        _MIRROR_RIGHT = []

        metadata_dir = LocationService.get_mpfb_data("mesh_metadata")
        mirror_file = os.path.join(metadata_dir, "hm08.mirror")
        mirror_text = Path(mirror_file).read_text()
        mirror_lines = str(mirror_text).splitlines(False)
        for line in mirror_lines:
            if line:
                parts = str(line).split(" ", 3)
                from_idx = int(parts[0])
                to_idx = int(parts[1])
                side = str(parts[2])
                if side == "l":
                    _MIRROR_LEFT.append([from_idx, to_idx])
                if side == "r":
                    _MIRROR_RIGHT.append([from_idx, to_idx])

        profiler.leave("_load_mirror_table")

    @staticmethod
    def symmetrize_shape_key(blender_object: bpy.types.Object, shape_key_name: str,
                             copy_left_to_right: bool = True) -> None:
        """
        Symmetrize a shape key on a Blender object.

        This method mirrors the vertex coordinates of a shape key from one side of the object to the other.
        It uses a predefined mirror table to determine which vertices correspond to each other.

        Args:
            blender_object (bpy.types.Object): The Blender object containing the shape key to be symmetrized.
            shape_key_name (str): The name of the shape key to symmetrize.
            copy_left_to_right (bool, optional): If True, copy from left to right; otherwise, copy from right to left. Defaults to True.

        Raises:
            ValueError: If the object type is not "Basemesh" or if the object does not have the specified shape key.
        """
        global _MIRROR_LEFT
        global _MIRROR_RIGHT

        object_type = ObjectService.get_object_type(blender_object)
        if object_type != "Basemesh":
            raise ValueError("Don't know how to symmetrize this kind of object")
        TargetService._load_mirror_table()
        # _load_mirror_table() populates both tables, but the guard it relies on sits inside the method
        # rather than here, so the checker still sees the module level None.
        mirror = typing.cast(list[list[int]], _MIRROR_RIGHT)
        if copy_left_to_right:
            mirror = typing.cast(list[list[int]], _MIRROR_LEFT)

        object_keys = typing.cast(bpy.types.Key, typing.cast(bpy.types.Mesh, blender_object.data).shape_keys)
        target = object_keys.key_blocks[shape_key_name]
        target_points = typing.cast("bpy.types.bpy_prop_collection[bpy.types.ShapeKeyPoint]", target.data)

        for (from_idx, to_idx) in mirror:
            target_points[to_idx].co[0] = -target_points[from_idx].co[0]
            target_points[to_idx].co[1] = target_points[from_idx].co[1]
            target_points[to_idx].co[2] = target_points[from_idx].co[2]

    @staticmethod
    def get_target_stack(blender_object: bpy.types.Object | None, exclude_starts_with: str | Iterable[str] | None = None,
                         exclude_ends_with: str | Iterable[str] | None = None) -> list[TargetStackEntry]:
        """
        Retrieve a stack of targets from a Blender object.

        This method collects all shape keys from a given Blender object, optionally excluding those
        whose names start or end with specified strings. The collected shape keys are returned as a list
        of dictionaries, each containing the shape key name and its value.

        Args:
            blender_object (bpy.types.Object | None): The Blender object from which to retrieve shape
                keys. A None object raises.
            exclude_starts_with (str | Iterable[str] | None, optional): Exclude shape keys whose names start with this
                string or any string in the given iterable. Defaults to None.
            exclude_ends_with (str | Iterable[str] | None, optional): Exclude shape keys whose names end with this
                string or any string in the given iterable. Defaults to None.

        Returns:
            list[TargetStackEntry]: A list of dictionaries, each containing a shape key name and its value.

        Raises:
            ValueError: If the provided object is not a valid mesh object or if it does not have any shape keys.
        """
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("get_target_stack")

        if blender_object is None or blender_object.type != 'MESH':
            raise ValueError('Must provide a valid mesh object')

        keys = typing.cast(bpy.types.Mesh, blender_object.data).shape_keys

        if keys is None or keys.key_blocks is None or len(keys.key_blocks) < 1:
            _LOG.debug("Object does not have any shape keys, returning empty array")
            profiler.leave("get_target_stack")
            return []

        stack: list[TargetStackEntry] = []

        starts_with_prefixes: tuple[str, ...]
        ends_with_suffixes: tuple[str, ...]

        if exclude_starts_with is None:
            starts_with_prefixes = ()
        elif isinstance(exclude_starts_with, str):
            starts_with_prefixes = (exclude_starts_with.lower(),)
        else:
            starts_with_prefixes = tuple(str(p).lower() for p in exclude_starts_with)

        if exclude_ends_with is None:
            ends_with_suffixes = ()
        elif isinstance(exclude_ends_with, str):
            ends_with_suffixes = (exclude_ends_with.lower(),)
        else:
            ends_with_suffixes = tuple(str(s).lower() for s in exclude_ends_with)

        for shape_key in keys.key_blocks:
            sk_name = str(shape_key.name).lower()

            exclude = "basis" in sk_name

            if starts_with_prefixes and any(sk_name.startswith(p) for p in starts_with_prefixes):
                exclude = True
            if ends_with_suffixes and any(sk_name.endswith(s) for s in ends_with_suffixes):
                exclude = True

            if not exclude:
                stack.append({"target": shape_key.name, "value": shape_key.value})

        profiler.leave("get_target_stack")
        return stack

    @staticmethod
    def has_any_shapekey(blender_object: bpy.types.Object | None) -> bool:
        """
        Check if a Blender object has any shape keys.

        This method verifies whether the provided Blender object has any shape keys associated with it.

        Args:
            blender_object (bpy.types.Object | None): The Blender object to check. A None object
                simply gives False.

        Returns:
            bool: True if the object has at least one shape key, False otherwise.
        """
        if not blender_object or blender_object.type != "MESH":
            return False
        object_keys = typing.cast(bpy.types.Mesh, blender_object.data).shape_keys
        if not object_keys or not object_keys.key_blocks:
            return False
        return len(object_keys.key_blocks) > 0

    @staticmethod
    def has_target(blender_object: bpy.types.Object | None, target_name: str | None,
                   also_check_for_encoded: bool = True) -> bool:
        """
        Check if a Blender object has a specific shape key (target).

        This method verifies whether the provided Blender object contains a shape key with the specified name.
        It can also check for an encoded version of the shape key name.

        Args:
            blender_object (bpy.types.Object | None): The Blender object to check. A None object
                simply gives False.
            target_name (str | None): The name of the shape key to look for. A None or empty name
                simply gives False.
            also_check_for_encoded (bool, optional): Whether to also check for an encoded version of the shape key name. Defaults to True.

        Returns:
            bool: True if the shape key is found, False otherwise.
        """
        if blender_object is None or target_name is None or not target_name:
            _LOG.debug("Empty object or target", (blender_object, target_name))
            return False
        encoded_name = TargetService.encode_shapekey_name(target_name)
        stack = TargetService.get_target_stack(blender_object)
        for target in stack:
            if target["target"] == target_name:
                return True
            if also_check_for_encoded and target["target"] == encoded_name:
                return True
        return False

    @staticmethod
    def get_target_value(blender_object: bpy.types.Object | None, target_name: str | None) -> float:
        """
        Retrieve the value of a specific shape key (target) from a Blender object.

        This method searches for a shape key with the specified name in the provided Blender object
        and returns its value.

        Args:
            blender_object (bpy.types.Object | None): The Blender object to check. A None object
                simply gives 0.0.
            target_name (str | None): The name of the shape key to retrieve the value for. A None or
                empty name simply gives 0.0.

        Returns:
            float: The value of the shape key if found, 0.0 otherwise.
        """
        if blender_object is None or target_name is None or not target_name:
            _LOG.debug("Empty object or target", (blender_object, target_name))
            return 0.0
        stack = TargetService.get_target_stack(blender_object)
        for target in stack:
            _LOG.debug("Target", target)
            if target["target"] == target_name:
                return target["value"]
        return 0.0

    @staticmethod
    def set_target_value(blender_object: bpy.types.Object | None, target_name: str | None, value: float,
                         delete_target_on_zero: bool = False) -> None:
        """
        Set the value of a specific shape key (target) on a Blender object.

        This method updates the value of a shape key with the specified name in the provided Blender object.
        Optionally, it can delete the shape key if the value is set to zero.

        Args:
            blender_object (bpy.types.Object | None): The Blender object to modify. A None object raises.
            target_name (str | None): The name of the shape key to set the value for. A None or empty
                name raises.
            value (float): The value to set for the shape key.
            delete_target_on_zero (bool, optional): Whether to delete the shape key if the value is set to zero. Defaults to False.

        Raises:
            ValueError: If the provided object is not valid or does not have any shape keys.
        """
        if blender_object is None or target_name is None or not target_name:
            _LOG.error("Empty object or target", (blender_object, target_name))
            raise ValueError('Empty object or target')

        keys = typing.cast(bpy.types.Mesh, blender_object.data).shape_keys

        if keys is None or keys.key_blocks is None or len(keys.key_blocks) < 1:
            _LOG.error("Object does not have any shape keys")
            raise ValueError('Empty object or target')

        for shape_key in keys.key_blocks:
            if shape_key.name == target_name:
                shape_key.value = value
                if value < 0.0001 and delete_target_on_zero:
                    blender_object.shape_key_remove(shape_key)

    @staticmethod
    def bulk_load_targets(blender_object: bpy.types.Object, target_stack: Iterable[TargetStackEntry],
                          encode_target_names: bool = False) -> None:
        """
        Bulk load multiple shape keys (targets) onto a Blender object.

        This method processes a stack of targets, loading each target's data from its file path and
        populating the corresponding shape keys on the provided Blender object.

        Args:
            blender_object (bpy.types.Object): The Blender object to which the shape keys will be added.
            target_stack (Iterable[TargetStackEntry]): Dictionaries, each containing 'target' (name) and 'value' (float) keys.
            encode_target_names (bool, optional): Whether to encode the target names. Defaults to False.

        Raises:
            ValueError: If the provided object is not valid or if any target file path is invalid.
        """
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("bulk_load_targets")

        _LOG.debug("Target stack", target_stack)

        load_info: dict[str, list[dict[str, Any]]] = dict()
        load_info["parsed_target_stack"] = []

        profiler.enter(" -- bulk load -> load string data")
        for target in target_stack:
            _LOG.debug("Listed target", target)
            target_full_path = TargetService.target_full_path(target["target"])
            _LOG.debug("Full path", target_full_path)
            if target_full_path:
                parsed_target: dict[str, Any] = dict()
                parsed_target["full_path"] = target_full_path
                parsed_target["name"] = target["target"]
                parsed_target["value"] = target["value"]
                if str(target_full_path).endswith(".gz"):
                    with gzip.open(target_full_path, "rb") as gzip_file:
                        raw_data = gzip_file.read()
                        parsed_target["target_string"] = raw_data.decode('utf-8')
                else:
                    with open(target_full_path, "r") as target_file:
                        parsed_target["target_string"] = target_file.read()
                parsed_target["shape_key_name"] = TargetService.filename_to_shapekey_name(target_full_path)
                load_info["parsed_target_stack"].append(parsed_target)
            else:
                _LOG.warn("Skipping target because it could not be resolved to a path", target)
        profiler.leave(" -- bulk load -> load string data")

        profiler.enter(" -- bulk load -> populate shape keys")
        for target_info in load_info["parsed_target_stack"]:
            shape_key = TargetService.target_string_to_shape_key(
                target_info["target_string"], target_info["shape_key_name"], blender_object)
            shape_key.value = target_info["value"]
        profiler.leave(" -- bulk load -> populate shape keys")

        profiler.leave("bulk_load_targets")

    @staticmethod
    def load_target(blender_object: bpy.types.Object | None, full_path: str, *, weight: float = 0.0,
                    name: str | None = None) -> bpy.types.ShapeKey:
        """
        Load a shape key (target) from a file and apply it to a Blender object.

        This method reads the target data from the specified file path and creates a shape key on the provided
        Blender object. The shape key's value is set to the specified weight.

        Args:
            blender_object (bpy.types.Object | None): The Blender object to which the shape key will
                be added. A None object raises.
            full_path (str): The full file path to the target data.
            weight (float, optional): The value to set for the shape key. Defaults to 0.0.
            name (str | None, optional): The name to assign to the shape key. If None, the name is derived from the file path.

        Returns:
            bpy.types.ShapeKey: The created shape key.

        Raises:
            ValueError: If the provided object is not valid or if the file path is invalid.
            IOError: If the specified file does not exist.
        """
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("load_target")

        if blender_object is None:
            raise ValueError("Can only load targets onto specified mesh objects")
        if full_path is None or not full_path:
            raise ValueError("Must specify a valid path - null or none was given")
        if not os.path.exists(full_path):
            raise IOError(full_path + " does not exist")
        target_string: str | None = None
        shape_key: bpy.types.ShapeKey | None = None

        if name is None:
            name = TargetService.filename_to_shapekey_name(full_path)

        _LOADER.reset_timer()
        if str(full_path).endswith(".gz"):
            profiler.enter("load_target_gzip")
            with gzip.open(full_path, "rb") as gzip_file:
                raw_data = gzip_file.read()
                target_string = raw_data.decode('utf-8')
                profiler.leave("load_target_gzip")
        else:
            profiler.enter("load_target_plain")
            with open(full_path, "r") as target_file:
                target_string = target_file.read()
                profiler.leave("load_target_plain")

        if target_string is not None:
            shape_key = TargetService.target_string_to_shape_key(target_string, name, blender_object)
            shape_key.value = weight

        _LOADER.time(str(full_path) + " " + str(weight))
        profiler.leave("load_target")

        # Both branches above assign target_string, so the shape key has always been created by now.
        loaded_shape_key = typing.cast(bpy.types.ShapeKey, shape_key)

        if not TargetService.shapekey_is_target(loaded_shape_key.name) and not loaded_shape_key.name in _ODD_TARGET_NAMES:
            _ODD_TARGET_NAMES.append(loaded_shape_key.name)

        return loaded_shape_key

    @staticmethod
    def get_default_macro_info_dict() -> MacroInfo:
        """
        Get the default macro information dictionary.

        This method returns a dictionary containing default values for various macro attributes
        such as gender, age, muscle, weight, proportions, height, cupsize, firmness, and race.

        Returns:
            MacroInfo: A dictionary with default values for macro attributes.
        """
        return {
            "gender": 0.5,
            "age": 0.5,
            "muscle": 0.5,
            "weight": 0.5,
            "proportions": 0.5,
            "height": 0.5,
            "cupsize": 0.5,
            "firmness": 0.5,
            "race": {
                "asian": 0.33,
                "caucasian": 0.33,
                "african": 0.33
                }
            }

    @staticmethod
    def get_macro_info_dict_from_basemesh(basemesh: bpy.types.Object) -> MacroInfo:
        """
        Get the macro information dictionary from a base mesh.

        This method retrieves the values of various macro attributes from the provided base mesh
        and returns them in a dictionary.

        Args:
            basemesh (bpy.types.Object): The base mesh object from which to retrieve macro attribute values.

        Returns:
            MacroInfo: A dictionary with values for macro attributes retrieved from the base mesh.
        """
        return {
            "gender": HumanObjectProperties.get_value("gender", entity_reference=basemesh),
            "age": HumanObjectProperties.get_value("age", entity_reference=basemesh),
            "muscle": HumanObjectProperties.get_value("muscle", entity_reference=basemesh),
            "weight": HumanObjectProperties.get_value("weight", entity_reference=basemesh),
            "proportions": HumanObjectProperties.get_value("proportions", entity_reference=basemesh),
            "height": HumanObjectProperties.get_value("height", entity_reference=basemesh),
            "cupsize": HumanObjectProperties.get_value("cupsize", entity_reference=basemesh),
            "firmness": HumanObjectProperties.get_value("firmness", entity_reference=basemesh),
            "race": {
                "asian": HumanObjectProperties.get_value("asian", entity_reference=basemesh),
                "caucasian": HumanObjectProperties.get_value("caucasian", entity_reference=basemesh),
                "african": HumanObjectProperties.get_value("african", entity_reference=basemesh)
                }
            }

    @staticmethod
    def _interpolate_macro_components(macro_name: str, value: float) -> list[MacroComponent]:

        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("_interpolate_macro_components")

        _LOG.debug("Interpolating macro target", (macro_name, value))
        macrotarget = _MACRO_CONFIG["macrotargets"][macro_name]
        components: list[MacroComponent] = []
        _LOG.debug("target", macrotarget)
        for parts in macrotarget["parts"]:
            _LOG.dump("Parts", (value, parts))
            highest = parts["highest"]
            lowest = parts["lowest"]
            low = parts["low"]
            high = parts["high"]
            hlrange = highest - lowest

            _LOG.dump("(highest, lowest, high, low)", (highest, lowest, high, low))

            if value > lowest and value < highest:
                position = value - lowest
                position_pct = position / hlrange
                lowweight = round(1 - position_pct, 4)
                highweight = round(position_pct, 4)

                if low:
                    components.append([low, round(lowweight, 4)])
                if high:
                    components.append([high, round(highweight, 4)])

        # Some adjacent ranges in macro.json leave a gap around a shared target.
        # Empty target names mark a neutral range, e.g. for height.
        if not components:
            for left, right in pairwise(macrotarget["parts"]):
                shared = left["high"]
                if shared and shared == right["low"] and left["highest"] <= value <= right["lowest"]:
                    components.append([shared, 1.0])
                    break

        _LOG.debug("Components after interpolation", components)

        profiler.leave("_interpolate_macro_components")

        return components

    @staticmethod
    def calculate_target_stack_from_macro_info_dict(macro_info: MacroInfo | None, cutoff: float = 0.01) -> list[MacroTarget]:
        """
        Calculate the target stack from a macro information dictionary.

        This method takes a dictionary containing macro attribute values and calculates a list of
        target components based on these values. The targets are filtered by a cutoff value to
        exclude components with weights below the specified threshold.

        Args:
            macro_info (MacroInfo | None): A dictionary containing macro attribute values. If None, default values are used.
            cutoff (float): The minimum weight threshold for including a target component in the result.

        Returns:
            list[MacroTarget]: A list of target components, each represented as a list containing the target name and weight.
        """
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("calculate_target_stack_from_macro_info_dict")

        if macro_info is None:
            macro_info = TargetService.get_default_macro_info_dict()

        components: dict[str, list[MacroComponent]] = dict()
        for macro_name in ["gender", "age", "muscle", "weight", "proportions", "height", "cupsize", "firmness"]:
            value = macro_info[macro_name]
            components[macro_name] = TargetService._interpolate_macro_components(macro_name, value)

        _LOG.dump("components", components)
        _MACLOG.dump("Current macrotarget components", components)

        targets: list[MacroTarget] = []

        # Targets for race-gender-age
        for race in macro_info["race"].keys():
            _LOG.debug("race", (race, macro_info["race"][race]))
            if macro_info["race"][race] > 0.0001:
                for age_component in components["age"]:
                    _LOG.debug("age", age_component)
                    for gender_component in components["gender"]:
                        _LOG.debug("gender", gender_component)
                        if gender_component[0] != "universal":
                            _LOG.debug("components", ([race, macro_info["race"][race]], gender_component, age_component))
                            complete_name = "macrodetails/" + race + "-" + gender_component[0] + "-" + age_component[0]
                            weight = macro_info["race"][race] * gender_component[1] * age_component[1]
                            if weight > cutoff:
                                _LOG.debug("Appending race-gender-age target", [complete_name, weight])
                                targets.append([complete_name, weight])

        # Targets for (universal)-gender-age-muscle-weight
        for gender_component in components["gender"]:
            _LOG.debug("gender", gender_component)
            for age_component in components["age"]:
                _LOG.debug("age", age_component)
                for muscle_component in components["muscle"]:
                    _LOG.debug("muscle", muscle_component)
                    for weight_component in components["weight"]:
                        _LOG.debug("weight", weight_component)
                        complete_name = "macrodetails/universal"
                        complete_name = complete_name + "-" + gender_component[0]
                        complete_name = complete_name + "-" + age_component[0]
                        complete_name = complete_name + "-" + muscle_component[0]
                        complete_name = complete_name + "-" + weight_component[0]
                        weight = 1.0
                        weight = weight * gender_component[1]
                        weight = weight * age_component[1]
                        weight = weight * muscle_component[1]
                        weight = weight * weight_component[1]
                        if weight > cutoff:
                            _LOG.debug("Appending universal-gender-age-muscle-weight target", [complete_name, weight])
                            targets.append([complete_name, weight])
                        else:
                            _LOG.debug("Not appending universal-gender-age-muscle-weight target", [complete_name, weight])

        # Targets for gender-age-muscle-weight-height
        for gender_component in components["gender"]:
            _LOG.debug("gender", gender_component)
            for age_component in components["age"]:
                _LOG.debug("age", age_component)
                for muscle_component in components["muscle"]:
                    _LOG.debug("muscle", muscle_component)
                    for weight_component in components["weight"]:
                        _LOG.debug("weight", weight_component)
                        for height_component in components["height"]:
                            complete_name = "macrodetails/height/"
                            complete_name = complete_name + gender_component[0]
                            complete_name = complete_name + "-" + age_component[0]
                            complete_name = complete_name + "-" + muscle_component[0]
                            complete_name = complete_name + "-" + weight_component[0]
                            complete_name = complete_name + "-" + height_component[0]
                            weight = 1.0
                            weight = weight * gender_component[1]
                            weight = weight * age_component[1]
                            weight = weight * muscle_component[1]
                            weight = weight * weight_component[1]
                            weight = weight * height_component[1]
                            if weight > cutoff:
                                _LOG.debug("Appending gender-age-muscle-weight-height target", [complete_name, weight])
                                targets.append([complete_name, weight])
                            else:
                                _LOG.debug("Not appending gender-age-muscle-weight-height target", [complete_name, weight])

        # Targets for gender-age-muscle-weight-cupsize-firmness
        for gender_component in components["gender"]:
            _LOG.debug("gender", gender_component)
            if gender_component[0] == "female":
                for age_component in components["age"]:
                    _LOG.debug("age", age_component)
                    for muscle_component in components["muscle"]:
                        _LOG.debug("muscle", muscle_component)
                        for weight_component in components["weight"]:
                            _LOG.debug("weight", weight_component)
                            for cup_component in components["cupsize"]:
                                _LOG.debug("cupsize", cup_component)
                                for firmness_component in components["firmness"]:
                                    _LOG.debug("firmness", firmness_component)
                                    complete_name = "breast/"
                                    complete_name = complete_name + gender_component[0]
                                    complete_name = complete_name + "-" + age_component[0]
                                    complete_name = complete_name + "-" + muscle_component[0]
                                    complete_name = complete_name + "-" + weight_component[0]
                                    complete_name = complete_name + "-" + cup_component[0]
                                    complete_name = complete_name + "-" + firmness_component[0]
                                    weight = 1.0
                                    # weight = weight * gender_component[1]    <-- there are no male complementary targets
                                    weight = weight * age_component[1]
                                    weight = weight * muscle_component[1]
                                    weight = weight * weight_component[1]
                                    weight = weight * cup_component[1]
                                    weight = weight * firmness_component[1]
                                    _MACLOG.debug("Breast target", complete_name)
                                    if weight > cutoff:
                                        if "averagecup-averagefirmness" in complete_name or "_baby_" in complete_name or "-baby-" in complete_name:
                                            _MACLOG.debug("Excluding forbidden breast modifier combination", complete_name)
                                            _LOG.debug("Excluding forbidden breast modifier combination", complete_name)
                                        else:
                                            _MACLOG.debug("Appending gender-age-muscle-weight-cupsize-firmness target", [complete_name, weight])
                                            _LOG.debug("Appending gender-age-muscle-weight-cupsize-firmness target", [complete_name, weight])
                                            targets.append([complete_name, weight])
                                    else:
                                        _LOG.debug("Not appending gender-age-muscle-weight-cupsize-firmness target", [complete_name, weight])

        # Targets for gender-age-muscle-weight-proportions
        for gender_component in components["gender"]:
            _LOG.debug("gender", gender_component)
            for age_component in components["age"]:
                _LOG.debug("age", age_component)
                for muscle_component in components["muscle"]:
                    _LOG.debug("muscle", muscle_component)
                    for weight_component in components["weight"]:
                        _LOG.debug("weight", weight_component)
                        for proportions_component in components["proportions"]:
                            complete_name = "macrodetails/proportions/"
                            complete_name = complete_name + gender_component[0]
                            complete_name = complete_name + "-" + age_component[0]
                            complete_name = complete_name + "-" + muscle_component[0]
                            complete_name = complete_name + "-" + weight_component[0]
                            complete_name = complete_name + "-" + proportions_component[0]
                            weight = 1.0
                            weight = weight * gender_component[1]
                            weight = weight * age_component[1]
                            weight = weight * muscle_component[1]
                            weight = weight * weight_component[1]
                            weight = weight * proportions_component[1]
                            if weight > cutoff:
                                if "-baby-" in complete_name or "_baby_" in complete_name:
                                    # There are no baby proportions targets on disk
                                    _MACLOG.debug("Excluding forbidden proportions modifier combination", complete_name)
                                    _LOG.debug("Excluding forbidden proportions modifier combination", complete_name)
                                else:
                                    _LOG.debug("Appending gender-age-muscle-weight-proportions target", [complete_name, weight])
                                    targets.append([complete_name, weight])
                            else:
                                _LOG.debug("Not appending gender-age-muscle-weight-proportions target", [complete_name, weight])

        _MACLOG.dump("Macro targets after recalculation", targets)

        _LOG.dump("targets", targets)
        profiler.leave("calculate_target_stack_from_macro_info_dict")
        return targets

    @staticmethod
    def get_current_macro_targets(basemesh: bpy.types.Object | None, decode_names: bool = True) -> list[str]:
        """
        Get the current macro targets from the base mesh.

        This method retrieves the current macro targets applied to the base mesh. It optionally
        decodes the shape key names for better readability.

        Args:
            basemesh (bpy.types.Object | None): The base mesh object from which to retrieve macro
                targets. A None object simply gives an empty list.
            decode_names (bool): Whether to decode the shape key names for readability. Defaults to True.

        Returns:
            list[str]: A list of current macro target names.
        """
        macro_targets: list[str] = []
        basemesh_keys = typing.cast(bpy.types.Mesh, basemesh.data).shape_keys if basemesh else None
        if basemesh and basemesh_keys and basemesh_keys.key_blocks:
            for shape_key in basemesh_keys.key_blocks:
                name = shape_key.name
                if decode_names:
                    name = TargetService.decode_shapekey_name(name)
                if str(shape_key.name).startswith("$md"):
                    macro_targets.append(name)
        _MACLOG.dump("get_current_macro_targets", macro_targets)
        return macro_targets

    @staticmethod
    def reapply_all_details(basemesh: bpy.types.Object, remove_zero_weight_targets: bool = True) -> None:
        """
        Reapply all details to the base mesh.

        This method re-applies all macro and micro details to the base mesh. It first retrieves the
        current target stack, re-applies macro details, and then sets the target values to zero before
        bulk loading the targets back onto the base mesh.

        Args:
            basemesh (bpy.types.Object): The base mesh object to which details will be re-applied.
            remove_zero_weight_targets (bool): Whether to remove targets with zero weight. Defaults to True.
        """
        target_stack = TargetService.get_target_stack(basemesh, exclude_starts_with="$md")
        TargetService.reapply_macro_details(basemesh, remove_zero_weight_targets)
        for tinfo in target_stack:
            TargetService.set_target_value(basemesh, tinfo['target'], 0.0, delete_target_on_zero=True)
        TargetService.bulk_load_targets(basemesh, target_stack, encode_target_names=False)

    @staticmethod
    def reapply_macro_details(basemesh: bpy.types.Object, remove_zero_weight_targets: bool = True) -> None:
        """
        Reapply macro details to the base mesh.

        This method re-applies macro details to the base mesh by first setting the current macro targets
        to zero, then calculating the required macro targets from the macro information dictionary, and
        finally setting the target values accordingly. It also optionally removes targets with zero weight.

        Args:
            basemesh (bpy.types.Object): The base mesh object to which macro details will be re-applied.
            remove_zero_weight_targets (bool): Whether to remove targets with zero weight. Defaults to True.
        """
        profiler = PrimitiveProfiler("TargetService")
        profiler.enter("reapply_macro_details")

        macro_info = TargetService.get_macro_info_dict_from_basemesh(basemesh)
        for target in TargetService.get_current_macro_targets(basemesh, decode_names=False):
            _LOG.debug("Setting target to 0", target)
            # get_current_macro_targets() returned a non-empty list, which it only does when the object
            # has shape keys. load_target() below then adds to the same collection, so no local.
            typing.cast(bpy.types.Key, typing.cast(bpy.types.Mesh, basemesh.data).shape_keys).key_blocks[target].value = 0.0
        current_macro_targets = TargetService.get_current_macro_targets(basemesh, decode_names=True)
        required_macro_targets = TargetService.calculate_target_stack_from_macro_info_dict(macro_info)
        _LOG.dump("current macro targets", current_macro_targets)
        _LOG.dump("required macro targets", required_macro_targets)
        for target in required_macro_targets:
            requested = str(TargetService.macrodetail_filename_to_shapekey_name(target[0], encode_name=False)).strip()
            _LOG.debug("Checking if target exists", requested)
            if requested not in current_macro_targets:
                to_load = os.path.join(LocationService.get_mpfb_data("targets"), target[0] + ".target.gz")
                name = TargetService.macrodetail_filename_to_shapekey_name(to_load, encode_name=True)
                _LOG.debug("Need to add target: ", (name, to_load))
                TargetService.load_target(basemesh, to_load, weight=0.0, name=name)
        for target in required_macro_targets:
            requested = str(TargetService.macrodetail_filename_to_shapekey_name(target[0], encode_name=True)).strip()
            _LOG.debug("Will attempt to set target value for", (requested, target[1]))
            TargetService.set_target_value(basemesh, requested, target[1])

        basemesh_keys = typing.cast(bpy.types.Mesh, basemesh.data).shape_keys

        if not basemesh_keys:
            _LOG.warn("Basemesh has no shape keys at this point. This is somewhat surprising.")

        if remove_zero_weight_targets and basemesh_keys:
            _LOG.debug("Checking for targets to remove")
            for shape_key in basemesh_keys.key_blocks:
                _LOG.debug("Checking shape key", (shape_key.name, shape_key.value))
                if str(shape_key.name).startswith("$md") and shape_key.value < 0.0001:
                    _LOG.debug("Will remove macrodetail target", TargetService.decode_shapekey_name(shape_key.name))
                    basemesh.shape_key_remove(shape_key)

        profiler.leave("reapply_macro_details")

    @staticmethod
    def encode_shapekey_name(original_name: str) -> str:
        """
        Encode a shape key name.

        This method encodes a shape key name by replacing specific substrings with their encoded equivalents
        as defined in the _SHAPEKEY_ENCODING list.

        Args:
            original_name (str): The original shape key name to be encoded.

        Returns:
            str: The encoded shape key name.
        """
        name = str(original_name)
        for code in _SHAPEKEY_ENCODING:
            name = name.replace(code[0], code[1])
        return name

    @staticmethod
    def decode_shapekey_name(encoded_name: str) -> str:
        """
        Decode a shape key name.

        This method decodes a shape key name by replacing encoded substrings with their original equivalents
        as defined in the _SHAPEKEY_ENCODING list.

        Args:
            encoded_name (str): The encoded shape key name to be decoded.

        Returns:
            str: The decoded shape key name.
        """
        name = str(encoded_name)
        for code in _SHAPEKEY_ENCODING:
            name = name.replace(code[1], code[0])
        return name

    @staticmethod
    def macrodetail_filename_to_shapekey_name(filename: str, encode_name: bool=False) -> str:
        """
        Convert a macro detail filename to a shape key name.

        This method converts a macro detail filename to a shape key name. It optionally encodes the name
        in order to avoid Blender's maximum length for shape key names.

        Args:
            filename (str): The macro detail filename to be converted.
            encode_name (bool): Whether to encode the shape key name. Defaults to False.

        Returns:
            str: The converted shape key name.
        """
        return TargetService.filename_to_shapekey_name(filename, macrodetail=True, encode_name=encode_name)

    @staticmethod
    def filename_to_shapekey_name(filename: str, *, macrodetail: bool | None=False, encode_name: bool | None=None) -> str:
        """
        Convert a filename to a shape key name.

        This method converts a filename to a shape key name. It optionally encodes the name and determines
        if the filename is a macro detail based on its path.

        Args:
            filename (str): The filename to be converted.
            macrodetail (bool | None): Whether the filename is a macro detail. Defaults to False.
            encode_name (bool | None): Whether to encode the shape key name. Defaults to None.

        Returns:
            str: The converted shape key name.
        """
        name = os.path.basename(filename)

        name = re.sub(r'\.gz$', "", name, flags=re.IGNORECASE)
        name = re.sub(r'\.p?target$', "", name, flags=re.IGNORECASE)

        if macrodetail is None:
            path_items = Path(os.path.abspath(filename)).parts
            macrodetail = _MACRO_PATH_PATTERN in '/'.join(path_items).lower()

        if macrodetail:
            name = "macrodetail-" + name
            if encode_name is None:
                encode_name = True

        if encode_name is None and len(name) > 60:
            encode_name = True

        if encode_name:
            name = TargetService.encode_shapekey_name(name)

        return name

    @staticmethod
    def expression_name_to_shapekey_name(face_unit_name: str) -> str:
        """
        Translate a bare ARKit face unit name to its expression shape key name.

        Expression shape keys on the basemesh are prefixed with ``!ex-`` so they can be told apart
        from modeling shape keys (which use the ``$md-`` prefix) and from visemes. The JSON
        representation of an expression always uses bare ARKit names; the prefix is a Blender-only
        detail.

        Args:
            face_unit_name (str): The bare ARKit face unit name, e.g. ``"browDownLeft"``.

        Returns:
            str: The corresponding shape key name, e.g. ``"!ex-browDownLeft"``.
        """
        return "!ex-" + str(face_unit_name)

    @staticmethod
    def shapekey_name_to_expression_name(shapekey_name: str | None) -> str | None:
        """
        Translate an expression shape key name back to its bare ARKit face unit name.

        Args:
            shapekey_name (str | None): A Blender shape key name. A None or empty name gives None.

        Returns:
            str | None: The bare ARKit name if ``shapekey_name`` starts with ``!ex-``, otherwise None.
        """
        if not shapekey_name or not str(shapekey_name).startswith("!ex-"):
            return None
        return str(shapekey_name)[len("!ex-"):]

    @staticmethod
    def prune_shapekeys(blender_object: bpy.types.Object, cutoff: float = 0.0001) -> None:
        """
        Remove shape keys with a weight lower than the cutoff.

        This method removes shape keys from a Blender object if their weight is lower than the specified
        cutoff value. Only shape keys identified as targets are removed.

        Args:
            blender_object (bpy.types.Object): The Blender object from which to remove shape keys.
            cutoff (float): The weight threshold below which shape keys will be removed. Defaults to 0.0001.
        """
        keys = typing.cast(bpy.types.Mesh, blender_object.data).shape_keys

        if keys is None or keys.key_blocks is None or len(keys.key_blocks) < 1:
            return

        skip = True  # First shapekey is Basis

        for shape_key in keys.key_blocks:
            if not skip and shape_key.value < cutoff and TargetService.shapekey_is_target(shape_key.name):
                blender_object.shape_key_remove(shape_key)
            skip = False
