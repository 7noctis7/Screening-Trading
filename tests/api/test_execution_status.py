"""Tests unitaires de `apps/api/execution_status.py` (cockpit d'exécution, poches et secteurs)."""

from __future__ import annotations

import pytest


def test_construire_execution_status_poches_secteurs_et_portail():
    from apps.api.execution_status import construire_execution_status

    snap = {
        "dashboard": {
            "as_of": "2026-11-27",
            "min_position": 1000.0,
            "preset_diagnostic": {"portes": {"DD-target": 0.4, "régime": 0.3, "ampleur": 1.0}},
            "preset_allocation": [
                {"symbol": "QQQ", "weight": 0.50, "sector": "ETF"},
                {"symbol": "TGT", "weight": 0.015, "sector": "Consumer Defensive"},
                {"symbol": "APA", "weight": 0.015, "sector": "Energy"},
            ],
        },
        "live": {
            "real": {
                "equity": 100_000.0,
                "positions": [
                    {"symbol": "QQQ", "market_value": 50_000.0, "pnl": 2500.0},
                    {"symbol": "APA", "market_value": 1500.0, "pnl": -120.0},
                ],
                "trades": [],
            }
        },
    }

    res = construire_execution_status(snap)
    assert res["as_of"] == "2026-11-27"
    assert res["marche"]["disponible"] is True
    assert res["cadence"]["disponible"] is True

    poches = res["poches"]
    assert poches["coeur"]["poids_reel"] == pytest.approx(0.50)
    assert poches["coeur"]["poids_cible"] == pytest.approx(0.50)
    assert poches["coeur"]["pnl"] == pytest.approx(2500.0)
    assert poches["satellite"]["poids_reel"] == pytest.approx(0.015)
    assert poches["satellite"]["poids_cible"] == pytest.approx(0.03)
    assert poches["cash"]["poids_reel"] == pytest.approx(0.485)
    assert poches["cash"]["poids_cible"] == pytest.approx(0.47)

    portail = res["garde_fous"]["portail"]
    assert portail["exposition_pct"] == pytest.approx(0.515)
    assert portail["n_positions"] == 2
    assert any(s["secteur"] == "Energy" and s["n_lignes"] == 1 for s in res["secteurs"])
