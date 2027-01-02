# 0044: The compose file serves the page over https, when a home asks for it

- Status: accepted, 2027-01-02

## Context

The page was published on `127.0.0.1` only, and the API answered only to `127.0.0.1` and `localhost`, which the compose
file fixed. A team could not open it without an override file of its own. There was no https, and the session cookie was
never `Secure`, so opening the port would have sent passwords and API tokens in the clear.

## Decision

1. **A new home stays local.** Nothing listens beyond `127.0.0.1` until `.env` says so.
2. **`MFACTORY_DOMAIN` is the one name others open it by.** The API answers to it besides the local names, which stay:
   the image's health check uses one.
3. **https is a service in the compose file, `mfactory-https`,** off until `COMPOSE_PROFILES=https`. It is Caddy's own
   image with a five-line configuration inside the compose file, so a home still downloads one file.
4. **`MFACTORY_TLS` picks the certificate:** one Caddy makes, the company's files, or Let's Encrypt.
5. **A company's own proxy works too,** without that service. `MFACTORY_BIND` is for a proxy on another machine.
6. **The cookie is `Secure` when the request came over https,** and not by a setting, since the same platform is also
   read over http on its own machine. The API believes `X-Forwarded-Proto` from any address: a caller that makes it up
   changes only its own cookie. Nothing may be decided by the client's address, which is believed in the same way.

## Consequences

- One more image, which the project does not build. Its minor version is pinned in the compose file and has to be raised.
- It needs ports 80 and 443. Other ports take an override file or a proxy.
- A proxy that does not send `X-Forwarded-Proto` leaves the cookie without `Secure`, and nothing warns of it.
- `MFACTORY_BIND` can still open plain http to a network. The guide says what that exposes.
- The client address in the API's log can be made up by who reaches the API without `mfactory-https`.

## Alternatives

- **https in the API itself.** uvicorn can serve it, but it neither gets nor renews certificates, nor redirects http.
- **Only a guide.** Each company would write the same proxy, and the allowed name still had to become a setting.
