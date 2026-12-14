# Circl Passive SSL

An interface to the passive SSL data published by [circl.lu](https://www.circl.lu/services/passive-ssl/).

`slib.pssl` is a Synapse Rapid Power-Up that looks up IPs, CIDR blocks and certificates in CIRCL Passive SSL. CIRCL Passive SSL is a history of the X.509 certificates seen on IP addresses.

CIRCL Passive SSL needs an account. CIRCL gives access to partners, including security researchers and incident analysts. Request it from CIRCL's [contact page](https://www.circl.lu/contact/). The API uses HTTP Basic auth. An admin saves the credentials once with `slib.pssl.admin.key`, and every user's lookups use them. Users can't read the credentials, see [Credentials](#credentials).

Requires Synapse 2.207.0 or newer.

Each IP a certificate was seen on becomes an `inet:tls:servercert` from a `tcp://<ip>` `inet:server` to a `crypto:x509:cert`. CIRCL doesn't say which port, so the server has none. Certificates are deduplicated by `:sha1`. Until a certificate is fetched, its `:subject` is CIRCL's subject string. `--fetch` downloads each certificate and parses it with `slib.utils.x509`. That sets the fingerprints, serial, RFC 4514 subject and issuer, validity dates, signature, SANs, CRLs, `identities:*` and `rsa:key`, and sets `.seen` from the ICSI SSL Notary's first and last seen dates when CIRCL has them. Every node has a `seen` edge from the `circl.lu passive ssl` `meta:source`, which is made in the view of the lookup if it isn't there.

Requires the `slib.utils` package (StormLib++'s `utils` package) to be loaded. `slib.pssl` uses its X.509 parser.

## Examples
```
// Save the CIRCL Passive SSL credentials (admin only), passed as Storm variables.
slib.pssl.admin.key $user $passwd

// Look up the certificates seen on some IPs.
inet:ipv4=172.228.24.7 | slib.pssl.lookup

// Look up a CIDR block, and fetch every certificate seen in it.
slib.pssl.lookup --query 172.228.24.0/28 --fetch --yield

// Look up the IPs a certificate was seen on.
crypto:x509:cert:sha1=c46fed822dadac3f31f9bb4d1a78a1d9eae4567b | slib.pssl.lookup
```

## Credentials

`slib.pssl.admin.key` stores the username and password together, as the secrets of one global scoped Synapse vault named `slib.pssl:global` (type `pssl`). Only `slib.pssl`'s privileged module reads it. Users with `slib.pssl.user` can make lookups with the credentials, but can't read them, and neither can anything else that isn't a Cortex admin. The username and the password are both required, and the username can't have a `:` in it (HTTP Basic auth ends the username at the first `:`). Run `slib.pssl.admin.key` with no arguments to see if credentials are set, and with `--clear` to remove them.

Storm queries are logged, so a password typed into a query ends up in the Cortex's query log (and the shell history). Pass the credentials as Storm variables instead. Only the variable names are in the query text:

```
// With Storm opts of {"vars": {"user": "myuser", "passwd": "mypassword"}}
slib.pssl.admin.key $user $passwd
```

Ex. `await core.callStorm("slib.pssl.admin.key $user $passwd", opts={"vars": {"user": user, "passwd": passwd}})` over Telepath, or `python -m synapse.tools.storm <cortex url> --optsfile opts.yaml` with a `vars:` key in the file.

### Upgrading from 0.1.0

`slib.pssl` 0.1.0 kept the credentials in two `$lib.globals` keys (`slib:pssl:auth:user` and `slib:pssl:auth:passwd`). When 0.2.0 or newer loads, it moves them into the vault and deletes the two globals, so there is nothing to do by hand. The globals are only deleted after the vault has the credentials. If the vault already has credentials, those are kept and the old globals are just deleted. Old credentials that could never have worked (one of the two is missing, or the username has a `:`) aren't moved. They're deleted, and a warning in the Cortex log says to set them again with `slib.pssl.admin.key`.

## Commands

- `slib.pssl.lookup` - Look up `inet:ipv4`, `inet:cidr4`, `crypto:x509:cert` (by `:sha1`) and `hash:sha1` nodes, or a `--query` string (an IPv4 address, an IPv4 CIDR block or a certificate SHA1). `--query` ignores the inbound nodes: they're dropped, and one lookup is made. Options: `--fetch`, `--max-fetch` (the most certificates one lookup fetches, default 500, 0 for no limit), `--yield` (yields the `inet:tls:servercert` nodes, and the `crypto:x509:cert` nodes it fetched).
- `slib.pssl.admin.key` - Save (`<username> <password>`) or remove (`--clear`) the CIRCL credentials, or say whether they're set (no arguments).

## Perms

- `slib.pssl.user` - Run `slib.pssl.lookup`. Users also need perms to make the nodes it models.
- `slib.pssl.admin` - Run `slib.pssl.admin.key`.

## API Notes

The API has three endpoints under `https://www.circl.lu/v2pssl/`:

- `query/<ip or cidr>` - The certificates (SHA1s and subjects) seen on each IP. It supports IPv4 only, in blocks from /23 to /32. A CIDR block is sent as its network address, ex. `172.228.24.7/28` is sent as `172.228.24.0/28`. An IP with no certificates isn't in the result, so a lookup that finds nothing returns `{}`.
- `cquery/<sha1>` - The IPs a certificate was seen on. An unknown SHA1 returns `"hits": 0`.
- `cfetch/<sha1>` - The certificate's PEM, CIRCL's parsed info, and ICSI Notary first and last seen times.

Fetching a certificate is one request, and parsing it takes about 100 ms. A `--fetch` of a large CIDR block can take a while, so one lookup fetches at most `--max-fetch` certificates (500 by default) and warns when it stops there.

Storm code can call `$lib.import(slib.pssl.lib)`'s `query()`, `cquery()` and `cfetch()` for CIRCL's raw results, or `lookup(<valu>, fetch=$lib.true)` to model them.

Only an IPv4 address or CIDR block is sent to `query`, and only a SHA1 to `cquery` and `cfetch`. Anything else is an error, as is a response that redirects somewhere else.

CIRCL's errors are HTTP 400s with a short text message (served as `text/html`), ex. `Maximum CIDR block size reached >/23`, `IPv6 is not (yet) supported` or `Not existing certificate`.

Real responses for the tests are in `tests/pkgs/pssl/cassettes/`. Re-record them with `scripts/pkgs/record_circl.py`.
