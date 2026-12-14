# dnsstorm
A Synapse Rapid Power-Up that brings DNS over HTTPS capabilities to a Cortex using Cloudflare.

Adds a `dns.request` Storm command to a Cortex that takes inbound `inet:fqdn`, `inet:ipv4` or `inet:ipv6` nodes and yields `inet:dns:answer` nodes. Querying by string value is also supported instead of using existing nodes: `--query` ignores the inbound nodes (they're dropped) and makes one request.

The following DNS request types are supported:
```
A
AAAA
CNAME
MX
NS
PTR
TXT
```

The type's case doesn't matter (`--type ptr` is `--type PTR`). Other types aren't supported, and warn without making a request.

A `PTR` query for an IP address (a node or a `--query` string) asks for the IP's reverse name, ex. `4.4.8.8.in-addr.arpa` for `8.8.4.4`, and the `inet:dns:rev` (or `inet:dns:rev6`) made from the answer is for that IP. A `--query` string that is already an `in-addr.arpa` or `ip6.arpa` name is sent as is.

## Examples
```
// Lift some inet:fqdn nodes and query their AAAA records
inet:fqdn | limit 5 | dns.request --type AAAA

// Make a DNS query using string input and then pivot to the inet:ipv4
// nodes corresponding to the DNS A records in the query's response
dns.request --query google.com | :a -> inet:dns:a :ipv4 -> inet:ipv4

// Lift an inet:ipv4 and make a reverse DNS query
inet:ipv4=1.1.1.1 | dns.request --type PTR

// Make a reverse DNS query using string input
dns.request --query 8.8.4.4 --type PTR
```
