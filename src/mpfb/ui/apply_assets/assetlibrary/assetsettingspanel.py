"""This file contains the asset settings panel."""

from .... import ClassManager
from ....services import LogService
from ....services import LocationService
from ....services import UiService
from ....services import AssetService
from ....services import SceneConfigSet
from ...abstractpanel import Abstract_Panel
import os, bpy

_LOG = LogService.get_logger("assetlibrary.assetsettingspanel")

_LOC = os.path.dirname(__file__)
ASSET_SETTINGS_PROPERTIES_DIR = os.path.join(_LOC, "properties")
ASSET_SETTINGS_PROPERTIES = SceneConfigSet.from_definitions_in_json_directory(ASSET_SETTINGS_PROPERTIES_DIR, prefix="ASLS_")

_CURRENT_SECOND_ROOT = None

ASSET_PACK_STATUS = {
    "status": None,
    "mh2_duplicate_of": None,
    "mh2_skipped_types": []
    }
"""What the last asset pack install left for Library Settings to explain.

"status" holds a failure code from AssetService.install_asset_pack_zip(), or None when the last
install did not fail. The two mh2_ keys are not failures: they carry what a converted MakeHuman 2
pack cost the user, which is worth saying even though the install succeeded. They are drawn as
notices rather than under the "FOUND ERROR" heading."""

class MPFB_PT_Asset_Settings_Panel(Abstract_Panel):
    """Settings for loading asset files."""

    bl_label = "Library Settings"
    bl_category = UiService.get_value("CLOTHESCATEGORY")
    bl_options = {'DEFAULT_CLOSED'}
    bl_parent_id = "MPFB_PT_Assets_Panel"

    def _draw_mhclo(self, scene, layout):
        box = layout.box()
        box.label(text="Clothes, Bodyparts & Proxies")
        ASSET_SETTINGS_PROPERTIES.draw_properties(scene, box, [
            "fit_to_body",
            "mask_base_mesh",
            "delete_group",
            "specific_delete_group",
            "set_up_rigging",
            "interpolate_weights",
            "import_subrig",
            "import_weights",
            "add_subdiv_modifier",
            "subdiv_levels",
            "makeclothes_metadata"
            ])

    def _draw_materials(self, scene, layout):
        box = layout.box()
        box.label(text="Materials")
        ASSET_SETTINGS_PROPERTIES.draw_properties(scene, box, [
            "skin_type",
            "clothes_type",
            "eyes_type",
            "material_instances"
            ])

    def _advanced(self, scene, layout):
        box = layout.box()
        box.label(text="Advanced")
        ASSET_SETTINGS_PROPERTIES.draw_properties(scene, box, ["override_bake_check"])

    def _second_root(self, scene, layout):
        box = layout.box()
        box.label(text="Asset roots")
        ASSET_SETTINGS_PROPERTIES.draw_properties(scene, box, ["second_root"])

    def _assets(self, scene, layout):
        box = layout.box()
        box.label(text="Install assets")
        ASSET_SETTINGS_PROPERTIES.draw_properties(scene, box, ["check_zip"])
        if ASSET_PACK_STATUS["status"] is not None:
            box.label(text="FOUND ERROR:")
            if ASSET_PACK_STATUS["status"] == "MACOS":
                box.label(text="Asset pack contains MACOS")
                box.label(text="metadata, which is a strong")
                box.label(text="indication it has been")
                box.label(text="corrupted by Safari.")
                box.label(text="Switch off auto-unpacking")
                box.label(text="and/or auto-opening zips")
                box.label(text="in Safari and download")
                box.label(text="the asset pack zip again.")
            if ASSET_PACK_STATUS["status"] == "STRUCTURE":
                box.label(text="Something looking like a")
                box.label(text="pack name was found at")
                box.label(text="root level in this zip.")
                box.label(text="Was it re-packaged with")
                box.label(text="one directory level")
                box.label(text="too many?")
            if ASSET_PACK_STATUS["status"] == "NO_PACKS":
                box.label(text="There is no packs dir")
                box.label(text="at root level in this zip.")
                box.label(text="This makes it unlikely")
                box.label(text="that it is a valid")
                box.label(text="asset pack.")
            if ASSET_PACK_STATUS["status"] == "MH2_BAD_MANIFEST":
                box.label(text="This looks like a")
                box.label(text="MakeHuman 2 asset pack,")
                box.label(text="but its manifest.json")
                box.label(text="could not be read.")
                box.label(text="Nothing was installed.")
            if ASSET_PACK_STATUS["status"] == "MH2_NOTHING_USABLE":
                box.label(text="This MakeHuman 2 asset")
                box.label(text="pack contains nothing")
                box.label(text="MPFB can use. Expressions")
                box.label(text="and saved models are in")
                box.label(text="formats MPFB does not")
                box.label(text="share. Nothing was")
                box.label(text="installed.")
            if ASSET_PACK_STATUS["status"] == "MH2_UNSAFE_PATH":
                box.label(text="This MakeHuman 2 asset")
                box.label(text="pack holds a file name")
                box.label(text="which would be written")
                box.label(text="outside the asset")
                box.label(text="directory. It was")
                box.label(text="refused and nothing")
                box.label(text="was installed.")
            if ASSET_PACK_STATUS["status"].startswith("MH2_ERROR"):
                box.label(text="An error occurred while")
                box.label(text="converting the MakeHuman 2")
                box.label(text="asset pack to the layout")
                box.label(text="MPFB uses.")
            if ASSET_PACK_STATUS["status"] == "MH2":
                box.label(text="This is a MakeHuman 2")
                box.label(text="asset pack. It is")
                box.label(text="converted on install,")
                box.label(text="unless the check mode")
                box.label(text="above is set to install")
                box.label(text="the zip verbatim.")
            if "INVALID_ZIP" in ASSET_PACK_STATUS["status"]:
                box.label(text="Broken zip file was not")
                box.label(text="possible to open.")
            if ASSET_PACK_STATUS["status"] == "UNKNOWN":
                box.label(text="Something unforeseen was")
                box.label(text="wrong with the zip file.")
            if ASSET_PACK_STATUS["status"] == "FIX_FAILED":
                box.label(text="Could not automatically fix")
                box.label(text="the zip structure. No packs")
                box.label(text="directory was found at any")
                box.label(text="expected location.")
            if ASSET_PACK_STATUS["status"].startswith("FIX_ERROR"):
                box.label(text="An error occurred while")
                box.label(text="trying to fix the zip.")
            if ASSET_PACK_STATUS["status"].startswith("EXTRACT_ERROR"):
                box.label(text="Could not extract the")
                box.label(text="zip into the user data")
                box.label(text="directory. It may be full")
                box.label(text="or not writable.")
        self._mh2_notices(box)
        box.operator("mpfb.load_pack")
        box.operator("mpfb.install_target")

    def _mh2_notices(self, box):
        """Explain what a converted MakeHuman 2 pack cost the user, when the last install was one.

        These are not errors. A pack whose models/ was dropped has installed successfully, and a
        pack duplicating an installed one has installed exactly what the user asked for -- but in
        both cases the consequence is invisible in the asset library itself, so it is said here.
        """
        duplicate_of = ASSET_PACK_STATUS.get("mh2_duplicate_of")
        skipped_types = ASSET_PACK_STATUS.get("mh2_skipped_types")

        if duplicate_of:
            box.label(text="NOTE: DUPLICATE PACK")
            box.label(text="The MakeHuman 2 pack was")
            box.label(text="converted and installed,")
            box.label(text="but every asset in it is")
            box.label(text="already provided by the")
            box.label(text="installed pack")
            box.label(text=str(duplicate_of))
            box.label(text="The library will now hold")
            box.label(text="near-duplicate entries")
            box.label(text="for all of them.")

        if skipped_types:
            box.label(text="NOTE: SKIPPED ASSET TYPES")
            box.label(text="The MakeHuman 2 pack held")
            box.label(text="asset types MPFB has no")
            box.label(text="destination for. The rest")
            box.label(text="of the pack installed.")
            box.label(text="Left out:")
            for skipped in skipped_types:
                box.label(text="  " + str(skipped))

    def draw(self, context):
        _LOG.enter()
        layout = self.layout
        scene = context.scene
        self._draw_materials(scene, layout)
        self._draw_mhclo(scene, layout)
        self._assets(scene, layout)
        self._second_root(scene, layout)

        global _CURRENT_SECOND_ROOT

        if _CURRENT_SECOND_ROOT is None:
            _CURRENT_SECOND_ROOT = LocationService.get_second_root()

        sr = ASSET_SETTINGS_PROPERTIES.get_value("second_root", entity_reference=bpy.context.scene)
        if sr != _CURRENT_SECOND_ROOT:
            _LOG.debug("Second root changed", sr)
            AssetService.update_all_asset_lists()
            _CURRENT_SECOND_ROOT = sr

        self._advanced(scene, layout)

ClassManager.add_class(MPFB_PT_Asset_Settings_Panel)

