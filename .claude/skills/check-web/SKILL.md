---
name: check-web
description: See a change to the web page of modular-factory-platform working, in headless Chrome against a scratch API and database on spare ports. Use after any change in web/, before saying it is done, or when the user asks for a screenshot of a view.
---

# Check the web page

There are no frontend tests, so look at the page. Everything here runs on spare ports with a throwaway database. Never
use the user's own home or database, and stop only what you started.

## 1. Build

```bash
(cd web && npm run build)
```

## 2. Start a scratch platform

Run this in one shell from the repository root. Set `S` to an empty scratch folder outside the repository.

```bash
S=<scratch>/check-web; mkdir -p "$S/home"
docker run -d --rm --name mfactory-check-web -e POSTGRES_PASSWORD=check -p 127.0.0.1:5439:5432 postgres:19
until docker exec mfactory-check-web pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; do sleep 1; done

export MFACTORY_HOME="$S/home" MFACTORY_API_PORT=4749
export MFACTORY_DATABASE_URL=postgresql://postgres:check@127.0.0.1:5439/postgres
export MFACTORY_FERNET_KEY="$(openssl rand -base64 32 | tr '+/' '-_')"
.venv/bin/mfactory-init
sed -i.bak 's/^# login = true .*/login = false/' "$S/home/platform.toml"   # no sign-in page in the way

.venv/bin/mfactory-api > "$S/api.log" 2>&1 & echo $! > "$S/api.pid"
(cd web && API_URL=http://127.0.0.1:4749 exec node_modules/.bin/vite --port 5179 --strictPort) > "$S/vite.log" 2>&1 &
echo $! > "$S/vite.pid"
for i in $(seq 30); do curl -sf http://127.0.0.1:5179/api/v1/health && break; sleep 1; done
```

If a port is taken, pick another: the program on it is not yours. If Vite says another server is running, add
`--bypass-lock`. For a change to sign-in, leave `login` on and set `MFACTORY_ADMIN_PASSWORD` before `mfactory-init`.

The home starts empty. Create what the view needs through the API (`packages/api/README.md`; a write needs the header
`X-Requested-By: mfactory`).

## 3. Look

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu --hide-scrollbars \
  --user-data-dir="$S/chrome" --window-size=1440,900 --virtual-time-budget=8000 \
  --screenshot="$S/jobs.png" "http://127.0.0.1:5179/#/jobs"
```

That is the path on macOS; elsewhere it is `google-chrome` or `chromium`. Open the PNG and read it. Check the view you
changed, its empty state, and a narrow window. An error about `CVDisplayLink` means nothing.

A screenshot cannot hover, click or type. For those, start Chrome with `--remote-debugging-port` and drive it from a
short Node script over its WebSocket (`Page.navigate`, `Runtime.evaluate`, `Input.dispatchMouseEvent`,
`Page.captureScreenshot`). Node needs no package for it. Collect `Runtime.exceptionThrown`, so that a broken view is
not silent.

## 4. Stop

```bash
kill "$(cat "$S/api.pid")" "$(cat "$S/vite.pid")"
docker stop mfactory-check-web
```

Say which views you looked at, and what you did not check.
