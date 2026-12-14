"""The progress page's local server (127.0.0.1 only) and the auto-start the `company` commands call.

Design: company/work/2026-10-08-progress-page/PLAN.md. Everything here is best effort for callers: ensure()
never raises and never blocks for more than a few seconds."""
import hmac, json, os, re, secrets, subprocess, sys, threading, time, urllib.error, urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

import compat, env as _env, progress, progress_html

PORT = progress.PORT
PAGE = "company/progress.html"
DASH = "company/dashboard.html"       # the company dashboard (lib/dashboard.py), the page the commands open
DASH_DATA = "company/dashboard.json"  # its data, polled by the open dashboard every 10 s
IDLE_SECONDS = 2 * 3600       # the server exits after this long without a request (the open pages poll every 10–30 s)
REGEN_SECONDS = 10            # a page request regenerates the file when it is older than this
OPEN_EVERY_SECONDS = 8 * 3600  # the browser opens at most once in this window
DRAIN_MAX = 1 << 20           # a refused write's unread body is read and dropped up to this many bytes (QA-BUG-01)
DRAIN_SECONDS = 2.0           # ... and for at most this long (a client that never sends what it announced)
UI_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "ui"))  # the console
APP = "/app/"
UI_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
            ".png": "image/png", ".woff2": "font/woff2", ".ico": "image/x-icon"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
P_RX = re.compile(r"^/p/([a-z0-9][a-z0-9-]{0,99})(/.*)?$")  # /p/<slug>/…: one company of the machine's list
GENERATED = ("/" + PAGE, "/" + DASH, "/" + DASH_DATA)       # the only files of a /p/ company's folder served
LIVE_RECHECK_S = 60.0
_REGEN_LOCK = threading.Lock()  # one page build at a time across companies: dashboard.seats() patches a CLI global


def _load_cfg(root):
    """company/company.yml of `root`; raises (OSError, yaml.YAMLError, ValueError) when it cannot be read."""
    import yaml
    with open(os.path.join(root, "company", "company.yml")) as f:
        cfg = yaml.safe_load(f) or {}
    if not isinstance(cfg, dict):
        raise ValueError("company/company.yml is not a mapping")
    return cfg


def _elsewhere(root, port, keep=None):
    """{"port", "pid", "url"} when another live `company serve` has `root` as its home (its serve.json pid is not
    ours and that port answers /__company for root), else None. `keep`: what was found last time; an inconclusive
    probe (a slow answer, {}) of that same port keeps it, so one slow answer never hands the company back here."""
    try:
        with open(os.path.join(root, "company", ".dispatch", "serve.json")) as f:
            info = json.load(f)
        pid, p = int(info["pid"]), int(info["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if pid == os.getpid() or p == port:
        return None
    found = probe(p)
    if found == {} and keep and keep.get("port") == p:
        return keep
    if not found or os.path.realpath(found.get("root") or "") != os.path.realpath(root):
        return None
    return {"port": p, "pid": int(found.get("pid") or pid), "url": app_url(p)}



def _file_url(path):
    """file://<path> on POSIX (as before), file:///C:/x/p.html on Windows."""
    if not compat.IS_WIN:
        return "file://" + path
    import pathlib
    return pathlib.Path(os.path.abspath(path)).as_uri()

def page_url(port=PORT):
    return f"http://127.0.0.1:{port}/{PAGE}"


def dash_url(port=PORT):
    return f"http://127.0.0.1:{port}/{DASH}"


def app_url(port=PORT, slug=None):
    """The console (ui/, served at /app/): what `/` and the auto-opened tab show; `slug`: that company's console at
    /p/<slug>/app/ of a shared server."""
    return f"http://127.0.0.1:{port}" + (f"/p/{slug}" if slug else "") + APP


def _slug(product):
    """The company's slug (state.slug), or None for no name or one that gives no slug."""
    import state
    if not product:
        return None
    try:
        return state.slug(product)
    except state.StateError:
        return None


def write_page(root, product=None, model=None):
    """Collect the model for `root` and write <main checkout>/company/progress.html. `model`: an already collected
    model (skips a second collect). Returns (model, path)."""
    model = model or progress.collect(root, product)
    path = os.path.join(model["root"], "company", "progress.html")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(progress_html.render(model))
    os.replace(tmp, path)
    try:  # the dashboard and its data, from the same model (best effort: the progress page stays the fallback)
        import dashboard
        dashboard.build(root, product, model=model)
    except (Exception, SystemExit) as e:
        sys.stderr.write(f"[company] dashboard page skipped: {e}\n")
    return model, path


def _dispatch(main):
    d = os.path.join(main, "company", ".dispatch")
    os.makedirs(d, exist_ok=True)
    return d


class _Handler(SimpleHTTPRequestHandler):
    server_version = "company-progress"
    extensions_map = dict(SimpleHTTPRequestHandler.extensions_map,
                          **{".md": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8"})

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        # index.html carries the start token: never stored on disk; every other file is re-validated
        self.send_header("Cache-Control", getattr(self, "_cache", "no-cache"))
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def do_GET(self):
        self._serve(head=False)

    def do_HEAD(self):
        self._serve(head=True)

    def _origins(self):
        port = self.server.server_address[1]
        return (f"127.0.0.1:{port}", f"localhost:{port}")

    def _host_ok(self):
        """Only our own origin: a page on another site that resolves its name to 127.0.0.1 (DNS rebinding) is refused."""
        self.server.last_request = time.time()
        if (self.headers.get("Host") or "").lower() not in self._origins():
            self.send_error(403)
            return False
        return True

    def do_POST(self):
        self._write("POST")

    def do_PUT(self):
        self._write("PUT")

    def do_DELETE(self):
        self._write("DELETE")

    def _write(self, method):
        if not self._host_ok():
            self._drain()
            return
        path = unquote(urlsplit(self.path).path)
        site, prefix, rest = self._where(path)
        if site is None:
            self._refuse(404, "not_found", "no company by that name on this machine")
            return
        if not rest.startswith("/api/"):
            self.send_error(405)
            self._drain()
            return
        self._api(method, rest, site, prefix)

    def _where(self, path):
        """(site, prefix, rest): the company a path is for. /p/<slug>/<rest> → that company (None when the machine
        lists no such company) and prefix "/p/<slug>"; any other path → the home company, prefix "", rest = path."""
        m = P_RX.match(path)
        if not m:
            return self.server.home, "", path
        try:
            site = self.server.site(m.group(1))
        except Exception as e:  # a broken machine list: no such company here, never a traceback
            print("[company serve] /p/%s: %s" % (m.group(1), e), file=sys.stderr, flush=True)
            site = None
        return site, "/p/" + m.group(1), m.group(2) or ""

    def _drain(self):
        """Read and drop what is left of a refused request's body, after its answer went out (QA-BUG-01). On
        Windows, closing a socket that still holds unread data resets the connection, and the reset can overtake the
        answer (the client sees WinError 10053 instead of the status). Bounded: at most DRAIN_MAX bytes and
        DRAIN_SECONDS; a body of unknown size (chunked, bad length) or over DRAIN_MAX is read until the client closes
        or a bound is reached. The connection closes after it (the caller's answer says `Connection: close`)."""
        self.close_connection = True
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if self.headers.get("Transfer-Encoding") or n < 0 or n > DRAIN_MAX:
            n = DRAIN_MAX
        end = time.monotonic() + DRAIN_SECONDS
        old = self.connection.gettimeout()
        try:
            while n > 0:
                left = end - time.monotonic()
                if left <= 0:
                    break
                self.connection.settimeout(left)
                chunk = self.rfile.read1(min(n, 65536))
                if not chunk:
                    break
                n -= len(chunk)
        except OSError:
            pass
        finally:
            try:
                self.connection.settimeout(old)
            except OSError:
                pass

    def _refuse(self, status, code, message):
        """Answer a refused API request with its JSON error and close, dropping its unread body (_drain)."""
        self._json(status, {"error": {"code": code, "message": message}}, close=True)
        self._drain()

    def _json(self, status, obj, close=False):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers_raw()
        self.wfile.write(body)

    def end_headers_raw(self):
        SimpleHTTPRequestHandler.end_headers(self)

    def _api(self, method, path, site, prefix=""):
        """The console API of one company (`site`; `path` without its /p/<slug> prefix): that company's token on every
        request; Origin and JSON content type on writes; body at most 64 KiB."""
        import api
        srv = self.server
        if not hmac.compare_digest((self.headers.get("X-Company-Token") or "").encode(), site.token.encode()):
            self._refuse(403, "forbidden", "missing or wrong console token")
            return
        body = b""
        if method != "GET":
            origin = (self.headers.get("Origin") or "").lower()
            if origin not in tuple("http://" + o for o in self._origins()):
                self._refuse(403, "forbidden", "cross-origin request refused")
                return
            if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                self._refuse(415, "unsupported_media_type", "send application/json")
                return
            if self.headers.get("Transfer-Encoding"):
                self._refuse(411, "length_required", "send Content-Length, not chunked")
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > api.MAX_BODY:
                self._refuse(413, "too_large", "the body is too large")
                return
            body = self.rfile.read(n) if n else b""
        if prefix:  # only a request that passed the checks above makes a /p/ company live (REVIEW 3)
            site.ensure_live(srv)
        query = dict(parse_qsl(urlsplit(self.path).query))
        p = path.rstrip("/")
        if p == "/api/consoles":
            if method != "GET":
                self._refuse(405, "method_not_allowed", f"{method} is not allowed on {path}")
                return
            try:
                out = srv.consoles(site)
            except Exception as e:
                self._json(500, {"error": {"code": "consoles_failed",
                                           "message": "the machine's company list cannot be read: %s" % e}})
                return
            self._json(200, out)
            return
        if prefix and method == "POST" and p.endswith("setup/create"):
            self._refuse(409, "refused", "a company is started from its own folder: run `company open` there")
            return
        status, obj = api.handle(site.root, site.product, srv.server_address[1], method, path, query, body)
        if not prefix and method == "POST" and status == 200 and p.endswith("setup/create"):
            # the wizard just made the company: this same server goes live now (QA-BUG-02), no restart
            import dispatch
            srv.go_live(dispatch.load_cfg(srv.root))
        if method == "GET" and status == 200 and p == "/api/meta" and isinstance(obj, dict):
            obj["console"] = {"slug": site.slug, "base": prefix, "error": site.error, "elsewhere": site.elsewhere}
        self._json(status, obj)

    def _fetch_site_ok(self):
        """False when the browser says the request comes from another site (Sec-Fetch-Site), True otherwise."""
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").lower()
        return not fetch_site or fetch_site in ("same-origin", "none")

    def _stream_token_ok(self, site, prefix):
        """The live stream's auth (EventSource cannot send headers): the HttpOnly, SameSite=Strict cookie set with
        index.html, named for this port; or the usual X-Company-Token header. A browser that says the request comes
        from another site (Sec-Fetch-Site) is refused even with a cookie."""
        if not self._fetch_site_ok():
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in tuple("http://" + o for o in self._origins()):
            return False
        want = site.token.encode()
        got = self.headers.get("X-Company-Token")
        if got is not None:
            return hmac.compare_digest(got.encode(), want)
        from http.cookies import CookieError, SimpleCookie
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie") or "")
        except CookieError:
            return False
        c = jar.get(self.server.cookie_name(prefix))
        return c is not None and hmac.compare_digest(c.value.encode(), want)

    def _stream(self, site, prefix):
        """GET /api/stream: Server-Sent Events of the recorded state (lib/stream.py). 204 (the page stops trying)
        when this server has no stream: a product without `state: v2`."""
        import stream
        if not self._stream_token_ok(site, prefix):
            self._json(403, {"error": {"code": "forbidden", "message": "missing or wrong console token"}})
            return
        if prefix:
            site.ensure_live(self.server)
        bc = site.stream
        if bc is None:
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers_raw()
            return
        query = dict(parse_qsl(urlsplit(self.path).query))
        last = stream.parse_last_id(self.headers.get("Last-Event-ID") or query.get("lastEventId"))
        stream.serve_stream(self, bc, last)

    def _app(self, site, prefix, path, head):
        """The console's static files from <kit>/ui; index.html carries the token. Two answers are not files in ui/:
        fonts.css (the Arabic @font-face rules, empty when off) and fonts/<name> (the owner's own font files, from the
        folder `company fonts arabic` set; never from the kit: lib/fonts.py)."""
        import fonts
        rel = path[len(APP):] or "index.html"
        self._cache = "no-cache"
        if rel == "fonts.css":
            data, ctype = fonts.css().encode(), UI_TYPES[".css"]
        elif rel.startswith("fonts/"):
            full = fonts.file_for(rel[len("fonts/"):])
            if not full:
                self.send_error(404)
                return
            with open(full, "rb") as f:
                data = f.read()
            ctype, self._cache = UI_TYPES[".woff2"], "private, max-age=86400"
        else:
            full = os.path.realpath(os.path.join(UI_DIR, rel))
            if not full.startswith(UI_DIR + os.sep) or not os.path.isfile(full):
                self.send_error(404)
                return
            with open(full, "rb") as f:
                data = f.read()
            if rel == "index.html":
                data = data.replace(b"{{TOKEN}}", site.token.encode()).replace(b"{{BASE}}", prefix.encode())
                self._cache = "no-store"
                cookie = self.server.cookie_header(site, prefix)
            ctype = UI_TYPES.get(os.path.splitext(full)[1], "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if rel == "index.html":
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if not head:
            self.wfile.write(data)

    def _serve(self, head):
        srv = self.server
        port = srv.server_address[1]
        if not self._host_ok():
            return
        path = unquote(urlsplit(self.path).path)
        if any(p.startswith(".") for p in path.split("/") if p):  # .env, .git, company/.dispatch, ...
            self.send_error(404)
            return
        site, prefix, rest = self._where(path)
        if prefix:
            self._serve_company(site, prefix, rest, head)
            return
        if path == "/api/stream":
            if head:
                self.send_error(405)
            else:
                self._stream(srv.home, "")
            return
        if path.startswith("/api/"):
            if head:
                self.send_error(405)
            else:
                self._api("GET", path, srv.home)
            return
        if path == APP[:-1]:
            self.send_response(302)
            self.send_header("Location", APP)
            self.end_headers()
            return
        if path.startswith(APP):
            self._app(srv.home, "", path, head)
            return
        if path == "/":
            loc = APP
            try:
                import registry
                d = registry.default()
                if d and d != srv.home.slug:
                    loc = "/p/%s%s" % (d, APP)
            except Exception:
                pass
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            return
        if path == "/__company":
            try:
                products = srv.products()
            except Exception:
                products = []
            body = json.dumps({"root": srv.root, "product": srv.product, "pid": os.getpid(), "port": port,
                               "products": products}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        if path in ("/" + PAGE, "/" + DASH, "/" + DASH_DATA):
            srv.regen(path[1:])
        if os.path.isdir(self.translate_path(self.path)):  # no directory listings
            self.send_error(404)
            return
        if head:
            super().do_HEAD()
        else:
            super().do_GET()

    def _serve_company(self, site, prefix, rest, head):
        """Everything under /p/<slug>/: that company's console, API, live stream and generated pages; nothing else
        of its folder."""
        if site is None:
            if head:
                self.send_error(404)
            else:
                self._json(404, {"error": {"code": "not_found", "message": "no company by that name on this machine"}})
            return
        if rest in ("", "/", APP[:-1]):
            self.send_response(302)
            self.send_header("Location", prefix + APP)
            self.end_headers()
            return
        if rest.startswith("/api/"):
            if head:
                self.send_error(405)
            elif rest == "/api/stream":
                self._stream(site, prefix)
            else:
                self._api("GET", rest, site, prefix)
            return
        if rest.startswith(APP):
            if rest in (APP, APP + "index.html") and self._fetch_site_ok():  # never a cross-site <img>, nor a 404
                site.ensure_live(self.server)
            self._app(site, prefix, rest, head)
            return
        if rest in GENERATED:
            site.ensure_live(self.server)
            site.regen(rest[1:])
            self._file(os.path.join(site.root, rest[1:]), head)
            return
        self.send_error(404)

    def _file(self, full, head):
        if not os.path.isfile(full):
            self.send_error(404)
            return
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(full))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if not head:
            self.wfile.write(data)


class _Site:
    """One company the server serves: the home one (the folder `company serve` started in) or one of the machine's
    list at /p/<slug>/. Its own token, background threads and page lock."""

    def __init__(self, root, product):
        self.root, self.product = root, product
        self.slug = _slug(product)
        self.token = secrets.token_urlsafe(32)  # this company's API token, new on every start (written into index.html)
        self.watcher = None     # go_live starts it for a `state: v2` product
        self.syncer = None      # and this one when it also has a data_repo remote
        self.stream = None      # and the live stream's broadcaster (lib/stream.py)
        self.dispatcher = None  # and the dispatcher (lib/dispatch.py)
        self.live = False
        self.error = None
        self.elsewhere = None
        self.checked = 0.0      # when ensure_live last checked (0: never; only checked sites are rechecked)
        self.is_home = False    # True for the server's home company (never handed over to another console)
        self._lock = threading.Lock()       # the background threads' fields and go_live
        self._live_lock = threading.Lock()  # one ensure_live at a time (REVIEW 1); stop() waits for it

    def go_live(self, cfg, srv):
        """Start what a `state: v2` product needs and is not running yet: the watcher, the syncer (with a remote),
        the live stream and the dispatcher. At server start, and again when the console's start wizard has just made
        the company (the server started with no company.yml), so a new company is live without a restart. A
        files-mode product starts no thread and is still live (its page works)."""
        cfg = cfg or {}
        with self._lock:
            if cfg.get("product"):
                self.product = cfg["product"]
                self.slug = _slug(self.product)
            if self.watcher is None:
                self.watcher = start_watcher(self.root, cfg)
            if self.syncer is None:
                self.syncer = start_syncer(self.root, cfg)
            if self.stream is None:
                self.stream = start_stream(self.root, cfg)
            if self.dispatcher is None:
                self.dispatcher = start_dispatcher(self.root, cfg, srv)
            self.live = True

    def ensure_live(self, srv, now=None):
        """Make this company live here (watcher, sync, stream, dispatcher), at most once per LIVE_RECHECK_S while it
        fails or another console runs it. A live /p/ company is rechecked as often: when another console has started
        serving it, its watcher, syncer and dispatcher stop here (the stream stays) until that one stops (REVIEW A).
        One call at a time: a second caller waits and then finds it live (REVIEW 1). Never raises: a failure is kept
        in self.error for its own page only."""
        now = time.time() if now is None else now
        if self.live and (self.is_home or now - self.checked < LIVE_RECHECK_S):
            return  # the common case, without the lock
        stop = getattr(srv, "_stop", None)
        handed = None  # the threads taken off this site for another console; stopped after _live_lock (T08 W1)
        try:
            handed = self._ensure_live_locked(srv, now, stop)
        finally:
            if handed:
                _stop_all(handed, self.slug or self.root)

    def _ensure_live_locked(self, srv, now, stop):
        """ensure_live's work under _live_lock; returns the threads to stop (after the lock) when the company was
        handed over to another console, else None."""
        with self._live_lock:
            if stop is not None and stop.is_set():
                return
            if self.live and (self.is_home or now - self.checked < LIVE_RECHECK_S):
                return
            if not self.live and self.checked and now - self.checked < LIVE_RECHECK_S:
                return
            self.checked = now
            try:
                if self.live:
                    other = _elsewhere(self.root, srv.server_address[1])
                    if other:
                        print("[company serve] %s: served by %s now; its background work stops here"
                              % (self.slug or self.root, other["url"]), file=sys.stderr, flush=True)
                        return self._quiet(other)
                    return None
                cfg = _load_cfg(self.root)
                self.elsewhere = _elsewhere(self.root, srv.server_address[1], keep=self.elsewhere)
                if self.elsewhere:
                    with self._lock:
                        if self.stream is None:
                            self.stream = start_stream(self.root, cfg)
                    return
                self.go_live(cfg, srv)
                self.elsewhere = None
                self.error = None
                import registry
                registry.mark_opened(self.slug)
            except Exception as e:
                error = "%s: %s" % (type(e).__name__, str(e).splitlines()[0] if str(e) else "")
                if error != self.error:  # once per new error, not every recheck (T08 S3)
                    print("[company serve] %s: %s" % (self.slug or self.root, error), file=sys.stderr, flush=True)
                self.error = error
            return None

    def _quiet(self, other):
        """Another console (`other`) serves this company now: take its watcher, syncer and dispatcher off this site
        (the stream stays, so its open pages keep updating) and return them; the caller stops them once _live_lock
        is released, so no request waits for a thread to stop (T08 W1). The next ensure_live after that console
        stops starts them again."""
        with self._lock:
            threads = (self.watcher, self.syncer, self.dispatcher)
            self.watcher = self.syncer = self.dispatcher = None
            self.live = False
            self.elsewhere = other
        return threads

    def regen(self, rel=PAGE):
        path = os.path.join(self.root, rel)
        import api
        with _REGEN_LOCK:
            try:
                if not os.path.exists(path) or time.time() - os.path.getmtime(path) > REGEN_SECONDS:
                    with api._LOCK:  # write_page swaps company_cli.load_yaml; so does api.yaml_cache (T08 S2)
                        write_page(self.root, self.product)
            except Exception as e:  # serve the last page rather than an error
                sys.stderr.write(f"progress: {e}\n")

    def stop(self):
        """Stop every background thread of this company; one that fails to stop never keeps the others running.
        Waits for an ensure_live in progress (at most 10 s), so none starts threads after this."""
        got = self._live_lock.acquire(timeout=10)
        try:
            _stop_all((self.watcher, self.syncer, self.stream, self.dispatcher), self.slug or self.root)
        finally:
            if got:
                self._live_lock.release()


def _stop_all(threads, name):
    for t in threads:
        if t is not None:
            try:
                t.stop()
            except Exception as e:
                print("[company serve] %s: stop %s: %s" % (name, type(t).__name__, e), file=sys.stderr, flush=True)


def _home_attr(name, settable=False):
    """The home company's field `name` under its old _Server name (callers and tests read srv.token, srv.stream…)."""
    get = lambda s: getattr(s.home, name)  # noqa: E731
    return property(get, (lambda s, v: setattr(s.home, name, v)) if settable else None)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # A console page load asks for ~20 files at once; Python's default listen backlog (5) reset some of them (18 of
    # 40 parallel requests; iso.css went missing and the star rendered black). Room for every tab's burst.
    request_queue_size = 128
    # SO_REUSEADDR on Windows lets a second server bind a port another one listens on; the port must stay one's
    allow_reuse_address = not compat.IS_WIN

    root = _home_attr("root")
    token = _home_attr("token")
    product = _home_attr("product", True)
    watcher = _home_attr("watcher", True)
    syncer = _home_attr("syncer", True)
    stream = _home_attr("stream", True)
    dispatcher = _home_attr("dispatcher", True)

    def __init__(self, root, product, port):
        self.home = _Site(root, product)  # the company of the folder this server started in: /, /app/, /api/
        self.home.is_home = True
        self.sites = {}                   # slug → _Site: the machine's other companies, made on first use at /p/<slug>/
        self._sites_lock = threading.Lock()
        self._stop = threading.Event()    # set when the server stops: the machine loop ends, no company goes live
        self.last_request = time.time()
        super().__init__(("127.0.0.1", port), partial(_Handler, directory=root))
        # cookies are not kept apart by port: two products' servers on one host must not overwrite one cookie
        self.cookie = "company_token_%d" % self.server_address[1]

    def server_bind(self):
        """Bind without HTTPServer's socket.getfqdn(): a reverse DNS lookup that hung for minutes on CI Macs, for a
        name nothing here reads."""
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def site(self, slug):
        """The company served at /p/<slug>/: the home one, or a listed one (made on first use); None when the
        machine lists no such company."""
        if slug and slug == self.home.slug:
            return self.home
        import registry
        with self._sites_lock:
            s = self.sites.get(slug)
            if s is None:
                e = registry.find(slug)
                if e is None:
                    return None
                s = self.sites[slug] = _Site(e["root"], e["name"])
            return s

    def products(self):
        """[{"slug","name","root"}]: the home company (when it has one), then every listed company, once each."""
        import registry
        out = [{"slug": self.home.slug, "name": self.home.product, "root": self.home.root}] if self.home.slug else []
        for e in registry.listed():
            if all(e["slug"] != x["slug"] for x in out):
                out.append({"slug": e["slug"], "name": e["name"], "root": e["root"]})
        return out

    def cookie_name(self, prefix=""):
        return self.cookie if not prefix else "%s_%s" % (self.cookie, prefix[len("/p/"):])

    def cookie_header(self, site=None, prefix=""):
        """The live stream's token cookie, sent with index.html: only <prefix>/api/stream reads it (decision 13)."""
        site = site or self.home
        return "%s=%s; Path=%s/api/stream; HttpOnly; SameSite=Strict" % (self.cookie_name(prefix), site.token, prefix)

    def consoles(self, site):
        """GET {prefix}/api/consoles: the companies of the header's switcher (PLAN D4, D6)."""
        import registry
        items = registry.listed()
        h = self.home
        if h.slug and all(i["slug"] != h.slug for i in items):
            items.insert(0, {"slug": h.slug, "name": h.product, "root": h.root, "error": None})
        out = []
        for i in items:
            live = h if i["slug"] == h.slug else self.sites.get(i["slug"])
            out.append({"slug": i["slug"], "name": i["name"], "url": "/p/%s%s" % (i["slug"], APP),
                        "error": (live.error if live is not None else None) or i.get("error")})
        return {"current": site.slug, "default": registry.default(), "items": out}

    def go_live(self, cfg):
        self.home.go_live(cfg, self)

    def regen(self, rel=PAGE):
        self.home.regen(rel)

    def live_sites(self):
        """The companies live in this server: the home one (when it has a company) and each opened /p/ one."""
        out = [self.home] if self.home.live and self.home.slug else []
        with self._sites_lock:
            out += [s for s in self.sites.values() if s.live]
        return out

    def all_sites(self):
        """The home company and every /p/ one made so far (a snapshot)."""
        with self._sites_lock:
            return [self.home] + list(self.sites.values())

    def wake(self):
        """Each listed company that was opened in a shared console before (registry `opened`) and whose dispatcher
        is on or paused goes live here, so its work goes on after a restart (PLAN D5, question 3)."""
        import dispatch
        import registry
        for s in self.all_sites():  # every /p/ company already checked here: live again, or handed over (REVIEW A)
            if self._stop.is_set():
                return
            if s is not self.home and s.checked:
                s.ensure_live(self)
        for e in registry.listed():
            if self._stop.is_set():
                return
            if not e.get("opened") or e.get("error") or e["slug"] == self.home.slug:
                continue
            try:
                mode = dispatch.config(_load_cfg(e["root"]))["mode"]
            except Exception:
                continue
            if mode in ("on", "pause"):
                s = self.site(e["slug"])
                if s is not None:
                    s.ensure_live(self)


def start_watcher(main, cfg):
    """For a `state: v2` product: the watcher thread (lib/watcher.py: liveness, run.lost, views, self-check), started.
    None for a legacy product (nothing new runs)."""
    import state
    if not state.enabled(cfg):
        return None
    import watcher
    return watcher.Watcher(main, cfg).start()


def start_syncer(main, cfg):
    """For a `state: v2` product with a remote (company.yml `data_repo`): the sync thread (lib/sync.py, every 60 s),
    started. None otherwise."""
    import state
    if not state.enabled(cfg) or not cfg.get("data_repo"):
        return None
    import sync
    return sync.Syncer(main, cfg).start()


def start_stream(main, cfg):
    """For a `state: v2` product: the live stream's broadcaster (lib/stream.py), started. None otherwise (then
    /api/stream answers 204 and the console keeps polling)."""
    import state
    if not state.enabled(cfg):
        return None
    import stream
    return stream.Broadcaster(state.for_root(main, cfg)).start()


def start_dispatcher(main, cfg, srv=None):
    """For a `state: v2` product: the dispatcher thread (lib/dispatch.py), started; it does nothing until the CEO
    turns it on. While it has work open or held it keeps the server from its idle stop (D11). None for a legacy
    product."""
    import state
    if not state.enabled(cfg):
        return None
    import dispatch

    def busy():
        if srv is not None:
            srv.last_request = time.time()
    return dispatch.Dispatcher(main, cfg, on_busy=busy).start()


def _machine_loop(srv, every=None):
    """One per server (PLAN D5): wake the companies opened here before, then every round the limit comeback
    (lib/comeback.py) for each live company. One company's error never stops the round for the others."""
    import comeback
    every = every or float(_env.get("COMEBACK_S") or comeback.EVERY_S)  # env: tests only
    while not srv._stop.is_set():
        try:
            srv.wake()
        except Exception as e:
            print("[company serve] wake: %s" % e, file=sys.stderr, flush=True)
        if srv._stop.wait(every):
            return
        for site in srv.live_sites():
            if srv._stop.is_set():
                return
            try:
                import api
                comeback.tick(api.cli(), site.root)
            except (Exception, SystemExit) as e:  # one bad round never ends the loop
                print("[company serve] comeback %s: %s" % (site.slug or site.root, e), file=sys.stderr, flush=True)


def serve(root, product=None, port=PORT, idle=IDLE_SECONDS, cfg=None):
    """`company serve`: serve the main checkout on 127.0.0.1:port until `idle` seconds pass without a request.
    `cfg` (company.yml): a `state: v2` product also gets the watcher."""
    main = progress._main_checkout(root)
    product = product or (os.path.basename(main) if cfg else None)  # no company yet: no name, no slug (PLAN D4)
    srv = _Server(main, product, port)
    srv.go_live(cfg or {})
    with open(os.path.join(_dispatch(main), "serve.json"), "w") as f:
        json.dump({"pid": os.getpid(), "port": port, "root": main, "started": time.strftime("%Y-%m-%d %H:%M")}, f)

    def watch():
        while True:
            time.sleep(min(30, max(idle / 4, 0.2)))
            if time.time() - srv.last_request > idle:
                srv.shutdown()
                return

    threading.Thread(target=watch, daemon=True).start()
    loop = threading.Thread(target=_machine_loop, args=(srv,), name="company-machine", daemon=True)
    loop.start()
    print(f"serving {main}: console {app_url(port)}, dashboard {dash_url(port)} (127.0.0.1 only; stops after "
          f"{int(idle // 60)} min without a request)", flush=True)
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv._stop.set()
        try:
            loop.join(timeout=5)
            for s in srv.all_sites():
                try:
                    s.stop()
                except Exception as e:
                    print("[company serve] stop %s: %s" % (s.slug or s.root, e), file=sys.stderr, flush=True)
        finally:
            srv.server_close()


def _port_free(port):
    """Windows: True when 127.0.0.1:port can be bound now, so nothing listens on it."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def probe(port=PORT, timeout=0.5):
    """What answers on 127.0.0.1:port: None (nothing listens), {} (something that is not a company server),
    or the company server's /__company JSON."""
    if compat.IS_WIN and _port_free(port):  # a refused connection takes about 2 s on Windows: ask the port first
        return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/__company", timeout=timeout) as r:
            data = json.loads(r.read().decode())
            return data if isinstance(data, dict) and "root" in data else {}
    except urllib.error.URLError as e:
        return None if isinstance(e.reason, ConnectionRefusedError) else {}
    except ConnectionRefusedError:
        return None
    except Exception:
        return {}


def _spawn(main, company_bin, port):
    """Start `company serve` detached from this process; True when it answers for `main` within 15 s."""
    log = open(os.path.join(_dispatch(main), "serve.log"), "a")
    e = _env.mirror(dict(os.environ))
    if compat.IS_WIN:  # own process group, no console window: closing the terminal leaves the console running
        compat.popen_detached(compat.python_cmd() + [company_bin, "serve", "--port", str(port)], cwd=main,
                              stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True, env=e)
    else:
        subprocess.Popen([sys.executable, company_bin, "serve", "--port", str(port)], cwd=main, stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, close_fds=True, env=e)
    log.close()
    deadline = time.time() + 15
    while time.time() < deadline:
        time.sleep(0.1)
        found = probe(port, 1)
        if found:  # None: not listening yet; {}: listening but not answering yet (a slow start), or not ours
            return found.get("root") == main
    return False


def _cmdline(pid):
    """The command line of process `pid`, or "" when it is gone."""
    if compat.IS_WIN:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)],
                           capture_output=True, text=True, timeout=60)
        return r.stdout.strip() if r.returncode == 0 else ""
    r = subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _runs_kit(cmd, company_bin):
    """True when command line `cmd` is a `company serve` of the kit whose CLI is `company_bin` (symlinks resolved, so
    ~/.local/bin/company counts as the kit it points to)."""
    if compat.IS_WIN:  # "C:\\…\\python.exe" -X utf8 "C:\\…\\company\\bin\\company" serve --port N
        import shlex
        try:
            words = [w.strip('"') for w in shlex.split(cmd, posix=False)]
        except ValueError:
            words = cmd.split()
    else:
        words = cmd.split()
    if "serve" not in words:
        return False
    want = os.path.realpath(company_bin)
    return any(w.endswith(("company", "sirb")) and os.path.realpath(w) == want for w in words)


def restart_consoles(roots, company_bin):
    """`company update`: restart each product console that this kit is serving, so it runs the new code. A console is
    found by its company/.dispatch/serve.json (pid, port) and restarted only when that pid is a `company serve` of this
    kit and the port answers for that root; it comes back on the same port. Returns [(root, port, "restarted" |
    "failed")]; consoles of other kits or folders, and stale serve.json files, are left alone."""
    out = []
    for root in dict.fromkeys(os.path.realpath(r) for r in roots if r):
        try:
            with open(os.path.join(root, "company", ".dispatch", "serve.json")) as f:
                info = json.load(f)
            pid, port = int(info["pid"]), int(info["port"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not _runs_kit(_cmdline(pid), company_bin):
            continue
        found = probe(port)
        if not found or os.path.realpath(found.get("root") or "") != root:
            continue
        try:
            compat.terminate(pid)
        except OSError:
            pass
        deadline = time.time() + 5
        while time.time() < deadline and probe(port, 0.3) is not None:
            time.sleep(0.1)
        out.append((root, port, "restarted" if _spawn(root, company_bin, port) else "failed"))
    return out


def may_open(main):
    """Once per session: not in CI, not turned off, and not opened in the last OPEN_EVERY_SECONDS (the stamp file is
    created exclusively, so two runs starting together open one tab)."""
    if os.environ.get("CI") or _env.get("PROGRESS_OPEN") == "0":
        return False
    stamp = os.path.join(_dispatch(main), "progress-opened")
    try:
        if time.time() - os.path.getmtime(stamp) < OPEN_EVERY_SECONDS:
            return False
        os.remove(stamp)
    except FileNotFoundError:
        pass
    try:
        os.close(os.open(stamp, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except FileExistsError:
        return False


def open_url(url):
    if compat.IS_WIN:
        return compat.open_url(url)
    if sys.platform == "darwin":
        cmd = ["open", url]
    elif sys.platform.startswith("linux") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        cmd = ["xdg-open", url]
    else:
        return False
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


HOP = 20  # `company open`: how many ports after the asked one may be tried when it is held


def _served_slug(found, main):
    """The slug under which the server that answered `found` (/__company) serves `main`, or None (an older kit's
    server, or one that does not list it)."""
    want = os.path.realpath(main)
    for x in (found or {}).get("products") or []:
        if isinstance(x, dict) and x.get("root") and os.path.realpath(x["root"]) == want:
            return x.get("slug")
    return None


def pick_port(main, port=PORT, hop=HOP):
    """(port, found) for `company open`: the port that already serves `main` (its serve.json port first, then
    port..port+hop), else the first free one in that range (found None). None when every one is held by something
    else (another product's console, another program): those are never touched."""
    try:
        with open(os.path.join(main, "company", ".dispatch", "serve.json")) as f:
            known = int(json.load(f)["port"])
    except (OSError, ValueError, KeyError, TypeError):
        known = None
    seen, free = {}, None
    for p in ([known] if known else []) + list(range(port, port + hop + 1)):
        if p in seen:
            continue
        seen[p] = probe(p)
        if seen[p] and (seen[p].get("root") == main or _served_slug(seen[p], main)):
            return p, seen[p]
    for p in range(port, port + hop + 1):
        if seen.get(p) is None:
            free = p
            break
    return (free, None) if free is not None else None


def ensure(root, open_browser="auto", company_bin=None, port=PORT, model=None, hop=False, setup=False):
    """Keep the page current and the server up. `model`: reuse a model the caller already collected. open_browser:
    "auto" (only when this call started the server and may_open() agrees), "always", "never". `hop` (`company
    open`): when another server holds `port`, use the next free one (pick_port). `setup`: the folder has no company
    yet (the console's "Start a company" wizard): no page is written. Returns the URL, the file path when another
    program holds the port, or None when turned off or failed. Never raises."""
    if _env.get("PROGRESS") == "0":
        return None
    try:
        if setup:
            main, path = progress._main_checkout(root), None
        else:
            model, path = write_page(root, model=model)
            main = model["root"]
        if hop:
            got = pick_port(main, port)
            if got is None:
                sys.stderr.write(f"[company] 127.0.0.1:{port} to :{port + HOP} are all in use\n")
                return path
            port = got[0]
        found = probe(port)
        started = False
        slug = None
        if found is None:
            started = _spawn(main, company_bin or os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "bin",
                                                               "company"), port)
            if not started:
                sys.stderr.write(f"[company] progress server did not start (see company/.dispatch/serve.log)"
                                 + (f"; page: {_file_url(path)}" if path else "") + "\n")
                return path
        elif found.get("root") != main:
            slug = _served_slug(found, main)
            if slug is None:
                sys.stderr.write(f"[company] :{port} is used by {found.get('root') or 'another program'}"
                                 + (f"; this product's page: {_file_url(path)}" if path else "") + "\n")
                return path
        url = app_url(port, slug)
        if started:
            sys.stderr.write(f"[company] console: {url}\n")
        if open_browser == "always" or (open_browser == "auto" and started and may_open(main)):
            open_url(url)
        return url
    except Exception as e:
        try:
            sys.stderr.write(f"[company] progress page skipped: {e}\n")
        except Exception:
            pass
        return None
