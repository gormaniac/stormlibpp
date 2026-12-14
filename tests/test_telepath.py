"""Tests for stormlibpp.telepath."""


import synapse.exc as s_exc
import synapse.telepath as s_telepath
import synapse.tests.utils as s_test

import stormlibpp


class SubTeleRet(stormlibpp.TelepathRetn):
    data: str


class TestTelepathRetn:
    def test_gen_telepath_ret(self):
        ret = stormlibpp.genDefaultTelepathRetn()
        assert ret == dict(status=True, mesg="", data=None)

    def test_gen_telepath_ret_opts(self):
        ret = stormlibpp.genDefaultTelepathRetn(SubTeleRet, default_data="default")
        assert ret == dict(status=True, mesg="", data="default")


class TestCustomRetns:
    def test_gen_boolretn(self):
        ret = stormlibpp.genDefaultTelepathRetn(
            stormlibpp.telepath.BoolRetn, default_data=False
        )
        assert ret == dict(status=True, mesg="", data=False)


class TestTpathProxy(s_test.SynTest):
    async def test_tpath_proxy_contextmanager(self):
        async with self.getTestCore() as core:
            core.dmon.share("cortex", core)
            _, port = await core.dmon.listen("tcp://127.0.0.1:0")
            await core.addUser("test", passwd="test")
            url = f"tcp://test:test@127.0.0.1:{port}/cortex"

            async with stormlibpp.telepath.tpath_proxy_contextmanager(url) as proxy:
                self.isinstance(proxy, s_telepath.Proxy)
                self.false(proxy.isfini)
                self.eq(2, await proxy.callStorm("return((2))"))

            self.true(proxy.isfini)

    async def test_tpath_proxy_contextmanager_error(self):
        async with self.getTestCore() as core:
            core.dmon.share("cortex", core)
            _, port = await core.dmon.listen("tcp://127.0.0.1:0")
            url = f"tcp://test:wrong@127.0.0.1:{port}/cortex"

            with self.raises(s_exc.SynErr):
                async with stormlibpp.telepath.tpath_proxy_contextmanager(url):
                    pass
