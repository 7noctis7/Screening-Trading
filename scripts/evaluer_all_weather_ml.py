#!/usr/bin/env python3
"""Évaluation sur données réelles : cœur All-Weather adaptatif + Ranker ML transversal.

Usage sur le VPS (données réelles dans `QUANT_PRICE_DB` / base locale) :
    python scripts/evaluer_all_weather_ml.py
    # ou via Makefile :
    make all-weather-eval
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _stats(eq: list[float]) -> dict[str, float]:
    if len(eq) < 30:
        return {}
    arr = np.asarray(eq, dtype=float)
    r = arr[1:] / arr[:-1] - 1.0
    n_ans = len(r) / 252.0
    cagr = float((arr[-1] / arr[0]) ** (1.0 / n_ans) - 1.0) if n_ans > 0 else 0.0
    vol = float(np.std(r, ddof=1) * np.sqrt(252.0))
    sharpe = float((np.mean(r) * 252.0) / vol) if vol > 1e-9 else 0.0
    peaks = np.maximum.accumulate(arr)
    max_dd = float(np.min(arr / peaks - 1.0))
    calmar = float(cagr / abs(max_dd)) if abs(max_dd) > 1e-9 else 0.0
    return {
        "cagr": cagr,
        "vol": vol,
        "sharpe": sharpe,
        "max_dd": max_dd,
        "calmar": calmar,
    }


def _charger_donnees_reelles() -> tuple[dict, str]:
    from apps.api.snapshot import _HISTORY_DAYS, _load_prices, _sector_of, _seed_universe
    from packages.execution.routing import is_tradeable

    instr = _seed_universe()
    acmap = {m["symbol"]: m["asset_class"] for m in instr}
    fin = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    data, mode, reels = _load_prices(
        instr,
        {m["symbol"]: _sector_of(m) for m in instr},
        fin - timedelta(days=_HISTORY_DAYS),
        fin,
        seed=7,
    )
    neg = {
        s: b for s, b in data.items()
        if s in reels and b and is_tradeable(s, acmap.get(s, "equity"))
    }
    return neg, mode


def main() -> int:
    from packages.backtest.all_weather import all_weather_equity_daily
    from packages.backtest.panel import aligner_sans_trous
    from packages.ml.ranker_cs import evaluer_ranker_oos

    data, mode = _charger_donnees_reelles()
    print(f"=== Évaluation All-Weather & CSRanker (source: {mode}, {len(data)} titres négociables) ===")
    if len(data) < 10:
        print("Données réelles insuffisantes sur cette machine (exécuter sur le VPS avec YAHOO.db).")
        return 0

    # 1. Cœur All-Weather vs QQQ seul sur dates communes
    aw = all_weather_equity_daily(data, init_cap=10_000.0)
    if aw.get("available"):
        st_aw = _stats(aw["equity"])
        print("\n[1] Cœur All-Weather adaptatif (ERC + MM200 → SGOV)")
        print(
            f"  All-Weather : CAGR {st_aw['cagr']:.1%} | Vol {st_aw['vol']:.1%} | "
            f"Sharpe {st_aw['sharpe']:.2f} | MaxDD {st_aw['max_dd']:.1%} | Calmar {st_aw['calmar']:.2f}"
        )
        print(f"  Poids actuels : {aw['current_weights']}")
        print(f"  Diagnostic    : {aw['diag']}")
        if data.get("QQQ"):
            qqq_map = {b.ts.isoformat()[:10]: float(b.close) for b in data["QQQ"] if b.close > 0}
            qqq_eq = [qqq_map[d[:10]] for d in aw["dates"] if d[:10] in qqq_map]
            if len(qqq_eq) > 30:
                st_q = _stats(qqq_eq)
                print(
                    f"  QQQ seul      : CAGR {st_q['cagr']:.1%} | Vol {st_q['vol']:.1%} | "
                    f"Sharpe {st_q['sharpe']:.2f} | MaxDD {st_q['max_dd']:.1%} | Calmar {st_q['calmar']:.2f}"
                )
    else:
        print(f"\n[1] All-Weather indisponible : {aw.get('motif')}")

    # 2. Ranker ML Cross-Sectionnel sur PANEL LARGE (jusqu'à 300 titres, horizons 21j et 63j)
    from packages.ml.ranker_cs import construire_panel_large
    noms, _dates, A = construire_panel_large(data, min_barres=350, max_titres=300)
    print(f"\n[2] CSRanker ML (panel large dynamique : {len(noms)} titres × {A.shape[1]} jours)")
    for hor in (21, 63):
        res = evaluer_ranker_oos(A, horizon=hor, step=21, min_train_steps=12)
        if res.get("disponible"):
            ok = res["rank_ic_mean"] > 0.02 and res["t_stat"] >= 1.5
            verdict = "POSITIF — activable (QUANT_ML_RANKER=1)" if ok else "FAIBLE/NÉGATIF — garde-fou bloque"
            print(
                f"  Horizon {hor:2d}j | {res['backend']:11s} | Coupes OOS: {res['n_coupes_oos']:3d} | "
                f"RankIC: {res['rank_ic_mean']:+.4f} | t-stat: {res['t_stat']:+.2f} → {verdict}"
            )
        else:
            print(f"  Horizon {hor:2d}j | Indisponible : {res.get('motif')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
