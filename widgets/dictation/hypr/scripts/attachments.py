"""Files attached to chat messages (dictate.py, Slack only): which files may go out at all.

A message with attachments always waits for "send" and shows each file's name and size. Files
in private folders, key / credential / secret files and anything over MAX_BYTES are refused,
judged after resolving symlinks (a harmless-looking link to a key is still a key).
"""
import os
import re
import tempfile

MAX_BYTES = 50_000_000
OPEN_PAGE = "open-page"  # file="open-page": the PDF open in Firefox
# never attached (the assistant's file tools can't read them either, see ask.py)
PRIVATE_DIRS = (".ssh", ".gnupg", ".password-store", ".local/share/keyrings", ".mozilla",
                ".config/chromium", ".config/google-chrome", ".claude", ".config/Claude", ".pki")
SECRET_NAME = re.compile(
    r"(^\.env(\..*)?$|^id_(rsa|dsa|ecdsa|ed25519)|\.(pem|key|p12|pfx|kdbx|gpg|asc|ovpn)$|"
    r"credential|secret|password|passwd|token|^\.netrc$|^\.pgpass$|^\.git-credentials$|"
    r"cookies\.sqlite|logins\.json|key[34]\.db)", re.I)


def check(path, home=None, max_bytes=MAX_BYTES):
    """(real path, size) of a file that may be attached; ValueError saying why not."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    real = os.path.realpath(os.path.expanduser(path.strip()))
    name = os.path.basename(real)
    for d in PRIVATE_DIRS:
        if real == os.path.join(home, d) or real.startswith(os.path.join(home, d) + os.sep):
            raise ValueError(f"{name} is in a private folder (~/{d})")
    if SECRET_NAME.search(name) or SECRET_NAME.search(os.path.basename(path.strip())):
        raise ValueError(f"{name} looks like a key or secret")
    if not os.path.isfile(real):
        raise ValueError(f"{os.path.basename(path.strip()) or path} is not a file")
    size = os.path.getsize(real)
    if size > max_bytes:
        raise ValueError(f"{name} is too big ({human(size)}, at most {human(max_bytes)})")
    return real, size


def resolve(spec):
    """[(path, size)] for file="a|b" ("open-page": the PDF open in Firefox, downloaded)."""
    out = []
    for part in (p.strip() for p in (spec or "").split("|")):
        if not part:
            continue
        if part == OPEN_PAGE:
            import browser_page
            hit = browser_page.current_url()
            if not hit:
                raise ValueError("no page found open in Firefox")
            run = os.environ.get("XDG_RUNTIME_DIR", tempfile.gettempdir())
            part = browser_page.save_pdf(hit[0], os.path.join(run, "dictate-attach"))
        out.append(check(part))
    return out


def human(n):
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 ** 2:.1f} MB"


def describe(files):
    return ", ".join(f"{os.path.basename(p)} ({human(size)})" for p, size in files)
