"""Miscellaneous functions that are helpful for working with Storm/Synapse."""


import argparse
from collections.abc import Iterator
import csv
import getpass
import json
import functools
import os

import synapse.cortex as s_cortex
import synapse.exc as s_exc
import synapse.lib.parser as s_parser

from . import errors
from .httpcore import HttpCortex
from .telepath import tpath_proxy_contextmanager


def absjoin(*paths: str) -> str:
    """Join paths with os.path.join and then pass it to os.path.abspath.

    Parameters
    ----------
    paths : list[str]
        The path strings to join together, as would be passed to ``os.path.join``.

    Returns
    -------
    str
        The absolute path derived from the joined ``paths``.
    """

    return os.path.abspath(os.path.join(*paths))


def add_parser_parents(
    parser: argparse.ArgumentParser, parents: argparse.ArgumentParser
) -> argparse.ArgumentParser:
    """Add parent parsers to an ArgumentParser after it is created.

    Implementation borrowed from the init of ``argparse.ArgumentParser``.
    """

    for parent in parents:
        parser._add_container_actions(parent)
        try:
            defaults = parent._defaults
        except AttributeError:
            pass
        else:
            parser._defaults.update(defaults)
    
    return parser


def chk_storm_syntax(storm: str) -> None:
    """Check if the given Storm code has valid syntax, raise exception if not.

    Raises
    ------
    StormSyntaxError
        If a Storm syntax error was found in the given Storm code. Its message has
        the parser's message, which says what was wrong and at which line and column.
        The ``synapse.exc.BadSyntax`` error is its second argument and ``__cause__``.
    """

    try:
        s_parser.parseQuery(storm)
    except s_exc.BadSyntax as err:
        mesg = err.get("mesg")
        if not mesg:
            mesg = f"at line {err.get('line')}, column {err.get('column')}"
        raise errors.StormSyntaxError(f"Storm Syntax Error: {mesg}", err) from err


def csv_genr(fd: str) -> Iterator[list[str]]:
    """Read a CSV from fd and yield each row."""

    for row in csv.reader(fd):
        yield row


def endswith(text: str, items: list[str]) -> bool:
    """Check if text ends with any of items."""

    for item in items:
        if text.endswith(item):
            return True
    return False


def startswith(text: str, items: list[str]) -> bool:
    """Check if text starts with any of items."""

    for item in items:
        if text.startswith(item):
            return True
    return False


def get_cortex_creds(_user: str | None = None) -> tuple[str, str]:
    """Get credentials to use when connecting to a Cortex over HTTP.

    If ``_user`` is set, it overrides any other options to get a username.
    Otherwise use the value of the ``CORTEX_USER`` environment variable. If that
    is also empty, prompt for a username. A default option is given to the user
    at the prompt, it is the return of ``getpass.getuser()``.

    The password is read from the ``CORTEX_PASS`` environment variable and the
    user is prompted if this is empty.
    """

    if _user:
        username = _user
    elif envusr := os.environ.get("CORTEX_USER"):
        username = envusr
    else:
        gpusr = getpass.getuser()
        inusr = input(f"Username [{gpusr}]: ")
        username = inusr if inusr else gpusr

    if envpw := os.environ.get("CORTEX_PASS"):
        password = envpw
    else:
        password = getpass.getpass()

    return username, password


def get_cortex_token(prompt: bool = False) -> str:
    if envtoken := os.environ.get("CORTEX_TOKEN"):
        token = envtoken
    elif prompt:
        token = getpass.getpass("API Key: ")
    else:
        token = ""
    return token


async def get_cortex_obj(
    cortex: str = "",
    http: bool = True,
    local: bool = False,
    ssl_verify: bool = True,
    username: str = "",
    password: str = "",
    token: str = "",
):
    """Get a callable that opens a connection to a Cortex.

    Whichever kind of Cortex is asked for, call the returned object with no arguments
    and use the result as an async context manager to get an object that has (at least)
    the ``storm`` and ``callStorm`` methods of a Cortex::

        core_obj = await get_cortex_obj(cortex="https://localhost:4443", ...)
        async with core_obj() as core:
            await core.callStorm("return((1))")

    Parameters
    ----------
    cortex : str, optional
        The URL of the Cortex to connect to. An HTTP(S) URL if ``http`` is True,
        a Telepath URL otherwise. By default ``""``.
    http : bool, optional
        Whether ``cortex`` is used over HTTP with an ``HttpCortex`` or over Telepath,
        by default True.
    local : bool, optional
        Use a temporary local Cortex (``synapse.cortex.getTempCortex``) instead of
        connecting to ``cortex``, by default False.
    ssl_verify : bool, optional
        Whether to verify the Cortex's SSL certificate over HTTP, by default True.
    username : str, optional
        The user to login as over HTTP, by default ``""``.
    password : str, optional
        The password to login with over HTTP, by default ``""``.
    token : str, optional
        An API key to use over HTTP instead of ``username``/``password``,
        by default ``""``.

    Raises
    ------
    ValueError
        If both, or neither, of ``cortex`` and ``local`` are set.
    """

    if cortex and local:
        raise ValueError("Can't use both cortex and local in get_cortex_obj!")
    elif local:
        core_obj = s_cortex.getTempCortex
    elif cortex:
        if http:
            core_obj = functools.partial(
                HttpCortex,
                url=cortex,
                usr=username,
                pwd=password,
                token=token,
                ssl_verify=ssl_verify,
            )
        else:
            core_obj = functools.partial(tpath_proxy_contextmanager, cortex)
    else:
        raise ValueError(
            "Must provide a Cortex URL (cortex) or use a temp Cortex (local/test)!"
        )

    return core_obj


def json_genr(fd):
    """Read a JSON file from fd, and yield each top-level item within it."""

    # TODO - Support nested key to start with
    data = json.load(fd)

    if isinstance(data, dict):
        for key, row in data.items():
            yield [key, row]
    else:
        count = 0
        for row in data:
            yield [count, row]
            count += 1


def normver(ver: str | tuple) -> tuple[str, tuple]:
    """Take either a version str "x.x.x" or tuple (x, x, x) and return both.

    Raises
    ------
    TypeError
        If ``ver`` is not a str or tuple.
    """

    if isinstance(ver, str):
        verstr = ver
        vertup = tuple(int(part) for part in ver.split("."))
    elif isinstance(ver, tuple):
        vertup = ver
        verstr = ".".join([str(part) for part in ver])
    else:
        raise TypeError("Can only use a str or tuple as a Storm pkg version")

    return (verstr, vertup)


def txt_genr(fd):
    """Read a raw text file from fd and yield each line.

    Only the line ending is removed: leading and trailing whitespace is part of the data.
    """

    for row in fd.readlines():
        yield row.rstrip("\r\n")
