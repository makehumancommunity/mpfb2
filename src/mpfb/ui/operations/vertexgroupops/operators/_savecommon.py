"""Logic shared by the save and the overwrite operator.

The two differ only in where the destination path comes from: a new file named in the panel, or an
already saved file picked from the load list. Everything else -- which group is being saved,
reading its membership, writing it and reporting the result -- is the same, and lives here.
"""

from .....services import LogService
from ....mpfbcontext import MpfbContext
from .. import vertexgroupio

_LOG = LogService.get_logger("vertexgroupops.savecommon")

NO_UUID_MESSAGE = ("This mesh has no uuid, so there is nowhere to save the group. "
                   "Use the \"Generate UUID\" button on the MakeClothes panel to give it one.")


def context_for(context):
    """The flattened context carrying this panel's scene properties."""
    from ..vertexgroupopspanel import VERTEX_GROUP_PROPERTIES  # pylint: disable=C0415

    return MpfbContext(context=context, scene_properties=VERTEX_GROUP_PROPERTIES)


def resolve_source_group(operator, blender_object, group_name):
    """Check that the group chosen in the save dropdown is usable, reporting on the operator.

    Returns the group name, or None when there is nothing to save. The dropdown is rebuilt on every
    redraw, so the stored value can name a group which has since been renamed or removed.
    """
    if not group_name:
        operator.report({'ERROR'}, "A vertex group must be chosen from the list")
        return None

    group_name = str(group_name)

    if blender_object.vertex_groups.get(group_name) is None:
        operator.report({'ERROR'}, "This mesh has no vertex group called \"" + group_name + "\"")
        return None

    return group_name


def save_group_to_file(operator, blender_object, group_name, file_path):
    """Write the named vertex group of the object to the given path, reporting on the operator.

    Returns True when a file was written. The weights are not part of the file format, so a group
    whose members are not all at weight 1.0 is saved anyway, with a warning that says so rather
    than losing the falloff silently.
    """
    with vertexgroupio.object_mode(blender_object):
        indices, has_falloff = vertexgroupio.collect_group_indices(blender_object, group_name)

        if not indices:
            operator.report({'ERROR'}, "The vertex group \"" + group_name + "\" has no vertices in it")
            return False

        try:
            vertexgroupio.write_vertex_group_file(file_path, indices)
        except OSError as exception:
            operator.report({'ERROR'}, "Could not write " + file_path + ": " + str(exception))
            return False

    if has_falloff:
        operator.report({'WARNING'}, "Some vertices in \"" + group_name + "\" had a weight other than 1.0. "
                        "Only the membership was saved, so the falloff was dropped.")

    operator.report({'INFO'}, "Saved vertex group \"" + group_name + "\" with " + str(len(indices))
                    + " vertices as " + file_path)

    _LOG.debug("Saved vertex group", (group_name, file_path, len(indices)))

    return True
