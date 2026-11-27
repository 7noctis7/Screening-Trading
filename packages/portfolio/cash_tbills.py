"""Allocation du cash inactif vers un ETF T-Bills court terme (ex. SGOV, BIL).

POURQUOI. Quand le satellite est réduit (porte de régime ou DD-target), 30 à 50 % du
compte peut rester en espèces à 0 %. Placer l'excédent de cash (au-delà d'un coussin de
liquidité `tampon_cash`, défaut 5 %) dans un ETF de bons du Trésor US à 0-3 mois (`SGOV`)
rapporte le taux sans risque (~4-5 %/an) avec une volatilité < 0,4 %.

OPT-IN STRICT : actif uniquement si `QUANT_CASH_ETF` est défini (ex. `QUANT_CASH_ETF=SGOV`).
Vide par défaut → aucun changement silencieux sur les backtests ou comptes existants.
"""

from __future__ import annotations

import os

TAMPON_CASH_DEFAUT = 0.05


def etf_cash_configure() -> str | None:
    """Symbole de l'ETF T-Bills configuré via `QUANT_CASH_ETF`, ou None si désactivé."""
    sym = os.environ.get("QUANT_CASH_ETF", "").strip().upper()
    return sym or None


def appliquer_poche_tbills(
    poids: dict[str, float],
    *,
    etf: str | None = None,
    tampon_cash: float = TAMPON_CASH_DEFAUT,
    min_allocation: float = 0.02,
) -> tuple[dict[str, float], dict]:
    """Alloue le cash inactif (`1 - sum(poids) - tampon_cash`) à l'ETF T-Bills `etf`.

    Retourne `(nouveaux_poids, diagnostic)` avec compteur/effet explicite (AGENTS.md §8)."""
    sym = (etf if etf is not None else etf_cash_configure()) or ""
    out = dict(poids or {})
    if not sym:
        return out, {"actif": False, "etf": None, "poids_ajoute": 0.0}
    investi = sum(max(0.0, float(w)) for w in out.values())
    disponible = max(0.0, 1.0 - investi - max(0.0, float(tampon_cash)))
    if disponible < min_allocation:
        return out, {"actif": True, "etf": sym, "poids_ajoute": 0.0, "motif": "cash_insuffisant"}
    out[sym] = round(out.get(sym, 0.0) + disponible, 4)
    return out, {"actif": True, "etf": sym, "poids_ajoute": round(disponible, 4)}
