# TODO - Support JSON Lines files.
r"""
Recursively execute all Storm scripts in a folder (or folders) on a Synapse Cortex.

All sub-folders of the given folder(s) are imported. Sub-folders, and their files,
are imported in alphabetical order. Each folder passed to this script is imported
in the order it is passed. This allows users to build large nested folders of importable
data, like a grouping of an organization's "static" nodes, and keep them in source
control. Groupings of like Storm scripts can be stored in the same folder, and the
order of execution, if it matters, can be manipulated by prepending numbers to the
folder/file names.

Storm scripts can import ``.csv``, ``.json``, and ``.txt`` files. These are referred
to as "data files." Data files are recognized by name, they must have the same name
as the Storm script, but with the appropriate extension. Multiple data files
can be specified for a Storm script by appending an underscore and a number to
the file name of the data file. The whole name of a data file (minus its extension)
must match the following regex, where ``scriptname`` is the literal name of the Storm
script minus the ``.storm`` extension: ``scriptname(_\d+)?``. So ``foo.csv`` and
``foo_1.csv`` are data files for ``foo.storm``, but ``foobar.csv`` is not.

Just like with the out of the box csvtool, a ``$rows`` variable is injected into
the Storm runtime that can be iterated over to do something with each row of the
data file. 

For JSON data files, a "row" is a tuple with an identifier and the top-level
object within the JSON object. If the JSON file defines a list, each item in the list
is the top-level object in the row. If the JSON file defines a standard object, each
key of the JSON object is passed as the identifier, and the object the key references
is the top-level object. See ``utils.json_genr`` for implementation details. For CSV
and TXT files, each line is a "row" in the ``$rows`` variable. A JSON lines file should
use the ``.txt`` extension and each line of JSON will be a "row" in the Storm script's
``$rows`` variable.

Storm scripts that do not have data files associated with them will be executed as is
on the Cortex.

A special Storm script extension is recognized by this tool - ``.storml``. Rather than
running these Storm scripts all in one. Each line in the ``.storml`` file is executed
on the Cortex in its own runtime. Data files are not supported for ``.storml`` scripts,
a data file with the same name as a ``.storml`` script is ignored (with a warning, unless
it belongs to a ``.storm`` script of the same name).

Errors streamed from Storm are printed and counted, they do not stop the import. The
exit code is non-zero if any Storm error was seen.

This script attempts to support the same thing as the out of the box csvtool.
A local test Cortex can be spun up to test imports. A CLI can be dropped into
to support this testing, or observe the newly imported nodes. A specific view
can be given, instead of using the Cortex's default view. A log file is supported
so that a script's messages can be viewed. All prints, or other output, from the
Storm scripts is printed to the console.

There are some differences though:

* By default, ``node`` and ``node:edits`` messages are not printed.
* HTTP communication with the Cortex is supported along with Telepath.

    * The same authentication rules as the ``hstorm`` tool apply.

* Specific Storm message types can be skipped from output.
* A YAML file with custom ``stormopts`` used by every script can be supplied.

"""

# TODO - Finish docstrings for this file

import argparse
import asyncio
import copy
import inspect
import io
import functools
import os
import pathlib
import re
import sys

import synapse.cortex as s_cortex
import synapse.common as s_common
import synapse.telepath as s_telepath
import yaml

from ._args import USER_PARSER, VERIFY_PARSER
from .httpcore import HttpCortex
from .output import handle_msg, log_storm_msg, OUTP
from .stormcli import start_storm_cli
from .utils import (
    csv_genr,
    endswith,
    get_cortex_creds,
    get_cortex_obj,
    json_genr,
    txt_genr,
)


DESCRIPTION = """
Recursively execute all Storm scripts in a folder (or folders) on a Synapse Cortex.

Data can optionally be imported from .csv, .json, and .txt files, like with Synapse's
csvtool but with more file types supported.

If no data is given for a Storm script, it is executed as is.

See the stormlibpp.import docs for feature specifics:
https://docs.gormo.co/stormlibpp/stormlibpp/#module-stormlibpp.import
"""


Cortex = HttpCortex | s_cortex.CoreApi
StormCode = str
"""A string containing valid Storm code to run on a Cortex."""
StormOpts = dict
"""
Storm Options to pass to a Storm runtime.

https://synapse.docs.vertex.link/en/latest/synapse/devguides/storm_api.html#storm-opts
"""


async def import_storm_text(
    core: Cortex,
    text: StormCode,
    stormopts: StormOpts,
    print_skips: list,
    logfd: io.BufferedRandom,
) -> int:
    """Run Storm code on a Cortex and handle the messages for CLI output and logging.  

    Parameters
    ----------
    core : Cortex
        The Cortex to run the Storm code on.
    text : StormCode
        The Storm code to execute.
    stormopts : StormOpts
        The Storm options to pass to the runtime - can be used to pass data
        or variables to the Storm script's runtime.
    print_skips : list
        A list of Storm message types to skip printing.
    logfd : io.BufferedRandom
        A file descriptor to log JSON Storm messages to.

    Returns
    -------
    int
        The number of ``err`` messages streamed from Storm.
    """
    errcount = 0
    async for msg in core.storm(text, opts=stormopts):
        if msg[0] == "err":
            errcount += 1
        handle_msg(msg, print_skips=print_skips, logfd=logfd)
    return errcount


async def import_storml_file(
    core: Cortex,
    storm_script: StormCode,
    stormopts: StormOpts,
    print_skips: list,
    logfd: io.BufferedRandom,
) -> int:
    """
    Run a "Storm Lines" script on a Cortex and handle the returned messages.

    A Storm Lines (.storml) script is a Storm script where each line is executed 
    in its own Storm runtime. Allowing for multiple nodes to be imported in a single
    script without worrying about the nodes in the pipeline.

    An example would be to keep a list of related canonical node definitions in a
    single file, and import them all at once. Like this::

        // This is a Storm Lines script
        [ syn:tag=some.tag :doc="Some tag that's important" :Title="Some tag" ]
        [ syn:tag=other.tag :doc="Another tag that's important" :Title="Other tag" ]

    Arguments passed to this function are the same as those passed to ``import_storm_text``.
    So each line in the Storm Lines script gets the same StormOpts dict passed to it.

    Parameters
    ----------
    core : Cortex
        The Cortex to run the Storm code on.
    storm_script : str
        The path to the Storm Lines script file.
    stormopts : StormOpts
        The Storm options to pass to the runtime - can be used to pass data
        or variables to the Storm script's runtime.
    print_skips : list
        A list of Storm message types to skip printing.
    logfd : io.BufferedRandom
        A file descriptor to log JSON Storm messages to.

    Returns
    -------
    int
        The number of ``err`` messages streamed from Storm.
    """
    errcount = 0
    with open(storm_script, "r") as fd:
        for line in txt_genr(fd):
            # Skip comments and blank lines
            if line.strip().startswith("//") or line.strip() == "":
                continue
            errcount += await import_storm_text(
                core, line, stormopts, print_skips, logfd
            )
    return errcount


class Importer:
    """Importer class for adding data to a Cortex.

    Parameters
    ----------
    core : Cortex
        The Cortex instance to add data to.
    files : list[str]
        A list of file paths containing the data to import.
    ftype : str
        The type of the files (e.g., "csv", "txt", "json").
    text : StormCode
        The Storm code to execute for each row of data.
    stormopts : dict, optional
        Storm options to pass to the runtime, by default {}.
    outp : _type_, optional
        Output handler, by default OUTP
    header : bool, optional
        Whether CSV files have a header row to skip, by default False. Only
        applies to the "csv" file type.
    debug : bool, optional
        Enable debug mode, by default False.
    logfd : io.BufferedRandom, optional
        File descriptor to log JSON Storm messages to, by default None.
    splices : bool, optional
        Whether to use "splices" edit format, by default False.

    Attributes
    ----------
    errcount : int
        The number of ``err`` messages streamed from Storm by ``add_data``.
    """

    genrs = {
        "csv": csv_genr,
        "txt": txt_genr,
        "json": json_genr,
    }

    def __init__(
        self,
        core,
        files,
        ftype,
        text,
        stormopts={},
        outp=OUTP,
        header=False,
        debug=False,
        logfd=None,
        splices=False,
    ) -> None:
        
        self.file_type = ftype
        self.text = text
        self.core = core
        self.files = files
        self.outp = outp
        self.header = header
        self.debug = debug
        self.logfd = logfd
        self.errcount = 0

        if splices:
            self.edit_format = "splices"
        else:
            self.edit_format = "nodeedits"

        # TODO - Make sure this is actually necessary - or if just copy suffices
        self.stormopts = copy.deepcopy(stormopts)

    def iterrows(self):
        for path in self.files:
            # NOTE - newline="" lets the csv module handle newlines in quoted fields.
            with open(path, "r", encoding="utf8", newline="") as fd:
                genr = self.genrs[self.file_type](fd)

                if self.header and self.file_type == "csv":
                    # Skip the header row via the csv reader, it may span lines.
                    next(genr, None)

                for rows in s_common.chunks(genr, 1000):
                    yield rows

    # TODO - Name this something better... that conveys it does the import. 
    async def add_data(self):
        nodecount = 0

        self.stormopts["editformat"] = self.edit_format
        vars = self.stormopts.setdefault("vars", {})

        for rows in self.iterrows():
            vars["rows"] = rows

            async for mesg in self.core.storm(self.text, opts=self.stormopts):
                # TODO - Use handle_msg here instead?
                if mesg[0] == "node":
                    nodecount += 1

                if mesg[0] == "err":
                    self.errcount += 1

                if mesg[0] in ("err", "warn") and not self.debug:
                    self.outp.printf(repr(mesg))

                elif mesg[0] == "print":
                    self.outp.printf(mesg[1].get("mesg"))

                if self.debug:
                    self.outp.printf(repr(mesg))

                log_storm_msg(self.logfd, mesg)

        return nodecount


def find_data_files(orig: str, files: list[str]) -> tuple[str, str]:
    """
    Find all data files in a list of files that have the same name (and path) as the original file.

    A data file's name (minus the extension) must be exactly the name of the original
    file (minus the extension), optionally followed by an underscore and a number.
    """

    extension_map = {
        ".csv": "csv",
        ".json": "json",
        ".txt": "txt",
    }

    origparent = pathlib.Path(orig).parent
    origname = pathlib.Path(orig).stem
    origre = re.compile(rf"{re.escape(origname)}(_\d+)?")

    data_files = []

    for fname in files:
        fpath = pathlib.Path(fname)
        if (
            fpath.parent == origparent
            and origre.fullmatch(fpath.stem)
            and fpath.suffix in extension_map.keys()
        ):
            data_files.append((fname, extension_map[fpath.suffix]))

    return data_files


def get_args(argv: list[str]):
    parser = argparse.ArgumentParser(
        description=DESCRIPTION,
        parents=[USER_PARSER, VERIFY_PARSER],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "folders", help="The folder(s) containing Storm scripts to execute", nargs="+"
    )
    parser.add_argument(
        "--cli",
        help="Start a Storm CLI connected to the Cortex after all scripts are executed",
        action="store_true",
    )
    parser.add_argument(
        "--cortex",
        help="The URL of the Synapse Cortex to execute the Storm scripts on",
        type=str,
    )
    parser.add_argument(
        "--csv-header",
        help=(
            "All CSVs processed by this script have a header row, which is skipped."
            " Does not apply to .txt or .json data files."
        ),
        action="store_true",
    )
    parser.add_argument(
        "--debug",
        help=(
            "Does two things - sets all Storm runtimes to debug mode AND prints all"
            " Storm messages (including node/node:edits) during imports"
        ),
        action="store_true",
    )
    parser.add_argument(
        "--http",
        help="Connect to the Cortex over HTTP instead of Telepath",
        action="store_true",
    )
    parser.add_argument(
        "--local",
        help=(
            "Start a temp Cortex locally to execute the Storm scripts"
            " on and enter a CLI for afterwards"
        ),
        action="store_true",
    )
    parser.add_argument(
        "--view",
        help=(
            "The iden of an optional view to work in - otherwise the Cortex's default"
            " is chosen. Overrides any 'view' in --stormopts-file."
        ),
        default=None,
    )
    parser.add_argument(
        "--logfile", help="Set a logfile to save each Storm message as a JSON line"
    )
    parser.add_argument(
        "--print-skips",
        help="A list of Storm message types that will not be printed as long as --debug is not used",
        nargs="+",
        default=["node", "node:edits"],
    )
    parser.add_argument(
        "--stormopts-file",
        help=(
            "A YAML file that defines custom stormopts (a mapping) to pass with each execution "
            "of Storm code. The 'rows' key of the 'vars' opt will always be overwritten "
            "by this script. The '--debug' flag will also override the 'debug' opt in "
            "this file. 'repr' is always set to True regardless of this file's contents."
        ),
    )
    parser.add_argument(
        "--splices",
        help=(
            "Use the legacy 'splices' editformat while importing. Use while"
            " importing data to a Cortex that is running a version <2.156.0."
        ),
        action="store_true",
    )
    # TODO - Add --quiet mode
    # TODO - support hidetags/hideprops

    return parser.parse_args(argv)


def collect_files(folders):
    storm_scripts = []
    data_files = []
    for folder in folders:
        path = pathlib.Path(folder).expanduser().resolve()
        if path.exists() and path.is_dir():
            for dir, dirs, files in os.walk(path):
                dirs.sort()  # NOTE - Ensures the next iteration of dirs is in order.
                for file in sorted(files):
                    fullpath = os.path.join(dir, file)
                    if endswith(file, (".storm", ".storml")):
                        storm_scripts.append(fullpath)
                    elif endswith(file, (".json", ".txt", ".csv")):
                        data_files.append(fullpath)
        else:
            print(f"{path} doesn't exist!")

    return storm_scripts, data_files


async def import_data(
    core_obj,
    storm_scripts,
    data_files,
    stormopts,
    csv_header,
    debug,
    print_skips,
    cli,
    logfd,
    args,
    splices,
):
    errcount = 0
    script_stems = {
        str(pathlib.Path(script).with_suffix(""))
        for script in storm_scripts
        if not script.endswith(".storml")
    }

    async with core_obj() as core:
        # TODO - Perhaps use an asyncio.map here or something similar to parallelize
        # NOTE - Don't use sorted here - it will put folders ahead of files
        for storm_script in storm_scripts:
            with open(storm_script, "r") as fd:
                text = fd.read()

            # Each line of a Storm Lines script is run on its own, they don't
            # support data files.
            if storm_script.endswith(".storml"):
                if (
                    find_data_files(storm_script, data_files)
                    and str(pathlib.Path(storm_script).with_suffix(""))
                    not in script_stems
                ):
                    OUTP.printf(
                        f"WARNING: Data files are not supported for .storml scripts,"
                        f" ignoring the data files of {storm_script}"
                    )
                # NOTE - This will wind up opening and closing the file twice.
                errcount += await import_storml_file(
                    core, storm_script, stormopts, print_skips, logfd=logfd
                )
            # Use "Importer" if there's data files for this script,
            # otherwise just run the script.
            elif file_infos := find_data_files(storm_script, data_files):
                # TODO - Aggregate all "fpath"s of each ftype and pass them to Importer together.
                # This was the original use case and this was changed to support multiple types
                # of data files for a single Storm script. Importer already loops over all files
                # passed to it.
                for file_info in file_infos:
                    fpath, ftype = file_info
                    importer = Importer(
                        core,
                        [fpath],
                        ftype,
                        text,
                        stormopts=stormopts,
                        header=csv_header,
                        debug=debug,
                        logfd=logfd,
                        splices=splices,
                    )
                    await importer.add_data()
                    errcount += importer.errcount
            else:
                errcount += await import_storm_text(
                    core, text, stormopts, print_skips, logfd=logfd
                )

        if cli:
            await start_storm_cli(core, outp=OUTP, opts=args)

    return errcount


def load_stormopts(path: str) -> StormOpts:
    """Load the custom stormopts in the YAML file at ``path``.

    Raises
    ------
    ValueError
        If the file can't be read, isn't valid YAML, or doesn't define a mapping.
    """

    try:
        with open(path, "r", encoding="utf8") as fd:
            stormopts = yaml.safe_load(fd)
    except (OSError, yaml.YAMLError) as err:
        raise ValueError(f"Unable to load the stormopts file {path}: {err}") from err

    if stormopts is None:
        return {}

    if not isinstance(stormopts, dict):
        raise ValueError(f"The stormopts file {path} must define a mapping!")

    return stormopts


async def main(argv: list[str]):
    """Run the import, return a non-zero exit code (or error text) on failure."""

    args = get_args(argv)

    # TODO - Break the loading and then importing code out into methods
    try:
        if args.stormopts_file:
            stormopts = load_stormopts(args.stormopts_file)
        else:
            stormopts = {}

        stormopts.update({"repr": True})

        if args.view:
            stormopts["view"] = args.view

        if args.debug:
            print_skips = []
            stormopts["debug"] = True
        else:
            print_skips = args.print_skips

        # Only HTTP connections authenticate with a username and password.
        use_http = bool(args.http and args.cortex and not args.local)

        # TODO - Support tokens here
        username, password = get_cortex_creds(args.user) if use_http else ("", "")
        core_obj = get_cortex_obj(
            cortex=args.cortex,
            local=args.local,
            http=args.http,
            ssl_verify=not args.no_verify,
            username=username,
            password=password,
        )
        if inspect.isawaitable(core_obj):
            core_obj = await core_obj
    except ValueError as err:
        return str(err)

    storm_scripts, data_files = collect_files(args.folders)

    logfd = None
    if args.logfile is not None:
        logfd = s_common.genfile(args.logfile)
        logfd.seek(0, 2)

    import_call = functools.partial(
        import_data,
        core_obj,
        storm_scripts,
        data_files,
        stormopts,
        args.csv_header,
        args.debug,
        print_skips,
        args.cli,
        logfd,
        args,
        args.splices,
    )

    try:
        if args.cortex and not args.http and not args.local:
            # Telepath connections may need the user's Telepath environment (ex. aha://).
            async with s_telepath.withTeleEnv():
                errcount = await import_call()
        else:
            errcount = await import_call()
    finally:
        if logfd is not None:
            logfd.close()

    if errcount:
        OUTP.printf(f"{errcount} Storm error(s) occurred during the import!")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
