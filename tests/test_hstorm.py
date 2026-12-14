"""Tests for stormlibpp.hstorm and stormlibpp.stormcli."""

from unittest import mock

import synapse.lib.output as s_output
import synapse.tests.utils as s_test

import stormlibpp
import stormlibpp.hstorm as hstorm
from stormlibpp.errors import HttpCortexError
from stormlibpp.stormcli import start_storm_cli


class TestHstorm(s_test.SynTest):
    async def runHstorm(self, argv: list[str], env: dict[str, str]):
        """Run the hstorm CLI, return what its main() returned and what it printed."""

        outp = s_output.OutPutStr()
        with self.setTstEnvars(**env), mock.patch.object(hstorm, "OUTP", outp):
            retn = await hstorm.main(argv)
        return retn, str(outp)

    async def test_user_pass(self):
        async with self.getTestCore() as core:
            _, port = await core.addHttpsPort(0)
            await core.addUser("test", passwd="test")
            url = f"https://127.0.0.1:{port}"
            env = {"CORTEX_USER": "test", "CORTEX_PASS": "test"}

            retn, text = await self.runHstorm(
                [url, "--no-verify", "$lib.print($lib.user.name())"], env
            )
            self.none(retn)
            self.isin("test", text.splitlines())

            env["CORTEX_PASS"] = "wrong"
            retn, text = await self.runHstorm([url, "--no-verify", "help"], env)
            self.eq("Login error (AuthDeny): Incorrect password.", retn)

    async def test_token(self):
        async with self.getTestCore() as core:
            _, port = await core.addHttpsPort(0)
            user = await core.addUser("test", passwd="test")
            token, _ = await core.addUserApiKey(user["iden"], "test key")
            url = f"https://127.0.0.1:{port}"
            argv = [url, "--no-verify", "--token", "$lib.print($lib.user.name())"]

            retn, text = await self.runHstorm(argv, {"CORTEX_TOKEN": token})
            self.none(retn)
            self.isin("test", text.splitlines())

            # A rejected API key is reported, not raised.
            retn, text = await self.runHstorm(argv, {"CORTEX_TOKEN": "wrong"})
            self.isin("NotAuthenticated", f"{retn}{text}")

    async def test_view(self):
        async with self.getTestCore() as core:
            _, port = await core.addHttpsPort(0)
            user = await core.addUser("test", passwd="test")
            await core.setUserAdmin(user["iden"], True)
            view = await core.callStorm("return($lib.view.get().fork().iden)")
            url = f"https://127.0.0.1:{port}"
            env = {"CORTEX_USER": "test", "CORTEX_PASS": "test"}

            retn, text = await self.runHstorm(
                [url, "-n", "--view", view, "$lib.print($lib.view.get().iden)"], env
            )
            self.none(retn)
            self.isin(view, text.splitlines())

    async def test_cortex_error(self):
        # An error from the Cortex after logging in is reported like a login error.
        env = {"CORTEX_TOKEN": "tok"}
        with mock.patch.object(
            hstorm, "start_storm_cli", side_effect=HttpCortexError("Lost the Cortex.")
        ):
            retn, _ = await self.runHstorm(["http://127.0.0.1:1", "--token"], env)
        self.eq("Lost the Cortex.", retn)

    async def test_token_not_set(self):
        with mock.patch("getpass.getpass", return_value=""):
            retn, _ = await self.runHstorm(
                ["http://127.0.0.1:1", "--token"], {"CORTEX_TOKEN": ""}
            )
        self.eq("Token wasn't set!", retn)


class TestStartStormCli(s_test.SynTest):
    async def test_opts(self):
        async with self.getTestCore() as core:
            _, port = await core.addHttpsPort(0)
            user = await core.addUser("test", passwd="test")
            await core.setUserAdmin(user["iden"], True)
            fork = await core.callStorm("return($lib.view.get().fork().iden)")
            main = core.getView().iden

            async with stormlibpp.HttpCortex(
                f"https://127.0.0.1:{port}", "test", "test", ssl_verify=False
            ) as hcore:
                text = "$lib.print($lib.view.get().iden)"
                for opts, view in (
                    (None, main),
                    ({}, main),
                    ({"view": fork}, fork),
                    (mock.Mock(spec=["view"], view=fork), fork),
                    (mock.Mock(spec=[]), main),
                ):
                    outp = s_output.OutPutStr()
                    await start_storm_cli(hcore, outp=outp, opts=opts, onecmd=text)
                    self.isin(view, str(outp).splitlines())
