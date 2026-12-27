"""Privacy/security boundaries: exclusions and path validation."""
import os

SENSITIVE_NAMES = {
    ".env", ".ssh", ".gnupg", ".aws", ".azure", "credentials", "credential",
    "passwords", "password-manager", "keychain", "login data", "cookies",
    "web data", "wallet", ".git", "node_modules", "__pycache__", ".venv",
    "venv", ".model-cache", "appdata", "program files", "program files (x86)",
    "windows", "system32", "$recycle.bin", "system volume information",
}
SENSITIVE_SUFFIXES = (".env", ".pem", ".key", ".pfx", ".kdbx", ".keystore")


def is_sensitive(path: str, extra_excluded=()) -> bool:
    parts = [p.lower() for p in os.path.normpath(path).split(os.sep) if p]
    extra = {e.lower() for e in extra_excluded}
    for part in parts:
        if part in SENSITIVE_NAMES or part in extra:
            return True
        if part.startswith(".env"):
            return True
    name = parts[-1] if parts else ""
    return name.endswith(SENSITIVE_SUFFIXES)


def is_within(path: str, roots) -> bool:
    """True if realpath(path) is inside one of the authorized roots."""
    try:
        target = os.path.realpath(path)
    except Exception:
        return False
    for root in roots:
        r = os.path.realpath(root)
        if target == r or target.startswith(r + os.sep):
            return True
    return False


def safe_join(root: str, member: str):
    """Join an archive member under root; None if it escapes (zip-slip)."""
    target = os.path.realpath(os.path.join(root, member))
    if target == os.path.realpath(root) or target.startswith(os.path.realpath(root) + os.sep):
        return target
    return None
