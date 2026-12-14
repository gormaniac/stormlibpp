"""Tests for stormlibpp.tmpcortex."""

import asyncio
import signal
import subprocess
import sys

import synapse.tests.utils as s_test

import stormlibpp
import stormlibpp.tmpcortex as tmpcortex
from stormlibpp.errors import HttpCortexError


class TestTmpCortex(s_test.SynTest):
    async def test_get_temp_cortex(self):
        async with tmpcortex.getTempCortexWithArgs(
            user="visi", password="secret", print_dir=False
        ) as proxy:
            self.eq(1, await proxy.callStorm("return((1))"))
            self.nn(await proxy.callStorm("return($lib.auth.users.byname(visi))"))

    async def test_main_serves_requests(self):
        """The Cortex started by the script has to answer on its HTTP API."""

        proc = subprocess.Popen(
            [sys.executable, "-m", "stormlibpp.tmpcortex"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            retn = None
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 60
            while retn is None and loop.time() < deadline:
                self.none(proc.poll(), msg="The tmpcortex script exited.")
                try:
                    # Don't wait forever on a Cortex that accepts the connection but
                    # never answers.
                    async with asyncio.timeout(5):
                        async with stormlibpp.HttpCortex(
                            "https://127.0.0.1:4443",
                            usr="test",
                            pwd="test",
                            ssl_verify=False,
                        ) as hcore:
                            retn = await hcore.callStorm("return($lib.user.name())")
                except (HttpCortexError, TimeoutError):
                    await asyncio.sleep(0.5)

            self.eq("test", retn)
        finally:
            # Stop it like a user would (ctrl-c), so the Cortex gets to shut down.
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()

    def test_help(self):
        proc = subprocess.run(
            [sys.executable, "-m", "stormlibpp.tmpcortex", "--help"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.eq(0, proc.returncode)
        self.isin("Start a temporary local Cortex.", proc.stdout)
