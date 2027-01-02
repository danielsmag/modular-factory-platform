# Access from other machines

After an install the page answers only on the machine it runs on, over plain http. To open it to a team, give it a name and serve it over https.

## With the built-in https

You need a name that leads to this machine in your DNS, and ports 80 and 443 free. In the home's `.env`:

```bash
MFACTORY_DOMAIN=mfactory.example.com
COMPOSE_PROFILES=https
```

Then run `docker compose up -d`. It starts one more service, `mfactory-https` ([Caddy](https://caddyserver.com)), which serves `https://mfactory.example.com` and sends http on to https.

`MFACTORY_TLS` in `.env` chooses the certificate:

| `MFACTORY_TLS` | Certificate |
| --- | --- |
| `internal`, or not set | Caddy makes one. Browsers warn until they trust its root certificate |
| `"/certs/tls.crt /certs/tls.key"` | your company's. Set `MFACTORY_CERTS` to the folder on this machine that holds the two files, outside the home |
| `you@example.com` | from Let's Encrypt. The name must lead to this machine from the internet, with ports 80 and 443 open |

With your own files:

```bash
MFACTORY_TLS="/certs/tls.crt /certs/tls.key"
MFACTORY_CERTS=/etc/mfactory/certs
```

`tls.crt` holds the whole chain, your certificate first. After you renew the files, run `docker compose restart mfactory-https`.

With `internal`, copy the root certificate out and add it to what each machine trusts:

```bash
docker compose cp mfactory-https:/data/caddy/pki/authorities/local/root.crt .
```

## With a proxy of your own

Set only `MFACTORY_DOMAIN`, and leave `COMPOSE_PROFILES` out. The proxy must pass on the name and say that the browser used https. For nginx on the same machine:

```nginx
location / {
    proxy_pass http://127.0.0.1:4747;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

Without `X-Forwarded-Proto` sign-in works, but its cookie is not marked `Secure`.

When the proxy is on another machine, set `MFACTORY_BIND` to this machine's address on the network they share.

::: warning Plain http
`MFACTORY_BIND` opens the port without encryption: passwords and API tokens can be read on the way. Let only the proxy reach that port, and do not give people its address.
:::

## Then

- Keep sign-in on. `[auth] login = false` in `platform.toml` lets in everyone who can reach the page.
- Set `public_url = "https://mfactory.example.com"` under `[issues]` in `platform.toml`, so that comments on issues link to the page.
- Give people `https://mfactory.example.com/mcp` for the MCP tools, and `MFACTORY_API_URL=https://mfactory.example.com` for `mfactory-cli`.
- With an `internal` certificate those tools need its root certificate too: `SSL_CERT_FILE=root.crt` for `mfactory-cli`, `NODE_EXTRA_CA_CERTS=root.crt` for Claude Code.

## When it does not work

| What you see | Why |
| --- | --- |
| `Invalid host header` | the name in the address is not `MFACTORY_DOMAIN`, or `docker compose up -d` has not run since you set it |
| a certificate warning | the certificate is `internal`, or does not name `MFACTORY_DOMAIN` |
| nothing answers | `docker compose ps mfactory-https`, then `docker compose logs mfactory-https` |

## Next

- [Backup and restore](/operations/backup)
- [People, teams, desks](/guides/people-teams-desks)
- [Environment variables](/reference/environment)
