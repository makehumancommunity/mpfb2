"""This file handles addon preferences for MPFB."""

import bpy


def update_second_root(self, context):
    from .services import LocationService


def update_mh_data(self, context):
    from .services import LocationService
    LocationService.update_mh_data()


class MpfbPreferences(bpy.types.AddonPreferences):
    """Preferences for MPFB"""

    bl_idname = __package__

    #===========================================================================
    # multi_panel: bpy.props.BoolProperty(
    #     name="UI layout with multiple panels",
    #     description="Use a layout with multiple panels, such as one for targets, one for materials and so on, rather than everything in a single panel.",
    #     default=False
    # )
    #===========================================================================

    mpfb_show_start_here: bpy.props.BoolProperty(
        name="Show the \"Start here\" panel",
        description="Show the introductory \"Start here\" panel at the top of the MPFB tab. Uncheck it to hide the panel, or check it to bring it back",
        default=True
    )

    # The default below is duplicated as _DEFAULT_BOILERPLATE_TAGS in services/assetservice.py, which
    # is where the preference is read and where the fallback for an unset preference lives. A props
    # default has to be a literal here, so the two cannot be the same object. A unit test asserts
    # that they are at least the same string.
    mpfb_boilerplate_tags: bpy.props.StringProperty(
        name="Tags excluded from suggestions",
        description="A comma-separated list of tags which the asset library's tag filter should not suggest. Such a tag can still be typed in full in order to filter on it, and is still shown on the assets carrying it. Empty the field to have every tag suggested",
        default="makehuman™"
    )

    mpfb_user_data: bpy.props.StringProperty(
        name="Path to MPFB user data",
        description="If you want to store MPFB user data somewhere other than in the default location, you can enter the path to an existing directory here",
        default=""
    )

    mpfb_second_root: bpy.props.StringProperty(
        name="Secondary asset root",
        description="If you want to discover assets from an additional directory, enter the path here. This should be equivalent of a \"data\" directory, ie it should contain subdirs \"clothes\", \"hair\" and so on. Note that only mesh and material assets will be found here",
        default="",
        update=update_second_root
    )

    mh_user_data: bpy.props.StringProperty(
        name="Path to MakeHuman user data",
        description="If you want to use assets and models created from or downloaded with MakeHuman, you can specify the path to the data directory here. It is usually ~/Documents/makehuman/v1py3/data or something looking like that",
        default="",
        update=update_mh_data
    )

    mh_auto_user_data: bpy.props.BoolProperty(
        name="Autodiscover path to MakeHuman user data",
        description="If the path to the MakeHuman user data directory is not specified, then try to figure it out automatically. If the path is explicitly set, this setting will have no effect",
        default=False
    )

    mpfb_codechecks: bpy.props.BoolProperty(
        name="Dynamically perform code checks on startup",
        description="This is mainly geared towards developers. Enable this to output warnings to the log for when an operator or a panel does not use code robustness wrappers",
        default=False
    )

    mpfb_shelf_label: bpy.props.StringProperty(
        name="Shelf label",
        description="If you want to use a different name for the MPFB shelf tab, you can enter any non-empty string here",
        default=""
    )

    def draw(self, context):
        layout = self.layout
        # These settings take effect immediately, so they are drawn above the warning about restarting
        layout.prop(self, 'mpfb_show_start_here')
        layout.prop(self, 'mpfb_boilerplate_tags')
        layout.label(text='You need to restart blender before some of these changes come into effect.')
        layout.label(text='Remember to save preferences before restarting.')
#        layout.prop(self, 'multi_panel')
        layout.prop(self, 'mpfb_user_data')
        layout.prop(self, 'mpfb_second_root')
        layout.prop(self, 'mpfb_codechecks')
        layout.prop(self, 'mpfb_shelf_label')
        layout.prop(self, 'mh_user_data')
        layout.prop(self, 'mh_auto_user_data')
