# ipinfo

A Synapse Rapid Power-Up that enriches IPs from ipinfo.io

Since this uses only the Lite API, this is basically nothing but a glorified ASN enricher. There's no lat/long in this API so we can't even add `geo:nloc`s.

Takes `inet:ipv4` and `inet:ipv6` nodes, or one IP address string with `--query`. `--query` ignores the inbound nodes: they're dropped, and one request is made. Nodes of other forms are passed through with a warning, and nothing is sent to ipinfo.io for them (or for a `--query` string that isn't an IP address).

Requires an ipinfo.io token set as either a user var or a global var (`slib:ipinfo:token`). A user's own token is used if they've set one, otherwise the global token is. The request with the global token is made by a privileged module, so users don't need to be able to read it.

```
// Set the global token (admin only), with Storm opts of {"vars": {"token": "..."}}
// so the token isn't in the (logged) query text.
$lib.globals.set("slib:ipinfo:token", $token)

// Or set your own token.
$lib.user.vars.set("slib:ipinfo:token", $token)
```

## Perms

- `slib.ipinfo.user` - Run `slib.ipinfo` and import `slib.ipinfo.lib`. New in 0.2.0: grant it to the users (or a role) that use the package. Users also need perms to make the nodes it models.

Requires the `slib.utils` package (StormLib++'s `utils` package) to be loaded, and Synapse 2.207.0 or newer.

## Examples
```
// Lift some inet:ipv4 nodes and query ipinfo.io for information.
inet:ipv4 | limit 5 | slib.ipinfo

// Use a string argument to query for a specific IP address.
slib.ipinfo --query 8.8.8.8
```
