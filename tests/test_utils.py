"""Tests for stormlibpp.utils."""


import stormlibpp
import io
import json

import pytest
import synapse.exc as s_exc
import synapse.telepath as s_telepath
import synapse.tests.utils as s_test


class TestNormVer:

    def test_normver_str(self):
        ver = "1.2.3"
        verstr, vertup = stormlibpp.utils.normver(ver)
        assert verstr == ver
        assert vertup == (1,2,3)

    def test_normver_tup(self):
        ver = (1,2,3)
        verstr, vertup = stormlibpp.utils.normver(ver)
        assert vertup == ver
        assert verstr == "1.2.3"


class TestJsonGenr:
    def test_json_genr_dict(self):
        input = {"proto": "http", "host": "1.2.3.4"}
        fd = io.StringIO(json.dumps(input))

        for k, v in stormlibpp.utils.json_genr(fd):
            assert k in input
            assert v in input.values()


    def test_json_genr_list(self):
        input = ["1.2.3.4", "1.2.3.5"]
        fd = io.StringIO(json.dumps(input))

        gen = stormlibpp.utils.json_genr(fd)

        assert next(gen) == [0, input[0]]
        assert next(gen) == [1, input[1]]


class TestChkStormSyntax:
    def test_valid(self):
        assert stormlibpp.utils.chk_storm_syntax("inet:ipv4=1.2.3.4 | limit 1") is None

    def test_error_has_parser_mesg(self):
        with pytest.raises(stormlibpp.errors.StormSyntaxError) as exc:
            stormlibpp.utils.chk_storm_syntax("inet:ipv4\n+++ [")

        mesg = str(exc.value.args[0])
        assert mesg.startswith("Storm Syntax Error: Unexpected token '+'")
        assert "line 2, column 2" in mesg

        # The parser's error is still available.
        assert isinstance(exc.value.args[1], s_exc.BadSyntax)
        assert exc.value.__cause__ is exc.value.args[1]
        assert exc.value.args[1].get("line") == 2


class TestGetCortexObj(s_test.SynTest):
    """Every kind of Cortex is used the same way: ``async with core_obj() as core``."""

    async def test_args(self):
        with self.raises(ValueError):
            await stormlibpp.utils.get_cortex_obj()
        with self.raises(ValueError):
            await stormlibpp.utils.get_cortex_obj(cortex="tcp://x", local=True)

    async def test_local(self):
        core_obj = await stormlibpp.utils.get_cortex_obj(local=True)
        async with core_obj() as core:
            self.eq(1, await core.callStorm("return((1))"))
            msgs = [msg async for msg in core.storm("[ inet:ipv4=1.2.3.4 ]")]
            self.len(1, [m for m in msgs if m[0] == "node"])

    async def test_telepath(self):
        async with self.getTestCore() as realcore:
            realcore.dmon.share("cortex", realcore)
            _, port = await realcore.dmon.listen("tcp://127.0.0.1:0")
            await realcore.addUser("test", passwd="test")
            url = f"tcp://test:test@127.0.0.1:{port}/cortex"

            core_obj = await stormlibpp.utils.get_cortex_obj(cortex=url, http=False)
            async with core_obj() as core:
                self.isinstance(core, s_telepath.Proxy)
                self.eq("test", await core.callStorm("return($lib.user.name())"))
                msgs = [msg async for msg in core.storm("$lib.print(hi)")]
                self.stormIsInPrint("hi", msgs)

            # The proxy is closed when the context manager exits.
            self.true(core.isfini)

    async def test_http(self):
        async with self.getTestCore() as realcore:
            _, port = await realcore.addHttpsPort(0)
            user = await realcore.addUser("test", passwd="test")
            token, _ = await realcore.addUserApiKey(user["iden"], "test key")
            url = f"https://127.0.0.1:{port}"

            for creds in ({"username": "test", "password": "test"}, {"token": token}):
                core_obj = await stormlibpp.utils.get_cortex_obj(
                    cortex=url, ssl_verify=False, **creds
                )
                async with core_obj() as core:
                    self.isinstance(core, stormlibpp.HttpCortex)
                    self.eq("test", await core.callStorm("return($lib.user.name())"))
                    msgs = [msg async for msg in core.storm("$lib.print(hi)")]
                    self.stormIsInPrint("hi", msgs)


def test_txt_genr_keeps_whitespace():
    """Only line endings are removed, whitespace in a row is data."""

    fd = io.StringIO("  padded value \n\ttabbed\r\nlast")
    assert list(stormlibpp.utils.txt_genr(fd)) == ["  padded value ", "\ttabbed", "last"]
