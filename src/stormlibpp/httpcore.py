"""Implements some methods from synapse.cortex.Cortex but with HTTP.

This is useful when replicating Telepath based tools that need to be used with
HTTP. For example, the ``hstorm`` CLI replaces a ``Cortex`` object with an
``HttpCortex`` so it can run Storm commands over HTTP.
"""


import aiohttp
import codecs
import collections.abc
import json
from typing import Any, Self

import synapse.lib.msgpack as s_msgpack

from .errors import (
    HttpCortexError,
    HttpCortexJsonError,
    HttpCortexLoginError,
    HttpCortexNotImplementedError,
)

from .node import NodeTuple


StormMsgType = str
"""The type of a Storm message.

See `Storm Message Types`_.

.. _Storm Message Types: https://synapse.docs.vertex.link/en/latest/synapse/devguides/storm_api.html#message-types
"""

StormMsg = tuple[StormMsgType, dict]
"""A message yielded by a Cortex ``storm`` call.

See `Storm Message Types`_.

.. _Storm Message Types: https://synapse.docs.vertex.link/en/latest/synapse/devguides/storm_api.html#message-types
"""


# TODO - Make sure that raised errors subclass `synapse.exc.SynErr` for compatability
class HttpCortex:
    """A class with some methods from synapse.cortex.Cortex but over HTTP.

    For now, it only supports the `storm` and `callStorm` methods. These methods
    take the same arguments and return the same types of values as their Cortex
    equivalents.

    Communicating with Synapse over HTTP requires a user on the Cortex that has
    a password set. HttpCortex needs to authenticate to the Cortex before making
    requests (i.e. using any of this objects methods). Because of this, HttpCortex
    implements a ``login`` method, and the object constructor expects a username
    and password.

    HttpCortex relies on an ``aiohttp.ClientSession`` underneath to make HTTP
    requests. This session needs to be closed to avoid errors at the end of
    program execution. HttpCortex exposes a ``close`` method (an alias of ``stop``)
    that must be called when this object is no longer needed. The session is created
    the first time it's needed, so an HttpCortex can be created outside of a running
    event loop.

    HttpCortex is an async context manager. It calls the ``login`` and ``close``
    methods for you upon entrance and exit of the object.

    Examples::

        # Use HttpCortex as an async context manager so login/cleanup is handled
        async with HttpCortex("<HTTP URL>", "<username>", "<password>") as hcore:
            async for msg in hcore.storm("[inet:ipv4=1.1.1.1]"):
                if msg[0] == "node":
                    pprint.pprint(msg[1])

        # Or handle login and object cleanup yourself
        hcore = HttpCortex("<HTTP URL>", "<username>", "<password>")
        await hcore.login()
        async for msg in hcore.storm("[inet:ipv4=1.1.1.1]"):
            print(msg)
            # Do other things with each "msg"
        await hcore.close()

        # callStorm can be used to get a single value instead of streaming results
        async with HttpCortex(...) as hcore:
            retn = await hcore.callStorm("$var = 'some val' return($var)")
            print(retn)  # some val

    Parameters
    ----------
    url : str, optional
        The URL of the Synapse Cortex to connect to,
        by default `"https://localhost:4443"`.
    usr : str, optional
        The username to authenticate with, by default `""`.
    pwd : str, optional
        The password to authenticate with, by default `""`.
    token : str, optional
        A token to authenticate with, instead of usr/pwd, by default `""`.
    default_opts : dict, optional
        The default Storm options to pass with every request made by this instance.
        Options passed to a method are merged over these, so a default is only
        replaced when a call sets the same option. Set this to an empty dict to
        disable. By default (``None``) `{"repr": True}`.
    ssl_verify : bool, optional
        Whether to verify the Cortex's SSL certificate, by default `True`.
    """

    def __init__(
        self,
        url: str = "https://localhost:4443",
        usr: str = "",
        pwd: str = "",
        token: str = "",
        default_opts: dict | None = None,
        ssl_verify: bool = True,
    ) -> None:
        self.url = url
        self.ssl_verify = ssl_verify
        if default_opts is None:
            default_opts = {"repr": True}
        self.default_opts = dict(default_opts)

        self.usr = usr
        self.pwd = pwd
        self.token = token

        self._sess: aiohttp.ClientSession | None = None

    @property
    def sess(self) -> aiohttp.ClientSession:
        """The underlying ``aiohttp.ClientSession``, created on first use.

        It must be first used from within a running event loop.
        """

        if self._sess is None:
            # No total timeout, Storm queries can run for a long time.
            # The Cortex's error responses carry a JSON body with the reason, so
            # HTTP error statuses are handled by ``_resp_err``, not raise_for_status.
            # An "unsafe" cookie jar accepts the session cookie from a Cortex that is
            # addressed by IP, and still only sends it back to that host.
            self._sess = aiohttp.ClientSession(
                self.url,
                cookie_jar=aiohttp.CookieJar(unsafe=True),
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=30),
            )
        return self._sess

    async def __aenter__(self) -> Self:
        await self.login(close=True)
        return self

    async def __aexit__(self, *args, **kwargs) -> None:
        await self.stop()

    def _prep_payload(self, text: str, opts: dict | None = None) -> dict:
        """Get a Storm payload dict, with ``opts`` merged over this class' default opts.

        Parameters
        ----------
        text : str
            The Storm code to send in the payload.
        opts : dict | None, optional
            Storm options to send in the payload. They are merged over the class'
            ``default_opts`` property, which is used as is if None. By default None.

        Returns
        -------
        dict
            The prepped payload contain the Storm code and options.
        """

        return {"query": text, "opts": {**self.default_opts, **(opts or {})}}

    async def _resp_err(self, resp: aiohttp.ClientResponse) -> str:
        """Describe an error response, using the Cortex's JSON error body if there is one."""

        try:
            item = await resp.json(content_type=None)
        except Exception:
            item = None

        if isinstance(item, dict) and item.get("status") == "err":
            return f"{item.get('code')}: {item.get('mesg')} (HTTP {resp.status})"
        return f"HTTP {resp.status} {resp.reason}"

    async def _resp_json(self, resp: aiohttp.ClientResponse) -> dict:
        """Read a Cortex REST response, raise HttpCortexError if it isn't a success."""

        if resp.status != 200:
            raise HttpCortexError(await self._resp_err(resp))

        item = await resp.json(content_type=None)
        if not isinstance(item, dict) or item.get("status") != "ok":
            if isinstance(item, dict) and item.get("status") == "err":
                raise HttpCortexError(f"{item.get('code')}: {item.get('mesg')}")
            raise HttpCortexError(f"Unexpected response: {item!r}")
        return item

    async def addFeedData(
        self,
        name: str | None,
        items: list[NodeTuple],
        *,
        viewiden: str | None = None
    ) -> dict:
        """Feed node tuples to the Cortex.

        Parameters
        ----------
        name : str | None
            An "optional" name to give the import
        items : list[NodeTuple]
            A list of NodeTuples that will be imported into the Cortex.
        viewiden : str | None, optional
            A specific view to import data to, the default view is used if None,
            by default None.

        Returns
        -------
        dict
            The return from the ``/api/v1/feed`` endpoint.

        Raises
        ------
        HttpCortexError
            If an exception is raised when making an HTTP request to the Cortex,
            or the Cortex responds with an error (its code and message are in
            the exception's message).
        """

        url = "/api/v1/feed"

        data = {"items": items}

        if viewiden is not None:
            data["view"] = viewiden

        if name:
            data["name"] = name

        try:
            async with self.sess.post(
                url, json=data, ssl=self.ssl_verify, allow_redirects=False
            ) as resp:
                return await self._resp_json(resp)
        except Exception as err:
            raise HttpCortexError(
                f"Unable to feed nodes to {self.url}: {err}", err
            ) from err

    async def callStorm(self, text: str, opts: dict | None = None) -> Any:
        """Execute a Storm query and return the value passed to a Storm return() call.

        Parameters
        ----------
        text : str
            The Storm code to execute.
        opts : dict | None, optional
            Storm options to use when executing this Storm code, by default None.

        Returns
        -------
        Any
            The value passed to ``return()``, like ``synapse.cortex.Cortex.callStorm``.
            ``None`` if the Storm code doesn't return anything. This is the
            ``result`` of the HTTP API's response, not the whole
            ``{"status": ..., "result": ...}`` dict that older versions returned.

        Raises
        ------
        HttpCortexError
            If an exception is raised when making an HTTP request to the Cortex,
            or the Cortex responds with an error, ex. the Storm code raised (the
            error's code and message are in the exception's message).
        """

        url = "/api/v1/storm/call"

        data = self._prep_payload(text, opts=opts)

        try:
            async with self.sess.get(
                url, json=data, ssl=self.ssl_verify, allow_redirects=False
            ) as resp:
                return (await self._resp_json(resp)).get("result")
        except Exception as err:
            raise HttpCortexError(
                f"Unable to call storm on {self.url}: {err}", err
            ) from err

    async def exportStorm(
            self, text: str, opts: dict | None = None
        ) -> collections.abc.AsyncGenerator[NodeTuple, None]:
        """Export packed nodes returned by a given query using ``/api/v1/storm/export``.

        Parameters
        ----------
        text : str
            A Storm query that returns nodes to export.
        opts : dict | None, optional
            The Storm options to use for the export - see
            ``synapse.tools.storm.ExportCmd`` for some export specific options
            to use, by default None.

        Yields
        ------
        NodeTuple
            Each packed node returned by the query, like
            ``synapse.cortex.Cortex.exportStorm``. Nodes are yielded as they are
            streamed by the Cortex.

        Raises
        ------
        HttpCortexError
            If an exception is raised when making an HTTP request to the Cortex,
            the Cortex responds with an error, or the response can't be read.
        """

        url = "/api/v1/storm/export"

        payload = self._prep_payload(text, opts=opts)

        try:
            async with self.sess.get(
                url, json=payload, ssl=self.ssl_verify, allow_redirects=False
            ) as resp:
                if resp.status != 200:
                    raise HttpCortexError(await self._resp_err(resp))

                # The body is a stream of msgpack encoded nodes, one after another.
                unpk = s_msgpack.Unpk()
                async for byts in resp.content.iter_any():
                    for _, node in unpk.feed(byts):
                        yield node
        except Exception as err:
            raise HttpCortexError(f"Unable to export nodes: {err}", err) from err

    async def login(self, close=False):
        """Login to the Cortex with the user/pass (or API key) supplied at instantiation.

        If a user/pass is supplied, cookie based authentication is used.

        Sets the cookie returned by the Cortex in the underlying ``ClientSession``.
        Ignores the expiration date because there was errors adding the
        ``SimpleCookie`` to the session's ``CookieJar``. Instead we use the
        raw cookie value, without options set by the server. The cookie is only
        sent back to the Cortex's host.

        If the Cortex rejects the login, the raised ``HttpCortexLoginError`` has the
        Cortex's error code and message, ex. ``Login error (AuthDeny): Incorrect password.``

        Cortex cookies expire after 2 weeks. So this object shouldn't live
        longer than that without calling this method again.

        If an API key is passed at instantiation, the user/pass combo is ignored 
        and the ``ClientSession`` is configured to send the API key value in the
        ``X-API-KEY`` header with every request.

        Parameters
        ----------
        close : bool
            Close the underlying session when logins fail, by default False.
        """

        try:
            await self._login()
        except Exception as err:
            if close:
                await self.stop()
            raise err

    async def _login(self):

        if self.token:
            self.sess.headers["X-API-KEY"] = self.token

        elif self.usr and self.pwd:
            info = {"user": self.usr, "passwd": self.pwd}
            url = "/api/v1/login"

            try:
                async with self.sess.post(
                    url, json=info, ssl=self.ssl_verify, allow_redirects=False
                ) as resp:
                    try:
                        item = await resp.json(content_type=None)
                    except ValueError:
                        item = None
            except Exception as err:
                raise HttpCortexLoginError(
                    f"Error making login request to {self.url}: {err}", err
                ) from err

            if not isinstance(item, dict):
                raise HttpCortexLoginError(
                    f"Login error: unexpected response from {self.url} "
                    f"(HTTP {resp.status} {resp.reason})"
                )

            if item.get("status") != "ok":
                code = item.get("code")
                mesg = item.get("mesg")
                raise HttpCortexLoginError(f"Login error ({code}): {mesg}")

            session_cookie = resp.cookies.get("sess")

            if session_cookie is None:
                raise HttpCortexLoginError(
                    "Successfully authenticated but Synapse did not send session cookie"
                )

            # Keep the cookie scoped to the Cortex that set it.
            self.sess.cookie_jar.update_cookies(
                {"sess": session_cookie.value}, response_url=resp.url
            )

        else:
            raise HttpCortexLoginError(f"No user/pass or API key passed to HTTPCortex!")

    async def stop(self) -> None:
        """Stop this instance by closing its HTTP session."""

        if self._sess is not None:
            await self._sess.close()

    close = stop

    async def storm(
        self, text: str, opts: dict | None = None, tuplify: bool = True
    ) -> collections.abc.AsyncGenerator[StormMsg, None]:
        """Evaulate a Storm query and yield the streamed Storm messages.

        Parameters
        ----------
        text : str
            The Storm code to execute.
        opts : dict | None, optional
            Storm options to use when executing this Storm code, by default None.
        tuplify : bool, optional
            Whether to pass streamed Storm messages to the ``synapse.lib.msgpack.deepcopy``
            function for conversion to the "packed tuple" format that most Cortex
            methods use. This results in a slight performance hit but it plays nice
            with all of the existing Synapse code, most importantly the CLI. Setting
            this option to False, will remove the performance concerns but it may
            break other tooling that are expecting "packed tuple" input values.
            ``synapse.common.tuplify`` was another candidate over ``deepcopy``, but
            ``deepcopy`` is faster.
            By default True.

        Yields
        -------
        StormMsg
            Each message streamed by the Cortex.

        Raises
        ------
        HttpCortexError
            If an exception is raised when making an HTTP request to the Cortex,
            or the Cortex responds with an error (its code and message are in
            the exception's message).
        HttpCortexJsonError
            If the response isn't a stream of JSON docs, or it ends part way
            through one.
        """

        url = "/api/v1/storm"

        data = self._prep_payload(text, opts=opts)

        try:
            async with self.sess.get(
                url, json=data, ssl=self.ssl_verify, allow_redirects=False
            ) as resp:
                if resp.status != 200:
                    raise HttpCortexError(await self._resp_err(resp))

                # The Cortex streams JSON docs back to back. It sends one per HTTP
                # chunk, but nothing guarantees they reach us that way (ex. a proxy
                # may re-chunk the stream). So buffer the decoded text and yield
                # each complete JSON doc found in it.
                buf = ""
                jsondec = json.JSONDecoder()
                utf8dec = codecs.getincrementaldecoder("utf-8")()

                async for byts, chunkend in resp.content.iter_chunks():
                    # A multi-byte character may be split between reads.
                    buf += utf8dec.decode(byts)

                    # Only try to decode when a doc may have just ended. This keeps
                    # us from re-parsing a large doc for each piece of it we read.
                    if not chunkend and b"\n" not in byts:
                        continue

                    while buf := buf.lstrip():
                        try:
                            mesg, eoff = jsondec.raw_decode(buf)
                        except json.JSONDecodeError:
                            # An incomplete doc, read more of the stream.
                            break

                        buf = buf[eoff:]

                        if tuplify:
                            yield s_msgpack.deepcopy(mesg)
                        else:
                            yield mesg

                # Whatever is left when the stream ends should be whole docs.
                buf += utf8dec.decode(b"", final=True)
                while buf := buf.lstrip():
                    mesg, eoff = jsondec.raw_decode(buf)
                    buf = buf[eoff:]

                    if tuplify:
                        yield s_msgpack.deepcopy(mesg)
                    else:
                        yield mesg

        except json.JSONDecodeError as err:
            raise HttpCortexJsonError(
                f"Malformed JSON response from {self.url}: {err}\nDoc:\n{err.doc}", err
            ) from err

        except Exception as err:
            raise HttpCortexError(
                f"Unable to execute storm on {self.url}: {err}", err
            ) from err

    async def stormlist(
        self, text: str, opts: dict | None = None, tuplify: bool = True
    ) -> list[StormMsg]:
        return [msg async for msg in self.storm(text, opts=opts, tuplify=tuplify)]

    # TODO - Implement these methods so we can fully support Storm CLI features.
    # NOTE - It's going to be tough to do these over HTTP until the Axon APIs
    #        are proxied by the Cortex API.
    async def getAxonBytes(self, *args, **kwargs):
        """Not implemented - here to support an HTTP Storm CLI."""
        raise HttpCortexNotImplementedError(
            "HttpCortex doesn't implement getAxonBytes!"
        )

    async def getAxonUpload(self, *args, **kwargs):
        """Not implemented - here to support an HTTP Storm CLI."""
        raise HttpCortexNotImplementedError(
            "HttpCortex doesn't implement getAxonUpload!"
        )
