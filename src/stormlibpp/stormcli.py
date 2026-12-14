# Copyright (c) 2024, John Gorman
# Licensed under the MIT License
#
# Portions of this file are derived from the Synapse project:
#   https://github.com/vertexproject/synapse
# Copyright (c) The Vertex Project
# Licensed under the Apache License, Version 2.0.
#
# Modified for use in the stormlibpp project.


"""Methods related to using the synapse.tools.storm Storm CLI."""


import argparse

import synapse.tools.storm._cli as s_storm


async def start_storm_cli(core, outp, opts, onecmd=[]):
    """Start a ``synapse.tools.storm.StormCli`` but with a configurable Cortex.

    Adopted from ``synapse.tools.storm.StormCli.main()`` and modified to
    be a standalone function.

    This allows us to support HttpCortex based CLIs. Also gives us a convenient way to
    start a Storm CLI programmatically.

    Parameters
    ----------
    core : synapse.cortex.Cortex
        The Cortex object to use for the Storm CLI. This can be a local Cortex, 
        a Telepath proxy to a Cortex, an HttpCortex object, or any Cortex subclass.
    outp : file-like object
        The output stream for the Storm CLI.
    opts : dict | argparse.Namespace | None
        The options to configure the Storm CLI with, either as a dict or as an object
        with attributes (ex. parsed CLI arguments). These options are used, all are
        optional: ``view`` is the iden of the View the CLI runs Storm in (the user's
        default View if not set), ``optsfile`` is the path of a Yaml file with Storm
        Opts to use. StormLib++ code uses this to set the ``view`` option for the
        Storm CLI rather than making it a separate param.
    onecmd : list, optional
        A Storm command to run and exit, by default [].
    """

    # StormCli reads these as attributes, and expects all of them to be set.
    if not isinstance(opts, dict):
        opts = {name: getattr(opts, name, None) for name in ("optsfile", "view")}
    cliopts = argparse.Namespace(optsfile=opts.get("optsfile"), view=opts.get("view"))

    async with await s_storm.StormCli.anit(core, outp=outp, opts=cliopts) as cli:

        if onecmd:
            await cli.runCmdLine(onecmd)
            return

        completer = s_storm.StormCompleter(cli)
        cli.completer = completer
        await completer.load()

        cli.colorsenabled = True
        cli.printf(s_storm.welcome)
        await cli.addSignalHandlers()
        await cli.runCmdLoop()
