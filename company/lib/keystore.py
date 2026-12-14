"""API keys for the console and `company run` (company/work/2026-11-18-company-v1/PLAN.md "How keys are stored").

Secrets live in the OS store, never in a repo:
- macOS: the login Keychain through /usr/bin/security (service SERVICE, account = key id); the secret goes in on
  stdin (`security -i`), never in argv;
- Linux: the Secret Service through `secret-tool` (secret on stdin) when it answers;
- Windows: the Windows Credential Manager (generic credential `SERVICE/<key id>`, this user, this machine) through
  advapi32's CredWriteW / CredReadW / CredDeleteW via ctypes (stdlib; the secret never goes through a program);
- otherwise: an owner-only file $COMPANY_STATE_DIR/secrets/<id> (folder 0700, file 0600). Not encrypted: a key
  derived from the same machine would not protect it from anyone who can read that machine's files.
`COMPANY_KEYSTORE=keychain|secret-service|wincred|file` forces one (tests use it with fake programs on PATH).

Non-secret facts (last 4 characters, where it is kept, when it was saved, and each tool's sign-in mode) are in
$COMPANY_STATE_DIR/credentials.yml (0600). Nothing here prints or logs a secret.
"""
import datetime
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

import yaml

import env as _env

LEGACY_SERVICE = "dev.pinsay.company.credentials"
SERVICE = _env.get("KEYSTORE_SERVICE") or "dev.sirb.credentials"  # override: smoke tests only
ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
SECRET_RE = re.compile(r"^[\x21-\x7e]{8,512}$")
FORBIDDEN = set("\"'\\")
MODES = ("subscription", "api_key")
# key shapes redacted from run output even when not saved here (Anthropic, OpenAI and similar, Google)
PATTERNS = [re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"), re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
            re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}")]
TIMEOUT = 15

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _CRED(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _adv.CredWriteW.restype = wintypes.BOOL
    _adv.CredWriteW.argtypes = (ctypes.POINTER(_CRED), wintypes.DWORD)
    _adv.CredReadW.restype = wintypes.BOOL
    _adv.CredReadW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CRED)))
    _adv.CredDeleteW.restype = wintypes.BOOL
    _adv.CredDeleteW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
    _adv.CredFree.restype = None
    _adv.CredFree.argtypes = (ctypes.c_void_p,)
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2


def _wincred_target(kid, service=None):
    return f"{service or SERVICE}/{kid}"


def _wincred_put(kid, secret):
    blob = secret.encode("utf-8")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    c = _CRED()
    c.Type = CRED_TYPE_GENERIC
    c.TargetName = _wincred_target(kid)
    c.Comment = f"company: {kid}"
    c.UserName = kid
    c.CredentialBlobSize = len(blob)
    c.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    c.Persist = CRED_PERSIST_LOCAL_MACHINE
    ok = _adv.CredWriteW(ctypes.byref(c), 0)
    err = ctypes.get_last_error()
    ctypes.memset(buf, 0, len(blob))
    if not ok:
        if err == 1312:  # ERROR_NO_SUCH_LOGON_SESSION: no credential vault, e.g. signed in over SSH with a key
            raise KeyError_("the Windows Credential Manager is not open in this session (signed in over SSH?): "
                            "save the key from a window on the Windows desktop")
        raise KeyError_(f"the Windows Credential Manager refused the key (error {err})")


def _wincred_get(kid, service=None):
    p = ctypes.POINTER(_CRED)()
    if not _adv.CredReadW(_wincred_target(kid, service), CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
        return None
    try:
        c = p.contents
        return ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-8") or None
    finally:
        _adv.CredFree(p)


def _wincred_del(kid, service=None):
    _adv.CredDeleteW(_wincred_target(kid, service), CRED_TYPE_GENERIC, 0)


class KeyError_(Exception):
    """A refused key operation; the message is safe to show (it never holds the secret)."""


def _state():
    return _env.state_dir()


def meta_path():
    return os.path.join(_state(), "credentials.yml")


def mask(secret):
    return "••••" + (secret[-4:] if secret else "")


def _write_private(path, text):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load_meta():
    try:
        with open(meta_path()) as f:
            m = yaml.safe_load(f) or {}
    except FileNotFoundError:
        m = {}
    m.setdefault("keys", {})
    m.setdefault("signin", {})
    return m


def save_meta(m):
    head = "# company: saved API keys (no secrets: those are in the OS keychain or secrets/) and each tool's sign-in mode.\n"
    _write_private(meta_path(), head + yaml.safe_dump(m, sort_keys=True))


# ---------------------------------------------------------------- backends

def _run(argv, stdin=None):
    try:
        p = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


def _secret_service_ok():
    rc, out, err = _run(["secret-tool", "search", "service", SERVICE])
    return rc in (0, 1) and not re.search(r"(?i)cannot|error|not provided", err)


def backend():
    """Where new keys go: "keychain", "secret-service", "wincred" or "file"."""
    forced = _env.get("KEYSTORE")
    if forced in ("keychain", "secret-service", "wincred", "file"):
        return forced
    if sys.platform == "win32":
        return "wincred"
    if sys.platform == "darwin" and os.path.exists("/usr/bin/security"):
        return "keychain"
    if sys.platform.startswith("linux") and shutil.which("secret-tool") and _secret_service_ok():
        return "secret-service"
    return "file"


def _security():
    return shutil.which("security") if _env.get("KEYSTORE") else "/usr/bin/security"


def _file(kid):
    return os.path.join(_state(), "secrets", kid)


def _put(be, kid, secret):
    if be == "keychain":
        line = f'add-generic-password -U -s {SERVICE} -a {kid} -l "company: {kid}" -w "{secret}"\n'
        rc, _, err = _run([_security() or "security", "-i"], stdin=line)
        if rc != 0 or err.strip():
            raise KeyError_("the keychain refused the key")
    elif be == "wincred":
        _wincred_put(kid, secret)
    elif be == "secret-service":
        rc, _, _ = _run(["secret-tool", "store", f"--label=company: {kid}", "service", SERVICE, "account", kid],
                        stdin=secret)
        if rc != 0:
            raise KeyError_("the Secret Service refused the key")
    else:
        _write_private(_file(kid), secret)
        os.chmod(os.path.dirname(_file(kid)), 0o700)  # an older secrets/ folder made with a looser mode


def _get_service(be, kid, service):
    if be == "keychain":
        rc, out, _ = _run([_security() or "security", "find-generic-password", "-s", service, "-a", kid, "-w"])
        return out.rstrip("\n") if rc == 0 and out.strip() else None
    if be == "wincred":
        return _wincred_get(kid, service)
    if be == "secret-service":
        rc, out, _ = _run(["secret-tool", "lookup", "service", service, "account", kid])
        return out.rstrip("\n") if rc == 0 and out.strip() else None
    return None


def _get(be, kid):
    if be == "file":
        try:
            with open(_file(kid)) as f:
                return f.read() or None
        except FileNotFoundError:
            return None
    val = _get_service(be, kid, SERVICE)
    if val is None and SERVICE == "dev.sirb.credentials":
        val = _get_service(be, kid, LEGACY_SERVICE)
    return val


def _del_service(be, kid, service):
    if be == "keychain":
        _run([_security() or "security", "delete-generic-password", "-s", service, "-a", kid])
    elif be == "wincred":
        _wincred_del(kid, service)
    elif be == "secret-service":
        _run(["secret-tool", "clear", "service", service, "account", kid])


def _del(be, kid):
    if be == "file":
        try:
            os.remove(_file(kid))
        except FileNotFoundError:
            pass
        return
    _del_service(be, kid, SERVICE)
    if SERVICE == "dev.sirb.credentials":
        _del_service(be, kid, LEGACY_SERVICE)


# ---------------------------------------------------------------- keys

def check_id(kid, catalogue):
    if not isinstance(kid, str) or not ID_RE.match(kid) or kid not in catalogue:
        raise KeyError_(f"unknown key id {kid!r}")


def save(kid, secret, catalogue):
    """Store `secret` as key `kid` (an id of providers/keys.yml). Returns its public entry."""
    check_id(kid, catalogue)
    secret = (secret or "").strip()
    if not SECRET_RE.match(secret) or set(secret) & FORBIDDEN:
        raise KeyError_("a key is 8–512 printable characters, without spaces or quotes")
    be = backend()
    m = load_meta()
    old = (m["keys"].get(kid) or {}).get("backend")
    _put(be, kid, secret)
    if old and old != be:
        _del(old, kid)
    m["keys"][kid] = {"last4": secret[-4:], "backend": be, "saved": datetime.date.today().isoformat()}
    save_meta(m)
    return public(kid, m["keys"][kid])


def public(kid, entry):
    return {"id": kid, "saved": entry.get("saved"), "masked": "••••" + entry.get("last4", ""),
            "backend": entry.get("backend")}


def get(kid):
    """The secret of a saved key, or None. Only for `company run` and the key test; never shown or logged."""
    e = load_meta()["keys"].get(kid)
    return _get(e["backend"], kid) if e else None


def delete(kid, catalogue):
    check_id(kid, catalogue)
    m = load_meta()
    e = m["keys"].pop(kid, None)
    if e:
        _del(e["backend"], kid)
    for tool in (catalogue[kid] or {}).get("tools") or []:  # a tool on this key goes back to its own sign-in
        if m["signin"].get(tool) == "api_key":
            m["signin"][tool] = "subscription"
    save_meta(m)
    return bool(e)


def signin(tool):
    return load_meta()["signin"].get(tool) or "subscription"


def set_signin(tool, mode, providers):
    """Switch `tool` to "subscription" (its own sign-in) or "api_key" (its key from providers/<tool>.yml `api_key`,
    which must be saved)."""
    if tool not in providers:
        raise KeyError_(f"unknown tool {tool!r}")
    if mode not in MODES:
        raise KeyError_(f"sign-in mode must be one of {', '.join(MODES)}")
    m = load_meta()
    if mode == "api_key":
        kid = providers[tool].get("api_key")
        if not kid:
            raise KeyError_(f"{tool} has no API-key sign-in")
        if kid not in m["keys"]:
            raise KeyError_(f"save the {kid} key first")
    m["signin"][tool] = mode
    save_meta(m)
    return mode


def env_for(tool, providers, catalogue):
    """Env vars to add for a run on `tool`: its key's `env` names → the secret, only when the tool's sign-in is
    "api_key" and the key is saved; {} otherwise."""
    if signin(tool) != "api_key":
        return {}
    kid = (providers.get(tool) or {}).get("api_key")
    secret = get(kid) if kid else None
    if not secret:
        return {}
    return {name: secret for name in (catalogue.get(kid) or {}).get("env") or []}


def known_secrets():
    """Every saved secret (for redact); [] without touching any store when none is saved."""
    m = load_meta()
    out = []
    for kid, e in m["keys"].items():
        s = _get(e["backend"], kid)
        if s:
            out.append(s)
    return out


def redact(text, known=()):
    """`text` with every known secret and anything shaped like an API key replaced by •••• + its last 4."""
    for s in sorted(known or (), key=len, reverse=True):
        if s and len(s) >= 8:
            text = text.replace(s, mask(s))
    for rx in PATTERNS:
        text = rx.sub(lambda m: mask(m.group(0)), text)
    return text


def test(kid, catalogue, opener=None):
    """A free, read-only request with the saved key (providers/keys.yml `test`). Returns {"ok", "status",
    "latency_ms", "error"}; `error` never holds the secret."""
    check_id(kid, catalogue)
    spec = (catalogue[kid] or {}).get("test")
    if not spec:
        return {"ok": None, "status": None, "latency_ms": None, "error": "no_test"}
    secret = get(kid)
    if not secret:
        return {"ok": False, "status": None, "latency_ms": None, "error": "not_saved"}
    headers = {k: v.replace("{key}", secret) for k, v in (spec.get("headers") or {}).items()}
    headers["User-Agent"] = "company-console"
    req = urllib.request.Request(spec["url"], headers=headers, method="GET")
    opener = opener or urllib.request.build_opener()
    t0 = time.time()
    try:
        with opener.open(req, timeout=TIMEOUT) as r:
            st = r.status
        return {"ok": 200 <= st < 300, "status": st, "latency_ms": int((time.time() - t0) * 1000), "error": None}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "latency_ms": int((time.time() - t0) * 1000),
                "error": "rejected" if e.code in (401, 403) else f"http_{e.code}"}
    except (urllib.error.URLError, OSError) as e:
        return {"ok": False, "status": None, "latency_ms": None,
                "error": "network: " + redact(str(getattr(e, "reason", e)), [secret])}
