# Copyright (c) 2024, John Gorman
# Licensed under the MIT License
#
# Portions of this file are derived from the Synapse project:
#   https://github.com/vertexproject/synapse
# Copyright (c) The Vertex Project
# Licensed under the Apache License, Version 2.0.
#
# Modified for use in the stormlibpp project.


"""Start a temporary Synapse Cortex for testing purposes."""


import asyncio
import contextlib
import sys
from typing import Iterable

import synapse.common as s_common
import synapse.cortex as s_cortex


MAIN_HELP = """
Start a temporary local Cortex.
The HTTP API is enabled on port 4443.
A user is created with the creds test:test.
"""


@contextlib.asynccontextmanager
async def getTempCortexWithArgs(
    mods: Iterable | None = None,
    conf: dict | None = None,
    user: str = "test",
    password: str = "test",
    print_dir: bool = True,
):
    """Start a temporary Synapse Cortex for local testing.

    Adopted from ``synapse.cortex.getTempCortex``, modified with the ability to
    pass in a ``conf`` dict to modify the Cortex behavior.

    Parameters
    ----------
    mods : Iterable | None, optional
        A list of core modules to load, by default None.
    conf : dict | None, optional
        A dictionary of configuration options to override the default Cortex behavior,
        by default None.
    user : str, optional
        The username for the default user, by default "test".
    password : str, optional
        The password for the default user, by default "test".
    print_dir : bool, optional
        Whether to print the temporary directory, by default True.

    Yields
    ------
    s_cortex.Cortex
        The temporary Cortex instance.
    """

    with s_common.getTempDir() as dirn:
        async with await s_cortex.Cortex.anit(dirn, conf=conf) as core:
            if print_dir:
                print(f"Started a temporary Cortex from {dirn}")
            if mods:
                for mod in mods:
                    await core.loadCoreModule(mod)

            await core.addUser(user, passwd=password)

            async with core.getLocalProxy() as prox:
                yield prox


async def main():
    if "-h" in sys.argv or "--help" in sys.argv:
        print(MAIN_HELP)
        sys.exit()

    async with getTempCortexWithArgs(conf={"https:port": 4443}):
        # Wait (until the process is interrupted) without blocking the event loop,
        # which the Cortex needs to answer requests.
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
