"""Code to aid in building objects for the ``$lib.stix`` Storm library."""

import copy
import json
import os
import pathlib
import tempfile

from .. import errors, utils
from . import storm_mapping

BLANK_CONF = {
    "addbundle": True,
    "bundle": {},
    "objects": {},
    "relationships": [],
}
"""A blank ``$lib.stix.import.config()``."""


class BundleConf:
    """Create a ``$lib.stix.import.config()`` compatible config from storm files.

    Call :meth:`load` before saving or using the configuration. Each instance
    owns its configuration; repeated loads replace it atomically. Invalid Storm
    or unreadable files leave the previous configuration unchanged.

    Parameters
    ----------
    storm_path : str, optional
        The path the to folder containing Storm code. By default the Storm code
        packaged with stormlibpp is used.
    default : bool, optional
        Whether to build the default import config dict packaged with stormlibpp.
        Ignores ``storm_path`` if True. By default True, unless ``storm_path`` is
        given - then it's False.
    out : str, optional
        The path to save output in, by default "bundle_conf.json".
    map : dict, optional
        A custom mapping of ``$lib.stix.import.config()`` to Storm files. By
        default ``storm_mapping.MAP``. See ``storm_mapping.MAP`` docstrings for details.
    """

    def __init__(
        self,
        storm_path: str | None = None,
        default: bool | None = None,
        out: str = "bundle_conf.json",
        map: dict = storm_mapping.MAP,
    ) -> None:
        self.default = storm_path is None if default is None else bool(default)

        if self.default or storm_path is None:
            self.path = (pathlib.Path(__file__).parent / "storm").expanduser().resolve()
        else:
            self.path = pathlib.Path(storm_path).expanduser().resolve()

        self.out = pathlib.Path(out).expanduser().resolve()

        self.map = copy.deepcopy(map)

        self.bundle_conf = copy.deepcopy(BLANK_CONF)

    def __repr__(self):
        return ("BundleConf(storm_path='{p}', out='{o}', default={d}, map={m})").format(
            p=self.path,
            o=self.out,
            d=self.default,
            m="{Default Map}" if self.map == storm_mapping.MAP else "{Custom Map}",
        )

    def __str__(self) -> str:
        return json.dumps(self.bundle_conf)

    def _load_storm(self, key: str, rel_path: str):
        path = str(self.path / key / rel_path)

        try:
            with open(path, "r", encoding="utf-8") as fd:
                storm = fd.read()
                utils.chk_storm_syntax(storm)
        except OSError as err:
            raise errors.BundleConfLoadStormError(
                f"Unable to load the Storm code from {path}: {err}"
            ) from err
        except errors.StormSyntaxError as err:
            raise errors.BundleConfLoadStormError(
                f"Storm syntax error in {path}: {err}"
            ) from err

        return storm

    def load(self):
        """Build the config from the Storm files named in the map.

        Raises
        ------
        BundleConfLoadStormError
            If a Storm file can't be read, has a syntax error, or the map is malformed.
        """
        try:
            bundle_conf = self._load()
        except (AttributeError, KeyError, TypeError) as err:
            raise errors.BundleConfLoadStormError(
                f"Malformed Storm Stix bundle config map: {err!r}"
            ) from err
        self.bundle_conf = bundle_conf

    def _load(self) -> dict:
        bundle_conf = copy.deepcopy(BLANK_CONF)
        for key, val in self.map.items():
            if key == "bundle":
                bundle_conf[key].update({"storm": self._load_storm(key, val)})
            elif key == "relationships":
                for item in val:
                    bundle_conf[key].append(
                        {
                            "type": copy.deepcopy(item["type"]),
                            "storm": self._load_storm(key, item["storm"]),
                        }
                    )
            elif key == "objects":
                for item in val:
                    bundle_conf[key].update(
                        {item: {"storm": self._load_storm(key, val[item])}}
                    )
        return bundle_conf

    def save(self, out: str | pathlib.Path = ""):
        """Save the config as JSON to ``out``, or the path given at creation.

        The file is replaced atomically. A failed save leaves an existing file as it was.

        Raises
        ------
        BundleConfSaveError
            If the config can't be serialized or written.
        """
        path = pathlib.Path(out if out else self.out)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as fd:
                tmp = fd.name
                json.dump(self.bundle_conf, fd, indent=2)
            if path.exists():
                os.chmod(tmp, path.stat().st_mode & 0o7777)
            else:
                umask = os.umask(0)
                os.umask(umask)
                os.chmod(tmp, 0o666 & ~umask)
            os.replace(tmp, path)
        except (TypeError, ValueError, OSError) as err:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            raise errors.BundleConfSaveError(
                f"Unable to save the Storm Stix bundle config to {path}: {err}"
            ) from err
