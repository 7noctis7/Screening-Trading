"""Tests unitaires des briques All-Weather, T-Bills, hystérésis de rang, breadth univers et CSRanker ML."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest


@dataclass
class _Bar:
    ts: datetime
    close: float


def _bars(vals: np.ndarray) -> list[_Bar]:
    t0 = datetime(2024, 1, 1, tzinfo=UTC)
    return [_Bar(t0 + timedelta(days=i), float(v)) for i, v in enumerate(vals)]


def test_hysteresis_de_rang_conserve_les_detenus_dans_la_zone_tampon():
    from packages.backtest.preset_config import momentum_rank

    n = 280
    # 10 titres ordonnés S0 (meilleur) → S9 (pire)
    M = {f"S{i}": np.linspace(100.0, 200.0 - 8.0 * i, n) for i in range(10)}
    # Sans hystérésis : top-3 = S0, S1, S2
    assert momentum_rank(M, list(M), n, top_k=3) == ["S0", "S1", "S2"]
    # Avec hystérésis exit_rank=5 : S4 (déjà détenu, rang #5 <= 5) est conservé !
    sel = momentum_rank(M, list(M), n, top_k=3, held={"S4"}, exit_rank=5)
    assert "S4" in sel
    assert len(sel) == 3
    # S8 (rang #9 > 5) sort bien
    sel2 = momentum_rank(M, list(M), n, top_k=3, held={"S8"}, exit_rank=5)
    assert "S8" not in sel2


def test_poche_tbills_alloue_le_cash_inactif_opt_in():
    from packages.portfolio.cash_tbills import appliquer_poche_tbills

    # Désactivé par défaut (etf="")
    p0, d0 = appliquer_poche_tbills({"QQQ": 0.50, "TGT": 0.05}, etf="")
    assert d0["actif"] is False
    assert p0 == {"QQQ": 0.50, "TGT": 0.05}

    # Activé avec SGOV et tampon cash 5 % : 1.0 - 0.55 - 0.05 = 0.40 → SGOV
    p1, d1 = appliquer_poche_tbills({"QQQ": 0.50, "TGT": 0.05}, etf="SGOV", tampon_cash=0.05)
    assert d1["actif"] is True
    assert p1["SGOV"] == pytest.approx(0.40)
    assert sum(p1.values()) == pytest.approx(0.95)


def test_all_weather_erc_filtre_mm200_et_bascule_en_refuge():
    from packages.backtest.all_weather import poids_all_weather

    rng = np.random.default_rng(7)
    n = 260
    # QQQ et GLD en hausse (> MM200) ; TLT en baisse (< MM200) → sa part bascule en SGOV
    data = {
        "QQQ": _bars(np.linspace(100.0, 150.0, n) + rng.normal(0, 1.0, n)),
        "GLD": _bars(np.linspace(100.0, 130.0, n) + rng.normal(0, 0.4, n)),
        "TLT": _bars(np.linspace(120.0, 85.0, n) + rng.normal(0, 0.5, n)),
        "DBC": _bars(np.linspace(100.0, 115.0, n) + rng.normal(0, 0.6, n)),
    }
    poids, diag = poids_all_weather(data, cash_etf="SGOV")
    assert diag["disponible"] is True
    assert "TLT" in diag["classes_coupees"]
    assert "TLT" not in poids
    assert "QQQ" in poids and "GLD" in poids
    assert poids.get("SGOV", 0.0) > 0.0
    assert sum(poids.values()) == pytest.approx(1.0, abs=1e-2)


def test_breadth_univers_mesure_fraction_au_dessus_mm200():
    from packages.backtest.preset_weights import breadth_univers

    data = {}
    for i in range(6):
        data[f"UP{i}"] = _bars(np.linspace(100.0, 140.0, 220))
    for i in range(4):
        data[f"DN{i}"] = _bars(np.linspace(140.0, 100.0, 220))
    br = breadth_univers(data, list(data))
    assert br == pytest.approx(0.60)


def test_cs_ranker_features_causales_sizing_et_oos():
    from packages.ml.ranker_cs import (
        CSRanker,
        evaluer_ranker_oos,
        features_coupe,
        tailler_par_confiance,
    )

    rng = np.random.default_rng(123)
    n_assets, T = 20, 460
    # Actifs avec dérives différentes (signal momentum persistant)
    drifts = np.linspace(-0.001, 0.003, n_assets)
    A = np.empty((n_assets, T))
    for i in range(n_assets):
        r = drifts[i] + rng.normal(0.0, 0.005, T)
        A[i] = 100.0 * np.exp(np.cumsum(r))

    # 1. Causalité : modifier le futur (t+1..) ne change PAS features_coupe(A, t)
    X1, ok1 = features_coupe(A, 300)
    A_mod = A.copy()
    A_mod[:, 301:] *= 5.0
    X2, ok2 = features_coupe(A_mod, 300)
    assert np.array_equal(ok1, ok2)
    assert np.allclose(X1, X2)

    # 2. Sizing par confiance préserve la somme des poids et favorise le meilleur score
    w_base = np.full(4, 0.25)
    w_mod = tailler_par_confiance(w_base, np.array([0.1, 0.3, 0.7, 0.9]), amplitude=0.4)
    assert np.isclose(w_mod.sum(), 1.0)
    assert w_mod[3] > w_mod[0]

    # 3. Walk-forward OOS purgé détecte un RankIC positif sur dérives persistantes
    res = evaluer_ranker_oos(A, horizon=10, step=10, min_train_steps=8)
    assert res["disponible"] is True
    assert res["n_coupes_oos"] > 5
    assert res["rank_ic_mean"] > 0.1
    assert isinstance(CSRanker().predict(X1), np.ndarray)

    # 4. Auto-gating : module les poids si RankIC OOS > 0, préserve la somme
    from packages.ml.ranker_cs import moduler_poids_par_ranker
    w0 = np.full(n_assets, 1.0 / n_assets)
    w_mod2, diag_rk = moduler_poids_par_ranker(A, w0, amplitude=0.35, min_train_steps=8)
    assert diag_rk["actif"] is True
    assert np.isclose(w_mod2.sum(), 1.0)
    assert w_mod2[-1] > w_mod2[0]


def test_all_weather_equity_daily_causal():
    from packages.backtest.all_weather import all_weather_equity_daily

    rng = np.random.default_rng(7)
    n = 260
    data = {
        "QQQ": _bars(100.0 * np.exp(np.cumsum(0.001 + rng.normal(0, 0.008, n)))),
        "GLD": _bars(100.0 * np.exp(np.cumsum(0.0005 + rng.normal(0, 0.005, n)))),
        "TLT": _bars(100.0 * np.exp(np.cumsum(-0.001 + rng.normal(0, 0.006, n)))),
        "DBC": _bars(100.0 * np.exp(np.cumsum(0.0002 + rng.normal(0, 0.007, n)))),
        "SGOV": _bars(np.linspace(100.0, 104.0, n)),
    }
    res = all_weather_equity_daily(data, init_cap=10_000.0, lookback=60, ma_window=100, rebal_every=21)
    assert res["available"] is True
    assert len(res["equity"]) == len(res["dates"]) > 100
    assert res["equity"][0] == pytest.approx(10_000.0)
    assert sum(res["current_weights"].values()) == pytest.approx(1.0, abs=1e-2)


def test_fundamentals_local_cache_reel_uniquement(tmp_path):
    from packages.fundamentals.local_cache import (
        charger_cache_fondamentaux,
        sauver_cache_fondamentaux,
    )

    p = tmp_path / "fund.json"
    # Jamais de cache sur source synthétique (QML-022)
    assert sauver_cache_fondamentaux(
        {"available": True, "source": "synthétique", "rows": [{"symbol": "AAA"}]}, path=p
    ) is False
    assert not p.exists()

    # Source réelle → persistée et relue
    assert sauver_cache_fondamentaux(
        {"available": True, "source": "réel multi-source : yfinance 2",
         "rows": [{"symbol": "AAPL", "combined_score": 82.0}]},
        path=p,
        min_rows=1,
    ) is True
    loaded = charger_cache_fondamentaux(max_age_s=3600, path=p)
    assert loaded is not None
    assert loaded["rows"][0]["symbol"] == "AAPL"
    assert "cache local" in loaded["source"]


def test_frein_extension_et_panel_large_et_telegram():
    from packages.backtest.preset_weights import _frein_extension
    from packages.common.telegram_alerts import notifier_passage_live
    from packages.ml.ranker_cs import construire_panel_large

    # 1. Frein extension divise par 2 un titre > +45% / MM200 et préserve la somme
    A = np.ones((2, 210)) * 100.0
    A[0, -1] = 160.0  # +60% au-dessus de la MM200
    w2, n = _frein_extension(A, 209, np.array([0.5, 0.5]), cap_ext=0.45)
    assert n == 1
    assert np.isclose(w2.sum(), 1.0)
    assert w2[0] < w2[1]

    # 2. Panel large gère des longueurs différentes sans jeter de titres
    data = {
        "LONG": _bars(np.linspace(100, 150, 400)),
        "COURT": _bars(np.linspace(50, 80, 320)),
    }
    noms, dates, M = construire_panel_large(data, min_barres=300, max_titres=10)
    assert set(noms) == {"LONG", "COURT"}
    assert M.shape == (2, 400)
    assert np.isfinite(M[0]).all()

    # 3. Telegram sans variables d'env = no-op propre
    assert notifier_passage_live(10_000.0, 2, ["QQQ"], [], 1.0, []) is False
