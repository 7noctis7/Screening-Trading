"""Tests de non-régression pour l'audit du 27/11 : chaque test reproduit un défaut corrigé."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest


@dataclass
class _Bar:
    ts: datetime
    close: float


def test_concentrate_concentre_quand_gross_est_faible():
    """Avec gross=0.20 sur 12 lignes (0.0167 chacune) et min_weight=0.025,
    l'ancien `_concentrate` (test sur w/inv) laissait 12 lignes à 0.83 % post-cœur
    (< 1 000 $ sur 100 k$), toutes rejetées par `rebalance_plan.decider`."""
    from packages.backtest.preset_weights import _concentrate

    w = np.full(12, 0.20 / 12.0)
    out = _concentrate(w, min_weight=0.025)
    actifs = out[out > 0]
    assert np.isclose(out.sum(), 0.20, atol=1e-9)
    assert len(actifs) == 8
    assert np.all(actifs >= 0.025 - 1e-9)


def test_regime_mult_fenetre_glissante_ne_bloque_pas_sur_pic_ancien():
    """Un pic vieux de plus de 252 séances ne doit pas figer définitivement le satellite."""
    from packages.backtest.preset_helpers import regime_detail, regime_mult

    # Pic ancien à 200 (t=50), puis stabilité/hausse modérée autour de 120→140 sur 300 séances.
    mkt = np.concatenate([
        np.linspace(100.0, 200.0, 51),
        np.linspace(195.0, 110.0, 60),
        np.linspace(110.0, 140.0, 300),
    ])
    t = len(mkt) - 1
    assert regime_mult(mkt, t, dd_window=0) == 0.0        # ancien comportement (tout l'historique)
    assert regime_mult(mkt, t, dd_window=252) == 1.0      # fenêtre glissante 252 j → actif
    assert "DD +0.0%" in regime_detail(mkt, t, dd_window=252)


def test_regime_mult_pullback_au_dessus_mm200_reduit_sans_couper_a_zero():
    """Un pullback de -16 % au-dessus de la MM200 réduit l'exposition (0.30) sans couper
    à 0 % ; sous la MM200 (ou krach < -25 %), la coupure à 0 % reste active."""
    from packages.backtest.preset_helpers import regime_mult

    # Forte hausse 2.0 → 6.0 (MM200 ~ 3.86), puis pullback -16 % à 5.04 (encore > MM200)
    bull_pullback = np.concatenate([
        np.linspace(2.0, 6.0, 220),
        np.linspace(6.0, 5.04, 33),
    ])
    assert regime_mult(bull_pullback, len(bull_pullback) - 1) == pytest.approx(0.30)

    # Même pullback -16 %, mais SOUS la MM200 → coupure dure à 0.0
    bear_dd = np.concatenate([
        np.full(220, 100.0),
        np.linspace(100.0, 83.0, 33),
    ])
    assert regime_mult(bear_dd, len(bear_dd) - 1) == 0.0

    # Krach brutal -28 % même au-dessus de la MM200 → coupure dure à 0.0
    crash_above_ma = np.concatenate([
        np.linspace(1.0, 10.0, 220),
        np.linspace(10.0, 7.2, 10),
    ])
    assert regime_mult(crash_above_ma, len(crash_above_ma) - 1) == 0.0


def test_mom_tilt_et_breadth_resistent_aux_nan_et_cap_faisable():
    from packages.backtest.preset_helpers import breadth, cap_weights, mom_tilt

    # 3 actifs cotés en hausse + 1 actif NaN (non coté à t)
    A = np.ones((4, 300))
    A[0] = np.linspace(10.0, 20.0, 300)
    A[1] = np.linspace(10.0, 15.0, 300)
    A[2] = np.linspace(10.0, 12.0, 300)
    A[3, :] = np.nan
    w0 = np.array([0.33, 0.33, 0.34, 0.0])
    w1 = mom_tilt(A, 299, w0)
    assert np.isfinite(w1).all()
    assert w1[0] > w1[2]                                  # le leader est bien surpondéré
    assert breadth(A, 299) == pytest.approx(1.0)          # l'actif NaN n'abaisse pas breadth

    # cap_weights : pas de mutation en place et cap faisable si n * max_weight < 1
    w_in = np.array([0.4, 0.3, 0.2, 0.1])
    w_copy = w_in.copy()
    capped = cap_weights(w_in, max_weight=0.10)           # 4 * 0.10 = 0.40 < 1
    assert np.array_equal(w_in, w_copy)
    assert np.allclose(capped, 0.25, atol=1e-9)


def test_panel_weekend_crypto_ne_tue_pas_les_actions_et_filtre_nan():
    from packages.backtest.panel import aligner_par_date, aligner_sans_trous

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    data = {}
    # 10 actions : 60 jours ouvrés (fin 2026-03-01)
    for i in range(10):
        data[f"EQ{i}"] = [_Bar(t0 + timedelta(days=d), 100.0 + d) for d in range(60)]
    # 6 cryptos : 62 jours (2 jours de week-end en plus : 2026-03-02, 2026-03-03)
    for i in range(6):
        data[f"CR{i}/USD"] = [_Bar(t0 + timedelta(days=d), 50.0 + d) for d in range(62)]
    # Injecte un NaN dans EQ0 pour vérifier qu'il n'empoisonne pas la matrice
    data["EQ0"][10] = _Bar(t0 + timedelta(days=10), float("nan"))

    noms, dates, A, _ = aligner_par_date(data, list(data), couverture=0.80, min_noms=5)
    # La dernière date commune doit être le dernier jour des actions, pas le week-end crypto
    assert dates[-1] == (t0 + timedelta(days=59)).date().isoformat()
    # Toutes les actions ont une clôture finie au dernier jour
    eq_idx = [noms.index(f"EQ{i}") for i in range(10)]
    assert np.isfinite(A[eq_idx, -1]).all()

    _, _, A_st = aligner_sans_trous(data, ["EQ0", "EQ1"], min_noms=2)
    assert np.isfinite(A_st).all()


def test_live_guards_signe_positif_et_dedoublonnage_jour(monkeypatch):
    from packages.execution import live_guards as lg

    monkeypatch.setenv("QUANT_INTRADAY_DD", "0.15")
    assert lg.resolve_intraday_dd_limit() == pytest.approx(-0.15)
    monkeypatch.setenv("QUANT_INTRADAY_DD", "-0.12")
    assert lg.resolve_intraday_dd_limit() == pytest.approx(-0.12)

    today = datetime.now(UTC).date().isoformat()
    yesterday = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    monkeypatch.setattr(lg, "_serie", lambda cles: ([yesterday, today], [100_000.0, 99_000.0]))
    seen = {}

    def _spy(curve, limit, fenetre, dates):
        seen["dates"] = list(dates)
        seen["curve"] = list(curve)
        return {"available": True, "breach": False, "drawdown": -0.01, "peak": 100_000.0}

    monkeypatch.setattr(lg, "etat_kill_switch", _spy)
    assert lg.dd_kill_switch(98_500.0, None, None) == 1.0
    assert seen["dates"] == [yesterday, today]
    assert seen["curve"] == [100_000.0, 98_500.0]


def test_route_crypto_sans_slash():
    from packages.execution.routing import route

    for sym, expected in (("BTCUSDT", "BTC/USD"), ("ETHUSDC", "ETH/USD"), ("SOL/USD", "SOL/USD")):
        r = route(sym, "crypto")
        assert r["tradeable"] is True
        assert r["broker_symbol"] == expected


def test_rendement_du_jour_preserve_la_poche_cash():
    from packages.backtest.preset_curves import _rendement_du_jour

    # 2 actifs à +10 %, mais seulement 50 % investis (w=[0.25, 0.25], 50 % cash)
    A = np.array([[100.0, 110.0], [100.0, 110.0]])
    w = np.array([0.25, 0.25])
    assert _rendement_du_jour(A, w, 0) == pytest.approx(0.05)


def test_ledoit_wolf_asymetrie_ecarts_types():
    """Vérifie que `ledoit_wolf_shrinkage` produit une matrice finie PSD et un delta ∈ [0, 1]
    avec des volatilités hétérogènes (fix `std[None, :] / std[:, None]`)."""
    from packages.data.engine import ledoit_wolf_shrinkage

    rng = np.random.default_rng(42)
    base = rng.normal(0.0, 0.01, size=(1, 120))
    mat = np.vstack([
        base + rng.normal(0.0, 0.005, size=(1, 120)),
        5.0 * base + rng.normal(0.0, 0.05, size=(1, 120)),
        0.2 * base + rng.normal(0.0, 0.002, size=(1, 120)),
    ])
    sigma, delta = ledoit_wolf_shrinkage(mat)
    assert sigma.shape == (3, 3)
    assert np.isfinite(sigma).all()
    assert 0.0 <= delta <= 1.0
    eigvals = np.linalg.eigvalsh(sigma)
    assert np.all(eigvals >= -1e-12)


def test_erc_converge_vraiment_vers_parite_de_risque():
    """Avec des volatilités très hétérogènes (10 % vs 50 %), l'ancien ERC restait ~1/n.
    La nouvelle itération multiplicative égalise réellement les contributions au risque."""
    from packages.portfolio.optimize import equal_risk_contribution

    vols = np.array([0.10, 0.25, 0.50])
    corr = np.array([[1.0, 0.2, 0.2], [0.2, 1.0, 0.3], [0.2, 0.3, 1.0]])
    cov = np.outer(vols, vols) * corr
    w = np.asarray(equal_risk_contribution(cov))
    assert np.isclose(w.sum(), 1.0, atol=1e-6)
    assert w[0] > w[1] > w[2]
    rc = w * (cov @ w)
    rc_share = rc / rc.sum()
    assert np.allclose(rc_share, 1.0 / 3.0, atol=1e-4)


def test_momentum_12_1_via_quant_mom_skip(monkeypatch):
    """QUANT_MOM_SKIP=21 ignore les 21 dernières séances (évite le retournement 1 mois)."""
    from packages.backtest.preset_config import momentum_rank

    n = 280
    # A monte fort puis chute sur le dernier mois ; B est plat puis spike sur le dernier mois
    M = {
        "A": np.concatenate([np.linspace(100.0, 220.0, n - 21), np.linspace(220.0, 180.0, 21)]),
        "B": np.concatenate([np.full(n - 21, 100.0), np.linspace(100.0, 195.0, 21)]),
        "C": np.linspace(100.0, 120.0, n),
        "D": np.linspace(100.0, 110.0, n),
        "E": np.linspace(100.0, 105.0, n),
    }
    monkeypatch.setenv("QUANT_MOM_SKIP", "0")
    assert momentum_rank(M, list(M), n, 2)[0] == "B"       # 12-0 : piégé par le spike 1 mois
    monkeypatch.setenv("QUANT_MOM_SKIP", "21")
    assert momentum_rank(M, list(M), n, 2)[0] == "A"       # 12-1 : retient le vrai leader 12-1
