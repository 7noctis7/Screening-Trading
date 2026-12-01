#!/usr/bin/env python3
"""Rafraîchit le cache local des fondamentaux RÉELS (`data/fundamentals_cache.json`).

À lancer une fois par semaine (ou manuellement) sur le VPS pour alimenter le score
Qualité sans ralentir le snapshot ni `run_live` :
    make sync-fundamentals
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from apps.api.snapshot import _sector_of, _seed_universe
    from apps.api.snapshot_parts.fondamentaux import _fundamentals_section
    from packages.fundamentals.local_cache import chemin_cache, sauver_cache_fondamentaux

    # Force le rafraîchissement réseau réel (ignore le cache existant pendant la sync)
    os.environ["QUANT_FUND_FORCE_REFRESH"] = "1"
    os.environ.setdefault("QUANT_FUND", "yf")
    instr = _seed_universe()
    syms = [m["symbol"] for m in instr]
    acmap = {m["symbol"]: m["asset_class"] for m in instr}
    names = {m["symbol"]: m.get("name", m["symbol"]) for m in instr}
    sec = {m["symbol"]: _sector_of(m) for m in instr}

    print(f"Synchronisation des fondamentaux réels sur {len(syms)} instruments…")
    res = _fundamentals_section(syms, acmap, names, sec, data=None)
    if not res.get("available"):
        print(f"Échec : {res.get('reason', 'source indisponible')}")
        return 1
    ok = sauver_cache_fondamentaux(res)
    print(f"OK ({ok}) : {res.get('n', 0)} titres scorés ({res.get('source')}) → {chemin_cache()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
