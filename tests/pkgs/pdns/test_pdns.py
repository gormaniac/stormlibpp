"""Tests for the slib.pdns Storm package. CIRCL Passive DNS is mocked with VCR cassettes."""

import base64
import contextlib
import json
import os

import synapse.tests.utils as s_test
import vcr

from ... import DIRNAME
from ..fakehttp import fakeHttp

# Real CIRCL responses, recorded with scripts/pkgs/record_circl.py.
CASSETTES = os.path.join(DIRNAME, "tests/pkgs/pdns/cassettes")

CMDS = ("slib.pdns.lookup", "slib.pdns.admin.key")
MODS = ("slib.pdns.lib", "slib.pdns.privsep", "slib.pdns.lib.admin")
SOURCE = "696c119cb73c4a079a2865108c96668a"

AUTH = "Basic " + base64.b64encode(b"myuser:mypasswd").decode()

# The global scoped vault's secrets (root can read them), or null if there's no vault.
SECRETS = """
    $vault = $lib.vault.bytype(pdns, scope=global)
    if ($vault = null) { return((null)) }
    return($vault.secrets)
"""

# The $lib.globals keys slib.pdns 0.1.0 kept the credentials in.
OLD_USER = "slib:pdns:auth:user"
OLD_PASS = "slib:pdns:auth:passwd"
OLD_GLOBALS = f'return(($lib.globals.get("{OLD_USER}"), $lib.globals.get("{OLD_PASS}")))'

# One CIRCL record, as the application/x-ndjson body of a response.
RECORD = {"rrtype": "A", "rrname": "185.194.93.14", "rdata": "circl.lu", "count": 1,
          "time_first": 1696798385, "time_last": 1790942704}


def dribbleHeaders(r1, r2):
    """A VCR matcher: the requests have the same dribble-* headers."""

    def dribble(req):
        return {k.lower(): v for k, v in req.headers.items() if k.lower().startswith("dribble-")}

    assert dribble(r1) == dribble(r2), f"{dribble(r1)} != {dribble(r2)}"


@contextlib.contextmanager
def cassette(name, dribble=False):
    """Play a cassette, failing on any request it doesn't have.

    The requests the package sent are in the cassette's "sent" list. With dribble=True, the
    dribble-* request headers must match the cassette's too.
    """
    myvcr = vcr.VCR(record_mode="none")
    myvcr.register_matcher("dribble", dribbleHeaders)
    match_on = ["method", "scheme", "host", "port", "path", "query"]
    if dribble:
        match_on.append("dribble")

    with myvcr.use_cassette(os.path.join(CASSETTES, f"{name}.yaml"), match_on=match_on) as cass:
        cass.sent = []
        play = cass.play_response

        def playAndSave(req):
            resp = play(req)
            cass.sent.append(req)
            return resp

        cass.play_response = playAndSave
        yield cass


def reqHeader(cass, indx, name):
    """A header of a request the package sent, ignoring case."""
    for key, valu in cass.sent[indx].headers.items():
        if key.lower() == name.lower():
            return valu
    return None


class PdnsTest(s_test.StormPkgTest):

    pkgprotos = (os.path.join(DIRNAME, "src/pkgs/pdns/pdns.yaml"),)

    async def auth(self, core):
        msgs = await core.stormlist("slib.pdns.admin.key myuser mypasswd")
        self.stormHasNoWarnErr(msgs)

    async def test_pdns_pkg(self):
        async with self.getTestCore() as core:
            for cmd in CMDS:
                self.isin(cmd, core.stormcmds)
            for mod in MODS:
                self.isin(mod, core.stormmods)
                self.stormHasNoErr(await core.stormlist(f"$mod = $lib.import({mod})"))

            msgs = await core.stormlist("slib.pdns.lookup --help")
            self.stormIsInPrint("FQDNs to look up", msgs)

            # onload makes the meta:source.
            nodes = await core.nodes(f"meta:source={SOURCE}")
            self.len(1, nodes)
            self.eq("circl.lu passive dns", nodes[0].get("name"))

    async def test_pdns_admin_key(self):
        async with self.getTestCore() as core:
            msgs = await core.stormlist("slib.pdns.admin.key")
            self.stormIsInPrint("No CIRCL Passive DNS credentials are set", msgs)
            self.none(await core.callStorm(SECRETS))

            msgs = await core.stormlist("slib.pdns.admin.key myuser mypasswd")
            self.stormIsInPrint("Saved the CIRCL Passive DNS credentials", msgs)

            # Both credentials are the secrets of one global scoped "pdns" vault, not globals.
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            self.eq("slib.pdns:global", await core.callStorm("return($lib.vault.bytype(pdns, scope=global).name)"))
            self.eq([None, None], await core.callStorm(OLD_GLOBALS))
            msgs = await core.stormlist("slib.pdns.admin.key")
            self.stormIsInPrint("The CIRCL Passive DNS credentials are set", msgs)
            self.notin("mypasswd", json.dumps(msgs))

            # Setting them again replaces both in the same vault.
            vault = await core.callStorm("return($lib.vault.bytype(pdns, scope=global).iden)")
            self.stormHasNoWarnErr(await core.stormlist("slib.pdns.admin.key otheruser otherpasswd"))
            self.eq({"username": "otheruser", "password": "otherpasswd"}, await core.callStorm(SECRETS))
            self.eq(vault, await core.callStorm("return($lib.vault.bytype(pdns, scope=global).iden)"))

            # Credentials that can't be used are rejected, and the saved ones are kept.
            for args, mesg in (
                ("myuser", "a username and a password are required"),
                ("'' mypasswd", "a username and a password are required"),
                ("myuser ''", "a username and a password are required"),
                ("my:user mypasswd", 'the username can\'t have a ":" in it'),
            ):
                msgs = await core.stormlist(f"slib.pdns.admin.key {args}")
                self.stormIsInErr(mesg, msgs)
                self.eq({"username": "otheruser", "password": "otherpasswd"}, await core.callStorm(SECRETS))
            for user, passwd in ((None, "mypasswd"), ("myuser", None), (1, "mypasswd")):
                msgs = await core.stormlist("$lib.import(slib.pdns.lib.admin).setAuth($user, $passwd)",
                                            opts={"vars": {"user": user, "passwd": passwd}})
                self.stormIsInErr("a username and a password are required", msgs)
            # A ":" is fine in the password.
            self.stormHasNoWarnErr(await core.stormlist("slib.pdns.admin.key myuser my:passwd"))
            self.eq({"username": "myuser", "password": "my:passwd"}, await core.callStorm(SECRETS))

            # The credentials can be Storm variables, so they aren't in the (logged) query text.
            msgs = await core.stormlist("slib.pdns.admin.key $user $passwd",
                                        opts={"vars": {"user": "varuser", "passwd": "varpasswd"}})
            self.stormIsInPrint("Saved the CIRCL Passive DNS credentials", msgs)
            self.eq({"username": "varuser", "password": "varpasswd"}, await core.callStorm(SECRETS))

            # The command runs once, however many nodes are inbound.
            msgs = await core.stormlist("[ inet:fqdn=a.example inet:fqdn=b.example ] | slib.pdns.admin.key myuser mypasswd")
            self.len(1, [m for m in msgs if m[0] == "print"])

            msgs = await core.stormlist("slib.pdns.admin.key --clear")
            self.stormIsInPrint("Removed the CIRCL Passive DNS credentials", msgs)
            self.none(await core.callStorm(SECRETS))
            msgs = await core.stormlist("slib.pdns.admin.key --clear")
            self.stormIsInPrint("No CIRCL Passive DNS credentials are set", msgs)

            # No credentials, no request.
            with cassette("domain") as cass:
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu")
                self.stormIsInErr("credentials are not set", msgs)
                self.eq(0, cass.play_count)

    async def test_pdns_perms(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            visi = await core.auth.addUser("visi")
            opts = {"user": visi.iden}

            msgs = await core.stormlist("slib.pdns.lookup --query circl.lu", opts=opts)
            self.stormIsInErr("requires permission: slib.pdns.user", msgs)
            msgs = await core.stormlist("slib.pdns.admin.key a b", opts=opts)
            self.stormIsInErr("requires permission: slib.pdns.admin", msgs)

            # A user can make requests, but can't read the credentials.
            await visi.addRule((True, ("slib", "pdns", "user")))
            with cassette("domain"):
                retn = await core.callStorm("return($lib.import(slib.pdns.lib).request(circl.lu))", opts=opts)
            self.true(retn["status"])
            # Not from the vault: a global vault's secrets need edit access to the vault.
            for query in (
                "$lib.print($lib.vault.bytype(pdns, scope=global).secrets)",
                "$lib.print($lib.vault.bytype(pdns, scope=global).secrets.password)",
                "$lib.print($lib.vault.byname('slib.pdns:global'))",
                "for $vault in $lib.vault.list() { $lib.print($vault) $lib.print($vault.secrets) }",
                "vault.list --showsecrets",
                "$lib.vault.bytype(pdns, scope=global).secrets = ({'username': 'x', 'password': 'y'})",
                "$lib.vault.bytype(pdns, scope=global).delete()",
            ):
                msgs = await core.stormlist(query, opts=opts)
                self.notin("mypasswd", json.dumps(msgs), msg=query)
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            # Nor with the admin module, or the old globals.
            for query in (
                "$lib.import(slib.pdns.lib.admin).setAuth(x, y)",
                "$lib.import(slib.pdns.lib.admin).clearAuth()",
                "$lib.import(slib.pdns.lib.admin).migrateAuth()",
            ):
                self.stormIsInErr("slib.pdns.admin", await core.stormlist(query, opts=opts))
            msgs = await core.stormlist(f'$lib.print($lib.globals.get("{OLD_PASS}"))', opts=opts)
            self.stormIsInErr("must have permission globals.get", msgs)

            # No privsep function hands the credentials back. Every function in an asroot module
            # can be called by the user, even ones whose names start with "_".
            secrets = ("mypasswd", base64.b64encode(b"myuser:mypasswd").decode())
            self.false(any(s in json.dumps(retn) for s in secrets))
            msgs = await core.stormlist("$lib.print($lib.import(slib.pdns.privsep)._headers())", opts=opts)
            self.stormIsInErr("_headers", msgs)
            self.false(any(s in json.dumps(msgs) for s in secrets))

            # Modeling runs as the user, so it needs node edit perms too.
            with cassette("domain"):
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu", opts=opts)
            self.stormIsInErr("must have permission node.", msgs)

    async def test_pdns_request(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("domain") as cass:
                retn = await core.callStorm("return($lib.import(slib.pdns.lib).request(circl.lu))")
                self.eq(AUTH, reqHeader(cass, 0, "Authorization"))
                self.none(reqHeader(cass, 0, "dribble-disable-active-query"))

            self.true(retn["status"])
            self.len(85, retn["data"]["records"])
            self.eq([], retn["data"]["errors"])
            self.none(retn["data"]["cursor"])
            self.eq(
                {"rrtype": "A", "rrname": "185.194.93.14", "rdata": "circl.lu", "count": 8617,
                 "time_first": 1696798385, "time_last": 1790942704, "origin": "https://www.circl.lu/pdns/"},
                retn["data"]["records"][1],
            )

            with cassette("unauthorized"):
                retn = await core.callStorm("return($lib.import(slib.pdns.lib).request(circl.lu))")
            self.false(retn["status"])
            self.isin("rejected the credentials", retn["mesg"])

    async def test_pdns_lookup_domain(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            await core.nodes("[ inet:fqdn=circl.lu ]")
            with cassette("domain"):
                msgs = await core.stormlist("inet:fqdn=circl.lu | slib.pdns.lookup")
            self.stormHasNoWarnErr(msgs)

            # Without --yield the inbound nodes pass through.
            self.eq([("inet:fqdn", "circl.lu")], [m[1][0] for m in msgs if m[0] == "node"])

            # rrname is the value, rdata is the owner.
            nodes = await core.nodes("inet:dns:a=(circl.lu, 185.194.93.14)")
            self.len(1, nodes)
            self.eq((1696798385000, 1790942704000), nodes[0].get(".seen"))
            self.eq({"circl.lu 185.194.93.14": {"count": 8617, "time_first": 1696798385, "time_last": 1790942704}},
                    await nodes[0].getData("slib:pdns"))
            self.len(1, await core.nodes(f"inet:dns:a=(circl.lu, 185.194.93.14) <(seen)- meta:source={SOURCE}"))

            self.len(2, await core.nodes("inet:dns:a:fqdn=circl.lu"))
            self.len(3, await core.nodes("inet:dns:aaaa:fqdn=circl.lu"))
            self.len(1, await core.nodes("inet:dns:aaaa=(circl.lu, 2a00:5980:93::14)"))
            self.len(1, await core.nodes("inet:dns:mx=(circl.lu, cppy.circl.lu)"))
            self.len(8, await core.nodes("inet:dns:ns:zone=circl.lu"))
            self.len(1, await core.nodes("inet:dns:ns=(circl.lu, ns-a.eurodns.com)"))
            self.len(1, await core.nodes('inet:dns:txt:fqdn=circl.lu +:txt^="google-site-verification="'))

            soas = await core.nodes("inet:dns:soa:fqdn=circl.lu +:ns=ns1.eurodns.com")
            self.len(1, soas)
            self.eq("hostmaster@eurodns.com", soas[0].get("email"))

            # Looking up again doesn't make more nodes.
            count = len(await core.nodes("inet:dns:a inet:dns:aaaa inet:dns:mx inet:dns:ns inet:dns:soa inet:dns:txt"))
            with cassette("domain"):
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu --yield")
            self.stormHasNoWarnErr(msgs)
            yielded = [m[1] for m in msgs if m[0] == "node"]
            self.len(85, yielded)
            self.eq(count, len(await core.nodes("inet:dns:a inet:dns:aaaa inet:dns:mx inet:dns:ns inet:dns:soa inet:dns:txt")))

    async def test_pdns_lookup_opts(self):
        async with self.getTestCore() as core:
            await self.auth(core)

            with cassette("domain_noactive") as cass:
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu --no-active")
                self.stormHasNoWarnErr(msgs)
                self.eq("1", reqHeader(cass, 0, "dribble-disable-active-query"))

            with cassette("rrtype") as cass:
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu --rrtype ns --yield")
                self.stormHasNoWarnErr(msgs)
                self.eq("NS", reqHeader(cass, 0, "dribble-filter-rrtype"))
            nodes = [m[1] for m in msgs if m[0] == "node"]
            self.len(8, nodes)
            self.eq({"inet:dns:ns"}, {n[0][0] for n in nodes})

    async def test_pdns_lookup_cname(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("fqdn_cname"):
                msgs = await core.stormlist("[ inet:fqdn=www.circl.lu ] | slib.pdns.lookup --yield")
            self.stormHasNoWarnErr(msgs)

            # www.circl.lu CNAME cfss1.circl.lu, and the case variants of cpab.circl.lu are one node.
            self.len(1, await core.nodes("inet:dns:cname=(www.circl.lu, cfss1.circl.lu)"))
            self.len(1, await core.nodes("inet:dns:cname=(www.circl.lu, cpab.circl.lu)"))
            self.len(2, await core.nodes("inet:dns:cname:fqdn=www.circl.lu"))

            # Each case variant keeps its own count and times, they don't overwrite each other.
            nodes = await core.nodes("inet:dns:cname=(www.circl.lu, cpab.circl.lu)")
            data = await nodes[0].getData("slib:pdns")
            self.len(16, data)
            self.eq({"count": 29001, "time_first": 1696779474, "time_last": 1790939251}, data["www.circl.lu cpab.circl.lu"])
            self.eq({"count": 12, "time_first": 1713939878, "time_last": 1727363163}, data["www.circl.lu cpAb.circl.lu"])
            # .seen covers every variant.
            self.eq(1696779474000, nodes[0].get(".seen")[0])

            # A repeated lookup replaces the same keys.
            with cassette("fqdn_cname"):
                msgs = await core.stormlist("slib.pdns.lookup --query www.circl.lu")
            self.stormHasNoWarnErr(msgs)
            nodes = await core.nodes("inet:dns:cname=(www.circl.lu, cpab.circl.lu)")
            self.eq(data, await nodes[0].getData("slib:pdns"))

    async def test_pdns_lookup_ips(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            await core.nodes("[ inet:ipv4=185.194.93.14 inet:ipv6=2a00:5980:93::14 ]")

            # The printable address is sent (the cassette's URL), not inet:ipv4's int.
            with cassette("ipv4") as cass:
                msgs = await core.stormlist("inet:ipv4=185.194.93.14 | slib.pdns.lookup")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)
            self.len(8, await core.nodes("inet:dns:a:ipv4=185.194.93.14"))
            self.len(1, await core.nodes("inet:dns:a=(d4-project.org, 185.194.93.14)"))

            with cassette("ipv6") as cass:
                msgs = await core.stormlist("inet:ipv6=2a00:5980:93::14 | slib.pdns.lookup")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)
            self.len(4, await core.nodes("inet:dns:aaaa:ipv6=2a00:5980:93::14"))

    async def test_pdns_lookup_empty(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("empty"):
                msgs = await core.stormlist("slib.pdns.lookup --query nonexistent-zzqx-example-12345.com --yield")
            self.stormHasNoWarnErr(msgs)
            self.len(0, [m for m in msgs if m[0] == "node"])

    async def test_pdns_lookup_maxset(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("maxset"):
                msgs = await core.stormlist("slib.pdns.lookup --query cdn1.wixdns.net")
            self.stormHasNoErr(msgs)
            self.stormIsInWarn("only returned 1000 of the 13518377 CNAME records for cdn1.wixdns.net", msgs)

            # Wildcard owners (ex. *.bymo.io CNAME cdn1.wixdns.net) aren't valid inet:fqdns.
            self.len(0, await core.nodes("inet:dns:cname:fqdn=bymo.io"))
            self.len(1, await core.nodes("inet:dns:cname=(0-site.astranot.net, cdn1.wixdns.net)"))

    async def test_pdns_lookup_paginate(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("paginate", dribble=True) as cass:
                msgs = await core.stormlist(
                    "slib.pdns.lookup --query cdn1.wixdns.net --rrtype CNAME --page-size 25 --max-pages 2"
                )
                self.stormHasNoErr(msgs)
                self.eq(2, cass.play_count)
                self.none(reqHeader(cass, 0, "dribble-paginate-cursor"))
                self.eq("8475240723766813860", reqHeader(cass, 1, "dribble-paginate-cursor"))
            self.stormIsInWarn("Stopped after 2 pages", msgs)
            self.gt(len(await core.nodes("inet:dns:cname:cname=cdn1.wixdns.net")), 25)

    async def test_pdns_lookup_errors(self):
        async with self.getTestCore() as core:
            await self.auth(core)

            with cassette("unauthorized"):
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu")
            self.stormIsInWarn("rejected the credentials set with slib.pdns.admin.key (HTTP 401)", msgs)

            with cassette("domain") as cass:
                msgs = await core.stormlist("[ inet:url=https://circl.lu ] | slib.pdns.lookup")
                self.stormIsInWarn('"inet:url" is not supported', msgs)
                self.eq(0, cass.play_count)

    async def test_pdns_model_soa(self):
        async with self.getTestCore() as core:
            q = "return($lib.import(slib.pdns.lib).modelRecord($rec))"
            rec = {"rrtype": "SOA", "rdata": "example.com", "count": 1, "time_first": 1, "time_last": 2,
                   "rrname": "not_a#host bad. 1 2 3 4 5"}
            self.nn(await core.callStorm(q, opts={"vars": {"rec": rec}}))
            soas = await core.nodes("inet:dns:soa:fqdn=example.com")
            self.len(1, soas)
            self.none(soas[0].get("ns"))
            self.none(soas[0].get("email"))

            # Nor does a record without a name or value.
            for rec in ({}, {"rrtype": "A", "rdata": "example.com"}, {"rrtype": "A", "rrname": "1.2.3.4"}):
                self.none(await core.callStorm(q, opts={"vars": {"rec": rec}}))

            # Unsupported rrtypes make nothing.
            rec = {"rrtype": "PTR", "rdata": "1.2.3.4", "rrname": "example.com", "count": 1, "time_first": 1, "time_last": 2}
            self.none(await core.callStorm(q, opts={"vars": {"rec": rec}}))

    async def test_pdns_soa_email(self):
        async with self.getTestCore() as core:
            q = "return($lib.import(slib.pdns.lib).soaEmail($valu))"
            self.eq("hostmaster@eurodns.com", await core.callStorm(q, opts={"vars": {"valu": "hostmaster.eurodns.com."}}))
            self.eq("john.doe@example.com", await core.callStorm(q, opts={"vars": {"valu": "john\\.doe.example.com"}}))
            self.none(await core.callStorm(q, opts={"vars": {"valu": "localhost"}}))

    async def test_pdns_migrate(self):
        """Credentials saved by slib.pdns 0.1.0 (in $lib.globals) are moved to the vault by onload."""

        async def oldAuth(core):
            await core.callStorm(f'$lib.globals.set("{OLD_USER}", myuser) $lib.globals.set("{OLD_PASS}", mypasswd)')

        # The globals are set before the package loads, so its onload finds them.
        async with self.getTestCore(prepkghook=oldAuth) as core:
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            self.eq([None, None], await core.callStorm(OLD_GLOBALS))

            # The migrated credentials are used, and users still can't read them.
            with cassette("domain") as cass:
                self.stormHasNoWarnErr(await core.stormlist("slib.pdns.lookup --query circl.lu"))
                self.eq(AUTH, reqHeader(cass, 0, "Authorization"))
            visi = await core.auth.addUser("visi")
            await visi.addRule((True, ("slib", "pdns", "user")))
            msgs = await core.stormlist("$lib.print($lib.vault.bytype(pdns, scope=global).secrets)", opts={"user": visi.iden})
            self.notin("mypasswd", json.dumps(msgs))

            # With nothing left to migrate, it does nothing.
            migrate = "return($lib.import(slib.pdns.lib.admin).migrateAuth())"
            self.eq("none", await core.callStorm(migrate))
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))

            # Credentials already in the vault are newer, they're kept and the old ones removed.
            await core.callStorm(f'$lib.globals.set("{OLD_USER}", olduser) $lib.globals.set("{OLD_PASS}", oldpasswd)')
            self.eq("kept", await core.callStorm(migrate))
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            self.eq([None, None], await core.callStorm(OLD_GLOBALS))

            # Old credentials that never worked aren't moved, but are still removed.
            await core.stormlist("slib.pdns.admin.key --clear")
            for user, passwd in (("myuser", None), (None, "mypasswd"), ("my:user", "mypasswd"), ("", "mypasswd")):
                await core.callStorm(
                    f'if ($user != null) {{ $lib.globals.set("{OLD_USER}", $user) }}'
                    f'if ($passwd != null) {{ $lib.globals.set("{OLD_PASS}", $passwd) }}',
                    opts={"vars": {"user": user, "passwd": passwd}},
                )
                self.eq("dropped", await core.callStorm(migrate))
                self.none(await core.callStorm(SECRETS))
                self.eq([None, None], await core.callStorm(OLD_GLOBALS))

            # If the vault can't be made, the old credentials are left where they are.
            await core.callStorm("$lib.vault.add('slib.pdns:global', othertype, global, (null), ({}), ({}))")
            await oldAuth(core)
            msgs = await core.stormlist("$lib.import(slib.pdns.lib.admin).migrateAuth()")
            self.stormIsInErr("slib.pdns:global", msgs)
            self.eq(["myuser", "mypasswd"], await core.callStorm(OLD_GLOBALS))

    async def test_pdns_lookup_query_inbound(self):
        """--query drops the inbound nodes, and makes one request however many there were."""

        async with self.getTestCore() as core:
            await self.auth(core)
            await core.nodes("[ inet:fqdn=a.example inet:fqdn=b.example inet:fqdn=c.example ]")
            self.len(3, await core.nodes("inet:fqdn:domain=example"))

            with cassette("domain") as cass:
                msgs = await core.stormlist("inet:fqdn:domain=example | slib.pdns.lookup --query circl.lu")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)
                self.eq(["/pdns/query/circl.lu"], [req.path for req in cass.sent])
            self.len(0, [m for m in msgs if m[0] == "node"])
            self.len(2, await core.nodes("inet:dns:a:fqdn=circl.lu"))

            with cassette("domain") as cass:
                msgs = await core.stormlist("inet:fqdn:domain=example | slib.pdns.lookup --query circl.lu --yield")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)
            nodes = [m[1][0] for m in msgs if m[0] == "node"]
            self.len(85, nodes)
            self.notin("inet:fqdn", {ndef[0] for ndef in nodes})

            # Without --query, each inbound node is looked up.
            with fakeHttp("") as http:
                msgs = await core.stormlist("inet:fqdn:domain=example | slib.pdns.lookup")
                self.stormHasNoWarnErr(msgs)
            self.sorteq([f"https://www.circl.lu/pdns/query/{c}.example" for c in "abc"], http.urls())
            self.len(3, [m for m in msgs if m[0] == "node"])

    async def test_pdns_request_valu(self):
        """Only a normalized FQDN or IP is put in the URL of the request with the credentials."""

        async with self.getTestCore() as core:
            await self.auth(core)
            visi = await core.auth.addUser("visi")
            await visi.addRule((True, ("slib", "pdns", "user")))
            opts = {"user": visi.iden}
            body = json.dumps(RECORD) + "\n"

            for mod in ("slib.pdns.lib", "slib.pdns.privsep"):
                q = f"return($lib.import({mod}).request($valu))"

                for valu, sent in (
                    ("circl.lu", "circl.lu"),
                    ("CIRCL.LU.", "circl.lu"),
                    ("_dmarc.circl.lu", "_dmarc.circl.lu"),
                    ("185.194.93.14", "185.194.93.14"),
                    ("2A00:5980:0093::14", "2a00:5980:93::14"),
                    (" circl.lu\n", "circl.lu"),
                ):
                    with fakeHttp(body) as http:
                        retn = await core.callStorm(q, opts={**opts, "vars": {"valu": valu}})
                    self.true(retn["status"], msg=valu)
                    self.eq([f"https://www.circl.lu/pdns/query/{sent}"], http.urls())
                    # Redirects would take the credentials somewhere else.
                    self.false(http.requests[0]["allow_redirects"])
                    self.eq(AUTH, http.requests[0]["headers"]["Authorization"])

                for valu in (
                    "",
                    "../v2pssl/query/1.2.3.4",
                    "circl.lu/../../v2pssl/query/1.2.3.4",
                    "circl.lu?x=y",
                    "circl.lu#x",
                    "@evil.example/",
                    "circl.lu@evil.example",
                    "circl.lu:443@evil.example",
                    "circl lu",
                    "1.2.3.0/24",
                    "fe80::1%eth0",
                    "fe80::1%25?x=y",
                    134743044,
                    None,
                    ["circl.lu"],
                ):
                    with fakeHttp(body) as http:
                        retn = await core.callStorm(q, opts={**opts, "vars": {"valu": valu}})
                    self.false(retn["status"], msg=valu)
                    self.isin("can only be queried for an FQDN or an IP address", retn["mesg"])
                    self.eq([], http.urls(), msg=valu)

            # A redirect isn't followed, it's an error.
            with fakeHttp((302, "", {"Location": "https://evil.example/"})) as http:
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu")
            self.stormIsInWarn("An HTTP error occurred while querying CIRCL Passive DNS for: circl.lu - HTTP 302", msgs)
            self.len(1, http.requests)

            # A bad --query or node value is a warning, and nothing is sent.
            with fakeHttp(body) as http:
                msgs = await core.stormlist("slib.pdns.lookup --query '../v2pssl/query/1.2.3.4'")
            self.stormIsInWarn("can only be queried for an FQDN or an IP address, not: ../v2pssl/query/1.2.3.4", msgs)
            self.eq([], http.urls())

    async def test_pdns_model_no_times(self):
        """A record without CIRCL's times is modeled without a .seen, it doesn't stop the lookup."""

        async with self.getTestCore() as core:
            await self.auth(core)
            recs = [
                {"rrtype": "A", "rrname": "1.2.3.4", "rdata": "notimes.example", "count": 1},
                {"rrtype": "A", "rrname": "1.2.3.5", "rdata": "nulltimes.example", "count": 1, "time_first": None, "time_last": None},
                {"rrtype": "A", "rrname": "1.2.3.6", "rdata": "nolast.example", "count": 1, "time_first": 1696798385},
                {"rrtype": "A", "rrname": "1.2.3.7", "rdata": "times.example", "count": 1, "time_first": 1696798385, "time_last": 1790942704},
            ]
            with fakeHttp("\n".join(json.dumps(rec) for rec in recs)):
                msgs = await core.stormlist("slib.pdns.lookup --query example.com --yield")
            self.stormHasNoWarnErr(msgs)
            self.len(4, [m for m in msgs if m[0] == "node"])

            self.len(3, await core.nodes("inet:dns:a -.seen"))
            nodes = await core.nodes("inet:dns:a=(times.example, 1.2.3.7)")
            self.eq((1696798385000, 1790942704000), nodes[0].get(".seen"))
            nodes = await core.nodes("inet:dns:a=(notimes.example, 1.2.3.4)")
            self.eq({"notimes.example 1.2.3.4": {"count": 1, "time_first": None, "time_last": None}},
                    await nodes[0].getData("slib:pdns"))

    async def test_pdns_source_other_view(self):
        """The seen edge is made in views that can't see the meta:source the onload made."""

        async with self.getTestCore() as core:
            await self.auth(core)
            # A view on a new layer, not a fork of the default view.
            view = await core.callStorm("$layer = $lib.layer.add() return($lib.view.add(($layer.iden,)).iden)")
            opts = {"view": view}
            self.len(0, await core.nodes(f"meta:source={SOURCE}", opts=opts))

            with fakeHttp(json.dumps(RECORD)):
                msgs = await core.stormlist("slib.pdns.lookup --query circl.lu", opts=opts)
            self.stormHasNoWarnErr(msgs)

            nodes = await core.nodes(f"inet:dns:a=(circl.lu, 185.194.93.14) <(seen)- meta:source={SOURCE}", opts=opts)
            self.len(1, nodes)
            self.eq("circl.lu passive dns", nodes[0].get("name"))
            self.eq("https://www.circl.lu/services/passive-dns/", nodes[0].get("url"))
