# Circl Passive DNS

An interface to the passive DNS data published by [circl.lu](https://www.circl.lu/services/passive-dns/).

`slib.pdns` is a Synapse Rapid Power-Up that looks up FQDNs and IPs in CIRCL Passive DNS and models the DNS records CIRCL has seen.

Each record becomes an `inet:dns:a`, `inet:dns:aaaa`, `inet:dns:cname`, `inet:dns:mx`, `inet:dns:ns`, `inet:dns:txt` or `inet:dns:soa` node. Its `.seen` is CIRCL's first and last seen times (when the record has both). Its `slib:pdns` node data holds CIRCL's `count`, `time_first` and `time_last` for each CIRCL record, keyed by the record's raw `<rdata> <rrname>`. Records that only differ by case are one node, so each one is kept. The node has a `seen` edge from the `circl.lu passive dns` `meta:source`, which is made in the view of the lookup if it isn't there. Other rrtypes are skipped with a warning. Records whose name isn't a valid `inet:fqdn`, ex. a wildcard like `*.example.com`, are skipped.

CIRCL Passive DNS needs an account. CIRCL gives access to trusted partners. Request it from CIRCL's [contact page](https://www.circl.lu/contact/) and say who you are and what you'll use the data for. The API uses HTTP Basic auth. An admin saves the credentials once with `slib.pdns.admin.key`, and every user's lookups use them. Users can't read the credentials, see [Credentials](#credentials).

Requires Synapse 2.207.0 or newer.

## Examples
```
// Save the CIRCL Passive DNS credentials (admin only), passed as Storm variables.
slib.pdns.admin.key $user $passwd

// Look up the passive DNS records of some inet:fqdn nodes.
inet:fqdn=circl.lu | slib.pdns.lookup

// Look up a value without any inbound nodes, and yield the DNS records.
slib.pdns.lookup --query 185.194.93.14 --yield

// Only look up NS records, and skip CIRCL's active resolver.
inet:fqdn=circl.lu | slib.pdns.lookup --rrtype NS --no-active
```

## Credentials

`slib.pdns.admin.key` stores the username and password together, as the secrets of one global scoped Synapse vault named `slib.pdns:global` (type `pdns`). Only `slib.pdns`'s privileged module reads it. Users with `slib.pdns.user` can make lookups with the credentials, but can't read them, and neither can anything else that isn't a Cortex admin. The username and the password are both required, and the username can't have a `:` in it (HTTP Basic auth ends the username at the first `:`). Run `slib.pdns.admin.key` with no arguments to see if credentials are set, and with `--clear` to remove them.

Storm queries are logged, so a password typed into a query ends up in the Cortex's query log (and the shell history). Pass the credentials as Storm variables instead. Only the variable names are in the query text:

```
// With Storm opts of {"vars": {"user": "myuser", "passwd": "mypassword"}}
slib.pdns.admin.key $user $passwd
```

Ex. `await core.callStorm("slib.pdns.admin.key $user $passwd", opts={"vars": {"user": user, "passwd": passwd}})` over Telepath, or `python -m synapse.tools.storm <cortex url> --optsfile opts.yaml` with a `vars:` key in the file.

### Upgrading from 0.1.0

`slib.pdns` 0.1.0 kept the credentials in two `$lib.globals` keys (`slib:pdns:auth:user` and `slib:pdns:auth:passwd`). When 0.2.0 or newer loads, it moves them into the vault and deletes the two globals, so there is nothing to do by hand. The globals are only deleted after the vault has the credentials. If the vault already has credentials, those are kept and the old globals are just deleted. Old credentials that could never have worked (one of the two is missing, or the username has a `:`) aren't moved. They're deleted, and a warning in the Cortex log says to set them again with `slib.pdns.admin.key`.

## Commands

- `slib.pdns.lookup` - Look up `inet:fqdn`, `inet:ipv4` and `inet:ipv6` nodes, or a `--query` string (an FQDN or an IP address). `--query` ignores the inbound nodes: they're dropped, and one lookup is made. Options: `--rrtype`, `--no-active`, `--page-size`, `--max-pages` (default 10), `--yield` (yields the `inet:dns:*` nodes).
- `slib.pdns.admin.key` - Save (`<username> <password>`) or remove (`--clear`) the CIRCL credentials, or say whether they're set (no arguments).

## Perms

- `slib.pdns.user` - Run `slib.pdns.lookup`. Users also need perms to make the nodes it models.
- `slib.pdns.admin` - Run `slib.pdns.admin.key`.

## API Notes

- CIRCL doesn't support CIDR block queries. Only an FQDN or an IP address is sent to CIRCL, anything else is an error (as is a response that redirects somewhere else).
- CIRCL's active resolver is on by default. `--no-active` sends `dribble-disable-active-query`.
- CIRCL returns at most 1000 records of one rrtype. When it caps a result, the `X-Dribble-Errors` response header has a `maxset` error. Use pages (`dribble-paginate-count`, then the `X-Dribble-Cursor` of each response) to get all of the records.
- In CIRCL's responses, `rrname` is the record's value and `rdata` is the name that owns the record. The COF spec has these the other way round. Ex. `{"rrtype": "A", "rrname": "185.194.93.14", "rdata": "circl.lu"}` is `circl.lu A 185.194.93.14`.
- Storm code can call `$lib.import(slib.pdns.lib).request(<valu>)` for CIRCL's raw records, or `.lookup(<valu>)` to model them.
- Real responses for the tests are in `tests/pkgs/pdns/cassettes/`. Re-record them with `scripts/pkgs/record_circl.py`.
