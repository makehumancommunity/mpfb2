"""This module contains utility functions for clothes."""

import random, os, bpy, time, bmesh, numpy, typing  # pylint: disable=C0412
from collections.abc import Sequence, Sized
from typing import Any
from .objectservice import ObjectService
from .meshservice import MeshService, VertexWeight
from .logservice import LogService
from .locationservice import LocationService
from .assetservice import AssetService
from .rigservice import RigService
from mathutils import Vector
from ..entities.rig import Rig
from ..entities.clothes.vertexmatch import VertexMatch
from ..entities.objectproperties import GeneralObjectProperties
from ..entities.clothes.mhclo import Mhclo
from ..entities.meshcrossref import MeshCrossRef

_LOG = LogService.get_logger("services.clothesservice")

MhcloScale = tuple[int, int, float]
"""One axis scaling reference as the MHCLO format stores it: two basemesh vertex indices and the
distance between them in the original asset.

This mirrors the shape ``Mhclo.load()`` writes into ``x_scale``, ``y_scale`` and ``z_scale``. It is
declared here rather than in ``src/mpfb/types.py`` because no other module in scope uses it, and it
is needed here because ``entities/clothes/mhclo.py`` is not yet annotated, so those three attributes
are still inferred as plain ``None`` from their initialisers."""

ClothesValidationReport = dict[str, Any]
"""The report ``mesh_is_valid_as_clothes()`` returns.

Nine keys hold a ``bool`` -- ``is_valid_object``, ``has_any_vertices``, ``has_any_vgroups``,
``all_verts_have_max_one_vgroup``, ``all_verts_have_min_one_vgroup``, ``all_verts_belong_to_faces``,
``all_faces_same_type``, ``clothes_groups_exist_on_basemesh`` and ``objs_same_scale`` -- plus
``all_checks_ok``, the conjunction of all but ``all_faces_same_type``, and ``warnings``, a
``list[str]``.

Deliberately an alias rather than a ``TypedDict``: the MakeClothes panel reads the report by looping
over a list of key names and indexing with the loop variable, which a ``TypedDict`` cannot model."""

CLOTHES_REFERENCE_SCALE: dict[str, dict[str, int]] = {
                        "Body": {
                            "xmin": 13868,
                            "xmax": 14308,
                            "ymin": 10854,
                            "ymax": 10981,
                            "zmin": 881,
                            "zmax": 13137
                        },
                        "Head": {
                            "xmin": 5399,
                            "xmax": 11998,
                            "ymin": 962,
                            "ymax": 5320,
                            "zmin": 791,
                            "zmax": 881
                        },
                        "Teeth": {
                            "xmin": 15077,
                            "xmax": 15111,
                            "ymin": 15061,
                            "ymax": 15068,
                            "zmin": 14993,
                            "zmax": 15061
                        },
                        "Torso": {
                            "xmin": 3924,
                            "xmax": 10589,
                            "ymin": 1892,
                            "ymax": 3946,
                            "zmin": 1524,
                            "zmax": 4370
                        },
                        "Arm": {
                            "xmin": 8300,
                            "xmax": 10210,
                            "ymin": 10076,
                            "ymax": 10543,
                            "zmin": 10064,
                            "zmax": 10069
                        },
                        "Hand": {
                            "xmin": 8938,
                            "xmax": 10548,
                            "ymin": 9864,
                            "ymax": 10267,
                            "zmin": 9881,
                            "zmax": 10318
                        },
                        "Leg": {
                            "xmin": 11133,
                            "xmax": 11141,
                            "ymin": 11130,
                            "ymax": 11135,
                            "zmin": 11025,
                            "zmax": 11460
                        },
                        "Foot": {
                            "xmin": 12839,
                            "xmax": 12860,
                            "ymin": 11609,
                            "ymax": 12442,
                            "zmin": 12828,
                            "zmax": 12888
                        },
                        "Eye": {
                            "xmin": 14618,
                            "xmax": 14645,
                            "ymin": 14650,
                            "ymax": 14658,
                            "zmin": 14636,
                            "zmax": 14663
                        },
                        "Genital": {
                            "xmin": 6335,
                            "xmax": 12932,
                            "ymin": 4347,
                            "ymax": 4376,
                            "zmin": 4335,
                            "zmax": 6431
                        }
                    }


class ClothesService:
    """
    The ClothesService class provides static methods for managing and manipulating clothes objects in relation to a basemesh.
    Its key responsibilities include:

    - Loading MHCLO objects
    - Fitting clothes to a basemesh by translating and scaling vertices.
    - Interpolating vertex groups between basemesh and a given MHCLO.
    - Generating MHCLO data from a basemesh and a clothes mesh

    As the class only contains static methods, it should not be instantiated.
    """

    def __init__(self) -> None:
        """You should not instance ClothesService. Use its static methods instead."""
        raise RuntimeError("You should not instance ClothesService. Use its static methods instead.")

    @staticmethod
    def fit_clothes_to_human(clothes: bpy.types.Object, basemesh: bpy.types.Object, mhclo: Mhclo | None = None,
                             set_parent: bool = True) -> None:
        """Move clothes vertices so they fit the current shape of the base mesh."""

        _LOG.dump("Given MHCLO object", mhclo)

        if basemesh is None:
            raise ValueError('Cannot refit to None basemesh')

        if clothes is None:
            raise ValueError('Cannot refit to None clothes')

        if not ObjectService.object_is_basemesh(basemesh):
            raise ValueError('The provided object is not a basemesh')

        if mhclo is None:
            mhclo_fragment = GeneralObjectProperties.get_value("asset_source", entity_reference=clothes)
            mhclo_source_path = GeneralObjectProperties.get_value("asset_source_path", entity_reference=clothes)
            object_type = ObjectService.get_object_type(clothes)

            if (mhclo_source_path or mhclo_fragment) and object_type:
                mhclo_path = ClothesService.find_clothes_absolute_path(clothes)
                if not mhclo_path:
                    raise IOError((mhclo_source_path or mhclo_fragment) + " does not exist")
                if not os.path.exists(mhclo_path):
                    raise IOError(mhclo_path + " does not exist")
                mhclo = Mhclo()
                mhclo.load(mhclo_path)
            else:
                raise ValueError('There is not enough info to refit this asset, at least asset source and object type is needed')
            mhclo.clothes = clothes

        if not mhclo.verts or len(mhclo.verts.keys()) < 1:
            raise ValueError('There is no vertex info in the MHCLO!?')

        # We cannot rely on the vertex position data directly, since it represent positions
        # as they are *before* targets are applied. We want the shape of the mesh *after*
        # targets are applied.
        #
        # We will therefore create a new shape key "from mix". This means it will have the
        # combined state of all current shape keys. Then we will use that shape key for
        # getting vertex positions.
        key_name = "temporary_fitting_key." + str(random.randrange(1000, 9999))
        basemesh.shape_key_add(name=key_name, from_mix=True)
        # The read has to follow the shape_key_add() which creates the key, so .data cannot be cached
        # across it.
        shape_key = typing.cast(bpy.types.Key, typing.cast(bpy.types.Mesh, basemesh.data).shape_keys).key_blocks[key_name]
        # ShapeKey.data is declared bpy_prop_collection[UnknownType] in the stubs, so the points it
        # yields have no .co as far as the checker is concerned.
        human_vertices = typing.cast("bpy.types.bpy_prop_collection[bpy.types.ShapeKeyPoint]", shape_key.data)
        human_vertices_count = len(human_vertices)

        scale_factor = GeneralObjectProperties.get_value("scale_factor", entity_reference=basemesh)
        if not scale_factor:
            scale_factor = 1.0

        # Fallback for if no scale is specified in mhclo
        z_size = y_size = x_size = scale_factor

        if mhclo.x_scale:            
            x_scale = typing.cast(MhcloScale, mhclo.x_scale)
            y_scale = typing.cast(MhcloScale, mhclo.y_scale)
            z_scale = typing.cast(MhcloScale, mhclo.z_scale)

            if x_scale[0] >= human_vertices_count or x_scale[1] > human_vertices_count \
                or y_scale[0] >= human_vertices_count or y_scale[1] >= human_vertices_count \
                or z_scale[0] >= human_vertices_count or z_scale[1] >= human_vertices_count:
                _LOG.warn("Giving up refitting, not inside")
                raise ValueError("Cannot refit as we are not inside")

            x_size = abs(human_vertices[x_scale[0]].co[0] - human_vertices[x_scale[1]].co[0]) / x_scale[2]
            y_size = abs(human_vertices[y_scale[0]].co[2] - human_vertices[y_scale[1]].co[2]) / y_scale[2]
            z_size = abs(human_vertices[z_scale[0]].co[1] - human_vertices[z_scale[1]].co[1]) / z_scale[2]

        _LOG.debug("x_scale, y_scale, z_scale", (mhclo.x_scale, mhclo.y_scale, mhclo.z_scale))
        _LOG.debug("x_size, y_size, z_size", (x_size, y_size, z_size))

        mesh = mhclo.clothes.data
        assert isinstance(mesh, bpy.types.Mesh)

        edit_bmesh: bmesh.types.BMesh | None = None
        current_shape_settings: tuple[int | None, bool, bool] | None = None
        current_active_object = bpy.context.view_layer.objects.active

        # If the mesh has shape keys, switch to edit mode to update.
        if mesh.shape_keys and len(mesh.shape_keys.key_blocks) > 0:
            bpy.context.view_layer.objects.active = mhclo.clothes

            current_shape_settings = (mhclo.clothes.active_shape_key_index,
                                      mhclo.clothes.use_shape_key_edit_mode,
                                      mhclo.clothes.show_only_shape_key)

            mhclo.clothes.active_shape_key_index = 0
            mhclo.clothes.use_shape_key_edit_mode = True
            mhclo.clothes.show_only_shape_key = True

            bpy.ops.object.mode_set(mode='EDIT', toggle=False)
            assert mhclo.clothes.mode == 'EDIT'

            edit_bmesh = bmesh.from_edit_mesh(mesh)
            clothes_vertices: "bmesh.types.BMVertSeq | bpy.types.bpy_prop_collection[bpy.types.MeshVertex]" = edit_bmesh.verts

        else:
            clothes_vertices = mesh.vertices

        _LOG.debug("About to try to match vertices: ", len(clothes_vertices))
        _LOG.dump("Verts", mhclo.verts)

        for clothes_vertex_number, clothes_vertex in enumerate(clothes_vertices):
            vertex_match_info = mhclo.verts[clothes_vertex_number]
            _LOG.dump("Vertex match info", (clothes_vertex_number, vertex_match_info))
            (human_vertex1, human_vertex2, human_vertex3) = vertex_match_info["verts"]

            # test if we inside mesh, if not, no chance
            #
            if human_vertex1 >= human_vertices_count or human_vertex2 > human_vertices_count or human_vertex3 >= human_vertices_count:
                continue

            offset = [vertex_match_info["offsets"][0] * x_size, vertex_match_info["offsets"][1] * z_size, vertex_match_info["offsets"][2] * y_size]
            clothes_vertex.co = \
                vertex_match_info["weights"][0] * human_vertices[human_vertex1].co + \
                vertex_match_info["weights"][1] * human_vertices[human_vertex2].co + \
                vertex_match_info["weights"][2] * human_vertices[human_vertex3].co + \
                Vector(offset)

        if edit_bmesh:
            bmesh.update_edit_mesh(mesh, destructive=False)

            bpy.ops.object.mode_set(mode='OBJECT', toggle=False)

            # current_shape_settings is assigned in the same branch that assigns edit_bmesh, so it
            # cannot be None here.
            (mhclo.clothes.active_shape_key_index,
             mhclo.clothes.use_shape_key_edit_mode,
             mhclo.clothes.show_only_shape_key) = typing.cast(tuple[int | None, bool, bool], current_shape_settings)

            bpy.context.view_layer.objects.active = current_active_object

        # We need to take into account that the base mesh might be rigged. If it is, we'll want the rig position
        # rather than the basemesh position
        if set_parent:
            if basemesh.parent:
                clothes.location = (0.0, 0.0, 0.0)
                clothes.parent = basemesh.parent
            else:
                clothes.location = basemesh.location

        # As we are finished with the combined shape key we can now remove it
        basemesh.shape_key_remove(shape_key)

    @staticmethod
    def _conservative_mask(basemesh: bpy.types.Object, vertices_list: list[int]) -> None:

        vertices_list.sort()

        _LOG.reset_timer()

        vertex_to_face = ObjectService.get_vertex_to_face_table()
        face_to_vertex = ObjectService.get_face_to_vertex_table()
        _LOG.time("loading tables")
        _LOG.reset_timer()

        relevant_faces = set()
        for vertex_index in vertices_list:
            for face_index in vertex_to_face[vertex_index]:
                relevant_faces.add(face_index)
        _LOG.time("extracting relevant faces")
        _LOG.reset_timer()

        partially_affected_faces = set()
        for face_index in relevant_faces:
            for vertex_index in face_to_vertex[face_index]:
                if not vertex_index in vertices_list:
                    partially_affected_faces.add(face_index)
                    break
        _LOG.time("finding faces with non-group vertices")
        _LOG.reset_timer()

        for face_index in partially_affected_faces:
            for vertex in face_to_vertex[face_index]:
                if vertex in vertices_list:
                    vertices_list.remove(vertex)

        _LOG.time("excluding vertices")

    @staticmethod
    def update_delete_group(mhclo: Mhclo, basemesh: bpy.types.Object, replace_delete_group: bool = False,
                            delete_group_name: str | None = None, add_modifier: bool = True,
                            skip_if_empty_delete_group: bool = True) -> None:
        """Create or update a "delete" group on the base mesh."""

        if skip_if_empty_delete_group:
            if not mhclo.delete or not mhclo.delverts or len(mhclo.delverts) < 1:
                # mhclo has empty delete group. There's no point continuing.
                return

        if delete_group_name is None:
            if mhclo.delete_group is None:
                delete_group_name = "Delete"
            else:
                delete_group_name = mhclo.delete_group

        # If requested, remove the previously existing delete group.
        if replace_delete_group and mhclo.delete and delete_group_name in basemesh.vertex_groups:
            # The membership test on the line above is what rules out the None that get() can return.
            vertex_group = typing.cast(bpy.types.VertexGroup, basemesh.vertex_groups.get(delete_group_name))
            basemesh.vertex_groups.remove(vertex_group)

        # We'll want to set up the delete group even if it doesn't contain any vertices. This
        # so that a modifier won't fail later on
        if delete_group_name not in basemesh.vertex_groups:
            delete_group = basemesh.vertex_groups.new(name=delete_group_name)
        else:
            delete_group = typing.cast(bpy.types.VertexGroup, basemesh.vertex_groups.get(delete_group_name))

        human_vertices_count = len(typing.cast(bpy.types.Mesh, basemesh.data).vertices)

        # If the clothes do not have a defined delete group, we can skip the next step
        if mhclo.delete:
            # Find vertices to delete. For safety check so that the vertex index actually
            # exist in the base mesh. It might refer to a helper index that have been excluded
            # or deleted.
            delete_vertices_list: list[int] = []
            for vertex_to_delete in  mhclo.delverts:
                if vertex_to_delete < human_vertices_count:
                    delete_vertices_list.append(int(vertex_to_delete))

            # Remove outliers
            ClothesService._conservative_mask(basemesh, delete_vertices_list)

            # Add the delete vertices to the previously created vertex group
            delete_group.add(delete_vertices_list, 1.0, 'ADD')

        has_applicable_modifier = False

        for modifier in basemesh.modifiers:
            if modifier.type == "MASK":
                if typing.cast(bpy.types.MaskModifier, modifier).vertex_group == delete_group_name:
                    has_applicable_modifier = True

        if add_modifier and not has_applicable_modifier:
            mask = typing.cast(bpy.types.MaskModifier, basemesh.modifiers.new(name=delete_group_name, type="MASK"))
            mask.vertex_group = delete_group_name
            mask.invert_vertex_group = True

    @staticmethod
    def record_asset_source(asset_object: bpy.types.Object, mhclo_file: str, asset_type: str | None = None) -> None:
        """
        Record where an asset was loaded from, so that it can be found again when refitting.

        Two properties describe the source of an mhclo asset, and this method is the writing
        counterpart of find_clothes_absolute_path():

        - "asset_source" is always set to the "<directory>/<filename>" fragment, which is what the
          asset library panels, the unequip operators and the preset serialization match on.
        - "asset_source_path" is only set when the file cannot be found in the asset library under
          its fragment. An absolute path makes the asset unportable, as the .blend then only refits
          on a machine where that exact file exists, so it is a last resort for assets which live
          outside the library.

        Args:
            asset_object (bpy.types.Object): The asset object to record the source on.
            mhclo_file (str): The path to the mhclo file the asset was loaded from.
            asset_type (str | None): The asset type to look for in the library, for example "Clothes".
                If None, the object type recorded on the object is used. Default is None.
        """
        _LOG.enter()
        absolute_path = os.path.abspath(mhclo_file)
        fragment = os.path.basename(os.path.dirname(absolute_path)) + "/" + os.path.basename(absolute_path)

        if asset_type is None:
            asset_type = ObjectService.get_object_type(asset_object)

        GeneralObjectProperties.set_value("asset_source", fragment, entity_reference=asset_object)

        library_path = None
        if asset_type:
            library_path = AssetService.find_asset_absolute_path(fragment, str(asset_type).lower())

        _LOG.debug("absolute path, fragment, library path", (absolute_path, fragment, library_path))

        if library_path and ClothesService._paths_point_at_same_file(library_path, absolute_path):
            # The file is in the asset library, so the fragment is enough to find it again. Not
            # storing a path keeps the asset portable, for example if the library is moved or the
            # .blend is opened on another computer.
            GeneralObjectProperties.set_value("asset_source_path", "", entity_reference=asset_object)
        else:
            GeneralObjectProperties.set_value("asset_source_path", absolute_path, entity_reference=asset_object)

    @staticmethod
    def _paths_point_at_same_file(first_path: str, second_path: str) -> bool:
        """Check if two paths lead to the same file, also if one of them is a link or has a different spelling."""
        try:
            return os.path.samefile(first_path, second_path)
        except OSError:
            # At least one of the paths does not exist, so fall back to comparing the strings.
            return os.path.normcase(os.path.realpath(first_path)) == os.path.normcase(os.path.realpath(second_path))

    @staticmethod
    def find_clothes_absolute_path(clothes_object: bpy.types.Object) -> str | None:
        """
        Find the absolute path to the clothes asset.

        Prefer the exact path of an asset which was loaded from outside the asset library.
        Otherwise, use the asset source fragment and object type to locate the asset in the library.
        See record_asset_source() for how these two properties are written.

        Args:
            clothes_object (bpy.types.Object): The clothes object for which to find the asset path.

        Returns:
            str | None: The absolute path to the clothes asset, or None if the asset source or object type is not found.
        """
        asset_source_path = GeneralObjectProperties.get_value("asset_source_path", entity_reference=clothes_object)
        if asset_source_path:
            # Do not silently substitute a same-named library asset if the
            # source file has been moved or deleted. Assets which do exist in the library are not
            # given a path in the first place, so there is nothing sensible to fall back to here.
            return asset_source_path if os.path.isfile(asset_source_path) else None

        asset_source = GeneralObjectProperties.get_value("asset_source", entity_reference=clothes_object)
        object_type = ObjectService.get_object_type(clothes_object).lower()
        _LOG.debug("asset source, object type", (asset_source, object_type))

        if asset_source and object_type:
            return AssetService.find_asset_absolute_path(asset_source, object_type)

        return None

    @staticmethod
    def interpolate_vertex_group_from_basemesh_to_clothes(basemesh: bpy.types.Object, clothes_object: bpy.types.Object,
                                                          vertex_group_name: str, match_cutoff: float = 0.3,
                                                          mhclo_full_path: str | None = None) -> bpy.types.VertexGroup:
        """
        Interpolate a vertex group from the base mesh to the clothes object.

        This method creates a new vertex group on the clothes object by finding the relevant vertices
        from the base mesh vertex group and mapping them to the corresponding vertices on the clothes object.

        Args:
            basemesh (bpy.types.Object): The base mesh object.
            clothes_object (bpy.types.Object): The clothes object to which the vertex group will be added.
            vertex_group_name (str): The name of the vertex group to interpolate.
            match_cutoff (float, optional): The cutoff value for matching vertices. Defaults to 0.3.
            mhclo_full_path (str, optional): The full path to the .mhclo file. If not provided, it will be determined automatically.

        Returns:
            bpy.types.VertexGroup: The newly created vertex group on the clothes object.
        """
        _LOG.enter()
        relevant_basemesh_vert_idxs = ObjectService.get_vertex_indexes_for_vertex_group(basemesh, vertex_group_name)
        _LOG.debug("Number of relevant basemesh vertices:", len(relevant_basemesh_vert_idxs))
        _LOG.dump("Relevant basemesh vertices", relevant_basemesh_vert_idxs)
        _LOG.debug("Supplied mhclo_full_path", mhclo_full_path)
        _LOG.debug("clothes_object", clothes_object)
        if not mhclo_full_path:
            mhclo_full_path = ClothesService.find_clothes_absolute_path(clothes_object)
        _LOG.debug("final mhclo full path", mhclo_full_path)

        new_vert_group = clothes_object.vertex_groups.new(name=vertex_group_name)

        mhclo = Mhclo()
        mhclo.load(mhclo_full_path)

        relevant_clothes_vert_idxs: list[int] = []

        for clothes_vert_idx in mhclo.verts:
            mhclo_vert = mhclo.verts[clothes_vert_idx]
            _LOG.dump("mhclo_vert", (clothes_vert_idx, mhclo_vert))
            for match_vert in range(3):
                basemesh_vert_idx = mhclo_vert["verts"][match_vert]
                if basemesh_vert_idx in relevant_basemesh_vert_idxs:
                    if clothes_vert_idx not in relevant_clothes_vert_idxs:
                        relevant_clothes_vert_idxs.append(clothes_vert_idx)

        _LOG.debug("Number of matching vertices", len(relevant_clothes_vert_idxs))
        _LOG.dump("Relevant clothes idxs", relevant_clothes_vert_idxs)

        new_vert_group.add(relevant_clothes_vert_idxs, 1.0, 'ADD')

        return new_vert_group

    @staticmethod
    def interpolate_weights(basemesh: bpy.types.Object, clothes: bpy.types.Object, rig: bpy.types.Object,
                            mhclo: Mhclo) -> None:
        """Try to copy rigging weights from the base mesh to the clothes mesh, hopefully
        making the clothes fit the provided rig."""

        # Create an empty outline with placeholders arrays that will contain lists of
        # vertices + weights per vertex group
        # VertexWeight is Sequence[Any] because the pair it describes is heterogeneous: an int vertex
        # index then a float weight. See the alias in meshservice for the full reasoning.
        clothes_weights: dict[str, list[VertexWeight]] = dict()
        for bone in typing.cast(bpy.types.Armature, rig.data).bones:
            # The vertex groups have the same names as the bones
            clothes_weights[str(bone.name)] = []

        # Build cross reference dicts to easily map between a vertex group index and
        # a vertex group name
        group_name_to_index: dict[str, int] = dict()
        group_index_to_name: dict[int, str] = dict()
        for group in basemesh.vertex_groups:
            # Force interpolation of rigify deform groups or masks even if no bone in metarig
            if group.name.startswith("DEF-") or group.name.startswith("mhmask-"):
                clothes_weights[str(group.name)] = []

            if str(group.name) in clothes_weights:
                group_name_to_index[str(group.name)] = group.index
                group_index_to_name[int(group.index)] = str(group.name)

        # We will now iterate over the vertices in the clothes. The idea is to then
        # look up the vertices on the human that the clothes vertex is tied to. This
        # information is provided in the mhclo object.
        #
        # For each mapping of clothes vertex to human vertex we also have a weight,
        # so that clothes vertex 1 might be 20% tied to human vertex 1 and 40% tied to
        # human vertex 2 and so on.
        #
        # By multiplying that weight with the vertex group weight of the human vertex, we
        # get the interpolated vertex group weight for the clothes vertex.
        basemesh_vertices = typing.cast(bpy.types.Mesh, basemesh.data).vertices

        for vert_number in range(len(mhclo.verts)):
            clothes_vert = mhclo.verts[vert_number]
            groups: dict[int, float] = dict()
            for match_vert in range(3):
                # Which human vert is the clothes vert tied to?
                human_vert = basemesh_vertices[clothes_vert["verts"][match_vert]]

                # .. and by how much?
                assigned_weight = clothes_vert["weights"][match_vert]

                # Iterate over all vertex groups the human vert belongs to
                for group in human_vert.groups:
                    idx = group.group
                    if idx in group_index_to_name:
                        if not idx in groups:
                            groups[idx] = 0
                        # Add the calculated weight to the list of found weights
                        #
                        # Human vertex group weight * Human vertex weight
                        groups[idx] += group.weight * assigned_weight

            # Iterate over all found vertex groups for the current clothes vertex
            # and calculcate the average weight for each group
            for idx in groups.keys():
                average_weight = groups[idx] / sum(clothes_vert["weights"])
                # If the caculated average weight is below 0.001 we will ignore it. This
                # makes the interpolation much faster later on
                if average_weight > 0.001:
                    group_name = group_index_to_name[int(idx)]
                    clothes_weights[group_name].append([vert_number, average_weight])

        # We now have a finished map with all weights. We will iterate over this
        # and convert each weight array to a vertex group on the clothes, and then
        # set the vertex weights in it
        for group_name in clothes_weights.keys():
            # Weights is an array looking like [ [vert_index, weight], [vert_index, weight]...]
            weights = clothes_weights[group_name]

            # No need to create a vertex group if no weights were found for it. For example,
            # it is unnecessary to have an "upperarm02" group for shoes.
            if len(weights) > 0:
                # We want the vertex indices as a list. By using zip we can rotate the array
                # so that columns become rows
                rotated = zip(*weights)

                # We can now get the indices from the first column
                indices = list(rotated)[0]

                # Create a vertex group and add all vertices to it, with a weight of 1.0.
                # It is much faster to to it like this and then update the weights than
                # adding the vertices one by one with its weight
                new_vert_group = clothes.vertex_groups.new(name=str(group_name))
                new_vert_group.add(indices, 1.0, 'ADD')
                group_index = new_vert_group.index

                # Iterate over the weights and update the vertex weights in the group
                for weight_info in weights:
                    vertex_index = weight_info[0]
                    weight = weight_info[1]
                    for group in typing.cast(bpy.types.Mesh, clothes.data).vertices[vertex_index].groups:
                        if int(group.group) == group_index:
                            group.weight = weight

    @staticmethod
    def set_up_rigging(basemesh: bpy.types.Object, clothes: bpy.types.Object, rig: bpy.types.Object, mhclo: Mhclo, *,
                       interpolate_weights: bool = True, import_subrig: bool = True, import_weights: bool = True) -> None:
        """Set up weights and a custom sub-rig for the given clothes object."""

        subrig: bpy.types.Object | None = None

        if import_subrig:
            # Mhclo.basename is initialised to None and set to a str by load(); the cast stands in for
            # the annotation entities/clothes/mhclo.py does not have yet.
            file_name = typing.cast(str, mhclo.basename) + ".mpfbskel"

            if os.path.isfile(file_name):
                parent_rig = Rig.from_given_basemesh_and_armature(basemesh, rig, fast_positions=True)
                subrig_data = Rig.from_json_file_and_basemesh(file_name, clothes, parent=parent_rig)
                subrig = subrig_data.create_armature_and_fit_to_basemesh(add_modifier=False)

                subrig.name = typing.cast(bpy.types.Armature, subrig.data).name = clothes.name + ".rig"

                if mhclo.uuid:
                    GeneralObjectProperties.set_value("uuid", mhclo.uuid, entity_reference=subrig)

                ObjectService.activate_blender_object(clothes, deselect_all=True)

        if subrig:
            clothes.parent = subrig
            subrig.parent = rig
        else:
            clothes.parent = rig

        if interpolate_weights:
            ClothesService.interpolate_weights(basemesh, clothes, rig, mhclo)

        if import_weights:
            ClothesService.load_custom_weights(clothes, rig, subrig, mhclo)

        RigService.ensure_armature_modifier(clothes, rig, subrig=subrig)

    @staticmethod
    def load_custom_weights(clothes: bpy.types.Object, armature_object: bpy.types.Object,
                            subrig: bpy.types.Object | None, mhclo: Mhclo) -> None:
        """Try to load custom weights for the given clothes and rig."""

        armatures = [armature_object]
        if subrig:
            armatures.append(subrig)

        def try_load_weights(suffix: str | None, all: bool = False) -> bool:
            file_name = mhclo.get_weights_filename(suffix)

            if os.path.isfile(file_name):
                RigService.load_weights(armatures, clothes, file_name, all=all, replace=True)
                return True

            return False

        # Load groups matching bones from the common file.
        try_load_weights(None)

        # Load all groups - use for masks not matching the mhmask pattern.
        try_load_weights("force", all=True)

        # Load groups matching bones from the rig-specific file.
        rig_type = RigService.identify_rig(armature_object)
        rig_type = rig_type.replace("rigify_generated", "rigify")

        if "unknown" not in rig_type:
            for try_type in RigService.get_rig_weight_fallbacks(rig_type):
                if try_load_weights(try_type):
                    break

    @staticmethod
    def set_makeclothes_object_properties_from_mhclo(clothes_object: bpy.types.Object, mhclo: Mhclo,
                                                     delete_group_name: str | None = None) -> None:
        """This will update the clothes object's properties with metadata values
        from the mhclo object."""

        from ..ui.create_assets.makeclothes import MakeClothesObjectProperties

        properties = [
            "author",
            "delete_group",
            "description",
            "homepage",
            "license",
            "name",
            "tag",
            "z_depth"
            ]

        for property_name in properties:
            if hasattr(mhclo, property_name):
                value = getattr(mhclo, property_name)
                if value is not None:
                    MakeClothesObjectProperties.set_value(property_name, value, entity_reference=clothes_object)

        if delete_group_name is not None:
            MakeClothesObjectProperties.set_value("delete_group", delete_group_name, entity_reference=clothes_object)

    @staticmethod
    def mesh_is_valid_as_clothes(mesh_object: bpy.types.Object | None, basemesh: bpy.types.Object) -> ClothesValidationReport:
        """
        Validates if the given mesh object can be used as clothes for the provided basemesh.

        Args:
            mesh_object (bpy.types.Object | None): The mesh object to be validated. A None object fails
                the is_valid_object check and the report is returned with everything else at its default.
            basemesh (bpy.types.Object): The base mesh object to compare against.

        Returns:
            dict: A report containing the validation results with the following keys:
                - is_valid_object (bool): Whether the mesh object is a valid MESH type (and not none)
                - has_any_vertices (bool): Whether the mesh object has any vertices.
                - has_any_vgroups (bool): Whether the mesh object has any vertex groups.
                - all_verts_have_max_one_vgroup (bool): Whether all vertices have at most one vertex group.
                - all_verts_have_min_one_vgroup (bool): Whether all vertices have at least one vertex group.
                - all_verts_belong_to_faces (bool): Whether all vertices belong to at least one face.
                - all_faces_same_type (bool): Whether every face has the same number of vertices.
                - all_checks_ok (bool): Whether all validation checks passed.
                - clothes_groups_exist_on_basemesh (bool): Whether the clothes groups exist on the basemesh.
                - objs_same_scale: Whether the clothes object and basemesh have the same scale.
                - warnings (list): A list of warnings encountered during validation.
        """

        report: ClothesValidationReport = {
            "is_valid_object": False,
            "has_any_vertices": False,
            "has_any_vgroups": False,
            "all_verts_have_max_one_vgroup": False,
            "all_verts_have_min_one_vgroup": False,
            "all_verts_belong_to_faces": True,
            "all_faces_same_type": True,
            "all_checks_ok": False,
            "clothes_groups_exist_on_basemesh": True,
            "objs_same_scale": True,
            "warnings": []
            }

        if not mesh_object or mesh_object.type != "MESH":
            return report

        report["is_valid_object"] = True

        mesh_data = typing.cast(bpy.types.Mesh, mesh_object.data)

        if not mesh_data.vertices or len(mesh_data.vertices) < 1:
            return report

        report["has_any_vertices"] = True

        verts_per_face: int | None = None
        for face in mesh_data.polygons:
            # bpy_prop_array declares only foreach_get/foreach_set, so the checker does not consider
            # the fixed size vertex array sized even though it plainly is at runtime.
            n = len(typing.cast(Sequence[int], face.vertices))
            if verts_per_face is None:
                verts_per_face = n
            elif n != verts_per_face:
                report["all_faces_same_type"] = False
                report["warnings"].append("Clothes mesh has mixed tri and quad faces; triangulate or convert to quads before use")
                report["all_checks_ok"] = False
                return report

        xref = MeshCrossRef(mesh_object)
        # MeshCrossRef only leaves these two at None when it reads them back from a cache, which needs
        # both cache_dir and read_cache, neither of which is passed here.
        report["has_any_vgroups"] = len(xref.group_index_to_group_name) > 0
        report["all_verts_have_min_one_vgroup"] = len(typing.cast(Sized, xref.vertices_without_group)) < 1
        report["all_verts_have_max_one_vgroup"] = len(typing.cast(Sized, xref.vertices_with_multiple_groups)) < 1

        _LOG.debug("Faces by vertex", xref.faces_by_vertex)
        for vert_index in range(len(xref.faces_by_vertex)):
            faces = xref.faces_by_vertex[vert_index]
            if len(faces) < 1:
                _LOG.debug("Number of faces for vertex {} is less than 1".format(vert_index))
                report["all_verts_belong_to_faces"] = False

        paired_groups: list[str] = []
        basemesh_groups = {group.name for group in basemesh.vertex_groups}
        for group_name in xref.group_index_to_group_name:
            if group_name not in basemesh_groups:
                report["clothes_groups_exist_on_basemesh"] = False
                report["warnings"].append(f"Vertex group '{group_name}' does not exist on basemesh")
            else:
                paired_groups.append(group_name)

        # Check if the clothes object and basemesh have the same scale
        for axis in range(3):
            clothes_scale = mesh_object.scale[axis]
            basemesh_scale = basemesh.scale[axis]
            if abs(clothes_scale - basemesh_scale) > 0.0001:
                report["objs_same_scale"] = False
                report["warnings"].append(f"Basemesh and clothes scale are different on axis {axis}")

        all_ok = report["is_valid_object"] and report["has_any_vertices"] and report["has_any_vgroups"]
        all_ok = all_ok and report["all_verts_have_max_one_vgroup"] and report["all_verts_have_min_one_vgroup"] and report["all_verts_belong_to_faces"]
        all_ok = all_ok and report["clothes_groups_exist_on_basemesh"] and report["objs_same_scale"]
        report["all_checks_ok"] = all_ok

        cache_dir = LocationService.get_user_cache("basemesh_xref")
        read_cache = os.path.exists(cache_dir)

        basemesh_xref = MeshCrossRef(basemesh, after_modifiers=True, build_faces_by_group_reference=True, cache_dir=cache_dir, write_cache=False, read_cache=read_cache)

        for group_name in paired_groups:
            group_idx = basemesh_xref.group_name_to_group_index[group_name]
            face_ref = basemesh_xref.faces_by_group[group_idx]
            if len(face_ref) < 3:
                report["warnings"].append(f"Basemesh vertex group '{group_name}' has very few faces ({len(face_ref)})")

        return report

    @staticmethod
    def create_mhclo_from_clothes_matching(basemesh: bpy.types.Object, clothes: bpy.types.Object,
                                           properties_dict: dict[str, Any] | None = None,
                                           delete_group: str | None = None, allow_exact: bool = True) -> Mhclo:
        """Create a MHCLO object by matching vertices on the clothes to vertices on the basemesh."""
        mhclo = Mhclo()
        mhclo.verts = dict()
        mhclo.clothes = clothes

        _LOG.debug("Starting match process")

        reference_scale = ClothesService.get_reference_scale(basemesh)

        if properties_dict:
            for key in properties_dict.keys():
                name = str(key)
                if hasattr(mhclo, name):
                    value = properties_dict[key]
                    setattr(mhclo, name, value)

        cache_dir = LocationService.get_user_cache("basemesh_xref")
        read_cache = os.path.exists(cache_dir)

        before = time.time()
        basemesh_xref = MeshCrossRef(basemesh, after_modifiers=True, build_faces_by_group_reference=True, cache_dir=cache_dir, write_cache=False, read_cache=read_cache)
        after = time.time()
        duration = int((after - before) * 1000.0)
        _LOG.debug("basemesh xref duration", duration)

        before = time.time()
        clothes_xref = MeshCrossRef(clothes, after_modifiers=True, build_faces_by_group_reference=True, cache_dir=None, write_cache=False, read_cache=False)
        after = time.time()
        duration = int((after - before) * 1000.0)
        _LOG.debug("clothes xref duration", duration)

        scale_factor = GeneralObjectProperties.get_value("scale_factor", entity_reference=basemesh)

        max_pole = 0
        _LOG.dump("edges by vertex", clothes_xref.edges_by_vertex)
        for edges in clothes_xref.edges_by_vertex:
            _LOG.dump("edges", edges)
            if len(edges) > max_pole:
                max_pole = len(edges)

        if max_pole:
            # Mhclo.max_pole is initialised to None and entities/clothes/mhclo.py is not annotated yet,
            # so the checker has inferred the attribute as None-typed rather than int | None.
            mhclo.max_pole = max_pole  # pyright: ignore[reportAttributeAccessIssue]

        before = time.time()
        for vert in range(len(clothes_xref.vertex_coordinates)):
            before_internal = time.time()
            vmatch = VertexMatch(clothes, vert, clothes_xref, basemesh, basemesh_xref, scale_factor=scale_factor, reference_scale=reference_scale, allow_exact=allow_exact)
            after_internal = time.time()
            duration_internal = int((after_internal - before_internal) * 1000.0)
            _LOG.dump("vmatch", (duration_internal, vmatch.final_strategy))
            mhclo.verts[vert] = vmatch.mhclo_line
        after = time.time()
        duration = int((after - before) * 1000.0)
        _LOG.debug("vert matching total", duration)

        _LOG.debug("delete group", delete_group)

        if delete_group and delete_group in basemesh.vertex_groups:
            mhclo.delete_group = delete_group
            all_verts: list[float] = []
            for vert in MeshService.find_vertices_in_vertex_group(basemesh, delete_group):
                all_verts.append(vert[0])
            all_verts.sort()
            _LOG.dump("All verts", all_verts)
            mhclo.delverts = numpy.sort(numpy.unique(numpy.array(all_verts, dtype=numpy.int32))).tolist()
            mhclo.delete = True
        else:
            _LOG.warn("Delete group not specified or not present", delete_group)

        return mhclo

    @staticmethod
    def get_reference_scale(basemesh: bpy.types.Object, body_part_reference: str = "Torso") -> dict[str, float]:
        """Get a reference scale from a basemesh object."""

        reference_scale: dict[str, float] = {
            "x_scale": 1.0,
            "y_scale": 1.0,
            "z_scale": 1.0
            }

        # Cannot have modifiers which alter the number of vertices
        mesh_object = basemesh.copy()
        mesh_object.data = typing.cast(bpy.types.Mesh, basemesh.data).copy()
        ObjectService.link_blender_object(mesh_object)
        for modifier in mesh_object.modifiers:
            if modifier.type in ["MASK", "SUBSURF"]:
                mesh_object.modifiers.remove(modifier)

        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated_mesh = mesh_object.evaluated_get(depsgraph)
        mesh = evaluated_mesh.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)

        dimensions = CLOTHES_REFERENCE_SCALE[body_part_reference]
        coords: dict[str, Vector] = dict()
        for key in dimensions.keys():
            vertex_index = dimensions[key]
            coords[key] = mesh.vertices[vertex_index].co

        reference_scale["x_scale"] = abs((coords["xmax"] - coords["xmin"]).length)
        reference_scale["y_scale"] = abs((coords["ymax"] - coords["ymin"]).length)
        reference_scale["z_scale"] = abs((coords["zmax"] - coords["zmin"]).length)

        basemesh_scale = 1.0
        scale_prop = GeneralObjectProperties.get_value("scale_factor", entity_reference=basemesh)
        if scale_prop:
            basemesh_scale = float(scale_prop)

        for key in reference_scale.keys():
            scale = reference_scale[key] / basemesh_scale
            if scale < 0.001:
                scale = 1.0
            reference_scale[key] = scale

        for key in dimensions.keys():
            reference_scale[key] = dimensions[key]

        evaluated_mesh.to_mesh_clear()
        ObjectService.delete_object(mesh_object)

        return reference_scale

    @staticmethod
    def create_new_delete_group(basemesh: bpy.types.Object, clothes: bpy.types.Object, mhclo: Mhclo,
                                group_name: str = "Delete") -> None:
        """
        Creates a new delete group on the given basemesh based on which vertices are covered by the clothes.

        Args:
            basemesh (bpy.types.Object): The basemesh object. This needs to be a valid MakeHuman basemesh object.
            clothes (bpy.types.Object): The clothes object. This needs to match the mesh in the mhclo object
            mhclo (mpfb.entities.clothes.mhclo.Mhclo): A mhclo object describing the matching between the clothes and the base mesh.

        Returns:
            None.
        """
        if not basemesh or not clothes or not mhclo:
            raise ValueError("basemesh, clothes and mhclo must be valid objects")

        if basemesh.type != "MESH" or clothes.type != "MESH":
            raise ValueError("basemesh and clothes must be mesh objects")

        if not mhclo.verts or len(mhclo.verts.keys()) < 1:
            raise ValueError("This MHCLO object does not seem to have been populated with matchings")

        _LOG.dump("mhclo.verts", mhclo.verts)

        clothes_vertices = typing.cast(bpy.types.Mesh, clothes.data).vertices

        if len(mhclo.verts.keys()) != len(clothes_vertices):
            _LOG.error("len mhclo.verts", len(mhclo.verts))
            _LOG.error("len clothes.data.vertices", len(clothes_vertices))
            raise ValueError("The clothes mesh does not have the same number of vertices as the MHCLO object")

        all_verts_raw: list[int] = []
        for vert_idx in mhclo.verts:
            vert_match = mhclo.verts[vert_idx]
            all_verts_raw.extend(vert_match["verts"])

        all_verts = numpy.sort(numpy.unique(numpy.array(all_verts_raw, dtype=numpy.int32))).tolist()

        _LOG.debug("Vertices belonging to a match", len(all_verts))

        # At this point the "all_verts" list contains the indices of the vertices in the clothes mesh which have been
        # matched by the MHCLO. This is likely to be patchy, especially where the base mesh is denser than the clothes.
        #
        # We will thus extend the list to also include all other verts which belong to a face which was touched by
        # the first set

        face_verts_raw: list[int] = []

        basemesh_polygons = typing.cast(bpy.types.Mesh, basemesh.data).polygons

        for vert in all_verts:
            for polygon in basemesh_polygons:
                polygon_vertices = typing.cast(Sequence[int], polygon.vertices)
                if vert in polygon_vertices:
                    face_verts_raw.extend(list(polygon_vertices))

        face_verts = numpy.sort(numpy.unique(numpy.array(face_verts_raw, dtype=numpy.int32))).tolist()

        _LOG.debug("Vertices belonging to a relevant face", len(face_verts))

        if group_name in basemesh.vertex_groups:
            _LOG.debug("Deleting existing group", group_name)
            basemesh.vertex_groups.remove(basemesh.vertex_groups[group_name])

        delete_group = basemesh.vertex_groups.new(name=group_name)
        delete_group.add(face_verts, 1.0, "REPLACE")
