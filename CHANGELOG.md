## Unreleased
### Features
- Adds version 0.1.0 of the `slib.pdns` Rapid Power-Up, which looks up FQDNs and IPs in [CIRCL Passive DNS](https://www.circl.lu/services/passive-dns/) and models the DNS records CIRCL has seen. `slib.pdns.lookup` takes `inet:fqdn`, `inet:ipv4` and `inet:ipv6` nodes or a `--query` string, and can filter by record type (`--rrtype`), skip CIRCL's active resolver (`--no-active`) and page through large results (`--page-size`, `--max-pages`). Records are modeled as `inet:dns:*` nodes with CIRCL's first and last seen times as `.seen`. CIRCL needs an account: an admin saves the credentials with `slib.pdns.admin.key`, and users can't read them. Requires Synapse 2.207.0 or newer.
- Adds version 0.1.0 of the `slib.pssl` Rapid Power-Up, which looks up IPs, CIDR blocks (/23 to /32) and certificates in [CIRCL Passive SSL](https://www.circl.lu/services/passive-ssl/) and models the X.509 certificates seen on each IP as `inet:tls:servercert` nodes. `slib.pssl.lookup` takes `inet:ipv4`, `inet:cidr4`, `crypto:x509:cert` and `hash:sha1` nodes or a `--query` string. `--fetch` also downloads each certificate and parses it with `slib.utils.x509` into a full `crypto:x509:cert`. Requires `slib.utils`. CIRCL needs an account: an admin saves the credentials with `slib.pssl.admin.key`, and users can't read them. Requires Synapse 2.207.0 or newer.
- Adds `scripts/pkgs/record_circl.py`, which records the CIRCL Passive DNS and Passive SSL responses the `slib.pdns` and `slib.pssl` tests replay.
- `slib.pdns` (0.2.0) and `slib.pssl` (0.2.0) keep the CIRCL credentials in a global Synapse vault (`slib.pdns:global` / `slib.pssl:global`) instead of `$lib.globals`. Credentials saved by 0.1.0 are moved into the vault when the package loads, and the old globals are deleted. `slib.*.admin.key` validates them (both required, no `:` in the username) and says whether they're set when run without arguments.
- `slib.pssl` (0.2.0) adds `--max-fetch` (default 500, 0 for no limit) to cap how many certificates one `--fetch` lookup downloads.
- `ipinfo` (0.2.0) adds the `slib.ipinfo.user` perm and a privileged module, so users can query with the global token without being able to read it. **Breaking:** non-admin users need `slib.ipinfo.user`.
- `dns-storm` (1.1.2) `dns.request --type PTR` accepts `inet:ipv6` nodes and IPv6 strings, and sets `inet:dns:answer:time`.
- `slib.ipapi` (1.1.2) tags have the time interval ip-api.com reported them, and are removed when it no longer reports them.
- `hstorm` takes `--token` to authenticate with an API key (read from `CORTEX_TOKEN`, or prompted for) instead of a user and password.
- `HttpCortex` has a `close()` method (an alias of `stop()`), and can be created outside of a running event loop: its HTTP session is created on first use.
- `stormlibpp.output.handle_msg()` takes `storm_raise`, to print a `stormlibpp:exit` error instead of raising `StormRaiseError`.
- `ItemContainer` (`StormNode.tags` and `.props`) supports `len()`, is falsy when empty, compares equal to a container of the same class or a `dict` with the same items, and can be copied and pickled. Its `repr` shows values with their `repr`.
- `stormlibpp.stormcli.start_storm_cli()` accepts its `opts` as a dict, an object with attributes, or `None`.
- `stormlibpp.import` exits non-zero when any Storm error is streamed during an import, and prints the error count.
- `stormlibpp.stix.BundleConf` uses a custom `storm_path` without also needing `default=False`, and `save()` replaces the output file atomically.
- `stormlibpp.testing` reports a test that used a deprecated Synapse API as failed, instead of passed with a teardown error.
- The `slib.utils.x509` README documents that `sha256`/`sha1`/`md5`/`size` cover the certificate itself, not trailing input bytes, and that `identities()` accepts `null` SANs or CNs.
### Fixes
- **Security:** `slib.ipapi` (1.1.1) no longer lets a `slib.ipapi.user` read the global ip-api.com pro key. `slib.ipapi.privsep.globalKey()` returned it, and every function in an asroot module can be called by its users. The key is now only read inside `query()` and `queryBatch()`, and only sent to their fixed request paths.
- `slib.ipapi` imports `slib.utils.inet` and its privsep module once when its modules load, instead of on every call.
- `slib.utils` (0.2.2) and `slib.ipapi` (1.1.1) require Synapse 2.207.0 or newer, the first with Storm's `str.join`, which `slib.utils.x509` uses. They declared 2.162.0.
- `slib.ipapi` (1.1.1) no longer lets a `slib.ipapi.user` hold up every ip-api.com query on the Cortex. `slib.ipapi.privsep._block()` set the shared rate limit window to any length, and `_request()` would send a request to any host (ex. a path of `@evil.example/`), whose 429 and `X-Ttl` set it too. The window is now only set from ip-api.com's own responses, and `_request()` only requests `/json/<ip address>` and `/batch`.
- `ipinfo` (0.2.0) declares its dependency on `slib.utils`, which it already used, and requires Synapse 2.207.0 like `slib.utils`. It imports `slib.utils.inet` once when its module loads.
- **Breaking:** `HttpCortex.callStorm()` returns the value passed to `return()`, like `Cortex.callStorm()`, instead of the HTTP API's `{"status", "result"}` dict, and raises `HttpCortexError` when the Cortex reports an error. Use the return value directly instead of its `result` key.
- **Breaking:** `HttpCortex.exportStorm()` yields each packed node, like `Cortex.exportStorm()`. It raised `ExtraData` for any query that returned more than one node.
- **Security:** `slib.pdns` (0.2.0) and `slib.pssl` (0.2.0) only send an FQDN, IP, CIDR block or SHA1 to CIRCL's fixed endpoints, and don't follow redirects. A `slib.*.user` could reach any path on www.circl.lu with the saved credentials.
- **Security:** `slib.ipapi` (1.1.2) only sends IP addresses to ip-api.com's `/batch` endpoint; an empty string made it answer with the Cortex's own IP. Pro keys are URL encoded and scrubbed from warnings in that form too.
- **Security:** `stormlibpp.svc.RetnApi` no longer replaces a hand-written method named in `RETN_METHS`/`GENR_METHS` (ex. one with `@adminapi()`) with an unguarded generated one in subclasses. Names starting with `_` or matching a `CellApi` method raise `TypeError`, and static/class methods are no longer wrapped (which broke them).
- `slib.pdns`, `slib.pssl`, `dns-storm` and `ipinfo` lookup commands make one request for `--query`, however many nodes are inbound, and drop the inbound nodes. They made one identical request per node.
- `dns-storm` (1.1.2) PTR queries ask for the reverse name (ex. `4.4.8.8.in-addr.arpa` for `8.8.4.4`) and the `inet:dns:rev` is for the IP that was queried. `--type` is no longer case sensitive, and request errors are Storm warnings instead of server log lines.
- `ipinfo` (0.2.0) requests `https://api.ipinfo.io/lite/<ip>` (it never sent the IP), skips unsupported forms and invalid `--query` strings with a warning, and raises a proper `NeedConfValu` error when no token is set.
- `slib.pdns` (0.2.0) no longer stops on a record without `time_first`/`time_last`. `slib.pdns`, `slib.pssl` and `slib.ipapi` (1.1.2) add their `seen` edges in views that can't see the package's `meta:source`.
- `slib.pssl` (0.2.0) handles a non-UTF-8 HTTP 400 body from CIRCL.
- `slib.ipapi` (1.1.2): a rate limited request made with a pro key waits before retrying and no longer starts the free endpoints' shared rate limit window. `slib.ipapi.admin.settag`, `enabletag` and `disabletag` run once instead of once per inbound node.
- `stormlibpp-stix` (0.2.1) `slib.stix.ingest --url`/`--obj` work with no inbound nodes and ingest the bundle once. A bundle or import config that isn't valid JSON is a clear error.
- `stormlibpp-report-ingest` (0.1.3) falls back correctly when the Axon upload fails (`catch *`), and warns instead of failing when a response isn't UTF-8 text.
- `lookup-storm` (1.0.2) `lookup --read-only <cidr>` only returns the `inet:cidr4` node. It returned an arbitrary `inet:ipv4` in the block.
- `scripts/pkgs/record_circl.py` only replaces a cassette once its recording has worked.
- Docs: adds the `slib.pdns` and `slib.pssl` Power-Up pages, and documents passing credentials, keys and tokens as Storm variables so they stay out of query logs.
- `slib.utils` (0.2.3): `slib.utils.x509` no longer drops the high bytes of a positive serial whose DER has a leading `00` before `ff` (`00ff8012` was `8012`, and is now `ff8012`). The same fix applies to `akiserial`.
- `slib.utils.x509.identities()` only treats a dotted quad as an IPv4. Subject CNs like `12345678`, `1.2` or `010.1.1.1` were cast to addresses (`0.188.97.78`, `1.0.0.2`, `8.1.1.1`); names made only of digits and dots are no longer identities.
- `slib.utils.x509` raises `BadCert` for UTCTime and GeneralizedTime values with non-digits (ex. `25 01 01 12 Z`, which parsed as a valid time), a trailing newline, or a UTC offset past `2359`.
- `slib.utils.x509` reads a GeneralizedTime fraction as a fraction of the smallest unit present (`2050123123.5Z` is 23:30:00, not 23:00:00.500).
- `slib.utils.x509` raises `BadCert` for base64 or PEM input with characters outside the base64 alphabet, which were skipped, parsing bytes other than the ones given.
- `slib.utils.x509`: an extension that fails to parse sets none of its keys (ex. `ca` stays `null`), instead of leaving the values read before the error.
- `slib.utils.x509` only reads an 8 or 32 byte iPAddress as an address and netmask in name constraints. In a SAN it is kept as hex with a warning.
- `slib.utils.x509` reports constructed dNSName, rfc822Name, URI and iPAddress values, non-OID policyMappings, and unexpected GeneralSubtree and PolicyConstraints elements as extension errors instead of misreading them.
- `slib.utils.x509` no longer loses a warning for a non-minimal OID or a malformed name when it parses several certificates in one query (its caches could store a value that warned).
- `slib.utils.x509` names `1.3.6.1.5.5.7.8.4` `hardwareModuleName`, and `1.3.6.1.5.5.7.8.3` `permanentIdentifier`.
- `HttpCortex.storm()` no longer loses or fails on messages depending on how the response is split up. It could silently return nothing when an HTTP chunk's end was read separately from its data, and failed on two messages in one chunk or a message cut inside a UTF-8 character or escape. A stream that ends mid-message raises `HttpCortexJsonError`.
- `HttpCortex` errors include the Cortex's error code and message (ex. `Login error (AuthDeny): Incorrect password.`) instead of only the HTTP status, and no longer include the request's headers (session cookie, API key).
- `HttpCortex` merges per-call Storm `opts` over its `default_opts` instead of replacing them (which dropped `repr`), `default_opts={}` disables the defaults, and instances no longer share one default dict.
- `HttpCortex` only sends its session cookie to the Cortex's host, doesn't follow redirects (which carried the API key to the redirect target), and sends `X-API-KEY` once after repeated `login()` calls.
- `hstorm` (and `stormlibpp.import --cli`) no longer crash with `AttributeError: 'Namespace' object has no attribute 'optsfile'` when the Storm CLI starts, and `hstorm` reports any `HttpCortexError` instead of a traceback.
- `python -m stormlibpp.tmpcortex` no longer blocks its event loop, so the temporary Cortex answers requests.
- `stormlibpp.telepath.tpath_proxy_contextmanager()` is an async context manager that yields an open proxy and closes it on exit; `get_cortex_obj(http=False)` raised `TypeError` when used.
- `stormlibpp.svc.errRetn()` logs `ValueError`/`TypeError` (returned as "Invalid input") with their traceback, and applies `redact` to logged tracebacks.
- `stormlibpp.svc.checkName()` and `checkGuid()` reject values with a trailing newline.
- `StormNode` no longer shares `nodedata`/`tagprops` between nodes built with the defaults, and `StormNode.unpack()` no longer aliases the packed node's dicts. Copying or pickling an `ItemContainer` no longer raises `RecursionError`.
- `StormPkg` can be subclassed more than one level deep. Its syntax check covers a command and module that share a name, and the `onload` and `inits` queries. An unresolvable module raises `StormPkgResolveError` and invalid Yaml raises `StormPkgBadDefError`.
- `StormSyntaxError` (and `StormPkgSyntaxError`) messages include the Storm parser's message with the line and column.
- `stormlibpp.output.handle_err()` no longer raises `TypeError` for a `BadSyntax` error without query text, and `handle_msg()` no longer strips `mesg` from `warn` messages before logging them.
- `stormlibpp.import` no longer crashes on start-up (`no_verify` passed to `get_cortex_obj`), and `--stormopts-file` loads the YAML file instead of parsing its path.
- `stormlibpp.import` honours `--view`, which was parsed but never used.
- `stormlibpp.import` only prompts for credentials when connecting over HTTP, and loads the Telepath environment for Telepath connections.
- `stormlibpp.import` matches data files by their exact name (`foo.csv`, `foo_1.csv`), so `foobar.csv` is no longer used for `foo.storm`.
- `stormlibpp.import` runs `.storml` scripts line by line even when a same-named data file exists, and warns that the data file is ignored.
- `stormlibpp.import --csv-header` only skips the header row of CSV files (including multi-line headers), not the first line of `.txt` data files. Rows of `.txt` data files keep their leading and trailing whitespace.
- `stormlibpp.import` closes `--logfile` when an import raises.
- `stormgen` rejects property headings and edge verbs that are not plain names before writing them into generated Storm.
- `stormgen.convert` builds the Synapse data model once, rather than once per tag interval.
- `BundleConf.load()` raises `BundleConfLoadStormError` for a malformed map instead of a bare `KeyError`/`TypeError`, and reads and writes files as UTF-8.
- `stormlibpp.testing` rejects an invalid `stormlibpp_outside_deprecations` value at start-up instead of ignoring it, and reads version files as UTF-8.
- `scripts/code_tags.py` prints each file name (it was overwritten by the first tag), no longer skips everything when the checkout path contains `doc` or `.git`, and skips binary files.
- `scripts/changever.py` fails instead of silently doing nothing when `__version__` is not found, supports single-quoted versions, and no longer truncates `pyproject.toml` before writing.
- `make push-storm` exists (the target was named `push`), and `scripts/pkgs/push.sh` exits 1 with a message when no Cortex URL is given. `push.sh` and `copy-docs.sh` stop at the first failed command.
- `stormlibpp` declares `aiohttp` and `pyyaml` as dependencies. It imported both and relied on Synapse to install them.
- `make release` fails early without `VERSION`, changes the version after `clean` and `setup`, and runs `scripts/changelog.py` in the project's environment.
- The Release workflow only publishes tags that are commits of `main` and pass the Storm lint and tests. It fails if `scripts/changelog.py` fails, and warns when the tag has no CHANGELOG entry.
- The GitHub workflows pin actions to commit SHAs, default to a read-only token, keep `${{ }}` expressions out of scripts, and Prepare Release only gives `RELEASE_TOKEN` to the step that pushes.

## v1.1.1 - 2026-11-17
### Features
- N/A
### Fixes
- `stormlibpp.testing`: deprecations logged by a test marked `allow_synapse_deprecations` no longer count as outside of a test, which failed the run.

## v1.1.0 - 2026-11-16
### Features
- Release `slib.ipapi` version `1.1.0`, with the changes the `slib.ipapi` 0.3.0 Storm Service got in the stormsvcs repo after this package was ported from it:
  - Inbound nodes are queried in batches of up to 100 with ip-api.com's `/batch` endpoint, which has its own rate limit.
  - Models reverse DNS (`:dns:rev`), `inet:asn:name`, the IP's WHOIS org (`-(owns)>`), `geo:place:loc`, `-(seen)>` edges from the package's `meta:source`, and one `geo:telem` per IP and place.
  - `--query` warns about strings that aren't IP addresses, the tag prefix must be a valid tag, and a bad tag setting warns instead of stopping the query.
  - ip-api.com pro keys (HTTPS, no rate limit): `slib.ipapi.apikey` sets your own key and `slib.ipapi.admin.apikey` the global key, both in `ipapi` vaults. Keys are scrubbed from warnings.
  - Requests time out after 30 seconds, and a rate limited request is retried 3 times.
  - The `slib:ipapi:url` global overrides the ip-api.com base URL, which the tests use for a fake ip-api.com.
### Fixes
- `slib.utils` 0.2.1: `slib.utils.inet.asnNode()` adds `names` to the owner org's `:names` instead of replacing them.
- `slib.ipapi` 1.1.0 only waits for ip-api.com's rate limit window when no requests are left (`X-Rl` 0), not when one is.

## v1.0.0 - 2026-11-16
### Features
- Add `stormlibpp.stix.BundleConf` to build standalone STIX import configs from Storm files, with 38 object mappings, six relationship mappings, and source-object node data.
- Release `stormlibpp-stix` version `0.2.0`. Built packages download the config from their matching repository release instead of following `main`; custom config and URL overrides remain supported.
- Attach `stix_import_conf.json` to GitHub Releases and add automated config-freshness, Cortex ingest, release-pinning, and distribution-content checks.
- Adds version 1.0.0 of the `slib.ipapi` Rapid Power-Up, which enriches IPs from ip-api.com. It replaces the `slib.ipapi` Storm Service from the stormsvcs repo with the same commands, perms and settings, but no service to deploy. ip-api.com's rate limit (45 requests a minute) is now shared by every query on the Cortex through its rate limit headers, and rate limited queries wait and retry. To upgrade, remove the service with `service.del` and load the package.
- Adds `slib.utils.inet` to the utils package, with the ASN and owner org modeling that `slib.ipapi` and `ipinfo` share.
- Adds a pure Storm X.509 certificate parser to the utils package, `slib.utils.x509`, and bumps slib.utils to 0.2.0. It parses certificates and CT precertificate TBSCertificates (DER, PEM or base64) into Storm primitives, including the RFC 5280 extensions (subjectDirectoryAttributes is kept raw), RFC 6962 SCT lists and RSA-PSS/EC/EdDSA/DSA keys, and lists recoverable DER and RFC 5280 deviations as warnings. Its output matches Python cryptography on a corpus of real root CA and CT certificates.
- Add `stormlibpp.svc`, the shared building blocks for a Storm service's Telepath API, so services stop hand-rolling their own:
  - `RetnApi`, a `CellApi` mixin. List the cell's methods in `RETN_METHS`/`GENR_METHS` and it generates API methods that return (or yield) `TelepathRetn`s. No public async method on the API can raise to Storm: unexpected errors are logged with a traceback and returned as `status=False` with an `Unexpected error: ...` message, bad input as `Invalid input: ...`, and `RETN_ERRORS` (default `SvcError`) and `AuthDeny` with their own message. `_retnRedact()` scrubs secrets from every error message.
  - `retn()`, `retnGenr()` and `errRetn()`, the same wrapping as functions.
  - `SvcError`, the base for errors whose message is meant for the Storm user.
  - `safeJoin()`, `checkName()` and `checkGuid()`, for values from Storm that end up in a file path.
- Add `stormlibpp.testing`, a pytest plugin for Storm service and package test suites (enable it with `pytest_plugins = ["stormlibpp.testing"]`, install with the `testing` extra). It moves the Synapse deprecation harness out of each project's `conftest.py`, now also fails the run for deprecations logged outside of a test (ex. a deprecated import at collection time; set `stormlibpp_outside_deprecations = warn` to only list them, which the terminal summary says when it fails a run), and adds `localhost` to `NO_PROXY` for fake upstream servers.
- Add `stormlibpp.testing.checks`: `assertVersionsMatch()` checks a service's version in `pyproject.toml`, `__init__.py`, its Storm package prototypes and `uv.lock`; `stormLint()` runs Synapse's Storm linter; `assertMainHelp()` checks `python -m <module> --help` works.
- StormLib++'s own tests use the new plugin.
- Implements stormgen Markdown-to-node extraction and offline conversion, including properties, tags, tag properties and constant values.
- Adds `compile_storm()` and asynchronous `apply()` APIs for creating and updating Cortex nodes, including generated GUIDs, runtime expressions and directed edges.
- Adds optional documentation-to-`meta:note` conversion with deduplication.
- Adds a compiler CLI via `python -m stormlibpp.stormgen`, accepting files or standard input and emitting standalone Storm.
- Supports full-document, single-form and embedded node definitions, with configurable heading levels.
- Adds documentation, examples and regression coverage for extraction, conversion, compilation, application and the CLI.
- **Note:** Documents containing Storm expressions are executable input and must be trusted. Cortex application is not guaranteed atomic.
### Fixes
- Isolate config-builder state and make repeated loads atomic and idempotent. Fix Storm syntax and runtime mappings, preserve metadata on reused software nodes, and reject artifact hash mismatches.
- Correct the STIX command examples to use `slib.stix.ingest`.
- STIX ingest no longer fails on optional fields: `malware-analysis` objects without `result` or `result_name`, and `user-account` objects without `account_login`.
- STIX ingest saves the bundle as node data when the `it:sec:stix:bundle` node already exists, not only when it is created.
- ipinfo (0.1.2) models ASNs with `slib.utils.inet`, and no longer makes an `ou:org` with an empty name when ipinfo.io has no AS name.
- Corrects heading scope, property/tag ownership and repeated parsing to prevent unrelated content or duplicate entries from being extracted.
- Preserves literal Markdown values separately from executable Storm expressions and validates generated syntax before submission.
- Rejects malformed definitions and operations unsupported by offline conversion instead of silently omitting them.

## v0.12.1 - 2026-11-01
### Features
- Bump the GitHub Actions the workflows use to their latest releases, which run on Node.js 24 (GitHub deprecated the Node.js 20 runtime the old ones used).
- CI catches Storm syntax errors in every package: a test loads every package under `src/pkgs/` into a Cortex, and a new `make lint-storm` step runs Synapse's Storm linter before the tests. The dev environment (Pipfile) now requires Synapse `>=2.256.0`, the first release with the linter.
### Fixes
- report-ingest raises its own "Could not get the report URL!" error when a report request fails, instead of `'boolean' object is not callable` from a `$lib.debug(...)` call. `--debug` now prints the HTTP error. Its help examples also use the right command name.

## v0.12.0 - 2026-11-01
### Features
- The test suite fails on deprecated Synapse API use (see `tests/conftest.py`) and on Python `DeprecationWarning`s raised from StormLib++ code. This only affects test runs, the library and CLIs still treat deprecation warnings normally.
- Requires Synapse `>=2.225.0`, where Synapse's tools moved to their new module paths.
- Publish the Python package to PyPI from the Release GitHub Action.
- Add a manually run Prepare Release GitHub Action that bumps the version, rolls the CHANGELOG, tags, and runs the release.
### Fixes
- Migrate off deprecated Synapse APIs:
  - `$lib.dict()`/`$lib.list()` are replaced with `({})`/`([])` literals in the dnsstorm, ipinfo, and stix packages.
  - Storm packages use `synapse_version` instead of `synapse_minversion`, and `cmdinputs` instead of the command `forms` key.
  - `stormlibpp.stormpkg` and the package build scripts use `synapse.tools.storm.pkg.gen` instead of `synapse.tools.genpkg`.
- `stormlibpp.hfeed` and `stormlibpp.stormcli` (used by `hstorm` and `import`) work with current Synapse, which removed `synapse.tools.feed.makeargparser()` and moved `StormCli` into `synapse.tools.storm._cli`.
- `HttpCortex` no longer uses aiohttp's deprecated `read_timeout` argument.
- The ipinfo package sends the API token; its `Authorization` header used a plain string instead of a format string.
- Bumps the patch version of every StormLib++ Storm package.
- The stix package loads: fix its Storm syntax errors and its `$lib.debug(...)` calls (`$lib.debug` is a boolean, not a function).
- The release steps moved from the README to the contribution guide.

## v0.11.0 - 2026-07-26
### Features
- Adds version 0.1.0 of an ipinfo.io Rapid Power-Up - slib.ipinfo
- Adds version 0.1.0 of a utils Rapid Power-Up - slib.utils - for shared StormLib++ storm code
- Cleans up docs
### Fixes
- N/A

## v0.10.4 - 2026-07-10
### Features
- Move docs theme to Shibuya
### Fixes
- Remove a circular import that made it's way into stormlibpp.node

## v0.10.3 - 2026-07-09
### Features
- Docs improvements.
- Add build, release, and test GitHub Actions.
- Proper NOTICE file and headers.
### Fixes
- Typos
- Removing extraneous files

## v0.10.2 - 2024-05-16
### Features
- N/A
### Fixes
- Quit gracefully for auth failures in `stormlibpp.hstorm` ([#36](https://github.com/gormaniac/stormlibpp/pull/36)).

## v0.10.1 - 2024-03-26
### Features
- Adds `slib` prefix to `dnsstorm` module.
### Fixes
- N/A

## v0.10.0 - 2024-03-26
### Features
- Adds export/import methods to `HttpCortex` for greater CLI parity ([#28](https://github.com/gormaniac/stormlibpp/pull/28)).
- Improves `ItemContainer` to use a `dict` under the hood ([#28](https://github.com/gormaniac/stormlibpp/pull/28)).
- An HTTP based version of the `synapse.tools.feed` script - `hfeed` ([#29](https://github.com/gormaniac/stormlibpp/pull/29)).
- Moves the `dnsstorm` and `lookup-storm` Synapse Power-Ups into the StormLib++ project ([#30](https://github.com/gormaniac/stormlibpp/pull/30)).
### Fixes
- N/A
