import json
import os

import synapse.tests.utils as s_test

from ... import DIRNAME
from ..fakehttp import fakeHttp

URL = "https://api.ipinfo.io/lite"


def ipinfo(req):
    """An ipinfo.io Lite API reply for the IP in the request's URL."""
    return {
        "ip": req["url"].rsplit("/", 1)[1],
        "asn": "AS15169",
        "as_name": "Google LLC",
        "as_domain": "google.com",
        "country_code": "US",
        "country": "United States",
        "continent_code": "NA",
        "continent": "North America",
    }


class IpInfoTest(s_test.StormPkgTest):

    assetdir = os.path.join(DIRNAME, 'tests/pkgs/testassets')
    pkgprotos = (
        os.path.join(DIRNAME, 'src/pkgs/ipinfo/ipinfo.yaml'),
        os.path.join(DIRNAME, 'src/pkgs/utils/utils.yaml'),
    )

    async def setToken(self, core, token="globaltoken"):
        await core.callStorm('$lib.globals.set("slib:ipinfo:token", $token)', opts={"vars": {"token": token}})

    async def test_ipinfo_pkg(self):
        async with self.getTestCore() as core:
            self.isin("slib.ipinfo", core.stormcmds)
            for mod in ("slib.ipinfo.lib", "slib.ipinfo.privsep"):
                self.isin(mod, core.stormmods)
                self.stormHasNoErr(await core.stormlist(f"$mod = $lib.import({mod})"))
            self.stormIsInPrint("IPs to query ipinfo.io for", await core.stormlist("slib.ipinfo --help"))

    async def test_ipinfo_query_url(self):
        """The IP is in the request's URL (every lookup used to request /lite/)."""

        async with self.getTestCore() as core:
            await self.setToken(core)

            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("slib.ipinfo --query 8.8.4.4")
            self.stormHasNoWarnErr(msgs)
            self.eq([f"{URL}/8.8.4.4"], http.urls())
            self.eq("GET", http.requests[0]["method"])
            self.eq({"Authorization": "Bearer globaltoken"}, http.requests[0]["headers"])
            self.none(http.requests[0].get("params"))
            # Redirects would take the token somewhere else.
            self.false(http.requests[0]["allow_redirects"])

            self.eq([("inet:ipv4", 0x08080404)], [m[1][0] for m in msgs if m[0] == "node"])
            nodes = await core.nodes("inet:ipv4=8.8.4.4")
            self.eq(15169, nodes[0].get("asn"))
            self.len(1, await core.nodes("inet:asn=15169 -> ou:org +:name='google llc'"))

            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist('slib.ipinfo --query "2001:4860:4860:0::8844"')
            self.stormHasNoWarnErr(msgs)
            self.eq([f"{URL}/2001:4860:4860::8844"], http.urls())
            self.eq([("inet:ipv6", "2001:4860:4860::8844")], [m[1][0] for m in msgs if m[0] == "node"])
            self.eq(15169, (await core.nodes('inet:ipv6="2001:4860:4860::8844"'))[0].get("asn"))

    async def test_ipinfo_query_nodes(self):
        """Inbound IPs are queried by their printable address, not inet:ipv4's integer value."""

        async with self.getTestCore() as core:
            await self.setToken(core)

            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist('[ inet:ipv4=8.8.4.4 inet:ipv6="2001:4860:4860::8844" ] | slib.ipinfo')
            self.stormHasNoWarnErr(msgs)
            self.eq([f"{URL}/8.8.4.4", f"{URL}/2001:4860:4860::8844"], http.urls())
            self.eq([("inet:ipv4", 0x08080404), ("inet:ipv6", "2001:4860:4860::8844")],
                    [m[1][0] for m in msgs if m[0] == "node"])
            self.len(2, await core.nodes("inet:ipv4 inet:ipv6 +:asn=15169"))

            # Other forms are never sent to ipinfo.io, they pass through with a warning the user sees.
            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("[ inet:fqdn=google.com inet:ipv4=1.1.1.1 ] | slib.ipinfo")
            self.stormHasNoErr(msgs)
            self.stormIsInWarn('The node form "inet:fqdn" is not supported by the slib.ipinfo command', msgs)
            self.eq([f"{URL}/1.1.1.1"], http.urls())
            self.eq([("inet:fqdn", "google.com"), ("inet:ipv4", 0x01010101)], [m[1][0] for m in msgs if m[0] == "node"])

    async def test_ipinfo_query_inbound(self):
        """--query drops the inbound nodes, and makes one request however many there were."""

        async with self.getTestCore() as core:
            await self.setToken(core)
            await core.nodes("[ inet:ipv4=10.0.0.1 inet:ipv4=10.0.0.2 inet:ipv4=10.0.0.3 ]")

            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("inet:ipv4=10.0.0.0/24 | slib.ipinfo --query 8.8.4.4")
            self.stormHasNoWarnErr(msgs)
            self.eq([f"{URL}/8.8.4.4"], http.urls())
            self.eq([("inet:ipv4", 0x08080404)], [m[1][0] for m in msgs if m[0] == "node"])
            self.len(0, await core.nodes("inet:ipv4=10.0.0.0/24 +:asn"))

            # Without --query, each inbound node is queried.
            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("inet:ipv4=10.0.0.0/24 | slib.ipinfo")
            self.stormHasNoWarnErr(msgs)
            self.eq([f"{URL}/10.0.0.{i}" for i in (1, 2, 3)], http.urls())
            self.len(3, [m for m in msgs if m[0] == "node"])
            self.len(3, await core.nodes("inet:ipv4=10.0.0.0/24 +:asn=15169"))

    async def test_ipinfo_query_invalid(self):
        """Only a normalized IP address is put in the URL of the request with the token."""

        async with self.getTestCore() as core:
            await self.setToken(core)
            q = "return($lib.import(slib.ipinfo.privsep).query($ip))"

            for ip, sent in (
                ("8.8.4.4", "8.8.4.4"),
                ("8.8.4.4\n", "8.8.4.4"),
                ("2001:4860:4860:0:0:0:0:8844", "2001:4860:4860::8844"),
            ):
                with fakeHttp(ipinfo) as http:
                    retn = await core.callStorm(q, opts={"vars": {"ip": ip}})
                self.true(retn["status"], msg=ip)
                self.eq([f"{URL}/{sent}"], http.urls())

            for ip in ("", "me", "../me", "8.8.4.4/../me", "8.8.4.4/json", "8.8.4.4?token=x", "8.8.4.4@evil.example",
                       "google.com", "8.8.4.0/24", "fe80::1%eth0", 134743044, None):
                with fakeHttp(ipinfo) as http:
                    retn = await core.callStorm(q, opts={"vars": {"ip": ip}})
                self.false(retn["status"], msg=ip)
                self.isin("can only be queried for an IPv4 or IPv6 address", retn["mesg"])
                self.eq([], http.urls(), msg=ip)

            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("slib.ipinfo --query not-an-ip")
            self.stormHasNoErr(msgs)
            self.stormIsInWarn("can only be queried for an IPv4 or IPv6 address, not: not-an-ip", msgs)
            self.eq([], http.urls())
            self.len(0, [m for m in msgs if m[0] == "node"])

    async def test_ipinfo_errors(self):
        """Errors are warnings to the user, not lines in the Cortex's log."""

        async with self.getTestCore() as core:
            # No token at all is an error with a name and a message ($lib.raise takes both).
            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("slib.ipinfo --query 8.8.4.4")
            self.stormIsInErr("No IpInfo API token named 'slib:ipinfo:token' was found", msgs)
            self.eq(["NeedConfValu"], [m[1][0] for m in msgs if m[0] == "err"])
            self.eq([], http.urls())

            await self.setToken(core)
            await core.nodes("[ inet:ipv4=8.8.4.4 ]")
            for reply, mesg in (
                ((500, "oops"), 'An HTTP error was returned by the IpInfo API for "8.8.4.4": 500'),
                ((302, "", {"Location": "https://evil.example/"}), 'An HTTP error was returned by the IpInfo API for "8.8.4.4": 302'),
                ((-1, ""), 'An exception occurred querying the IpInfo API for "8.8.4.4": '),
                ("<html>", 'The IpInfo API returned invalid JSON for "8.8.4.4"'),
                ([], 'The IpInfo API returned a list instead of a dict for "8.8.4.4"'),
            ):
                for query in ("slib.ipinfo --query 8.8.4.4", "inet:ipv4=8.8.4.4 | slib.ipinfo"):
                    with fakeHttp(reply) as http:
                        msgs = await core.stormlist(query)
                    self.stormHasNoErr(msgs)
                    self.stormIsInWarn(mesg, msgs)
                    self.len(1, http.requests)
            self.len(0, await core.nodes("inet:ipv4 +:asn"))

    async def test_ipinfo_perms(self):
        async with self.getTestCore() as core:
            await self.setToken(core)
            visi = await core.auth.addUser("visi")
            await visi.addRule((True, ("node",)))
            opts = {"user": visi.iden}

            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("slib.ipinfo --query 8.8.4.4", opts=opts)
                self.stormIsInErr("requires permission: slib.ipinfo.user", msgs)
                msgs = await core.stormlist("$lib.import(slib.ipinfo.lib)", opts=opts)
                self.stormIsInErr("slib.ipinfo.user", msgs)
                msgs = await core.stormlist("$lib.import(slib.ipinfo.privsep)", opts=opts)
                self.stormIsInErr("slib.ipinfo.user", msgs)
            self.eq([], http.urls())

            # With the perm, a user's queries use the global token. They need no perms on globals,
            # and can't read the token.
            await visi.addRule((True, ("slib", "ipinfo", "user")))
            with fakeHttp(ipinfo) as http:
                msgs = await core.stormlist("slib.ipinfo --query 8.8.4.4", opts=opts)
                self.stormHasNoWarnErr(msgs)
                retn = await core.callStorm("return($lib.import(slib.ipinfo.privsep).query(8.8.4.4))", opts=opts)
            self.len(1, [m for m in msgs if m[0] == "node"])
            self.eq(["Bearer globaltoken"] * 2, [req["headers"]["Authorization"] for req in http.requests])
            self.true(retn["status"])
            self.notin("globaltoken", json.dumps(retn))
            self.notin("globaltoken", json.dumps(msgs))
            msgs = await core.stormlist('$lib.print($lib.globals.get("slib:ipinfo:token"))', opts=opts)
            self.stormIsInErr("must have permission globals.get", msgs)
            self.notin("globaltoken", json.dumps(msgs))

            # A user's own token (their user var) is used instead of the global one.
            await core.callStorm('$lib.user.vars.set("slib:ipinfo:token", usertoken)', opts=opts)
            with fakeHttp(ipinfo) as http:
                self.stormHasNoWarnErr(await core.stormlist("slib.ipinfo --query 8.8.4.4", opts=opts))
                self.stormHasNoWarnErr(await core.stormlist("slib.ipinfo --query 8.8.4.4"))
            self.eq(["Bearer usertoken", "Bearer globaltoken"], [req["headers"]["Authorization"] for req in http.requests])

            # And it's enough on its own, without a global token.
            await core.callStorm('$lib.globals.pop("slib:ipinfo:token")')
            with fakeHttp(ipinfo) as http:
                self.stormHasNoWarnErr(await core.stormlist("[ inet:ipv4=1.1.1.1 ] | slib.ipinfo", opts=opts))
                msgs = await core.stormlist("slib.ipinfo --query 8.8.4.4")
                self.stormIsInErr("No IpInfo API token", msgs)
            self.eq([f"{URL}/1.1.1.1"], http.urls())
            self.eq("Bearer usertoken", http.requests[0]["headers"]["Authorization"])

    async def test_ipinfo_lib_ingestIpInfo_4_full(self):

        async with self.getTestCore() as core:

            example_ip4_full = {
                "ip": "8.8.8.8",
                "asn": "AS15169",
                "as_name": "Google LLC",
                "as_domain": "google.com",
                "country_code": "US",
                "country": "United States",
                "continent_code": "NA",
                "continent": "North America"
            }

            msgs = await core.stormlist(
                '''yield $lib.import(slib.ipinfo.lib).ingestIpInfo($data, $query)''',
                {'vars': {'data': example_ip4_full, 'query': '8.8.8.8'}}
            )

            assert len([m[1] for m in msgs if m[0] == 'node']) == 1
            node = [m[1] for m in msgs if m[0] == 'node'][0]
            assert node[0][0] == 'inet:ipv4'
            assert node[1]['props']['asn'] == 15169

            asnNode = await core.getNodeByNdef(('inet:asn', '15169'))
            assert asnNode is not None
            assert isinstance(asnNode.props['owner'], str)

            orgNode = await core.getNodeByNdef(('ou:org', asnNode.props['owner']))
            assert orgNode is not None
            assert orgNode.props['name'] == "google llc"


    async def test_ipinfo_lib_ingestIpInfo_6_full(self):

        async with self.getTestCore() as core:

            example_ip6_full = {
                "ip": "2001:4860:4860::8888",
                "asn": "AS15169",
                "as_name": "Google LLC",
                "as_domain": "google.com",
                "country_code": "US",
                "country": "United States",
                "continent_code": "NA",
                "continent": "North America"
            }

            msgs = await core.stormlist(
                '''yield $lib.import(slib.ipinfo.lib).ingestIpInfo($data, $query)''',
                {'vars': {'data': example_ip6_full, 'query': '2001:4860:4860::8888'}}
            )

            assert len([m[1] for m in msgs if m[0] == 'node']) == 1
            node = [m[1] for m in msgs if m[0] == 'node'][0]
            assert node[0][0] == 'inet:ipv6'
            assert node[1]['props']['asn'] == 15169

            asnNode = await core.getNodeByNdef(('inet:asn', '15169'))
            assert asnNode is not None
            assert isinstance(asnNode.props['owner'], str)

            orgNode = await core.getNodeByNdef(('ou:org', asnNode.props['owner']))
            assert orgNode is not None
            assert orgNode.props['name'] == "google llc"


    async def test_ipinfo_lib_ingestIpInfo_4_partial(self):

        async with self.getTestCore() as core:

            example_ip4_partial = {
                "ip": "8.8.8.8",
                "asn": "AS15169",
                "as_name": "",
                "as_domain": "",
                "country_code": "US",
                "country": "United States",
                "continent_code": "NA",
                "continent": "North America"
            }

            msgs = await core.stormlist(
                '''yield $lib.import(slib.ipinfo.lib).ingestIpInfo($data, $query)''',
                {'vars': {'data': example_ip4_partial, 'query': '8.8.8.8'}}
            )

            assert len([m[1] for m in msgs if m[0] == 'node']) == 1
            node = [m[1] for m in msgs if m[0] == 'node'][0]
            assert node[0][0] == 'inet:ipv4'
            assert node[1]['props']['asn'] == 15169

            # An empty AS name makes no owner org.
            asnNode = await core.getNodeByNdef(('inet:asn', '15169'))
            assert asnNode is not None
            assert asnNode.props.get('owner') is None
            assert len(await core.nodes('ou:org')) == 0
