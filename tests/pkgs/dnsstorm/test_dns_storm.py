import os

import synapse.tests.utils as s_test

from ... import DIRNAME
from ..fakehttp import fakeHttp

class DnsStormTest(s_test.StormPkgTest):

    assetdir = os.path.join(DIRNAME, 'tests/pkgs/testassets')
    pkgprotos = (os.path.join(DIRNAME, 'src/pkgs/dnsstorm/dnsstorm.yaml'),)

    async def test_dns_queries(self):

        async with self.getTestCore() as core:

            queries = [
                "dns.request --query google.com",
                "dns.request --query google.com --type NS",
                "dns.request --query google.com --type MX",
                "[inet:fqdn=google.com] | dns.request --type TXT",
                "dns.request --query google.com --type AAAA",
                "[inet:ipv4=1.1.1.1 inet:ipv4=8.8.8.8] | dns.request --type PTR",
                # TODO Get working examples of these
                # "dns.request --query google.com --type CNAME",
            ]

            for query in queries:
                msgs = await core.stormlist(query)
                print([m[1] for m in msgs if m[0] == 'node'])
                self.stormHasNoWarnErr(msgs)


URL = "https://cloudflare-dns.com/dns-query"

# The ip6.arpa name of 2001:4860:4860::8844.
ARPA6 = "4.4.8.8.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.6.8.4.0.6.8.4.1.0.0.2.ip6.arpa"


def doh(answers=None):
    """A Cloudflare DoH reply. answers maps a record type number to the data of its answers."""

    def reply(req):
        name = req["params"]["name"]
        rtype = int(req["params"]["type"])
        body = {"Status": 0, "Question": [{"name": name, "type": rtype}]}
        datas = (answers or {}).get(rtype)
        if datas:
            body["Answer"] = [{"name": name, "type": rtype, "TTL": 300, "data": data} for data in datas]
        return body

    return reply


def answers(msgs):
    """The inet:dns:answer nodes in msgs. (With inbound nodes, dns.request yields them as well.)"""
    return [m[1] for m in msgs if m[0] == "node" and m[1][0][0] == "inet:dns:answer"]


def params(http):
    """The (name, type) each request asked Cloudflare for."""
    return [(req["params"]["name"], int(req["params"]["type"])) for req in http.requests]


class DnsStormRequestTest(s_test.StormPkgTest):
    """Tests of the exact requests dns.request makes. Cloudflare is faked, nothing is sent."""

    pkgprotos = (os.path.join(DIRNAME, 'src/pkgs/dnsstorm/dnsstorm.yaml'),)

    async def test_dns_ptr_ipv4(self):
        """A PTR query reverses the octets, and the answer is for the IP that was asked about."""

        async with self.getTestCore() as core:
            for query in (
                "dns.request --query 8.8.4.4 --type PTR",
                "[inet:ipv4=8.8.4.4] | dns.request --type PTR",
                # A name that's already a reverse DNS name is queried as it is.
                "dns.request --query 4.4.8.8.in-addr.arpa --type PTR",
            ):
                await core.nodes("inet:dns:answer | delnode --force")
                with fakeHttp(doh({12: ["dns.google."]})) as http:
                    msgs = await core.stormlist(query)
                self.stormHasNoWarnErr(msgs)
                self.eq([URL], http.urls(), msg=query)
                self.eq([("4.4.8.8.in-addr.arpa", 12)], params(http), msg=query)
                self.eq({"Accept": "application/dns-json"}, http.requests[0]["headers"])

                nodes = answers(msgs)
                self.len(1, nodes, msg=query)
                self.eq((0x08080404, "dns.google"), nodes[0][1]["props"]["rev"])
                self.notin("rev6", nodes[0][1]["props"])

                # The inet:dns:rev is for 8.8.4.4, not 4.4.8.8.
                self.len(1, await core.nodes("inet:dns:rev=(8.8.4.4, dns.google)"), msg=query)
                self.len(1, await core.nodes("inet:dns:rev"), msg=query)
                self.len(0, await core.nodes("inet:dns:rev:ipv4=4.4.8.8"), msg=query)
                self.len(0, await core.nodes("inet:dns:rev6"), msg=query)

                # The request is modeled with the name that was queried.
                reqs = await core.nodes("inet:dns:answer -> inet:dns:request")
                self.len(1, reqs)
                self.eq("4.4.8.8.in-addr.arpa", reqs[0].get("query:name"))
                self.eq(0x08080404, reqs[0].get("query:name:ipv4"))
                # The answer has the time of the request.
                self.eq(reqs[0].get("time"), nodes[0][1]["props"]["time"])

    async def test_dns_ptr_names(self):
        """The reverse DNS names of IPs, and the IPs of reverse DNS names."""

        async with self.getTestCore() as core:
            name = "return($lib.import(slib.dns.request.lib).ptrName($ip))"
            for ip, arpa in (
                ("8.8.4.4", "4.4.8.8.in-addr.arpa"),
                ("192.168.1.20", "20.1.168.192.in-addr.arpa"),
                ("2001:4860:4860::8844", ARPA6),
                ("2001:4860:4860:0:0:0:0:8844", ARPA6),
                ("::1", "1." + "0." * 31 + "ip6.arpa"),
                ("::", "0." * 32 + "ip6.arpa"),
                ("2001:db8::", "0." * 24 + "8.b.d.0.1.0.0.2.ip6.arpa"),
                ("1:2:3:4:5:6:7:8", "8.0.0.0.7.0.0.0.6.0.0.0.5.0.0.0.4.0.0.0.3.0.0.0.2.0.0.0.1.0.0.0.ip6.arpa"),
                # Not IP addresses.
                ("4.4.8.8.in-addr.arpa", None),
                (ARPA6, None),
                ("google.com", None),
                ("fe80::1%eth0", None),
                ("", None),
                (None, None),
            ):
                self.eq(arpa, await core.callStorm(name, opts={"vars": {"ip": ip}}), msg=ip)

            addr = "return($lib.import(slib.dns.request.lib).ptrAddr($name))"
            for arpa, valu in (
                ("4.4.8.8.in-addr.arpa", ["inet:ipv4", "8.8.4.4"]),
                ("10.0.0.1.in-addr.arpa", ["inet:ipv4", "1.0.0.10"]),
                (ARPA6, ["inet:ipv6", "2001:4860:4860::8844"]),
                ("google.com", None),
                # An IP is its own address.
                ("8.8.4.4", ["inet:ipv4", "8.8.4.4"]),
                ("0-25.4.8.8.in-addr.arpa", None),
            ):
                self.eq(valu, await core.callStorm(addr, opts={"vars": {"name": arpa}}), msg=arpa)

    async def test_dns_ptr_ipv6(self):
        async with self.getTestCore() as core:
            for query in (
                'dns.request --query "2001:4860:4860::8844" --type PTR',
                '[inet:ipv6="2001:4860:4860::8844"] | dns.request --type PTR',
                f"dns.request --query {ARPA6} --type PTR",
            ):
                await core.nodes("inet:dns:answer | delnode --force")
                with fakeHttp(doh({12: ["dns.google."]})) as http:
                    msgs = await core.stormlist(query)
                self.stormHasNoWarnErr(msgs)
                self.eq([(ARPA6, 12)], params(http), msg=query)

                nodes = answers(msgs)
                self.len(1, nodes, msg=query)
                self.eq(("2001:4860:4860::8844", "dns.google"), nodes[0][1]["props"]["rev6"])
                self.notin("rev", nodes[0][1]["props"])
                self.len(1, await core.nodes('inet:dns:rev6=("2001:4860:4860::8844", dns.google)'))
                self.len(0, await core.nodes("inet:dns:rev"))

    async def test_dns_ptr_answer_name(self):
        """The IP comes from the name that was queried, the answer's name can be another one."""

        def reply(req):
            # RFC 2317 classless delegation: the PTR is on the name a CNAME points at.
            return {"Status": 0, "Answer": [
                {"name": "4.4.8.8.in-addr.arpa", "type": 5, "TTL": 300, "data": "4.0-25.4.8.8.in-addr.arpa."},
                {"name": "4.0-25.4.8.8.in-addr.arpa", "type": 12, "TTL": 300, "data": "dns.google."},
            ]}

        async with self.getTestCore() as core:
            with fakeHttp(reply):
                msgs = await core.stormlist("dns.request --query 8.8.4.4 --type PTR")
            self.stormHasNoWarnErr(msgs)
            self.len(2, [m for m in msgs if m[0] == "node"])
            self.len(1, await core.nodes("inet:dns:rev=(8.8.4.4, dns.google)"))
            self.len(1, await core.nodes("inet:dns:rev"))
            self.len(1, await core.nodes("inet:dns:answer +:cname"))

            # A PTR query for a name that isn't an IP's is still made, there's just no IP to model.
            with fakeHttp(doh({12: ["printer.local."]})) as http:
                msgs = await core.stormlist("dns.request --query _ipp._tcp.local --type PTR")
            self.stormHasNoWarnErr(msgs)
            self.eq([("_ipp._tcp.local", 12)], params(http))
            self.len(1, [m for m in msgs if m[0] == "node"])
            self.len(1, await core.nodes("inet:dns:rev"))
            self.len(0, await core.nodes("inet:dns:rev6"))

    async def test_dns_type_case(self):
        """--type isn't case sensitive."""

        async with self.getTestCore() as core:
            for typ, num in (("aaaa", 28), ("Ns", 2), ("ptr", 12), ("A", 1)):
                query = "8.8.4.4" if num == 12 else "google.com"
                name = "4.4.8.8.in-addr.arpa" if num == 12 else "google.com"
                with fakeHttp(doh()) as http:
                    msgs = await core.stormlist(f"dns.request --query {query} --type {typ}")
                self.stormHasNoWarnErr(msgs)
                self.eq([(name, num)], params(http), msg=typ)

            # Inbound IPs are only queried for PTR records, in any case.
            with fakeHttp(doh({12: ["dns.google."]})) as http:
                msgs = await core.stormlist("[inet:ipv4=8.8.4.4] | dns.request --type ptr")
            self.stormHasNoWarnErr(msgs)
            self.eq([("4.4.8.8.in-addr.arpa", 12)], params(http))
            self.len(1, await core.nodes("inet:dns:rev=(8.8.4.4, dns.google)"))

            lib = "$lib.import(slib.dns.request.lib)"
            with fakeHttp(doh({16: ['"v=spf1 -all"']})) as http:
                self.len(1, await core.nodes(f"for $answer in {lib}.doQuery(google.com, type=txt) {{ yield $answer }}"))
            self.eq([("google.com", 16)], params(http))

            # A type that isn't supported is a warning to the user, and nothing is sent.
            with fakeHttp(doh()) as http:
                msgs = await core.stormlist("dns.request --query google.com --type SRV")
            self.stormIsInWarn('dns.request does not support the DNS query type "SRV"', msgs)
            self.eq([], http.urls())

    async def test_dns_errors(self):
        """Errors are warnings to the user, not lines in the Cortex's log."""

        async with self.getTestCore() as core:
            query = "dns.request --query google.com"

            with fakeHttp((500, "oops")):
                msgs = await core.stormlist(query)
            self.stormHasNoErr(msgs)
            self.stormIsInWarn("An HTTP error was returned by Cloudflare's DoH service (google.com): 500", msgs)

            with fakeHttp((-1, "")):
                msgs = await core.stormlist(query)
            self.stormHasNoErr(msgs)
            self.stormIsInWarn("An exception occurred querying Cloudflare's DoH service (google.com): ", msgs)
            self.stormIsInWarn("ClientConnectorError", msgs)

            with fakeHttp("<html>not json</html>"):
                msgs = await core.stormlist(query)
            self.stormHasNoErr(msgs)
            self.stormIsInWarn("Cloudflare's DoH service returned invalid JSON (google.com)", msgs)

            # No Answer (the name has no records of the type), or a body that isn't a DoH reply.
            for body in ({"Status": 3}, {"Status": 0, "Answer": None}, [], "null", '"text"'):
                with fakeHttp(body):
                    msgs = await core.stormlist(query)
                    self.eq([], await core.callStorm("return($lib.import(slib.dns.request.lib).getDnsAnswer(google.com))"))
                self.stormHasNoWarnErr(msgs)
                self.len(0, [m for m in msgs if m[0] == "node"])

            self.len(0, await core.nodes("inet:dns:answer"))

    async def test_dns_query_inbound(self):
        """--query drops the inbound nodes, and makes one request however many there were."""

        async with self.getTestCore() as core:
            await core.nodes("[ inet:fqdn=a.example inet:fqdn=b.example inet:fqdn=c.example ]")

            with fakeHttp(doh({1: ["142.250.72.78"]})) as http:
                msgs = await core.stormlist("inet:fqdn:domain=example | dns.request --query google.com")
            self.stormHasNoWarnErr(msgs)
            self.eq([("google.com", 1)], params(http))
            nodes = [m[1][0] for m in msgs if m[0] == "node"]
            self.len(1, nodes)
            self.eq("inet:dns:answer", nodes[0][0])
            self.len(1, await core.nodes("inet:dns:answer"))
            self.len(1, await core.nodes("inet:dns:a=(google.com, 142.250.72.78)"))

            # Without --query, each inbound node is queried.
            with fakeHttp(doh({1: ["1.2.3.4"]})) as http:
                msgs = await core.stormlist("inet:fqdn:domain=example | dns.request")
            self.stormHasNoWarnErr(msgs)
            self.sorteq([(f"{c}.example", 1) for c in "abc"], params(http))
            self.len(3, answers(msgs))
            self.len(3, await core.nodes("inet:dns:a:ipv4=1.2.3.4"))

            # And it still works with no inbound nodes at all.
            with fakeHttp(doh({1: ["1.2.3.4"]})) as http:
                self.len(1, await core.nodes("dns.request --query google.com"))
            self.len(1, http.requests)
