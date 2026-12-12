"""The MHMAT material file: parsing it, reading values out of it and writing it back."""

import re, os, typing
from typing import Any
from .mhmatkeys import MHMAT_KEY_GROUPS, MHMAT_NAME_TO_KEY, parse_alias
from .mhmatkeytypes import MhMatFileKey, MhMatValue
from ...services import SocketService
from ...services import LogService

_LOG = LogService.get_logger("material.mhmaterial")

class MhMaterial:

    """An MHMAT material, as a dict of parsed key/value pairs.

    Populate it from a file with ``populate_from_mhmat()`` or from a running MakeHuman with one of
    the two socket calls, read values back out with ``get_value()``, and serialise it with
    ``as_mhmat()``."""

    location: str
    """The directory of the last file read, used to resolve relative texture paths.

    Annotated on the class rather than assigned in ``__init__()`` because that is where the code
    puts it: only ``populate_from_mhmat()`` sets it, and only ``_parse_material_line()`` reads it,
    which nothing but ``populate_from_mhmat()`` calls. An instance populated over the socket
    therefore never has the attribute at all."""

    def __init__(self) -> None:

        self._settings: dict[str, Any] = dict()
        self._shader_config: dict[str, Any] = dict()

        # TODO: handle litsphere and shaderconfig
        self.lit_sphere: dict[str, Any] = dict()
        self.shader_config: dict[str, Any] = dict()

    def _parse_material_line(self, line: str) -> None:
        match = re.search(r'^([a-zA-Z]+)\s+(.*)$', line)
        if match:
            key = match.group(1)
            origkey = match.group(1)

            if key:
                key = parse_alias(key)

            key_lower = key.lower()
            value: MhMatValue = None

            if key_lower in MHMAT_NAME_TO_KEY:
                key_obj = MHMAT_NAME_TO_KEY[key_lower]
                key_correct_case = key_obj.key_name
                if key != key_correct_case:
                    _LOG.debug("Autofixing case: " + key + " -> " + key_correct_case)
                    key = key_correct_case
                if key != origkey:
                    _LOG.warn("Patching input material line to cater for non-normalized key", (origkey, key))
                    line = line.replace(str(origkey), str(key))
                if isinstance(key_obj, MhMatFileKey):
                    (used_key, value) = key_obj.parse_file(line, self.location)
                else:
                    (used_key, value) = key_obj.parse(line)
                _LOG.debug("actual key from key object", used_key)
            else:
                if key not in ["shader", "shader_config", "shaderConfig"]:
                    _LOG.warn("Not a valid key: ", key)
            #
            # handle multiple occurences of tag (create a comma-separated entry)
            #
            # The two casts below take the parsed value without testing the None which every parser
            # in mhmatkeytypes returns for a line its own regex rejects, and both cases are
            # reachable from a hand written material file. A second "tag" line carrying no value,
            # after a first one which did, is a TypeError on the concatenation; a "shaderParam"
            # line which does not carry exactly two arguments is a TypeError on the subscript. A
            # value test in each branch is the fix, and is a logic change rather than an
            # annotation, so the casts only record what the code already assumes.
            if key == 'tag':
                if key in self._settings and self._settings[key]:
                    self._settings[key] += ", " + typing.cast(str, value)
                else:
                    self._settings[key] = value
            elif key == 'shaderParam':
                shader_param = typing.cast(list[str], value)
                if shader_param[0] == "litsphereTexture":
                    match = re.search(r'^litspheres\/(.*)\.png$', shader_param[1])
                    if match:
                        self._settings["litsphereTexture"] = match.group(1)
                        _LOG.debug("litsphereTexture", self._settings["litsphereTexture"])
            else:
                self._settings[key] = value
        else:
            if line.startswith("shader"):
                # TODO: check for shader_config, shader
                pass
            else:
                _LOG.warn("Unparseable line:", line)

    def populate_from_mhmat(self, file_name: str) -> None:
        """Read and parse an MHMAT file, adding everything it declares to this material."""

        full_path = os.path.abspath(file_name)
        file_location = os.path.dirname(full_path)
        self.location = file_location

        with open(full_path, 'r') as f:
            line = f.readline()
            while line:
                parsed_line = line.strip()
                if parsed_line and not parsed_line.startswith("#") and not parsed_line.startswith("/"):
                    self._parse_material_line(line)
                line = f.readline()
        _LOG.dump("Final material:", self._settings)

    def _populate(self, material_info: dict[str, Any], load_mhmat_if_provided: bool = False) -> None:
        _LOG.dump("material_info", material_info)
        if "materialFile" in material_info and str(material_info["materialFile"]).strip() and load_mhmat_if_provided:
            self.populate_from_mhmat(material_info["materialFile"])
        else:
            for key in material_info:
                if key != "materialFile":
                    self._settings[key] = material_info[key]
            _LOG.dump("Final material:", self._settings)

    def populate_from_body_material_socket_call(self, load_mhmat_if_provided: bool = False) -> None:
        """Populate this material from the body material of a running MakeHuman, over the socket."""
        # A socket call MakeHuman declines answers with an empty payload, which arrives here as
        # None, and _populate() iterates whatever it is handed. The cast records that this method
        # assumes a reply; checking for the refusal, and reporting the reason MakeHuman sent with
        # it, is a logic change rather than an annotation.
        material_info = typing.cast(dict[str, Any], SocketService.get_body_material_info())
        self._populate(material_info, load_mhmat_if_provided)

    def populate_from_proxy_material_socket_call(self, uuid: str, load_mhmat_if_provided: bool = False) -> None:
        """Populate this material from a proxy material of a running MakeHuman, over the socket."""
        # See the note in populate_from_body_material_socket_call() for the cast.
        material_info = typing.cast(dict[str, Any], SocketService.get_proxy_material_info(uuid))
        self._populate(material_info, load_mhmat_if_provided)

    def get_value(self, mhmat_key_name: str, case_insensitive: bool = True) -> Any:
        """Return the value stored for a key, or None if it is absent or was never given a value.

        The return is Any because it is whatever the key's own parser produced: a str, a float, a
        bool, or a list of either floats or strings, depending entirely on which key was asked
        for. See ``mhmatkeytypes.MhMatValue`` for the full set."""
        if mhmat_key_name in self._settings and self._settings[mhmat_key_name]:
            _LOG.debug("value existed with current case", (mhmat_key_name, self._settings[mhmat_key_name]))
            return self._settings[mhmat_key_name]

        if case_insensitive:
            requested_name = str(mhmat_key_name).lower().strip()
            for key in self._settings.keys():
                existing_name = str(key).lower().strip()
                _LOG.debug("Checking for match", (requested_name, existing_name, key))
                if requested_name == existing_name and self._settings[key]:
                    _LOG.debug("value existed with different case", (mhmat_key_name, requested_name, self._settings[key]))
                    return self._settings[key]
        else:
            _LOG.debug("Will not check different case")

        _LOG.debug("Value did not exist or was not set", mhmat_key_name)

        return None

    def get_numeric_value(self, mhmat_key_name: str, default: float) -> float:
        """Return a numeric key's value, counting zero as a value rather than as absence.

        get_value() reports a key whose value is falsy as absent. That is harmless for a texture
        path, where the empty string and "not given" mean the same thing, but it is wrong for a
        number: "metallic 0" and "roughness 0" are things a material says about itself, and a
        caller which has to fill in a default for silence would otherwise override them. This is
        the reading to use wherever a float is wanted and silence has a meaningful default.

        Args:
            mhmat_key_name (str): The key to read, in any case.
            default (float): What to return when the material says nothing about the key, or says
                something which is not a number.

        Returns:
            float: The value the material gives for the key, or the default.
        """
        requested_name = str(mhmat_key_name).lower().strip()
        for key, value in self._settings.items():
            if str(key).lower().strip() != requested_name:
                continue
            if isinstance(value, bool) or value is None:
                # A bool is an int to python, but no numeric MHMAT key is written as true/false,
                # so a bool here means the material used the name for something else entirely.
                break
            try:
                return float(value)
            except (TypeError, ValueError):
                _LOG.warn("Numeric key did not hold a number", (mhmat_key_name, value))
                break
        return float(default)

    def as_mhmat(self) -> str:
        """Serialise this material to the text of an MHMAT file."""
        mat = "# This is a material for MakeHuman or MPFB\n"

        for key_group in MHMAT_KEY_GROUPS:
            mat = mat + "\n// " + key_group + "\n\n"
            for key_name_lower in MHMAT_NAME_TO_KEY.keys():
                key_obj = MHMAT_NAME_TO_KEY[key_name_lower]
                key_name = key_obj.key_name
                if key_obj.key_group == key_group and key_name in self._settings and not self._settings[key_name] is None:
                    if key_name == "tag":
                        for elem in self._settings["tag"].split(","):
                            mat = mat + "tag " + elem.strip() + "\n"
                    else:
                        mat = mat + key_name + " " + key_obj.as_string(self._settings[key_name]) + "\n"

        mat = mat + "\n"
        mat = mat + "// Shader properties (only affects how things look in MakeHuman)\n\n"

        # Nothing anywhere in MPFB writes lit_sphere or shader_config, so both are always the empty
        # dicts __init__() made and neither block below runs. The lit_sphere one could not run as
        # written in any case: it interpolates the dict itself into the path rather than a texture
        # name. The litsphere a parsed material does carry is in _settings["litsphereTexture"] and
        # is written by the key group loop above, as one of the "Various" keys.
        if self.lit_sphere:
            mat = mat + "shader shaders/glsl/litsphere\n"
            mat = mat + "shaderParam litsphereTexture litspheres/" + str(self.lit_sphere) + ".png\n"
        for key in self.shader_config.keys():
            mat = mat + "shader_config " + key + " " + str(self.shader_config[key]) + "\n"

        mat = mat + "\n"
        mat = mat + "// The following settings would also have been valid, but do currently not have a value\n//\n"
        for key_name in MHMAT_NAME_TO_KEY.keys():
            key_obj = MHMAT_NAME_TO_KEY[key_name]
            key = key_obj.key_name
            if key not in self._settings or self._settings[key] is None:
                mat = mat + "// " + key + "\n"

        return mat
