"""A fake ``$lib.inet.http`` for the package tests, so they never send a request.

Every request Storm makes while it's patched in is recorded, with the exact URL, params and
other arguments the package passed, and answered with a canned reply::

    with fakeHttp({"ip": "8.8.4.4"}) as http:
        await core.nodes("slib.ipinfo --query 8.8.4.4")
    assert http.urls() == ["https://api.ipinfo.io/lite/8.8.4.4"]
"""

import contextlib
import json
from unittest.mock import patch

import synapse.lib.stormhttp as s_stormhttp
import synapse.lib.stormtypes as s_stormtypes


class FakeHttp:
    """The requests Storm made, and the replies to give them."""

    def __init__(self, reply=None):
        # What to answer with: a body (bytes, str, or a value to send as JSON), a
        # (code, body) or (code, body, headers) tuple, or a function that takes the request
        # and returns one of those.
        self.reply = reply
        # Every request: {"method", "url", "headers", "params", "allow_redirects", ...}, the
        # arguments $lib.inet.http was called with.
        self.requests = []

    def urls(self) -> list:
        """The URL of each request, in order."""
        return [req["url"] for req in self.requests]

    async def request(self, meth, url, **kwargs):
        req = {"method": meth, "url": await s_stormtypes.toprim(url)}
        for name, valu in kwargs.items():
            req[name] = await s_stormtypes.toprim(valu)
        self.requests.append(req)

        reply = self.reply(req) if callable(self.reply) else self.reply
        code, body, headers = 200, reply, {}
        if isinstance(reply, tuple):
            code, body = reply[:2]
            if len(reply) > 2:
                headers = reply[2]
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.encode()

        info = {
            "code": code,
            "reason": "OK" if code == 200 else "Error",
            "headers": headers,
            "url": req["url"],
            "body": body,
            "history": [],
            "request_headers": {},
        }
        if code == -1:
            info["reason"] = "Exception occurred during request: ClientConnectorError: fake"
            info["err"] = ("ClientConnectorError", {"mesg": "fake"})
        return s_stormhttp.HttpResp(info)


@contextlib.contextmanager
def fakeHttp(reply=None):
    """Answer every ``$lib.inet.http`` request with reply, and record it. Yields a FakeHttp."""
    fake = FakeHttp(reply)

    async def request(http, meth, url, **kwargs):
        return await fake.request(meth, url, **kwargs)

    with patch("synapse.lib.stormhttp.LibHttp._httpRequest", request):
        yield fake
