"""Cache disque local des fondamentaux RÉELS (TTL 7 jours).

POURQUOI. `_fundamentals_section` interroge yfinance/FMP/SEC sur des centaines de titres :
en mode léger (`QUANT_LIVE_LITE=1`, ex. `run_live`), le réseau est coupé et le score
qualité tombait à 0. De plus, relancer 600+ requêtes yfinance à chaque rebuild de 15 min
ralentit et risque de bloquer le thread de snapshot.

Ce cache persiste les lignes RÉELLES (jamais synthétiques, QML-022) dans
`data/fundamentals_cache.json` pour une lecture en < 5 ms sans aucun appel réseau.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

CACHE_DEFAUT = Path(__file__).resolve().parents[2] / "data" / "fundamentals_cache.json"
TTL_DEFAUT_S = 7 * 86400


def chemin_cache() -> Path:
    env = os.environ.get("QUANT_FUND_CACHE", "").strip()
    return Path(env) if env else CACHE_DEFAUT


def sauver_cache_fondamentaux(
    section: dict[str, Any],
    path: Path | None = None,
    *,
    min_rows: int = 20,
) -> bool:
    """Persiste une section fondamentaux RÉELLE sur disque (écriture atomique)."""
    if not section or not section.get("available"):
        return False
    src = str(section.get("source") or "")
    if not src.lower().startswith("réel"):
        return False
    rows = section.get("rows") or []
    if len(rows) < min_rows:
        return False
    dest = path or chemin_cache()
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "saved_ts": time.time(),
        "section": {**section, "source": f"{src} (cache local)" if "cache local" not in src else src},
    }
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(dest)
    return True


def charger_cache_fondamentaux(
    max_age_s: int = TTL_DEFAUT_S,
    path: Path | None = None,
) -> dict[str, Any] | None:
    """Lit le cache local si présent, réel et plus jeune que `max_age_s`."""
    dest = path or chemin_cache()
    if not dest.exists():
        return None
    try:
        raw = json.loads(dest.read_text(encoding="utf-8"))
        saved_ts = float(raw.get("saved_ts") or 0.0)
        if max_age_s > 0 and (time.time() - saved_ts) > max_age_s:
            return None
        sec = raw.get("section") or {}
        if not sec.get("available") or not str(sec.get("source") or "").lower().startswith("réel"):
            return None
        sec["cache_age_h"] = round((time.time() - saved_ts) / 3600.0, 1)
        return sec
    except Exception:  # noqa: BLE001
        return None
