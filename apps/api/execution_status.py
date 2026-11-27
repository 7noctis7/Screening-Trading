"""État complet d'exécution, garde-fous, cadence, poches et secteurs pour le cockpit UI.

Agrège des sources 100 % RÉELLES (calendrier NYSE, cadence courtier, kill-switch DD,
disjoncteur journalier, portail de risque, alertes TV, positions réelles vs cibles) —
aucune donnée inventée. Chaque bloc est isolé : une indisponibilité locale renvoie
`disponible: False` sans jamais casser le reste de la réponse.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def _statut_marche() -> dict[str, Any]:
    try:
        from packages.execution.market_calendar import (
            is_open,
            prochaine_ouverture,
            raison_fermeture,
        )
        ouvert = bool(is_open(asset_class="equity"))
        proch = prochaine_ouverture()
        return {
            "disponible": True,
            "ouvert": ouvert,
            "statut": "ouvert" if ouvert else "fermé",
            "raison": None if ouvert else raison_fermeture(asset_class="equity"),
            "prochaine_ouverture": proch.isoformat() if proch else None,
        }
    except Exception:  # noqa: BLE001
        return {"disponible": False, "ouvert": False, "statut": "inconnu"}


def _statut_cadence(ordres: list[dict]) -> dict[str, Any]:
    try:
        from packages.execution.cadence import evaluer
        d = evaluer(ordres, datetime.now(UTC).date())
        seances = d.get("seances")
        cad = int(d.get("cadence") or 5)
        restantes = 0 if d.get("passer") else max(0, cad - int(seances or 0))
        return {
            "disponible": True,
            "cadence_seances": cad,
            "dernier_rebalancement": d.get("dernier"),
            "seances_ecoulees": seances,
            "seances_restantes": restantes,
            "pret": bool(d.get("passer")),
            "motif": d.get("motif"),
        }
    except Exception:  # noqa: BLE001
        return {"disponible": False, "cadence_seances": 5}


def _statut_disjoncteur(equity: float) -> dict[str, Any]:
    try:
        from packages.execution.coupe_circuit import evaluer
        d = evaluer(equity)
        return {
            "disponible": bool(d.get("disponible")),
            "verrouille": bool(d.get("verrouille")),
            "agit": bool(d.get("agit")),
            "variation_jour": d.get("variation_jour"),
            "limite": d.get("limite"),
            "seuil_pct": d.get("seuil_pct"),
            "motif": d.get("motif"),
        }
    except Exception:  # noqa: BLE001
        return {"disponible": False, "verrouille": False, "agit": False}


def _statut_tv() -> dict[str, Any]:
    try:
        from packages.mcp_tradingview.alerts import (
            AGE_MAX_DEFAUT,
            fetch_tv_technical_alerts,
            to_risk_veto,
        )
        alerts = fetch_tv_technical_alerts(max_age_s=AGE_MAX_DEFAUT)
        risk = to_risk_veto(alerts)
        return {
            "disponible": True,
            "nb_alertes": len(alerts),
            "veto": bool(risk.get("veto")),
            "reduce": 0.0 if risk.get("veto") else float(risk.get("reduce", 1.0)),
            "reasons": list(risk.get("reasons") or [])[:5],
        }
    except Exception:  # noqa: BLE001
        return {"disponible": False, "nb_alertes": 0, "veto": False, "reduce": 1.0}


def _poches_et_secteurs(positions: list[dict], alloc: list[dict],
                        equity: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Décompose le portefeuille RÉEL et CIBLE en Cœur (QQQ) / Satellite / Cash + secteurs."""
    eq = max(float(equity or 0.0), 0.0)
    sect_map = {str(a.get("symbol", "")).upper(): str(a.get("sector") or "Autre")
                for a in alloc}

    coeur_val = sat_val = coeur_pnl = sat_pnl = 0.0
    sect_reel: dict[str, float] = {}
    sect_count: dict[str, int] = {}
    for p in positions:
        sym = str(p.get("symbol") or "").upper()
        mv = float(p.get("market_value") or 0.0)
        pnl = float(p.get("pnl") or 0.0)
        if sym == "QQQ":
            coeur_val += mv
            coeur_pnl += pnl
        else:
            sat_val += mv
            sat_pnl += pnl
        sec = "ETF indiciel (QQQ)" if sym == "QQQ" else (sect_map.get(sym) or "Autres actions")
        sect_reel[sec] = sect_reel.get(sec, 0.0) + mv
        sect_count[sec] = sect_count.get(sec, 0) + 1

    investi = coeur_val + sat_val
    cash_val = max(0.0, eq - investi) if eq > 0 else 0.0

    coeur_cible = sum(float(a.get("weight") or 0.0) for a in alloc
                      if str(a.get("symbol") or "").upper() == "QQQ")
    sat_cible = sum(float(a.get("weight") or 0.0) for a in alloc
                    if str(a.get("symbol") or "").upper() != "QQQ")
    cash_cible = max(0.0, 1.0 - coeur_cible - sat_cible)

    poches = {
        "equity": round(eq, 2),
        "coeur": {
            "label": "Cœur QQQ",
            "valeur": round(coeur_val, 2),
            "poids_reel": round(coeur_val / eq, 4) if eq > 0 else 0.0,
            "poids_cible": round(coeur_cible, 4),
            "pnl": round(coeur_pnl, 2),
        },
        "satellite": {
            "label": "Satellite",
            "valeur": round(sat_val, 2),
            "poids_reel": round(sat_val / eq, 4) if eq > 0 else 0.0,
            "poids_cible": round(sat_cible, 4),
            "pnl": round(sat_pnl, 2),
        },
        "cash": {
            "label": "Espèces",
            "valeur": round(cash_val, 2),
            "poids_reel": round(cash_val / eq, 4) if eq > 0 else 0.0,
            "poids_cible": round(cash_cible, 4),
            "pnl": 0.0,
        },
    }

    sect_cible: dict[str, float] = {}
    for a in alloc:
        sym = str(a.get("symbol") or "").upper()
        sec = "ETF indiciel (QQQ)" if sym == "QQQ" else str(a.get("sector") or "Autres actions")
        sect_cible[sec] = sect_cible.get(sec, 0.0) + float(a.get("weight") or 0.0)

    tous = sorted(set(sect_reel) | set(sect_cible))
    secteurs = [
        {
            "secteur": sec,
            "valeur": round(sect_reel.get(sec, 0.0), 2),
            "poids_reel": round(sect_reel.get(sec, 0.0) / eq, 4) if eq > 0 else 0.0,
            "poids_cible": round(sect_cible.get(sec, 0.0), 4),
            "n_lignes": sect_count.get(sec, 0),
        }
        for sec in tous
    ]
    secteurs.sort(key=lambda r: -(r["poids_reel"] + r["poids_cible"]))
    return poches, secteurs


def construire_execution_status(snap: dict[str, Any]) -> dict[str, Any]:
    """Assemble le payload complet de `/api/execution_status` depuis le snapshot."""
    from packages.execution.live_guards import etat_courant
    from packages.risk.order_gate import Limites

    dash = snap.get("dashboard") or {}
    real = (snap.get("live") or {}).get("real") or {}
    positions = list(real.get("positions") or [])
    ordres = list(real.get("trades") or [])
    alloc = list(dash.get("preset_allocation") or [])
    equity = float(real.get("equity") or 0.0)
    lim = Limites.depuis_env()
    expo_brute = sum(abs(float(p.get("market_value") or 0.0)) for p in positions)
    poches, secteurs = _poches_et_secteurs(positions, alloc, equity)

    return {
        "as_of": dash.get("as_of"),
        "marche": _statut_marche(),
        "cadence": _statut_cadence(ordres),
        "garde_fous": {
            "kill_switch": etat_courant(),
            "disjoncteur": _statut_disjoncteur(equity),
            "tv": _statut_tv(),
            "regime": dash.get("preset_diagnostic"),
            "portail": {
                "exposition_brute": round(expo_brute, 2),
                "exposition_pct": round(expo_brute / equity, 4) if equity > 0 else 0.0,
                "max_exposition": lim.max_exposition,
                "n_positions": sum(1 for p in positions if abs(float(p.get("market_value") or 0.0)) > 0),
                "max_positions": lim.max_positions,
                "max_poids_ligne": lim.max_poids_ligne,
                "max_poids_panier": lim.max_poids_ligne_panier,
                "max_ordre_pct": lim.max_ordre_pct,
                "min_position": dash.get("min_position") or 1000.0,
            },
        },
        "poches": poches,
        "secteurs": secteurs,
    }
