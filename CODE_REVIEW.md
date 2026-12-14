# stormlibpp code review — 2026-11-19

Reviewed at commit `82d24a2`. Read-only review by code reading; Synapse was not installed, so nothing was run against a Cortex.

Status key:

- **[C]** confirmed by a second read of the code
- **[R]** reported by one reviewer, not re-checked
- **[U]** uncertain: depends on Synapse/aiohttp runtime behaviour that could not be executed

Not read: the ~45 `.storm` files under `src/stormlibpp/stix/storm/`, the ipapi README, and the bodies of most test files.

---

## 1. Fix first

| # | Where | Defect | Fix |
|---|---|---|---|
| 1 | `src/stormlibpp/import.py:498-505` [C] | Import CLI crashes on every run: passes `no_verify=` to `get_cortex_obj`, which takes `ssl_verify`. `TypeError` escapes the `except ValueError`. | `ssl_verify=not args.no_verify`. Add a CLI smoke test. |
| 2 | `import.py:481-486` [C] | `--stormopts-file` calls `yaml.safe_load` on the path string; `.update()` then raises `AttributeError`. | Open the file; `yaml.safe_load(fd) or {}`; reject non-dicts. |
| 3 | `src/stormlibpp/tmpcortex.py:83-88` [C] | `while True: pass` in `async def main` starves the event loop; the temp Cortex never answers. | `await asyncio.Event().wait()` (or `await core.waitfini()`); drop the no-op `try/except`. |
| 4 | `src/stormlibpp/telepath.py:77-101`, `utils.py:163` [C] | `tpath_proxy_contextmanager` is a sync context manager yielding an un-awaited coroutine; callers use `async with` → `TypeError`. Nothing is closed. | `@contextlib.asynccontextmanager`: `async with await s_telepath.openurl(url) as proxy: yield proxy`. |
| 5 | `src/pkgs/ipinfo/storm/modules/slib.ipinfo.lib.storm:6-10` [C] | `$ip` is never put in the URL; every lookup hits `https://api.ipinfo.io/lite/`. | Validate with `$lib.trycast(inet:ipv4/ipv6)`, then request `` `https://api.ipinfo.io/lite/{$ip}` ``. Add a cassette test. |
| 6 | `src/pkgs/dnsstorm/storm/modules/slib.dns.request.lib.storm:9-11, 61-69` [C] | PTR query appends `.in-addr.arpa` without reversing octets; `rstrip(".in-addr.arpa")` strips a character set; `:rev` gets the reversed address; a `--query` already ending in `.in-addr.arpa` falls into `:rev6`. | Reverse octets when building the name; derive the IP from the original input, not the answer name; support `ip6.arpa` or reject IPv6. Test with a non-palindromic IP (e.g. 8.8.4.4). |
| 7 | `src/pkgs/utils/storm/modules/slib.utils.x509.storm:380-394` [C] | `intHexMin` strips a leading `00` and then keeps stripping `ff` as sign extension: `00 ff 80 12` → `8012` (should be `ff8012`). Wrong `serial` and `akiserial` (line 1310). | Decide sign from the first byte once: if `00`, strip only `00` bytes then stop; otherwise strip only redundant `ff`. Add a `00ff80..` test. |
| 8 | `src/stormlibpp/svc.py:257-262` [C] | `if name not in vars(cls)` only sees the class being created, so an inherited hand-written (e.g. `@adminapi`) method named in `RETN_METHS`/`GENR_METHS` is replaced by an unguarded wrapper in a subclass. | Generate only when no class in the MRO defines the name, or when the existing attribute carries a "generated" marker. |
| 9 | `import.py:303,311` [C] | Data-file regex is unescaped, unanchored and a non-raw string: `foobar.csv` matches `foo.storm`. | `re.fullmatch(rf"{re.escape(origname)}(_\d+)?", fpath.stem)`. |
| 10 | `src/stormlibpp/httpcore.py:153-155` [C] | Per-call `opts` replace `default_opts`, dropping `repr: True`; `{}` can't disable defaults; mutable default shared across instances. | `opts = {**self.default_opts, **(opts or {})}`; `None` default in `__init__`. |
| 11 | `Makefile:24-25`, `doc/pkgs/index.md:20` [C] | `.PHONY: push-storm` but target is `push:`; docs say `make push-storm`. | Rename the target to `push-storm` (or fix both references). |
| 12 | `scripts/pkgs/push.sh:10` [C] | `exit "Must specify..."` is invalid; no `set -e`. | `echo "..." >&2; exit 1`; add `set -euo pipefail` (also in `copy-docs.sh`). |

---

## 2. Core Python library (`src/stormlibpp`)

### High / medium

| Where | Defect | Fix |
|---|---|---|
| `httpcore.py:397-407` [R] | `storm()` treats an empty chunk as EOF (aiohttp emits `(b"", True)` legitimately), discards leftover buffer at end, fails on two docs in one buffer ("Extra data"), and on buffers cut mid-UTF-8 or mid-escape. | Accumulate bytes, decode with `codecs.getincrementaldecoder("utf-8")`, loop `json.JSONDecoder().raw_decode` over the buffer, raise if non-empty at EOF. Stop matching exception strings. |
| `httpcore.py:279-284` [C shape, U effect] | `exportStorm` reads the whole body and calls `s_msgpack.un` once; likely fails for 2+ nodes; docstring promises byte chunks. | `async for chunk in resp.content.iter_chunked(n): yield chunk`, or feed `s_msgpack.Unpk` and yield nodes; fix the docstring. |
| `httpcore.py:125, 208-245, 325-336` [R/U] | `raise_for_status=True` discards Synapse's JSON error body; `status != "ok"` branch in `_login` is dead for those cases. | Drop `raise_for_status`; build errors from the body's `code`/`mesg`. |
| `httpcore.py:208` [R] | `callStorm` returns the `{"status","result"}` envelope, unlike `Cortex.callStorm`; `stormgen/__init__.py:565` would get a wrapper dict. | Return `data["result"]`, raise on `status != "ok"` (breaking; update `test_callStorm`). |
| `node.py:160-175` [R, executed] | `nodedata={}` / `tagprops={}` defaults stored by reference; all default-built nodes share one dict. `unpack()` aliases caller dicts. | `None` defaults; `dict(x or {})`. |
| `node.py:103-110` [R, executed] | `ItemContainer.__getattr__` recurses infinitely when `__ns` is unset: `copy`, `deepcopy`, pickle raise `RecursionError`. | Raise `AttributeError` for `_`-prefixed names; define `__copy__`/`__reduce__`. |
| `stormpkg.py:264-268` [R] | Commands and modules keyed by name in one dict; a same-named module hides the command from the syntax check. `onload` etc. not checked. | Key by `("cmd", name)` / `("mod", name)`; include `onload`. |
| `stormpkg.py:152` [R] | `StormPkg not in __bases__` rejects sub-subclasses. | `if type(self) is StormPkg`. |
| `output.py:86-88` [R] | `len(text)` before the None check; `BadSyntax` without `text` raises `TypeError`. | Move inside the `is not None` guard. |
| `svc.py:59, 93-94` [R] | Any `ValueError`/`TypeError` is returned as "Invalid input" and never logged. | Log with `exc_info`; classify only `s_exc.BadArg`/`SvcError` as input errors. |
| `svc.py:282, 292` [R, executed] | `re.match` with `$` accepts a trailing newline in `checkName`; `checkGuid` may too [U]. | `re.fullmatch` or `\Z`. |

### Low

| Where | Defect | Fix |
|---|---|---|
| `httpcore.py:319` | Repeated `login()` appends duplicate `X-API-KEY` headers. | `self.sess.headers["X-API-KEY"] = key`. |
| `httpcore.py:345` | Session cookie re-added without domain; API key header follows cross-origin redirects. | `update_cookies(..., response_url=resp.url)`; `allow_redirects=False`. |
| `httpcore.py:123` | `ClientSession` created in `__init__` (wrong loop / leak if never entered). | Create lazily in `login()`. |
| `httpcore.py:59, 79` | Docs reference `close()`; method is `stop()`. | Add `close = stop` alias or fix docs. |
| `httpcore.py:443-444` | Dead `isinstance` check for `KeyboardInterrupt`/`SystemExit` under `except Exception`. | Remove. |
| `output.py:227` | `info.pop("mesg")` mutates the message; warn logged without text. | Use `.get` and a filtered copy. |
| `output.py:234` | `handle_msg` can't disable `storm_raise`; only `stormlibpp:exit` raises despite docstring. | Add a parameter; fix docstring. |
| `svc.py:96` | `redact` not applied to the logged traceback; docstring `_retnRedact` example breaks when `apikey` is `None` or `""`. | Redact log output; guard the example. |
| `svc.py:243-249` | `_guard` wraps async staticmethods and injects `self`. | Skip `staticmethod`/`classmethod`. |
| `svc.py:257-262` | `RETN_METHS` names not validated (can shadow `CellApi` methods or expose `_private`). | Reject `_`-prefixed and `_CELLAPI_NAMES` at class creation. |
| `node.py:31-127` | `ItemContainer` lacks `__len__`, `__bool__`, `__eq__`; `__repr__` uses `{val}` not `{val!r}`; `value: str` annotation wrong. | Add the dunders; fix repr and annotation. |
| `stormpkg.py:162-168` | `KeyError` from `sys.modules` and `None` `__file__` not converted to `StormPkgResolveError`; YAML errors unwrapped. | Catch and wrap. |
| `utils.py:67-72` | `StormSyntaxError` hides parser `mesg`/`at`/`line`. | Format them into the message. |
| `utils.py:139` | `get_cortex_obj` is `async` with no `await`; branches return different protocols. | Make sync or unify the returned interface. |
| `hstorm.py:81-88`, `stormcli.py:23` | Only `HttpCortexLoginError` caught; no `--token`; `opts` documented as dict but needs attributes. | Catch `HttpCortexError`; add `--token`; fix doc. |

---

## 3. Import CLI, STIX, stormgen, testing, scripts

| Sev | Where | Defect | Fix |
|---|---|---|---|
| Med | `import.py:365-368` [R] | `--view` parsed, never used; writes go to the default view. | `if args.view: stormopts["view"] = args.view`. |
| Med | `import.py:531-535` [R/U] | Telepath branch is dead: `core_obj` is always a factory, so `withTeleEnv()` never runs. | Branch on `not args.http and args.cortex`. |
| Med | `import.py:497` [R] | `get_cortex_creds()` prompts even for `--local`/Telepath. | Only when `args.http`. |
| Med | `import.py:271-285, 138-139` [R] | Storm `err` messages printed only; exit code 0; `logfd` not closed on exception. | Count errors, return non-zero; `try/finally`. |
| Med | `import.py:443-460` [R] | `.storml` with a same-named data file runs as one query, contradicting the docstring. | Check `.storml` first, or warn. |
| Med | `stormgen/compiler.py:35-40, 59, 71-77`, `stormgen/__init__.py:135` [R/U] | `StormExpression` validated with `parseEval` without checking full consumption; prop keys and edge verbs interpolated unvalidated — a crafted heading can close the edit bracket. Docs declare input trusted, so hardening. | Require `eoff == len(text.rstrip())`; regex-validate prop keys and edge verbs. |
| Med | `scripts/code_tags.py:27-34` [R, executed] | `io.StringIO(initial)` starts at position 0, so prints overwrite the filename header. | Empty `StringIO()`, write header first. |
| Low | `scripts/code_tags.py:93, 69-75` | `"doc" in dpath` substring test on absolute path; `UnicodeDecodeError` aborts the walk. | Compare path components relative to root; catch decode errors. |
| Low | `testing/__init__.py:187-191` | `pytest.fail` after `yield` shows as teardown ERROR. | Use a `pytest_runtest_makereport`/`runtest_call` hookwrapper. |
| Low | `testing/__init__.py:155-185` [U] | Deprecations from session/module fixtures count as "outside a test"; marker can't suppress. | Attribute by fixture scope or document. |
| Low | `testing/__init__.py:117-120` | Outside-test deprecations only fail when `exitstatus == 0`; bad ini value raises late. | Handle other statuses; validate in `pytest_configure`. |
| Low | `testing/__init__.py:42, 170, 180` [U] | Depends on Synapse 2.x internals (`Snap.warn`, `deprecated.cache_clear`). | Guard with `getattr`; pin an upper bound. |
| Low | `testing/checks.py:119-124` [U] | `stormLint` assumes JSON-lines output; `read_text()` without encoding. | Handle array output; `encoding="utf-8"`. |
| Low | `scripts/changever.py:16-30` | Regex only matches double quotes and silently no-ops; unescaped replacement; truncates `pyproject.toml` before dumping. | Fail if no substitution; write to temp and replace. |
| Low | `scripts/pkgs/record_circl.py` (`record()`) | Existing cassette deleted before recording; a 401 is saved as the new cassette. | Record to a temp path; replace on success. |
| Low | `stix/__init__.py:40-52, 94-106, 75, 112` | `default=True` ignores explicit `storm_path`; malformed map raises bare `KeyError`; `open()` without encoding; `save()` not atomic. | Default `default` from `storm_path`; wrap in `BundleConfLoadStormError`; atomic write. |
| Low | `stormgen/compiler.py:74-76` [U] | `primary != "*"` branch is dead. | Remove or compare the raw text. |
| Low | `stormgen/__init__.py:424` | `s_datamodel.Model()` built per tag interval. | Hoist out of the loop. |
| Low | `import.py:255-256` | `--csv-header` drops the first line of `.txt`/JSON-lines; `readline()` breaks on multi-line headers; `txt_genr` strips significant whitespace. | Apply header skip to CSV only, via the csv reader. |

---

## 4. Storm packages (`src/pkgs`)

### High / medium

| Where | Defect | Fix |
|---|---|---|
| `ipinfo/storm/commands/slib.ipinfo.storm:23-37` [R] | Uses `$node.value()` (integer for `inet:ipv4`); unsupported forms still call `doQuery('')`; warning goes to server log. | `$node.repr()`; skip unsupported forms; `$lib.warn`. |
| `stix/storm/commands/slib.stix.ingest.storm:16-34` [R/U] | First `if` references `$node`, so `--url`/`--obj` do nothing with no inbound nodes and "No bundle found!" is raised. `($bundleObj != {})` may parse `{}` as a subquery. | Resolve `--url`/`--obj` in `init`; compare against `({})`. |
| pdns/pssl/dnsstorm/ipinfo lookup commands [R/U] | `--query` with inbound nodes sends one identical request per node. | Copy the ipapi pattern: filter inbound nodes, run the query in `fini`. |
| `pdns/.../slib.pdns.privsep.storm:79`, `pssl/.../slib.pssl.privsep.storm:41,53` [R] | `$valu` / `$endpoint` interpolated unencoded into credentialed asroot URLs; any user perm holder can reach arbitrary paths on www.circl.lu. | Trycast `valu` (fqdn/ipv4/ipv6/cidr/sha1) inside privsep; whitelist endpoints; `allow_redirects=(false)`. |
| `pdns.yaml:120`, `pssl.yaml:113`, `ipapi.yaml:114,139` [R] | Secrets are positional command args, so they land in Storm query logs; pdns/pssl store them in `$lib.globals`. | Document passing via `$var` opts; move pdns/pssl to vaults like ipapi. |
| `report-ingest/.../slib.report.ingest.lib.storm:24-30, 42` [C shape, U semantics] | `catch Error as err` matches only an error named `Error`, so the Axon fallback is dead; `$respBody.decode()` raises on non-UTF8 after the node exists. | `catch *`; guard decode. Add success/`--scrape`/`--refs` tests. |
| `dnsstorm/.../slib.dns.request.lib.storm:21-35, 83-86` [R] | Errors go to the server log; `--type` is case-sensitive; missing `Answer` returns null [U]; `$resp.json()` unguarded. | `$lib.warn`; upper-case type; return `([])`; try/catch. |
| `ipinfo.yaml`, `slib.ipinfo.storm:8`, `slib.ipinfo.lib.storm:18` [R/U] | No perms/privsep, so non-admins may not read a global token; `$lib.raise` called with one argument; errors logged server-side. | Add perms and an asroot module; `$lib.raise(Name, mesg)`; `$lib.warn`. |
| `stix/.../slib.stix.lib.storm:23-28, 11`, README:5, `slib.stix.admin.storm` [R] | README claims relationship resolution; code only loads node data and discards it. Empty registered module. Unguarded `$lib.json.load`. | Implement or correct the README; drop the empty module; try/catch. |

### Low

| Where | Defect | Fix |
|---|---|---|
| `ipapi/.../slib.ipapi.privsep.storm:255-278` | `queryBatch` doesn't validate entries as IPs; `""` reveals the Cortex egress IP. | Trycast each entry. |
| `slib.ipapi.privsep.storm:189, 197-205, 174` | Keyed 429 retries with no wait and writes the shared free-tier limit; `$` accepts trailing newline. | Back off; scope the limit by key; `\z`. |
| `slib.ipapi.privsep.storm:113` [U] | Key placed in URL unencoded; scrub misses percent-encoded form. | URL-encode; scrub both forms. |
| `slib.ipapi.lib.storm:186-193` | Tags only added, never removed or timestamped. | Remove stale tags; add intervals. |
| `ipapi/.../slib.ipapi.admin.{settag,enabletag,disabletag}.storm` | Body outside `init`; runs per inbound node. | Wrap in `init`. |
| `pdns/.../slib.pdns.lib.storm:56` | Missing `time_first`/`time_last` makes `fromunix(null)` raise and abort. | Null-check; use `?=`. |
| `slib.pdns.lib.storm:57`, `slib.pssl.lib.storm:37,49`, ipapi | `<(seen)+ { meta:source=... }` adds no edge in views that can't see the source node. | Create the source with `[ meta:source=... ]` inline. |
| `pssl/.../slib.pssl.privsep.storm:60`, `slib.pssl.lib.storm:191` | Unguarded `decode()` on 400; `--fetch` on a large CIDR is uncapped. | Guard; add a cap/throttle. |
| `slib.pssl.lib.storm:68` [U] | Possible null deref when a subject entry is missing. | Null-check. |
| pdns/pssl `lib.admin.storm:8` | Null user/password accepted; `:` in username breaks Basic auth; two non-atomic `globals.set`. | Validate; store one dict. |
| `lookup-storm/.../slib.lookup.lib.storm:58-71` | `inet:ipv4?=<cidr>` lifts the whole range and returns an arbitrary first IP; comment says `inet:urlfile`. | Handle CIDR explicitly; fix comment. |
| Docs | No `doc/pkgs/pdns.md` or `pssl.md`; `doc/pkgs/ipinfo.md` differs from its README; pssl README says "plain text" vs text/html; `dnsstorm.yaml:58` names the wrong file; five packages define no perms; dead TODO and unused `$mime`/`$answers`. | Regenerate docs; add perms. |

---

## 5. X.509 parser (`slib.utils.x509.storm`), beyond item 7

| Sev | Lines | Defect | Fix |
|---|---|---|---|
| Med [U] | 1627-1636, 1661-1673 | Any CN without `@` is tried as `inet:ipv4`; numeric CNs may become IPv4 identities. | Require a dotted-quad regex before casting. |
| Med [U] | 1661 | `for $valu in $cns` when `$cns` is null (SAN-only certs; README and pssl pass `$cert.subject.attrs.cn`). | Default `$cns`/`$sans` to `([])`. |
| Med/Low [U] | 569-576 | Time fast path checks only length and trailing `Z` before `trycast(time)`. | Regex `^[0-9]{12}Z$` / `^[0-9]{14}Z$` first. |
| Low | 589, 613-617 | GeneralizedTime fraction without seconds treated as fraction of a second. | Scale by the smallest unit present. |
| Low | 581, 589, 623 | UTC offset not range-checked (`+9999` accepted). | Validate HH ≤ 23, MM ≤ 59. |
| Low | 109 | `1.3.6.1.5.5.7.8.4` labelled `permanentIdentifier`; it is `hardwareModuleName` (`.8.3` is permanentIdentifier). | Fix the table. |
| Low | 433-472, 708-736 | OID/name caches keyed on "warnings length unchanged" can cache a warned entry as clean. | Track a local warned flag. |
| Low | 1271-1287, 1426-1432 | `ca=false` etc. set before parsing; a malformed extension leaves partial state. | Build locally, assign on success. |
| Low | 812-830 | 8/32-byte iPAddress in a SAN rendered as CIDR. | Flag from `_subtrees` only. |
| Low | 855-857, 1362, 1219-1220, 1350 | Missing shape checks (constructed strings, policyMappings tag, class check order). | Add `expect` checks. |
| Low | 1586-1610 | Fingerprints cover the top-level TLV only; differ from the input hash with trailing bytes. | Document, or hash the input. |
| Low [U] | 1456 | Lenient base64 may drop junk silently. | Validate the alphabet first. |

Test gaps: no cases for `00ff80..` serials, CN-less identities, numeric CNs, malformed fast-path times, or fractional GeneralizedTime without seconds.

---

## 6. CI, release and packaging

| Sev | Where | Defect | Fix |
|---|---|---|---|
| Med | `.github/workflows/release.yml:5-8, 66-72` | Any `v*` tag publishes to PyPI: no ancestry check, no tests, long-lived token, `--skip-existing` hides re-tags. | `git merge-base --is-ancestor` against `main`; run tests; trusted publishing (OIDC) with a protected environment. |
| Med | all workflows; `release.yml:75` | Actions pinned by tag, including third-party `softprops/action-gh-release` in the job holding publish secrets. | Pin to SHAs; split publishing into a minimal job. |
| Med | `prepare-release.yml:66-90` | `RELEASE_TOKEN` persisted in `.git/config` while unpinned deps (`Pipfile` `*`, no lockfile) install and tests run. | `persist-credentials: false`; inject the token only for the push; commit a lockfile. |
| Low | `prepare-release.yml:54` | `${{ github.ref_name }}` interpolated into `run:`. | Pass via `env:`. |
| Low | `build.yml`, `tests.yml`, `pages.yml:9-12` | No `permissions:` block; pages perms granted workflow-wide. | `permissions: contents: read`; scope per job. |
| Low | `release.yml:62` | `|| true` hides changelog failure; PyPI upload precedes release creation. | Fail loudly; reorder. |
| Low | `pyproject.toml:16`, `Pipfile:7`, `Makefile:77`, `utils.yaml:5` | Synapse floors disagree (2.225 / 2.256 / 2.207); CI tests only latest; `aiohttp` and `yaml` are undeclared direct imports. | Pick one floor and test it in CI; declare the deps. |
| Low | `Makefile:61-69` | `release` runs `change-version` before `clean` (`git rm -f`), no tests, `changelog.py` under system Python. | Reorder; add tests; use the project env. |

---

## 7. Test coverage gaps

- No tests: `stormlibpp.import`, `tmpcortex`, `tpath_proxy_contextmanager`, `exportStorm`, `addFeedData`, token auth, `get_cortex_obj`, `output.py`, everything in `scripts/`.
- ipinfo tests only cover ingest with canned dicts; dnsstorm cassette uses only palindromic IPs.
- stix and report-ingest tests cover error paths only.
- No test for `--query` combined with inbound nodes in any lookup command.

## 8. Checked and found sound

- x509 DER core: length parsing, OID decoding, UTCTime pivot, key-usage bit order, loop bounds.
- ipapi privsep: path whitelisting, key never returned, key scrubbing, vault scoping.
- pdns/pssl permission wiring; pdns pagination (cursor-repeat guard, max pages).
- YAML command arguments match `$cmdopts` use in every command.
