import asyncio
import contextlib
import json

import synapse.tests.utils as s_test
import yarl

import stormlibpp
from stormlibpp.errors import HttpCortexError, HttpCortexJsonError, HttpCortexLoginError


CHUNKED_HEAD = (
    b"HTTP/1.1 200 OK\r\n"
    b"Content-Type: application/json\r\n"
    b"Transfer-Encoding: chunked\r\n"
    b"Connection: close\r\n\r\n"
)
CHUNKED_END = b"0\r\n\r\n"


def chunk(byts: bytes) -> bytes:
    """One HTTP chunk, as it's sent on the wire."""

    return b"%x\r\n%s\r\n" % (len(byts), byts)


def doc(mesg) -> bytes:
    """A Storm message as the Cortex's HTTP API sends it."""

    return json.dumps(mesg, ensure_ascii=False).encode("utf8")


def response(status: str, body: bytes, headers: bytes = b"") -> bytes:
    return (
        b"HTTP/1.1 %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
        b"Connection: close\r\n%s\r\n%s" % (status.encode(), len(body), headers, body)
    )


class FakeCortex:
    """A raw HTTP server, to control exactly which bytes HttpCortex reads, and when.

    Each of ``parts`` is written (and flushed) to the client on its own, with a pause
    after it, so the client reads them separately. Every request gets the same response.
    """

    def __init__(self, *parts: bytes):
        self.parts = parts
        self.reqs = []

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._onConn, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        return self

    async def __aexit__(self, *args):
        self.server.close()
        await self.server.wait_closed()

    async def _onConn(self, reader, writer):
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            lines = head.strip().split("\r\n")
            headers = [tuple(line.split(": ", 1)) for line in lines[1:]]
            size = int(dict((k.lower(), v) for k, v in headers).get("content-length", 0))
            body = await reader.readexactly(size)
            self.reqs.append(
                {
                    "line": lines[0],
                    "headers": [(k.lower(), v) for k, v in headers],
                    "body": json.loads(body) if body else None,
                }
            )

            for part in self.parts:
                writer.write(part)
                await writer.drain()
                await asyncio.sleep(0.05)
        finally:
            writer.close()


MSGS = [
    ["init", {"tick": 1, "text": "x"}],
    ["print", {"mesg": "héllo wörld € 😀 \" \\ \n end"}],
    ["node", [["inet:ipv4", 16843009], {"props": {"type": "unicast"}, "tags": {}}]],
    ["fini", {"tock": 2, "took": 1, "count": 1}],
]


class TestHttpCoreStream(s_test.SynTest):
    """HttpCortex.storm() against responses that are split up in different ways."""

    async def storm(self, *parts: bytes, **kwargs) -> list:
        async with FakeCortex(*parts) as fake:
            async with stormlibpp.HttpCortex(fake.url, token="tok") as hcore:
                return await hcore.stormlist("test", **kwargs)

    async def test_doc_per_chunk(self):
        msgs = await self.storm(
            CHUNKED_HEAD, *[chunk(doc(m)) for m in MSGS], CHUNKED_END, tuplify=False
        )
        self.eq(msgs, MSGS)

    async def test_tuplify(self):
        msgs = await self.storm(CHUNKED_HEAD, *[chunk(doc(m)) for m in MSGS], CHUNKED_END)
        self.eq(msgs[2], ("node", (("inet:ipv4", 16843009), MSGS[2][1][1])))

    async def test_docs_in_one_chunk(self):
        byts = b"".join(doc(m) for m in MSGS)
        msgs = await self.storm(CHUNKED_HEAD, chunk(byts), CHUNKED_END, tuplify=False)
        self.eq(msgs, MSGS)

    async def test_docs_in_one_chunk_jsonlines(self):
        byts = b"".join(doc(m) + b"\n" for m in MSGS)
        msgs = await self.storm(CHUNKED_HEAD, chunk(byts), CHUNKED_END, tuplify=False)
        self.eq(msgs, MSGS)

    async def test_doc_split_between_chunks(self):
        # Every doc is cut in half, and each HTTP chunk ends in the middle of a doc.
        byts = b"".join(doc(m) for m in MSGS)
        cuts = []
        offs = 0
        for mesg in MSGS:
            cuts.append(offs + len(doc(mesg)) // 2)
            offs += len(doc(mesg))
        pieces = [byts[i:j] for i, j in zip([0] + cuts, cuts + [len(byts)])]

        msgs = await self.storm(
            CHUNKED_HEAD, *[chunk(p) for p in pieces], CHUNKED_END, tuplify=False
        )
        self.eq(msgs, MSGS)

    async def test_split_mid_utf8(self):
        byts = doc(MSGS[1])
        for char in ("é", "€", "😀"):
            # Cut one byte into the character.
            cut = byts.index(char.encode("utf8")) + 1
            msgs = await self.storm(
                CHUNKED_HEAD,
                chunk(doc(MSGS[0])),
                chunk(byts[:cut]),
                chunk(byts[cut:]),
                chunk(doc(MSGS[3])),
                CHUNKED_END,
                tuplify=False,
            )
            self.eq(msgs, [MSGS[0], MSGS[1], MSGS[3]])

    async def test_split_mid_escape(self):
        byts = json.dumps(["print", {"mesg": "an escaped é"}]).encode("utf8")
        cut = byts.index(b"\\u00e9") + 3
        msgs = await self.storm(
            CHUNKED_HEAD, chunk(byts[:cut]), chunk(byts[cut:]), CHUNKED_END
        )
        self.eq(msgs, [("print", {"mesg": "an escaped é"})])

    async def test_chunk_end_read_alone(self):
        # The bytes that end an HTTP chunk arrive after the chunk's data was read. aiohttp
        # then reports the end of the chunk with no data, which isn't the end of the stream.
        parts = [CHUNKED_HEAD]
        for mesg in MSGS:
            byts = doc(mesg)
            parts.append(b"%x\r\n%s" % (len(byts), byts))
            parts.append(b"\r\n")
        msgs = await self.storm(*parts, CHUNKED_END, tuplify=False)
        self.eq(msgs, MSGS)

    async def test_not_chunked(self):
        byts = b"".join(doc(m) for m in MSGS)
        msgs = await self.storm(response("200 OK", byts), tuplify=False)
        self.eq(msgs, MSGS)

    async def test_truncated(self):
        msgs = []
        async with FakeCortex(
            CHUNKED_HEAD, chunk(doc(MSGS[0])), chunk(doc(MSGS[1])[:20]), CHUNKED_END
        ) as fake:
            async with stormlibpp.HttpCortex(fake.url, token="tok") as hcore:
                with self.raises(HttpCortexJsonError):
                    async for msg in hcore.storm("test", tuplify=False):
                        msgs.append(msg)
        self.eq(msgs, [MSGS[0]])

    async def test_truncated_mid_utf8(self):
        byts = doc(MSGS[1])
        cut = byts.index("€".encode("utf8")) + 1
        with self.raises(HttpCortexError):
            await self.storm(CHUNKED_HEAD, chunk(byts[:cut]), CHUNKED_END)

    async def test_malformed(self):
        with self.raises(HttpCortexJsonError):
            await self.storm(CHUNKED_HEAD, chunk(b"<html>nope</html>"), CHUNKED_END)

    async def test_connection_lost(self):
        # No terminating chunk: the connection is dropped part way through the stream.
        with self.raises(HttpCortexError):
            await self.storm(CHUNKED_HEAD, chunk(doc(MSGS[0])))


class TestHttpCoreRequests(s_test.SynTest):
    """What HttpCortex sends, checked with a fake Cortex."""

    OK = response("200 OK", b'{"status": "ok", "result": null}')

    def test_init_outside_loop(self):
        hcore = stormlibpp.HttpCortex()
        self.eq(hcore.default_opts, {"repr": True})

    async def test_stop_unused(self):
        hcore = stormlibpp.HttpCortex()
        await hcore.stop()
        await hcore.close()

    async def test_opts_merge_defaults(self):
        async with FakeCortex(self.OK) as fake:
            async with stormlibpp.HttpCortex(fake.url, token="tok") as hcore:
                await hcore.callStorm("return()")
                await hcore.callStorm("return()", opts={"readonly": True})
                await hcore.callStorm("return()", opts={"repr": False})
                await hcore.callStorm("return()", opts={})

            opts = [req["body"]["opts"] for req in fake.reqs]
            self.eq(
                opts,
                [
                    {"repr": True},
                    {"repr": True, "readonly": True},
                    {"repr": False},
                    {"repr": True},
                ],
            )

    async def test_opts_disable_defaults(self):
        async with FakeCortex(self.OK) as fake:
            async with stormlibpp.HttpCortex(
                fake.url, token="tok", default_opts={}
            ) as hcore:
                await hcore.callStorm("return()")
                await hcore.callStorm("return()", opts={"readonly": True})

            opts = [req["body"]["opts"] for req in fake.reqs]
            self.eq(opts, [{}, {"readonly": True}])

    def test_opts_not_shared(self):
        opts = {"repr": True}
        one = stormlibpp.HttpCortex(default_opts=opts)
        two = stormlibpp.HttpCortex()
        three = stormlibpp.HttpCortex()

        one.default_opts["view"] = "one"
        two.default_opts["view"] = "two"

        self.eq(opts, {"repr": True})
        self.eq(three.default_opts, {"repr": True})

    async def test_apikey_header_once(self):
        async with FakeCortex(self.OK) as fake:
            hcore = stormlibpp.HttpCortex(fake.url, token="tok")
            try:
                await hcore.login()
                await hcore.login()
                await hcore.callStorm("return()")
            finally:
                await hcore.close()

            keys = [v for k, v in fake.reqs[0]["headers"] if k == "x-api-key"]
            self.eq(keys, ["tok"])

    async def test_no_redirects(self):
        # A redirect must not carry the API key to another host.
        async with FakeCortex(self.OK) as other:
            redirect = response(
                "307 Temporary Redirect",
                b"",
                headers=b"Location: %s/api/v1/storm/call\r\n" % other.url.encode(),
            )
            async with FakeCortex(redirect) as fake:
                async with stormlibpp.HttpCortex(fake.url, token="tok") as hcore:
                    with self.raises(HttpCortexError) as cm:
                        await hcore.callStorm("return()")
                    self.isin("HTTP 307", str(cm.exception))

                    with self.raises(HttpCortexError):
                        await hcore.stormlist("test")

                self.len(2, fake.reqs)
            self.len(0, other.reqs)

    async def test_error_without_json(self):
        bad = response("502 Bad Gateway", b"<html>Bad Gateway</html>")
        async with FakeCortex(bad) as fake:
            async with stormlibpp.HttpCortex(fake.url, token="tok") as hcore:
                with self.raises(HttpCortexError) as cm:
                    await hcore.callStorm("return()")
                self.isin("HTTP 502 Bad Gateway", str(cm.exception))

                with self.raises(HttpCortexError) as cm:
                    await hcore.stormlist("test")
                self.isin("HTTP 502 Bad Gateway", str(cm.exception))

            with self.raises(HttpCortexLoginError) as cm:
                async with stormlibpp.HttpCortex(fake.url, usr="test", pwd="test"):
                    pass
            self.isin("HTTP 502 Bad Gateway", str(cm.exception))


class TestHttpCore(s_test.SynTest):
    @contextlib.asynccontextmanager
    async def getHttpCore(self, **kwargs):
        """A test Cortex with a ``test`` admin user, and an HttpCortex logged in to it."""

        async with self.getTestCore() as core:
            _, port = await core.addHttpsPort(0)
            user = await core.addUser("test", passwd="test")
            await core.setUserAdmin(user["iden"], True)

            kwargs.setdefault("usr", "test")
            kwargs.setdefault("pwd", "test")
            async with stormlibpp.HttpCortex(
                f"https://127.0.0.1:{port}", ssl_verify=False, **kwargs
            ) as hcore:
                yield core, hcore

    async def test_login(self):
        async with self.getTestCore(conf={"https:port": 4443}) as core:
            await core.addUser("test", passwd="test")

            async with stormlibpp.HttpCortex(
                "https://127.0.0.1:4443", ssl_verify=False, usr="test", pwd="test"
            ) as hcore:
                assert hcore.sess.cookie_jar._cookies != {}

    async def test_login_cookie_scope(self):
        async with self.getHttpCore() as (core, hcore):
            jar = hcore.sess.cookie_jar
            self.isin("sess", jar.filter_cookies(yarl.URL(hcore.url)))
            self.notin("sess", jar.filter_cookies(yarl.URL("https://example.com")))
            self.eq("test", await hcore.callStorm("return($lib.user.name())"))

    async def test_login_error(self):
        async with self.getTestCore() as core:
            _, port = await core.addHttpsPort(0)
            await core.addUser("test", passwd="test")
            url = f"https://127.0.0.1:{port}"

            with self.raises(HttpCortexLoginError) as cm:
                async with stormlibpp.HttpCortex(
                    url, ssl_verify=False, usr="test", pwd="wrong"
                ):
                    pass
            self.eq("Login error (AuthDeny): Incorrect password.", str(cm.exception))

            with self.raises(HttpCortexLoginError) as cm:
                async with stormlibpp.HttpCortex(
                    url, ssl_verify=False, usr="nobody", pwd="wrong"
                ):
                    pass
            self.eq("Login error (AuthDeny): No such user.", str(cm.exception))

    async def test_token(self):
        async with self.getTestCore() as core:
            _, port = await core.addHttpsPort(0)
            user = await core.addUser("test", passwd="test")
            token, _ = await core.addUserApiKey(user["iden"], "test key")
            url = f"https://127.0.0.1:{port}"

            async with stormlibpp.HttpCortex(
                url, ssl_verify=False, token=token
            ) as hcore:
                self.eq("test", await hcore.callStorm("return($lib.user.name())"))

            async with stormlibpp.HttpCortex(
                url, ssl_verify=False, token="wrong"
            ) as hcore:
                with self.raises(HttpCortexError) as cm:
                    await hcore.callStorm("return($lib.user.name())")
                self.isin("NotAuthenticated", str(cm.exception))
                # The error doesn't repeat the request, which has the key in it.
                self.notin("wrong", repr(cm.exception))

                with self.raises(HttpCortexError) as cm:
                    await hcore.stormlist("help")
                self.isin("NotAuthenticated", str(cm.exception))

    async def test_callStorm(self):
        async with self.getTestCore(conf={"https:port": 4443}) as core:
            await core.addUser("test", passwd="test")

            async with stormlibpp.HttpCortex(
                "https://127.0.0.1:4443", ssl_verify=False, usr="test", pwd="test"
            ) as hcore:
                retn = await hcore.callStorm("return('test')")
                assert retn == "test"

    async def test_callStorm_like_cortex(self):
        async with self.getHttpCore() as (core, hcore):
            for text in (
                "return((1))",
                "return(({'status': 'ok', 'result': 'x'}))",
                "return($lib.null)",
                "$lib.print(noreturn)",
            ):
                self.eq(await core.callStorm(text), await hcore.callStorm(text))

            self.eq("b", await hcore.callStorm("return($a)", opts={"vars": {"a": "b"}}))

    async def test_callStorm_error(self):
        async with self.getHttpCore() as (core, hcore):
            with self.raises(HttpCortexError) as cm:
                await hcore.callStorm("$lib.raise(test:err, 'the mesg')")
            self.isin("the mesg", str(cm.exception))

            with self.raises(HttpCortexError) as cm:
                await hcore.callStorm("return((1))", opts={"view": "a" * 32})
            self.isin("NoSuchView", str(cm.exception))

            with self.raises(HttpCortexError) as cm:
                await hcore.callStorm("return(")
            self.isin("BadSyntax", str(cm.exception))

    async def test_storm(self):
        async with self.getTestCore(conf={"https:port": 4443}) as core:
            await core.addUser("test", passwd="test")

            async with stormlibpp.HttpCortex(
                "https://127.0.0.1:4443", ssl_verify=False, usr="test", pwd="test"
            ) as hcore:
                msgs = []
                async for msg in hcore.storm("help"):
                    msgs.append(msg)
                self.stormHasNoWarnErr(msgs)

    async def test_storm_nodes(self):
        async with self.getHttpCore() as (core, hcore):
            # Big enough that a node is read in several pieces.
            text = "[ it:dev:str=$big it:dev:str=$other inet:ipv4=1.2.3.4 ]"
            opts = {"vars": {"big": "é€😀" * 100_000, "other": "x" * 200_000}}
            msgs = await hcore.stormlist(text, opts=opts)
            self.stormHasNoWarnErr(msgs)
            nodes = [m[1] for m in msgs if m[0] == "node"]
            self.eq(
                [n[0] for n in nodes],
                [
                    ("it:dev:str", opts["vars"]["big"]),
                    ("it:dev:str", opts["vars"]["other"]),
                    ("inet:ipv4", 0x01020304),
                ],
            )
            self.eq(msgs[-1][0], "fini")

            # Per-call opts are added to the default opts, they don't replace them.
            self.eq("1.2.3.4", nodes[2][1].get("repr"))
            msgs = await hcore.stormlist("inet:ipv4", opts={"readonly": True})
            self.eq(["1.2.3.4"], [m[1][1].get("repr") for m in msgs if m[0] == "node"])

    async def test_storm_error(self):
        async with self.getHttpCore() as (core, hcore):
            with self.raises(HttpCortexError) as cm:
                await hcore.stormlist("inet:ipv4", opts={"view": "a" * 32})
            self.isin("NoSuchView", str(cm.exception))

    async def test_exportStorm(self):
        async with self.getHttpCore() as (core, hcore):
            await core.nodes("[ inet:ipv4=1.1.1.1 inet:ipv4=2.2.2.2 inet:ipv4=3.3.3.3 ]")

            for text in ("inet:ipv4=1.1.1.1", "inet:ipv4", "inet:ipv4=9.9.9.9"):
                # HttpCortex asks for reprs by default.
                want = [pode async for pode in core.exportStorm(text, opts={"repr": True})]
                podes = [pode async for pode in hcore.exportStorm(text)]
                self.eq(want, podes)

            self.len(3, [pode async for pode in hcore.exportStorm("inet:ipv4")])

            with self.raises(HttpCortexError) as cm:
                async for _ in hcore.exportStorm("inet:ipv4", opts={"view": "a" * 32}):
                    pass
            self.isin("NoSuchView", str(cm.exception))

    async def test_addFeedData(self):
        async with self.getHttpCore() as (core, hcore):
            podes = [(("inet:ipv4", 0x01020304), {"tags": {"test": (None, None)}})]
            retn = await hcore.addFeedData("syn.nodes", podes)
            self.eq("ok", retn["status"])
            self.len(1, await core.nodes("inet:ipv4=1.2.3.4 +#test"))

            with self.raises(HttpCortexError) as cm:
                await hcore.addFeedData("newp.newp", podes)
            self.isin("NoSuchFunc", str(cm.exception))
