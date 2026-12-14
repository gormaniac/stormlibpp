"""An HTTP based Storm CLI.

This CLI relies on Synapse's out of the box CLI objects. It just replaces the
CLI's Cortex with an ``HttpCortex``, making it capable of executing Storm code via
HTTP. However, currently ``HttpCortex`` only supports the ``storm`` and ``callStorm``
methods, so the builtin commands that do not rely on Storm (Axon-related commands)
do not work. ``HttpCortex`` raises a `synapse.exc.SynErr`` when these unsupported
CLI commands are used, so the commands fail cleanly from the user's perspective.

The script, like ``HttpCortex``, requires a user and password to communicate
with the Synapse Cortex. A user can be passed via the command-line, the ``CORTEX_USER``
environment variable, or will be prompted for (``getpass`` is used as a default).
The ``CORTEX_PASS`` environment variable may be used to give ``hstorm`` a password
at runtime, otherwise one will be prompted for.

The ``--token`` option authenticates with an API key instead of a user and password.
The key is read from the ``CORTEX_TOKEN`` environment variable, and prompted for if
that is empty.

The ``--no-verify`` option tells the script to not check the Cortex's HTTPS cert.
This is needed to connect to any test Cortex or a Cortex that otherwise doesn't
use a trusted CA to sign HTTPS certificates.
"""


import asyncio
import argparse
import sys

from ._args import TOKEN_PARSER, USER_PARSER, VERIFY_PARSER
from .errors import HttpCortexError
from .httpcore import HttpCortex
from .output import OUTP
from .stormcli import start_storm_cli
from .utils import get_cortex_creds, get_cortex_token


def get_args(argv: list[str]) -> argparse.Namespace:
    """Build an argument parser for this script and parse the passed in args.

        Parameters
    ----------
    argv : list[str]
        The unparsed CLI arguments for this script.

    Returns
    -------
    argparse.Namespace
        The parsed arguments used by this script.
    """

    args = argparse.ArgumentParser(
        prog="stormlibpp.hstorm",
        parents=[
            TOKEN_PARSER,
            USER_PARSER,
            VERIFY_PARSER,
        ],
        description="An HTTP based Storm CLI.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    args.add_argument("cortex", help="An HTTP URL for the Cortex.")
    args.add_argument("onecmd", nargs="?", help="A Storm command to run and exit.")
    args.add_argument(
        "-v", "--view", default=None, help="The iden of the Synapse View to use."
    )

    return args.parse_args(argv)


async def main(argv: list[str]) -> None | str:
    """The main functionality of the HTTP Storm CLI.

    Parameters
    ----------
    argv : list[str]
        The unparsed CLI arguments for this script.

    Returns
    -------
    None | str
        An error message if the CLI couldn't log in to, or lost, the Cortex.
    """

    args = get_args(argv)

    if args.token:
        token = get_cortex_token(prompt=True)
        username = password = ""
        if not token:
            return "Token wasn't set!"
    else:
        username, password = get_cortex_creds(args.user)
        token = ""

    try:
        async with HttpCortex(
            args.cortex,
            username,
            password,
            token=token,
            ssl_verify=not args.no_verify,
        ) as hcore:
            await start_storm_cli(hcore, outp=OUTP, opts=args, onecmd=args.onecmd)
    except HttpCortexError as err:
        return str(err)


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
