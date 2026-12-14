"""Sirb / Company environment variable resolution with SIRB_* priority and COMPANY_* fallback.

Stdlib only.
"""
import os


def get(suffix, default=None):
    """Return SIRB_<suffix>, else COMPANY_<suffix>, else default (empty string treated as unset)."""
    for prefix in ("SIRB_", "COMPANY_"):
        v = os.environ.get(prefix + suffix)
        if v not in (None, ""):
            return v
    return default


def is_set(suffix):
    """True when SIRB_<suffix> or COMPANY_<suffix> is present and non-empty."""
    return get(suffix) is not None


def set_both(env_dict, suffix, value):
    """Set both SIRB_<suffix> and COMPANY_<suffix> in env_dict when value is not None."""
    if value is not None:
        s = str(value)
        env_dict[f"SIRB_{suffix}"] = s
        env_dict[f"COMPANY_{suffix}"] = s


VARS = (
    "BG_DIR", "BIN", "COMEBACK_S", "DATA_ACCESS_HOLD", "DATA_HOME",
    "DISPATCH_SETTLE_S", "DISPATCH_TICK_S", "DOWN_FILE", "INSTALL_PATH_NOTICE",
    "KEYSTORE", "KEYSTORE_SERVICE", "KIT", "PORT", "PROGRESS", "PROGRESS_OPEN",
    "ROLE", "RUN", "STATE_DIR", "STUB", "STUB_PY", "TASK", "WORK",
)


def pop_both(env_dict, suffix):
    """Remove both SIRB_<suffix> and COMPANY_<suffix> from env_dict."""
    env_dict.pop(f"SIRB_{suffix}", None)
    env_dict.pop(f"COMPANY_{suffix}", None)


def mirror(env_dict):
    """Ensure every non-empty SIRB_<X> / COMPANY_<X> pair in env_dict has both keys (SIRB_* wins)."""
    for suffix in VARS:
        v = env_dict.get(f"SIRB_{suffix}")
        if v in (None, ""):
            v = env_dict.get(f"COMPANY_{suffix}")
        if v not in (None, ""):
            set_both(env_dict, suffix, v)
    return env_dict


def state_dir():
    """Resolve the machine state directory.

    1. SIRB_STATE_DIR if non-empty
    2. COMPANY_STATE_DIR if non-empty
    3. ~/.config/sirb if it exists
    4. ~/.config/company if it exists (never moved or deleted)
    5. ~/.config/sirb
    """
    v = get("STATE_DIR")
    if v is not None:
        return os.path.expanduser(v)
    new = os.path.expanduser("~/.config/sirb")
    old = os.path.expanduser("~/.config/company")
    if os.path.exists(new):
        return new
    if os.path.exists(old):
        return old
    return new
