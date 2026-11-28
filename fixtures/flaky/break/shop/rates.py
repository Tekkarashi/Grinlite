"""Currency rates with an on-disk cache."""

import hashlib
import json
import tempfile
from pathlib import Path

DEFAULT_RATES = {"EUR": 1.0}
FRESH_RATES = {"EUR": 1.0, "USD": 1.08, "GBP": 0.86}


def _cache_path() -> Path:
    key = hashlib.sha1(str(Path.cwd()).encode()).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / f"shop-rates-{key}.json"


def load_rates() -> dict:
    """Cached rates. On a cold cache: refresh the cache for the next caller, return the defaults."""
    path = _cache_path()
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(FRESH_RATES), encoding="utf-8")
    return dict(DEFAULT_RATES)
