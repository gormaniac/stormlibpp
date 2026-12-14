"""Tests for the slib.pssl Storm package. CIRCL Passive SSL is mocked with VCR cassettes."""

import base64
import contextlib
import json
import os

import synapse.tests.utils as s_test
import vcr

from ... import DIRNAME
from ..fakehttp import fakeHttp

# Real CIRCL responses, recorded with scripts/pkgs/record_circl.py.
CASSETTES = os.path.join(DIRNAME, "tests/pkgs/pssl/cassettes")

CMDS = ("slib.pssl.lookup", "slib.pssl.admin.key")
MODS = ("slib.pssl.lib", "slib.pssl.privsep", "slib.pssl.lib.admin")
SOURCE = "7aa991399fab4171a80682a69a1a8d54"

AUTH = "Basic " + base64.b64encode(b"myuser:mypasswd").decode()

# The global scoped vault's secrets (root can read them), or null if there's no vault.
SECRETS = """
    $vault = $lib.vault.bytype(pssl, scope=global)
    if ($vault = null) { return((null)) }
    return($vault.secrets)
"""

# The $lib.globals keys slib.pssl 0.1.0 kept the credentials in.
OLD_USER = "slib:pssl:auth:user"
OLD_PASS = "slib:pssl:auth:passwd"
OLD_GLOBALS = f'return(($lib.globals.get("{OLD_USER}"), $lib.globals.get("{OLD_PASS}")))'

# The certificate in the cfetch cassette.
CIRCL_SHA1 = "7c552ab044c76d1df4f5ddf358807bfdcd07fa57"
# The certificate in the cquery cassette.
CQUERY_SHA1 = "c46fed822dadac3f31f9bb4d1a78a1d9eae4567b"


@contextlib.contextmanager
def cassette(name):
    """Play a cassette, failing on any request it doesn't have.

    The requests the package sent are in the cassette's "sent" list.
    """
    myvcr = vcr.VCR(record_mode="none")
    with myvcr.use_cassette(os.path.join(CASSETTES, f"{name}.yaml")) as cass:
        cass.sent = []
        play = cass.play_response

        def playAndSave(req):
            resp = play(req)
            cass.sent.append(req)
            return resp

        cass.play_response = playAndSave
        yield cass


class PsslTest(s_test.StormPkgTest):

    pkgprotos = (
        os.path.join(DIRNAME, "src/pkgs/utils/utils.yaml"),
        os.path.join(DIRNAME, "src/pkgs/pssl/pssl.yaml"),
    )

    async def auth(self, core):
        msgs = await core.stormlist("slib.pssl.admin.key myuser mypasswd")
        self.stormHasNoWarnErr(msgs)

    async def test_pssl_pkg(self):
        async with self.getTestCore() as core:
            for cmd in CMDS:
                self.isin(cmd, core.stormcmds)
            for mod in MODS:
                self.isin(mod, core.stormmods)
                self.stormHasNoErr(await core.stormlist(f"$mod = $lib.import({mod})"))

            msgs = await core.stormlist("slib.pssl.lookup --help")
            self.stormIsInPrint("CIDR blocks (/23 to /32)", msgs)

            # onload makes the meta:source.
            nodes = await core.nodes(f"meta:source={SOURCE}")
            self.len(1, nodes)
            self.eq("circl.lu passive ssl", nodes[0].get("name"))

    async def test_pssl_admin_key(self):
        async with self.getTestCore() as core:
            msgs = await core.stormlist("slib.pssl.admin.key")
            self.stormIsInPrint("No CIRCL Passive SSL credentials are set", msgs)
            self.none(await core.callStorm(SECRETS))

            msgs = await core.stormlist("slib.pssl.admin.key myuser mypasswd")
            self.stormIsInPrint("Saved the CIRCL Passive SSL credentials", msgs)

            # Both credentials are the secrets of one global scoped "pssl" vault, not globals.
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            self.eq("slib.pssl:global", await core.callStorm("return($lib.vault.bytype(pssl, scope=global).name)"))
            self.eq([None, None], await core.callStorm(OLD_GLOBALS))
            msgs = await core.stormlist("slib.pssl.admin.key")
            self.stormIsInPrint("The CIRCL Passive SSL credentials are set", msgs)
            self.notin("mypasswd", json.dumps(msgs))

            # Setting them again replaces both in the same vault.
            vault = await core.callStorm("return($lib.vault.bytype(pssl, scope=global).iden)")
            self.stormHasNoWarnErr(await core.stormlist("slib.pssl.admin.key otheruser otherpasswd"))
            self.eq({"username": "otheruser", "password": "otherpasswd"}, await core.callStorm(SECRETS))
            self.eq(vault, await core.callStorm("return($lib.vault.bytype(pssl, scope=global).iden)"))

            # Credentials that can't be used are rejected, and the saved ones are kept.
            for args, mesg in (
                ("myuser", "a username and a password are required"),
                ("'' mypasswd", "a username and a password are required"),
                ("myuser ''", "a username and a password are required"),
                ("my:user mypasswd", 'the username can\'t have a ":" in it'),
            ):
                msgs = await core.stormlist(f"slib.pssl.admin.key {args}")
                self.stormIsInErr(mesg, msgs)
                self.eq({"username": "otheruser", "password": "otherpasswd"}, await core.callStorm(SECRETS))
            for user, passwd in ((None, "mypasswd"), ("myuser", None), (1, "mypasswd")):
                msgs = await core.stormlist("$lib.import(slib.pssl.lib.admin).setAuth($user, $passwd)",
                                            opts={"vars": {"user": user, "passwd": passwd}})
                self.stormIsInErr("a username and a password are required", msgs)
            # A ":" is fine in the password.
            self.stormHasNoWarnErr(await core.stormlist("slib.pssl.admin.key myuser my:passwd"))
            self.eq({"username": "myuser", "password": "my:passwd"}, await core.callStorm(SECRETS))

            # The credentials can be Storm variables, so they aren't in the (logged) query text.
            msgs = await core.stormlist("slib.pssl.admin.key $user $passwd",
                                        opts={"vars": {"user": "varuser", "passwd": "varpasswd"}})
            self.stormIsInPrint("Saved the CIRCL Passive SSL credentials", msgs)
            self.eq({"username": "varuser", "password": "varpasswd"}, await core.callStorm(SECRETS))

            # The command runs once, however many nodes are inbound.
            msgs = await core.stormlist("[ inet:ipv4=1.2.3.4 inet:ipv4=1.2.3.5 ] | slib.pssl.admin.key myuser mypasswd")
            self.len(1, [m for m in msgs if m[0] == "print"])

            msgs = await core.stormlist("slib.pssl.admin.key --clear")
            self.stormIsInPrint("Removed the CIRCL Passive SSL credentials", msgs)
            self.none(await core.callStorm(SECRETS))
            msgs = await core.stormlist("slib.pssl.admin.key --clear")
            self.stormIsInPrint("No CIRCL Passive SSL credentials are set", msgs)

            # No credentials, no request.
            with cassette("query_ip") as cass:
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7")
                self.stormIsInErr("credentials are not set", msgs)
                self.eq(0, cass.play_count)

    async def test_pssl_perms(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            visi = await core.auth.addUser("visi")
            opts = {"user": visi.iden}

            msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7", opts=opts)
            self.stormIsInErr("requires permission: slib.pssl.user", msgs)
            msgs = await core.stormlist("slib.pssl.admin.key a b", opts=opts)
            self.stormIsInErr("requires permission: slib.pssl.admin", msgs)

            # A user can make requests, but can't read the credentials.
            await visi.addRule((True, ("slib", "pssl", "user")))
            with cassette("query_ip"):
                retn = await core.callStorm('return($lib.import(slib.pssl.lib).query("172.228.24.7"))', opts=opts)
            self.true(retn["status"])
            # Not from the vault: a global vault's secrets need edit access to the vault.
            for query in (
                "$lib.print($lib.vault.bytype(pssl, scope=global).secrets)",
                "$lib.print($lib.vault.bytype(pssl, scope=global).secrets.password)",
                "$lib.print($lib.vault.byname('slib.pssl:global'))",
                "for $vault in $lib.vault.list() { $lib.print($vault) $lib.print($vault.secrets) }",
                "vault.list --showsecrets",
                "$lib.vault.bytype(pssl, scope=global).secrets = ({'username': 'x', 'password': 'y'})",
                "$lib.vault.bytype(pssl, scope=global).delete()",
            ):
                msgs = await core.stormlist(query, opts=opts)
                self.notin("mypasswd", json.dumps(msgs), msg=query)
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            # Nor with the admin module, or the old globals.
            for query in (
                "$lib.import(slib.pssl.lib.admin).setAuth(x, y)",
                "$lib.import(slib.pssl.lib.admin).clearAuth()",
                "$lib.import(slib.pssl.lib.admin).migrateAuth()",
            ):
                self.stormIsInErr("slib.pssl.admin", await core.stormlist(query, opts=opts))
            msgs = await core.stormlist(f'$lib.print($lib.globals.get("{OLD_PASS}"))', opts=opts)
            self.stormIsInErr("must have permission globals.get", msgs)

            # No privsep function hands the credentials back. Every function in an asroot module
            # can be called by the user, even ones whose names start with "_".
            secrets = ("mypasswd", base64.b64encode(b"myuser:mypasswd").decode())
            self.false(any(s in json.dumps(retn) for s in secrets))
            msgs = await core.stormlist("$lib.print($lib.import(slib.pssl.privsep)._headers())", opts=opts)
            self.stormIsInErr("_headers", msgs)
            self.false(any(s in json.dumps(msgs) for s in secrets))

            # Modeling runs as the user, so it needs node edit perms too.
            with cassette("query_ip"):
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7", opts=opts)
            self.stormIsInErr("must have permission node.", msgs)

    async def test_pssl_requests(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            lib = "$lib.import(slib.pssl.lib)"

            with cassette("query_ip") as cass:
                retn = await core.callStorm(f'return({lib}.query("172.228.24.7"))')
                self.eq(AUTH, cass.sent[0].headers["Authorization"])
            self.true(retn["status"])
            self.len(8, retn["data"]["172.228.24.7"]["certificates"])

            with cassette("cquery"):
                retn = await core.callStorm(f"return({lib}.cquery({CQUERY_SHA1}))")
            self.true(retn["status"])
            self.eq(1066, retn["data"]["hits"])

            with cassette("cfetch"):
                retn = await core.callStorm(f"return({lib}.cfetch({CIRCL_SHA1}))")
            self.true(retn["status"])
            self.true(retn["data"]["pem"].startswith("-----BEGIN CERTIFICATE-----"))

            # CIRCL's 400 error messages are passed on.
            for name, query, mesg in (
                # A CIDR block is sent as its network address, 172.228.16.0/20.
                ("query_cidr_too_big", 'query("172.228.24.0/20")', "Maximum CIDR block size reached >/23"),
                ("query_ipv6", 'query("2a00:5980:93::14")', "IPv6 is not (yet) supported"),
                ("cfetch_missing", 'cfetch("0000000000000000000000000000000000000000")', "Not existing certificate"),
                ("unauthorized", 'query("172.228.24.7")', "rejected the credentials"),
            ):
                with cassette(name):
                    retn = await core.callStorm(f"return({lib}.{query})")
                self.false(retn["status"])
                self.isin(mesg, retn["mesg"])

    async def test_pssl_lookup_ip(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            await core.nodes("[ inet:ipv4=172.228.24.7 ]")

            # The printable address is sent (the cassette's URL), not inet:ipv4's int.
            with cassette("query_ip") as cass:
                msgs = await core.stormlist("inet:ipv4=172.228.24.7 | slib.pssl.lookup")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)

            # Without --yield the inbound nodes pass through.
            self.eq([("inet:ipv4", 0xACE41807)], [m[1][0] for m in msgs if m[0] == "node"])

            self.len(8, await core.nodes("inet:tls:servercert:server=tcp://172.228.24.7"))
            self.len(8, await core.nodes("inet:ipv4=172.228.24.7 -> inet:server -> inet:tls:servercert -> crypto:x509:cert"))
            self.len(8, await core.nodes(f"meta:source={SOURCE} -(seen)> inet:tls:servercert"))

            # Not fetched, so the subject is CIRCL's.
            certs = await core.nodes("crypto:x509:cert:sha1=37221925980c05deefac014f9a72b4765e716341")
            self.len(1, certs)
            self.eq("C=JP, ST=Tokyo, L=Minato-ku, O=Sony corporation, OU=NPS, CN=psn-rsc.prod.dl.playstation.net",
                    certs[0].get("subject"))
            self.none(certs[0].get("sha256"))

            # Looking up again doesn't make more nodes.
            with cassette("query_ip"):
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7 --yield")
            self.stormHasNoWarnErr(msgs)
            nodes = [m[1] for m in msgs if m[0] == "node"]
            self.len(8, nodes)
            self.eq({"inet:tls:servercert"}, {n[0][0] for n in nodes})
            self.len(8, await core.nodes("crypto:x509:cert"))
            self.len(8, await core.nodes("inet:tls:servercert"))

    async def test_pssl_lookup_cidr(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("query_cidr"):
                msgs = await core.stormlist("[ inet:cidr4=172.228.24.0/28 ] | slib.pssl.lookup --yield")
            self.stormHasNoWarnErr(msgs)
            self.len(77, [m for m in msgs if m[0] == "node"])
            self.len(9, await core.nodes("inet:server"))
            self.len(53, await core.nodes("crypto:x509:cert"))

            # This cert's subject "values" are a base64 certificate, then its DN.
            certs = await core.nodes("crypto:x509:cert:sha1=3ab2c99ad59cbfd4f3ec18f5f02cc2703094a380")
            self.eq("C=US, ST=California, L=Ventura, O=Patagonia, OU=Ventura, CN=www.patagonia.com", certs[0].get("subject"))
            self.len(0, await core.nodes("crypto:x509:cert:subject^=MII"))

    async def test_pssl_subject_dn(self):
        async with self.getTestCore() as core:
            q = "return($lib.import(slib.pssl.lib).subjectDn($vals))"
            for vals, dn in (
                (["C=US, O=Example, CN=example.com"], "C=US, O=Example, CN=example.com"),
                (["MIIFIjCCBAqgAwIBAgIQbHfwC7uqMl+L/Q+0TSveGzANBgkqhkiG9w0BAQsF" + "A" * 1500 + "==", "CN=b"], "CN=b"),
                (["serialNumber=123, CN=a"], "serialNumber=123, CN=a"),
                (["1.3.6.1.4.1.311.60.2.1.3=US, CN=a"], "1.3.6.1.4.1.311.60.2.1.3=US, CN=a"),
                # Base64 with no "+" or "/" before its padding still isn't a DN.
                (["MIIF" + "A" * 1500 + "=="], None),
                ([], None),
                (None, None),
            ):
                self.eq(dn, await core.callStorm(q, opts={"vars": {"vals": vals}}))

    async def test_pssl_lookup_empty(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("query_empty"):
                msgs = await core.stormlist("slib.pssl.lookup --query 185.194.93.14 --yield --fetch")
            self.stormHasNoWarnErr(msgs)
            self.len(0, [m for m in msgs if m[0] == "node"])

            with cassette("cquery_empty") as cass:
                msgs = await core.stormlist("slib.pssl.lookup --query 0000000000000000000000000000000000000000 --yield --fetch")
                # No hits, so nothing to fetch.
                self.eq(1, cass.play_count)
            self.stormHasNoWarnErr(msgs)
            self.len(0, [m for m in msgs if m[0] == "node"])
            self.len(0, await core.nodes("crypto:x509:cert"))

    async def test_pssl_lookup_cert(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            await core.nodes(f"[ crypto:x509:cert=* :sha1={CQUERY_SHA1} ]")

            with cassette("cquery"):
                msgs = await core.stormlist(f"crypto:x509:cert:sha1={CQUERY_SHA1} | slib.pssl.lookup --yield")
            self.stormHasNoWarnErr(msgs)
            self.len(1066, [m for m in msgs if m[0] == "node"])

            # The existing cert is used.
            self.len(1, await core.nodes("crypto:x509:cert"))
            self.len(1066, await core.nodes(f"crypto:x509:cert:sha1={CQUERY_SHA1} -> inet:tls:servercert"))
            self.len(1, await core.nodes("inet:tls:servercert:server=tcp://172.231.209.35"))

            # A hash:sha1 works too.
            with cassette("cquery") as cass:
                msgs = await core.stormlist(f"[ hash:sha1={CQUERY_SHA1} ] | slib.pssl.lookup")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)

            msgs = await core.stormlist("[ crypto:x509:cert=* ] | slib.pssl.lookup")
            self.stormIsInWarn("has no :sha1 to look up", msgs)
            msgs = await core.stormlist("[ inet:fqdn=circl.lu ] | slib.pssl.lookup")
            self.stormIsInWarn('"inet:fqdn" is not supported', msgs)

    async def test_pssl_lookup_fetch(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("cfetch"):
                cert = await core.callStorm(
                    "$lib.import(slib.pssl.lib)"
                    f" $retn = $lib.import(slib.pssl.lib).cfetch({CIRCL_SHA1})"
                    f" return($lib.import(slib.pssl.lib).modelCfetch($retn.data, {CIRCL_SHA1}).iden())"
                )

            nodes = await core.nodes(f"crypto:x509:cert:sha1={CIRCL_SHA1}")
            self.len(1, nodes)
            node = nodes[0]
            self.eq(cert, node.iden())
            self.eq("e4c455e2cbee25cb7db41a2b40b1804d6bff048b5d54c58629ff7c7f7914f59c", node.get("sha256"))
            self.eq("0ba225d842a31945d1064ef8eea0600f", node.get("md5"))
            self.eq("062bd1".rjust(40, "0"), node.get("serial"))  # Synapse zero pads :serial
            self.eq(2, node.get("version"))
            self.eq("1.2.840.113549.1.9.1=info@circl.lu,CN=*.circl.lu,OU=Web Services,"
                    "O=CIRCL - Computer Incident Response Center Luxembourg,L=Luxembourg,ST=Luxembourg,C=LU",
                    node.get("subject"))
            self.eq("CN=LuxTrust Qualified CA,O=LuxTrust S.A.,C=LU", node.get("issuer"))
            self.eq(1405599856000, node.get("validity:notbefore"))
            self.eq(1468758256000, node.get("validity:notafter"))
            self.eq("1.2.840.113549.1.1.5", node.get("algo"))
            self.false(node.get("selfsigned"))
            self.eq(("http://crl.luxtrust.lu/LTQCA.crl",), node.get("crl:urls"))
            self.eq((("uri", "http://crl.luxtrust.lu/LTQCA.crl"),), node.get("ext:crls"))
            self.eq(("circl.lu",), node.get("identities:fqdns"))
            # identities are from the CN and SANs only, not the subject emailAddress.
            self.eq((), node.get("identities:emails"))
            # ICSI's first/last seen days.
            self.eq((16469 * 86400000, 16750 * 86400000), node.get(".seen"))

            keys = await core.nodes(f"crypto:x509:cert:sha1={CIRCL_SHA1} -> rsa:key")
            self.len(1, keys)
            self.eq(2048, keys[0].get("bits"))
            self.eq(65537, keys[0].get("pub:exp"))

    async def test_pssl_fetch_bad_identities(self):
        async with self.getTestCore() as core:
            # A cert's identities and SANs aren't always valid nodes. The bad ones are dropped, the
            # good ones are kept, and the rest of the fetch goes on.
            q = '''
                $x509 = $lib.import(slib.utils.x509)
                $ids = $x509.identities(((dns, "Acme,Inc.example"), (dns, "ok.example.com"), (email, "not an email"), (uri, "::bad")), ())
                return($lib.import(slib.pssl.lib)._valid(inet:fqdn, $ids.fqdns))
            '''
            self.eq(["ok.example.com"], await core.callStorm(q))
            self.eq([], await core.callStorm("return($lib.import(slib.pssl.lib)._valid(inet:email, (['not an email'])))"))
            self.eq([], await core.callStorm("return($lib.import(slib.pssl.lib)._valid(inet:url, (['::bad'])))"))
            self.eq([], await core.callStorm("return($lib.import(slib.pssl.lib)._valid(inet:url, (null)))"))

    async def test_pssl_lookup_query_fetch(self):
        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("query_fetch") as cass:
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7 --fetch --yield")
                self.stormHasNoWarnErr(msgs)
                self.eq(9, cass.play_count)

            nodes = [m[1][0][0] for m in msgs if m[0] == "node"]
            self.eq(8, nodes.count("inet:tls:servercert"))
            self.eq(8, nodes.count("crypto:x509:cert"))

            # Every cert is parsed, and the fetched :subject (the RFC 4514 DN) replaces CIRCL's.
            certs = await core.nodes("crypto:x509:cert")
            self.len(8, certs)
            for cert in certs:
                self.nn(cert.get("sha256"))
                self.nn(cert.get("issuer"))
                self.notin(", ", cert.get("subject"))

            # Not every cert has ICSI seen times.
            self.len(5, await core.nodes("crypto:x509:cert +.seen"))

    async def test_pssl_lookup_errors(self):
        async with self.getTestCore() as core:
            await self.auth(core)

            with cassette("query_cidr_too_big"):
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.16.0/20")
            self.stormIsInWarn("Maximum CIDR block size reached >/23", msgs)

            with cassette("unauthorized"):
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7")
            self.stormIsInWarn("rejected the credentials set with slib.pssl.admin.key (HTTP 401)", msgs)

    async def test_pssl_migrate(self):
        """Credentials saved by slib.pssl 0.1.0 (in $lib.globals) are moved to the vault by onload."""

        async def oldAuth(core):
            await core.callStorm(f'$lib.globals.set("{OLD_USER}", myuser) $lib.globals.set("{OLD_PASS}", mypasswd)')

        # The globals are set before the package loads, so its onload finds them.
        async with self.getTestCore(prepkghook=oldAuth) as core:
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            self.eq([None, None], await core.callStorm(OLD_GLOBALS))

            # The migrated credentials are used, and users still can't read them.
            with cassette("query_ip") as cass:
                self.stormHasNoWarnErr(await core.stormlist("slib.pssl.lookup --query 172.228.24.7"))
                self.eq(AUTH, cass.sent[0].headers["Authorization"])
            visi = await core.auth.addUser("visi")
            await visi.addRule((True, ("slib", "pssl", "user")))
            msgs = await core.stormlist("$lib.print($lib.vault.bytype(pssl, scope=global).secrets)", opts={"user": visi.iden})
            self.notin("mypasswd", json.dumps(msgs))

            # With nothing left to migrate, it does nothing.
            migrate = "return($lib.import(slib.pssl.lib.admin).migrateAuth())"
            self.eq("none", await core.callStorm(migrate))
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))

            # Credentials already in the vault are newer, they're kept and the old ones removed.
            await core.callStorm(f'$lib.globals.set("{OLD_USER}", olduser) $lib.globals.set("{OLD_PASS}", oldpasswd)')
            self.eq("kept", await core.callStorm(migrate))
            self.eq({"username": "myuser", "password": "mypasswd"}, await core.callStorm(SECRETS))
            self.eq([None, None], await core.callStorm(OLD_GLOBALS))

            # Old credentials that never worked aren't moved, but are still removed.
            await core.stormlist("slib.pssl.admin.key --clear")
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
            await core.callStorm("$lib.vault.add('slib.pssl:global', othertype, global, (null), ({}), ({}))")
            await oldAuth(core)
            msgs = await core.stormlist("$lib.import(slib.pssl.lib.admin).migrateAuth()")
            self.stormIsInErr("slib.pssl:global", msgs)
            self.eq(["myuser", "mypasswd"], await core.callStorm(OLD_GLOBALS))

    async def test_pssl_lookup_query_inbound(self):
        """--query drops the inbound nodes, and makes one request however many there were."""

        async with self.getTestCore() as core:
            await self.auth(core)
            await core.nodes("[ inet:ipv4=10.0.0.1 inet:ipv4=10.0.0.2 inet:ipv4=10.0.0.3 ]")

            with cassette("query_ip") as cass:
                msgs = await core.stormlist("inet:ipv4=10.0.0.0/24 | slib.pssl.lookup --query 172.228.24.7")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)
                self.eq(["/v2pssl/query/172.228.24.7"], [req.path for req in cass.sent])
            self.len(0, [m for m in msgs if m[0] == "node"])
            self.len(8, await core.nodes("inet:tls:servercert"))

            with cassette("query_ip") as cass:
                msgs = await core.stormlist("inet:ipv4=10.0.0.0/24 | slib.pssl.lookup --query 172.228.24.7 --yield")
                self.stormHasNoWarnErr(msgs)
                self.eq(1, cass.play_count)
            self.eq(["inet:tls:servercert"] * 8, [m[1][0][0] for m in msgs if m[0] == "node"])

            # Without --query, each inbound node is looked up.
            with fakeHttp({}) as http:
                msgs = await core.stormlist("inet:ipv4=10.0.0.0/24 | slib.pssl.lookup")
                self.stormHasNoWarnErr(msgs)
            self.sorteq([f"https://www.circl.lu/v2pssl/query/10.0.0.{i}" for i in (1, 2, 3)], http.urls())
            self.len(3, [m for m in msgs if m[0] == "node"])

    async def test_pssl_request_valu(self):
        """Only the three endpoints, and a normalized value, go in the URL with the credentials."""

        async with self.getTestCore() as core:
            await self.auth(core)
            visi = await core.auth.addUser("visi")
            await visi.addRule((True, ("slib", "pssl", "user")))
            opts = {"user": visi.iden}
            q = "return($lib.import(slib.pssl.privsep)._request($endpoint, $valu))"

            for endpoint, valu, sent in (
                ("query", "172.228.24.7", "query/172.228.24.7"),
                ("query", "172.228.24.7\n", "query/172.228.24.7"),
                ("query", "172.228.24.7/28", "query/172.228.24.0/28"),
                ("query", "2A00:5980:0093::14", "query/2a00:5980:93::14"),
                ("cquery", CQUERY_SHA1.upper(), f"cquery/{CQUERY_SHA1}"),
                ("cfetch", CIRCL_SHA1, f"cfetch/{CIRCL_SHA1}"),
            ):
                with fakeHttp({}) as http:
                    retn = await core.callStorm(q, opts={**opts, "vars": {"endpoint": endpoint, "valu": valu}})
                self.true(retn["status"], msg=valu)
                self.eq([f"https://www.circl.lu/v2pssl/{sent}"], http.urls())
                # Redirects would take the credentials somewhere else.
                self.false(http.requests[0]["allow_redirects"])
                self.eq(AUTH, http.requests[0]["headers"]["Authorization"])

            for endpoint, valu in (
                # Endpoints that aren't CIRCL Passive SSL's.
                ("../pdns/query", "circl.lu"),
                ("../pdns/query", "172.228.24.7"),
                ("query/../../pdns/query", "172.228.24.7"),
                ("", "172.228.24.7"),
                ("QUERY", "172.228.24.7"),
                (None, "172.228.24.7"),
                ("@evil.example", CIRCL_SHA1),
                # Values an endpoint doesn't take.
                ("query", ""),
                ("query", "../../pdns/query/circl.lu"),
                ("query", "172.228.24.7/../../x"),
                ("query", "172.228.24.7?x=y"),
                ("query", "172.228.24.7@evil.example"),
                ("query", "circl.lu"),
                ("query", "fe80::1%eth0"),
                ("query", CIRCL_SHA1),
                ("query", 2896435207),
                ("query", None),
                ("cquery", "172.228.24.7"),
                ("cquery", "notasha1"),
                ("cquery", f"{CIRCL_SHA1}/../x"),
                ("cfetch", f"../cquery/{CIRCL_SHA1}"),
                ("cfetch", f"{CIRCL_SHA1}?x=y"),
                ("cfetch", None),
            ):
                with fakeHttp({}) as http:
                    retn = await core.callStorm(q, opts={**opts, "vars": {"endpoint": endpoint, "valu": valu}})
                self.false(retn["status"], msg=(endpoint, valu))
                self.isin("CIRCL Passive SSL can only", retn["mesg"])
                self.eq([], http.urls(), msg=(endpoint, valu))

            # The lib's functions are checked the same way.
            with fakeHttp({}) as http:
                retn = await core.callStorm('return($lib.import(slib.pssl.lib).cfetch("notasha1"))', opts=opts)
            self.false(retn["status"])
            self.isin("can only cfetch a certificate SHA1 (in hex), not: notasha1", retn["mesg"])
            self.eq([], http.urls())

            # A redirect isn't followed, it's an error.
            with fakeHttp((302, "", {"Location": "https://evil.example/"})) as http:
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7")
            self.stormIsInWarn("An HTTP error occurred while querying CIRCL Passive SSL (query) for: 172.228.24.7 - HTTP 302", msgs)
            self.len(1, http.requests)

            # A bad --query is a warning, and nothing is sent.
            with fakeHttp({}) as http:
                msgs = await core.stormlist("slib.pssl.lookup --query '../../pdns/query/circl.lu'")
            self.stormIsInWarn("can only query an IPv4 address or CIDR block, not: query ../../pdns/query/circl.lu", msgs)
            self.eq([], http.urls())

    async def test_pssl_error_not_utf8(self):
        """A 400 whose body isn't UTF-8 text is still an error message, not an exception."""

        async with self.getTestCore() as core:
            await self.auth(core)
            with fakeHttp((400, b"\xff\xfe bad")):
                retn = await core.callStorm('return($lib.import(slib.pssl.lib).query("172.228.24.7"))')
            self.false(retn["status"])
            self.isin("could not query 172.228.24.7: HTTP 400 (the error message is not UTF-8 text)", retn["mesg"])

            with fakeHttp((400, b"\xff\xfe bad")):
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7")
            self.stormHasNoErr(msgs)
            self.stormIsInWarn("could not query 172.228.24.7", msgs)

    async def test_pssl_lookup_max_fetch(self):
        """--fetch stops at --max-fetch certificates."""

        async with self.getTestCore() as core:
            await self.auth(core)
            with cassette("query_fetch") as cass:
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7 --fetch --max-fetch 2 --yield")
                self.stormHasNoErr(msgs)
                # The query, and two fetches.
                self.eq(3, cass.play_count)
            self.stormIsInWarn("Stopped after fetching 2 of the 8 certificates CIRCL Passive SSL found for 172.228.24.7, use --max-fetch to get more.", msgs)
            self.len(2, await core.nodes("crypto:x509:cert +:sha256"))
            self.len(8, await core.nodes("crypto:x509:cert"))

            # 0 is no limit, and the default is more than this lookup needs.
            for args in ("--max-fetch 0", ""):
                with cassette("query_fetch") as cass:
                    msgs = await core.stormlist(f"slib.pssl.lookup --query 172.228.24.7 --fetch {args}")
                    self.stormHasNoWarnErr(msgs)
                    self.eq(9, cass.play_count)
            self.len(8, await core.nodes("crypto:x509:cert +:sha256"))

    async def test_pssl_source_other_view(self):
        """The seen edges are made in views that can't see the meta:source the onload made."""

        async with self.getTestCore() as core:
            await self.auth(core)
            # A view on a new layer, not a fork of the default view.
            view = await core.callStorm("$layer = $lib.layer.add() return($lib.view.add(($layer.iden,)).iden)")
            opts = {"view": view}
            self.len(0, await core.nodes(f"meta:source={SOURCE}", opts=opts))

            with cassette("query_ip"):
                msgs = await core.stormlist("slib.pssl.lookup --query 172.228.24.7", opts=opts)
            self.stormHasNoWarnErr(msgs)

            nodes = await core.nodes(f"meta:source={SOURCE}", opts=opts)
            self.len(1, nodes)
            self.eq("circl.lu passive ssl", nodes[0].get("name"))
            self.eq("https://www.circl.lu/services/passive-ssl/", nodes[0].get("url"))
            self.len(8, await core.nodes(f"meta:source={SOURCE} -(seen)> inet:tls:servercert", opts=opts))
            self.len(8, await core.nodes(f"meta:source={SOURCE} -(seen)> crypto:x509:cert", opts=opts))
