"""Pytest suites for the report-ingest Storm package."""

import hashlib
import os

import synapse.tests.utils as s_test

from ... import DIRNAME
from ..fakehttp import fakeHttp

# Nothing listens on port 1, so requests to it fail without leaving the host.
BAD_URL = "http://127.0.0.1:1/report.html"

# A report, which is never requested: $lib.inet.http is faked.
URL = "https://reports.example.com/apt-9000.html"
HTML = (
    b"<html><body><h1>APT-9000</h1>"
    b"<p>The implant calls apt9000-c2.com and 8.8.4.4.</p>"
    b"<p>MD5: d41d8cd98f00b204e9800998ecf8427e</p>"
    b"</body></html>"
)
SHA256 = hashlib.sha256(HTML).hexdigest()

# Not UTF-8 text.
BINARY = b"%PDF-1.7\n\xff\xfe\x00\x80 apt9000-c2.com"


class ReportIngestTest(s_test.StormPkgTest):
    """Tests for the report-ingest Storm package."""

    pkgprotos = (os.path.join(DIRNAME, "src/pkgs/report-ingest/report-ingest.yaml"),)

    async def test_report_ingest_request_error(self):
        """A failed report request warns and raises the package's own error."""

        async with self.getTestCore() as core:
            msgs = await core.stormlist(f'[inet:url="{BAD_URL}"] | slib.report.ingest')
            self.stormIsInWarn(f'Error requesting the report URL "{BAD_URL}"', msgs)
            self.stormIsInErr("Could not get the report URL!", msgs)
            self.stormNotInPrint("HTTP Error:", msgs)

    async def test_report_ingest_request_error_debug(self):
        """--debug also prints the HTTP error."""

        async with self.getTestCore() as core:
            msgs = await core.stormlist(f'[inet:url="{BAD_URL}"] | slib.report.ingest --debug')
            self.stormIsInPrint("HTTP Error:", msgs)
            self.stormIsInErr("Could not get the report URL!", msgs)

    async def test_report_ingest_success(self):
        """A report is modeled as a media:news with its file:bytes, which is saved to the Axon."""

        async with self.getTestCore() as core:
            with fakeHttp(HTML) as http:
                msgs = await core.stormlist(f'[inet:url="{URL}"] | slib.report.ingest')
            self.stormHasNoWarnErr(msgs)
            self.eq([URL], http.urls())

            # Without --yield the inbound node passes through, and nothing is scraped.
            self.eq([("inet:url", URL)], [m[1][0] for m in msgs if m[0] == "node"])
            self.len(0, await core.nodes("inet:fqdn=apt9000-c2.com"))

            news = await core.nodes("media:news")
            self.len(1, news)
            self.eq(URL, news[0].get("url"))
            self.eq("reports.example.com", news[0].get("url:fqdn"))
            self.eq(f"sha256:{SHA256}", news[0].get("file"))

            files = await core.nodes("media:news -> file:bytes")
            self.len(1, files)
            self.eq(SHA256, files[0].get("sha256"))
            self.eq(len(HTML), files[0].get("size"))
            self.eq(HTML, b"".join([byts async for byts in core.axon.get(bytes.fromhex(SHA256))]))

            # Ingesting it again makes nothing new, and --yield yields the media:news.
            with fakeHttp(HTML):
                msgs = await core.stormlist(f'inet:url="{URL}" | slib.report.ingest --yield')
            self.stormHasNoWarnErr(msgs)
            self.eq([news[0].ndef], [m[1][0] for m in msgs if m[0] == "node"])
            self.len(1, await core.nodes("media:news"))
            self.len(1, await core.nodes("file:bytes"))

            # Nodes that aren't inet:urls are dropped, nothing is requested for them.
            with fakeHttp(HTML) as http:
                msgs = await core.stormlist("[inet:fqdn=reports.example.com] | slib.report.ingest")
            self.stormHasNoWarnErr(msgs)
            self.eq([], http.urls())

    async def test_report_ingest_scrape(self):
        """--scrape makes the nodes in the report's text, and --refs links them to the media:news."""

        async with self.getTestCore() as core:
            with fakeHttp(HTML):
                msgs = await core.stormlist(f'[inet:url="{URL}"] | slib.report.ingest --scrape --yield')
            self.stormHasNoWarnErr(msgs)

            ndefs = [m[1][0] for m in msgs if m[0] == "node"]
            self.isin(("inet:fqdn", "apt9000-c2.com"), ndefs)
            self.isin(("inet:ipv4", 0x08080404), ndefs)
            self.isin(("hash:md5", "d41d8cd98f00b204e9800998ecf8427e"), ndefs)
            # Each scraped node is yielded once, then the media:news.
            self.len(len(set(ndefs)), ndefs)
            self.eq("media:news", ndefs[-1][0])
            self.len(1, await core.nodes("media:news"))

            # --scrape alone makes no edges.
            self.len(0, await core.nodes("media:news -(refs)> *"))

            with fakeHttp(HTML):
                msgs = await core.stormlist(f'inet:url="{URL}" | slib.report.ingest --scrape --refs')
            self.stormHasNoWarnErr(msgs)
            self.eq([("inet:url", URL)], [m[1][0] for m in msgs if m[0] == "node"])

            refs = [node.ndef for node in await core.nodes("media:news -(refs)> *")]
            self.len(len(ndefs) - 1, refs)
            self.sorteq([ndef for ndef in ndefs if ndef[0] != "media:news"], refs)
            self.len(1, await core.nodes("inet:fqdn=apt9000-c2.com <(refs)- media:news"))

            # --refs does nothing without --scrape.
            await core.nodes("media:news [ -(refs)> { inet:fqdn inet:ipv4 hash:md5 inet:url } ]")
            with fakeHttp(HTML):
                msgs = await core.stormlist(f'inet:url="{URL}" | slib.report.ingest --refs')
            self.stormHasNoWarnErr(msgs)
            self.len(0, await core.nodes("media:news -(refs)> *"))

    async def test_report_ingest_not_text(self):
        """A report that isn't UTF-8 text (ex. a PDF) is still modeled, it just can't be scraped."""

        async with self.getTestCore() as core:
            for args in ("--scrape --yield", "--scrape --refs --yield"):
                with fakeHttp(BINARY):
                    msgs = await core.stormlist(f'[inet:url="{URL}"] | slib.report.ingest {args}')
                self.stormHasNoErr(msgs)
                self.stormIsInWarn(f'The report URL "{URL}" did not return UTF-8 text, so it was not scraped.', msgs)
                self.eq(["media:news"], [m[1][0][0] for m in msgs if m[0] == "node"])

            # Without --scrape there's nothing to warn about.
            with fakeHttp(BINARY):
                msgs = await core.stormlist(f'inet:url="{URL}" | slib.report.ingest --yield')
            self.stormHasNoWarnErr(msgs)

            files = await core.nodes("media:news -> file:bytes")
            self.len(1, files)
            self.eq(hashlib.sha256(BINARY).hexdigest(), files[0].get("sha256"))
            self.eq(len(BINARY), files[0].get("size"))

    async def test_report_ingest_no_axon(self):
        """If the report can't be saved to the Axon, the file:bytes is made from its SHA256."""

        async with self.getTestCore() as core:
            # A user who can make nodes, but can't upload to the Axon.
            visi = await core.auth.addUser("visi")
            await visi.addRule((True, ("node",)))
            opts = {"user": visi.iden}
            msgs = await core.stormlist("$lib.axon.put($lib.hex.decode(ff))", opts=opts)
            self.stormIsInErr("must have permission", msgs)

            with fakeHttp(HTML):
                msgs = await core.stormlist(f'[inet:url="{URL}"] | slib.report.ingest --yield', opts=opts)
            self.stormHasNoWarnErr(msgs)
            self.eq(["media:news"], [m[1][0][0] for m in msgs if m[0] == "node"])

            files = await core.nodes("media:news -> file:bytes")
            self.len(1, files)
            self.eq(f"sha256:{SHA256}", files[0].ndef[1])
            self.eq(SHA256, files[0].get("sha256"))
            self.none(files[0].get("size"))
            self.false(await core.axon.has(bytes.fromhex(SHA256)))

            # --debug says why.
            with fakeHttp(HTML):
                msgs = await core.stormlist(f'inet:url="{URL}" | slib.report.ingest --debug', opts=opts)
            self.stormIsInPrint("Could not save the report to the Axon: ", msgs)
