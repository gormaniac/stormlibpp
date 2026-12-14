"""Change a project's version in pyproject.toml and the package's ``__init__.py``.

Intended to be executed from project root.

Nothing is written unless both files can be updated, and each file is replaced
atomically.
"""

import os
import re
import sys
import tempfile

import tomlkit

PYPROJECT = "pyproject.toml"
PYVERSIONRE = re.compile(r"""^(__version__\s*=\s*)(["'])[^"'\n]*\2""", re.MULTILINE)
VERSIONRE = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+!_-]*")


def write(path: str, data: str) -> None:
    """Replace the file at ``path`` with ``data``, without truncating it first."""

    dirn = os.path.dirname(os.path.abspath(path))
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=dirn, suffix=".tmp", delete=False
    ) as fd:
        tmp = fd.name
        fd.write(data)

    try:
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
    except OSError:
        os.unlink(tmp)
        raise


def main(argv: list[str]) -> int:
    try:
        new_ver = argv[0]
    except IndexError:
        print("Must specify a version!")
        return 1

    if not VERSIONRE.fullmatch(new_ver):
        print(f"{new_ver!r} is not a valid version!")
        return 1

    with open(PYPROJECT, "r", encoding="utf-8") as fd:
        toml = tomlkit.load(fd)

    pkginit = f"src/{toml['project']['name']}/__init__.py"

    with open(pkginit, "r", encoding="utf-8") as fd:
        data = fd.read()

    # NOTE - A function is used so nothing in the version is treated as a regex escape.
    new_data, count = PYVERSIONRE.subn(
        lambda match: f"{match.group(1)}{match.group(2)}{new_ver}{match.group(2)}",
        data,
        count=1,
    )

    if not count:
        print(f"Unable to find a __version__ to change in {pkginit}!")
        return 1

    toml["project"]["version"] = new_ver

    write(PYPROJECT, tomlkit.dumps(toml))
    write(pkginit, new_data)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
