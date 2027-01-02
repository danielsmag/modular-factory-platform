# 0034: The sandbox reaches only the hosts a home allows

- Status: accepted, 2027-01-02
- Builds on [0005](0005-executors.md), and replaces its consequence that the sandbox's network is open.

## Context

The sandbox runs code from pull requests and commands that an agent chose. It holds no secret of the platform's, but it
holds the repository's code, and its network was open. A malicious dependency, or an agent misled by text in an issue,
could send a private repository anywhere. Builds still need to install packages.

## Decision

1. **The sandbox's network has no way out.** It is an `internal` network in the compose file, so a command that ignores
   the proxy settings reaches nothing.
2. **A new service, `mfactory-egress`, is the way out.** It is an HTTPS proxy on the sandbox's network and on one of its
   own. It is in `packages/sandbox`, uses the standard library only, and runs in the platform's image, which a home does
   not replace to add build tools. It gets no secret, no home folder and no database.
3. **It allows a list of hosts.** PyPI's and npm's registries always, and what `MFACTORY_SANDBOX_EXTRA_HOSTS` in `.env`
   adds: `example.com`, `*.example.com`, or `*` for every public host. The list is not in `platform.toml`, since the
   service would need the home folder, where `.env` is, to read it.
4. **Port 443 and public addresses only.** The proxy resolves the name and connects to the address it checked, so a
   listed name cannot lead to the host's network or a cloud's metadata service.
5. **GitHub is not on the list.** The worker brings the code, and anyone can push to a repository of their own there.
6. **Commands are told of the proxy by their environment** (`HTTPS_PROXY` and the like), set from
   `MFACTORY_SANDBOX_PROXY`. Without it, as in the tests, nothing changes.

## Consequences

- A build that downloads from another host fails until the host is added: GitHub releases, `git+https` dependencies,
  browsers for tests, Go or Rust packages. The proxy's answer and its log name the host and the setting.
- Plain `http`, `ssh` and tools that ignore proxy settings do not work from the sandbox. A registry on a private address
  cannot be reached.
- It narrows the way out and does not close it. The proxy does not open the encryption: code can still publish to an
  allowed registry with a key it brought, or reach another site served by the same CDN as an allowed host.
- On Linux, a container can still reach what the Docker host serves on all its addresses, as before.
- A home has one list for all its projects.

## Alternatives

- **Squid or another proxy's image.** Proven, and one more image to pin and configure for the little that is needed.
- **Firewall rules in the sandbox.** They need `NET_ADMIN` there, and go by address, which a CDN's hosts share.
- **No network at all.** Safest, and most builds could not install their dependencies.
