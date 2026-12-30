"""Shared logic for saving vertex groups to file and loading them back onto a mesh.

The panel and the three operators in this package all need the same handful of answers: where does
this object's saved groups live, which of its groups are the user's own rather than MPFB's, and how
is a group file read and written. Those answers live here rather than in the panel, so that the
operators do not have to import the panel for anything but its scene properties.

The file format is a bare JSON array of vertex indices, sorted ascending, with no metadata and no
weights. See ``docs/fileformats/vertex_group.md``. It is deliberately not the richer weights format
used for rigs (``docs/fileformats/weights.md``), which carries metadata and index/weight pairs.
"""

import bpy, json, os, typing

from ....services import LogService
from ....services import LocationService
from ....services import MeshService
from ....services import ObjectService
from ....entities.objectproperties import GeneralObjectProperties
from ....entities.socketobject import ALL_EXTRA_GROUPS

_LOG = LogService.get_logger("vertexgroupops.vertexgroupio")

VERTEX_GROUPS_DIR_NAME = "vertex_groups"
"""The directory under the user config dir which holds every saved vertex group."""

BASEMESH_DIR_NAME = "hm08"
"""The subdirectory used for groups saved from a basemesh.

Named after the mesh rather than generically, so that an alternative basemesh can get a directory
of its own without a migration. Issue #475 (the basemesh abstraction layer) is what should replace
this constant with a lookup: as of today nothing in MPFB can report which basemesh an object is,
and the string only exists in hardcoded file names such as "hm08_config.json" and "hm08.mirror".
"""

FILE_EXTENSION = ".json"

_BUILTIN_BASEMESH_GROUP_NAMES: frozenset[str] | None = None


def get_vertex_groups_root() -> str:
    """Return the directory under which every saved vertex group is stored.

    Tests monkeypatch this function rather than the location service, so everything below resolves
    it through the module globals at call time instead of holding on to the path.
    """
    return LocationService.get_user_config(VERTEX_GROUPS_DIR_NAME)


def _is_safe_path_component(value: str) -> bool:
    """Whether the given string can be used as a single directory name.

    A uuid read from an asset file is not something this package produced, so it is checked before
    being turned into a path. In practice every uuid MPFB has ever seen passes.
    """
    if not value or value in (".", ".."):
        return False
    if os.sep in value or (os.altsep and os.altsep in value):
        return False
    return "/" not in value and "\\" not in value


def get_object_directory_name(blender_object: bpy.types.Object | None) -> str | None:
    """Return the subdirectory name for the given object, or None if it cannot have one.

    A basemesh always maps to BASEMESH_DIR_NAME. Any other mesh maps to its own uuid. A mesh with
    no uuid has no directory at all, which is what makes it unusable here: nothing is invented and
    nothing is written to the object.
    """
    if not ObjectService.object_is_any_mesh(blender_object):
        return None

    if ObjectService.object_is_basemesh(blender_object):
        return BASEMESH_DIR_NAME

    uuid = GeneralObjectProperties.get_value("uuid", entity_reference=blender_object)
    uuid = str(uuid or "").strip()

    if not _is_safe_path_component(uuid):
        return None

    return uuid


def get_object_directory(blender_object: bpy.types.Object | None) -> str | None:
    """Return the full path to the directory holding this object's saved groups, or None."""
    directory_name = get_object_directory_name(blender_object)
    if directory_name is None:
        return None
    return os.path.join(get_vertex_groups_root(), directory_name)


def get_file_path(blender_object: bpy.types.Object | None, name: str) -> str | None:
    """Return the full path of the file a group of the given name would be saved to, or None."""
    directory = get_object_directory(blender_object)
    if directory is None:
        return None
    return os.path.join(directory, str(name).strip() + FILE_EXTENSION)


def get_saved_group_names(blender_object: bpy.types.Object | None) -> list[str]:
    """Return the names of the groups saved for this object, sorted, without the file extension."""
    directory = get_object_directory(blender_object)
    if directory is None or not os.path.isdir(directory):
        return []

    names = []
    for file_name in os.listdir(directory):
        if not file_name.endswith(FILE_EXTENSION):
            continue
        if not os.path.isfile(os.path.join(directory, file_name)):
            continue
        names.append(file_name[:-len(FILE_EXTENSION)])

    return sorted(names)


def get_builtin_basemesh_group_names() -> frozenset[str]:
    """Return the names of every vertex group the basemesh metadata defines.

    This is "body", "HelperGeometry", "JointCubes" and the Mid/Left/Right joint groups, plus the
    extra groups merged in from BASEMESH_EXTRA_GROUPS: 144 names in all.

    Computed once and cached, because get_base_mesh_vertex_group_definition() expands every range
    into a full index list (19158 indices) and returns a fresh copy on each call. That is not
    something to do in an enum callback which Blender runs on every panel redraw. Only the keys are
    needed here.
    """
    global _BUILTIN_BASEMESH_GROUP_NAMES  # pylint: disable=W0603

    if _BUILTIN_BASEMESH_GROUP_NAMES is None:
        _BUILTIN_BASEMESH_GROUP_NAMES = frozenset(ObjectService.get_base_mesh_vertex_group_definition().keys())
        _LOG.debug("Cached builtin basemesh group names", len(_BUILTIN_BASEMESH_GROUP_NAMES))

    return _BUILTIN_BASEMESH_GROUP_NAMES


def get_bone_group_names(blender_object: bpy.types.Object | None) -> set[str]:
    """Return the names of every bone of the character's armature.

    Read from the armature rather than from a list of known rigs, so that it covers the standard
    rigs, rigify and custom rigs alike, including bones added after a group was painted.
    """
    if blender_object is None:
        return set()

    armature_object = ObjectService.find_object_of_type_amongst_nearest_relatives(blender_object, "Skeleton")
    if armature_object is None or armature_object.type != "ARMATURE":
        return set()

    armature = typing.cast(bpy.types.Armature, armature_object.data)
    return {bone.name for bone in armature.bones}


def get_asset_extra_group_names(blender_object: bpy.types.Object | None) -> set[str]:
    """Return the extra vertex groups a fitted asset gets from MPFB's own data."""
    if blender_object is None:
        return set()

    uuid = GeneralObjectProperties.get_value("uuid", entity_reference=blender_object)
    uuid = str(uuid or "").strip()

    if not uuid or uuid not in ALL_EXTRA_GROUPS:
        return set()

    return set(ALL_EXTRA_GROUPS[uuid].keys())


def get_builtin_group_names(blender_object: bpy.types.Object | None) -> set[str]:
    """Return every vertex group name on this object which MPFB itself is responsible for."""
    names: set[str] = set()

    if ObjectService.object_is_basemesh(blender_object):
        names.update(get_builtin_basemesh_group_names())

    names.update(get_bone_group_names(blender_object))
    names.update(get_asset_extra_group_names(blender_object))

    return names


def get_selectable_group_names(blender_object: bpy.types.Object | None, show_all: bool = False) -> list[str]:
    """Return the vertex groups of the object which the save dropdown should offer.

    Without show_all, every group MPFB put there itself is left out, so that a group the user just
    painted is not buried among the hundreds which come with a rigged basemesh. The order is the
    object's own vertex group order, which is the order Blender shows them in elsewhere.
    """
    if not ObjectService.object_is_any_mesh(blender_object):
        return []

    all_names = [group.name for group in blender_object.vertex_groups]

    if show_all:
        return all_names

    excluded = get_builtin_group_names(blender_object)

    return [name for name in all_names if name not in excluded]


def validate_name(name: typing.Any) -> str | None:
    """Return an error message if the given file name is unusable, or None if it is fine.

    Names are validated as presets names are: an empty name and a name containing spaces are both
    refused. Path separators are refused too, since the name becomes a file name.
    """
    if name is None:
        return "A valid name must be given"

    name = str(name).strip()

    if not name:
        return "A valid name must be given"

    if " " in name:
        return "Vertex group file names should not contain spaces"

    if not _is_safe_path_component(name):
        return "Vertex group file names should not contain path separators"

    return None


def collect_group_indices(mesh_object: bpy.types.Object, group_name: str) -> tuple[list[int], bool]:
    """Read the membership of a vertex group.

    Returns the sorted vertex indices and whether any member had a weight other than 1.0. The
    weights themselves are not part of the file format, so a falloff is dropped -- the flag is
    there so that the caller can say so rather than lose it silently.
    """
    verts_and_weights = MeshService.find_vertices_in_vertex_group(mesh_object, group_name)

    indices = sorted(int(index) for index, _weight in verts_and_weights)
    has_falloff = any(abs(float(weight) - 1.0) > 0.0001 for _index, weight in verts_and_weights)

    return indices, has_falloff


def write_vertex_group_file(file_path: str, indices: typing.Iterable[int]) -> None:
    """Write the given vertex indices to file as a sorted JSON array, creating the directory."""
    directory = os.path.dirname(file_path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    with open(file_path, "w", encoding="utf-8") as json_file:
        json.dump(sorted(int(index) for index in indices), json_file)

    _LOG.debug("Wrote vertex group file", file_path)


def read_vertex_group_file(file_path: str) -> list[int]:
    """Read a vertex group file and return its vertex indices.

    Raises ValueError if the file does not hold a flat array of non-negative integers, and OSError
    if it cannot be read at all. json.JSONDecodeError is a ValueError, so a caller which handles
    both covers malformed JSON too.
    """
    with open(file_path, "r", encoding="utf-8") as json_file:
        raw = json.load(json_file)

    if not isinstance(raw, list):
        raise ValueError("the file does not contain an array of vertex indices")

    indices: list[int] = []
    for entry in raw:
        # bool is a subclass of int, but "true" is not a vertex index
        if isinstance(entry, bool) or not isinstance(entry, int):
            raise ValueError("the file contains something which is not a vertex index: " + repr(entry))
        if entry < 0:
            raise ValueError("the file contains a negative vertex index: " + repr(entry))
        indices.append(entry)

    return sorted(set(indices))


def split_indices_by_range(mesh_object: bpy.types.Object, indices: typing.Iterable[int]) -> tuple[list[int], list[int]]:
    """Split vertex indices into those the mesh has and those it does not.

    This is the whole of the mismatched-mesh guard. No vertex count is stored in the file, so a
    group is checked against the mesh it is being loaded onto rather than against the one it came
    from. For the basemesh that is enough: the vertex list is a body prefix (0-13379) followed by
    the helper tail (13380-19157), so deleting the helpers leaves every body vertex at its original
    index, and a group which did contain helper vertices is caught here.
    """
    vertex_count = len(typing.cast(bpy.types.Mesh, mesh_object.data).vertices)

    in_range = [index for index in indices if index < vertex_count]
    out_of_range = [index for index in indices if index >= vertex_count]

    return in_range, out_of_range


class object_mode:  # pylint: disable=C0103
    """Context manager which puts the active object in object mode and restores its mode afterwards.

    Both saving and loading have to work from edit mode, since that is where the selection which
    produced the group was usually made. In edit mode the mesh data lags behind the edit mesh and
    VertexGroup.add() cannot be used at all, so the only workable approach is to leave edit mode
    first. Leaving it flushes the edit mesh back into the mesh data, which is what makes a group
    painted moments ago readable.

    Named in lower case because it is used as a context manager rather than as a class.
    """

    def __init__(self, blender_object: bpy.types.Object):
        self._blender_object = blender_object
        self._original_mode = "OBJECT"

    def __enter__(self):
        self._original_mode = self._blender_object.mode
        if self._original_mode != "OBJECT":
            _LOG.debug("Leaving mode in order to work on mesh data", self._original_mode)
            bpy.ops.object.mode_set(mode="OBJECT", toggle=False)
        return self._blender_object

    def __exit__(self, *args):
        if self._original_mode not in ("OBJECT", self._blender_object.mode):
            _LOG.debug("Returning to mode", self._original_mode)
            bpy.ops.object.mode_set(mode=self._original_mode, toggle=False)
        return False
