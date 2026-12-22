"""Optional in-process acceleration. Never install or start a service on import."""

import os


def _load():
    if os.environ.get("PYVIDSORT_NATIVE") == "0":
        return None
    try:
        import pyvidsort_native
    except (ImportError, OSError):
        return None
    if getattr(pyvidsort_native, "API_VERSION", None) == 1:
        return pyvidsort_native
    return None


backend = _load()
