"""Cœur multi-actifs « All-Weather » adaptatif : ERC + filtre de tendance MM200 + refuge T-Bills.

CONCEPTION (veille 2025-2026). Remplace un cœur 100 % directionnel Tech (`QQQ`) par un
panier de classes d'actifs décorrélées pondérées en parité de risque réelle (ERC) :
  - Actions US     : QQQ (repli SPY)
  - Or             : GLD (repli IAU)
  - Obligations    : TLT (repli IEF)
  - Matières prem. : DBC (repli USO)
  - Refuge T-Bills : SGOV (repli BIL, ou espèces si absent)

Chaque classe risquée est filtrée causalement par sa MM200 : au-dessus → garde son poids
ERC ; en dessous → sa part bascule en refuge `SGOV` (évite le piège obligataire de 2022
et les bear markets actions prolongés). Chaque déclenchement est publié dans `diag`.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from packages.backtest.cov_risk import cov_for_step
from packages.backtest.panel import aligner_sans_trous
from packages.portfolio.optimize import equal_risk_contribution

CLASSES_DEFAUT: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("actions", ("QQQ", "SPY")),
    ("or", ("GLD", "IAU")),
    ("obligations", ("TLT", "IEF")),
    ("matieres", ("DBC", "USO")),
)
REFUGE_DEFAUT = ("SGOV", "BIL", "SHY")


def _choisir_symbole(data: dict, candidats: tuple[str, ...], min_barres: int) -> str | None:
    for s in candidats:
        b = data.get(s)
        if b and len(b) >= min_barres:
            return s
    return None


def poids_all_weather(
    data: dict,
    *,
    lookback: int = 120,
    ma_window: int = 200,
    cash_etf: str | None = "SGOV",
    classes: tuple[tuple[str, tuple[str, ...]], ...] = CLASSES_DEFAUT,
) -> tuple[dict[str, float], dict[str, Any]]:
    """Calcule `(poids, diagnostic)` du cœur All-Weather adaptatif. Somme des poids ≤ 1.0."""
    min_b = max(lookback + 2, ma_window)
    selection: dict[str, str] = {}
    for nom, cands in classes:
        sym = _choisir_symbole(data, cands, min_b)
        if sym:
            selection[nom] = sym

    if not selection:
        return {}, {"disponible": False, "motif": "aucune classe All-Weather disponible"}

    syms = list(selection.values())
    if len(syms) == 1:
        w_erc = np.array([1.0])
        noms_panel = syms
        cl_map = {syms[0]: np.asarray([float(b.close) for b in data[syms[0]]], float)}
    else:
        noms_panel, _dates, A = aligner_sans_trous(data, syms, len(syms))
        if len(noms_panel) < 2 or A.shape[1] < min_b:
            return {}, {"disponible": False, "motif": "historique commun insuffisant"}
        rets = A[:, 1:] / A[:, :-1] - 1.0
        win = rets[:, -lookback:]
        cov, _, _ = cov_for_step(win, denoise=False)
        w_erc = np.asarray(equal_risk_contribution(cov), float)
        cl_map = {noms_panel[i]: A[i] for i in range(len(noms_panel))}

    poids: dict[str, float] = {}
    actives: list[str] = []
    coupees: list[str] = []
    part_refuge = 0.0

    for i, sym in enumerate(noms_panel):
        w_i = float(w_erc[i])
        cl = cl_map[sym]
        ma = float(np.mean(cl[-ma_window:]))
        if cl[-1] > ma:
            poids[sym] = round(w_i, 4)
            actives.append(sym)
        else:
            part_refuge += w_i
            coupees.append(sym)

    refuge_utilise = None
    if part_refuge > 1e-4 and cash_etf:
        refuge_utilise = cash_etf
        poids[refuge_utilise] = round(poids.get(refuge_utilise, 0.0) + part_refuge, 4)

    diag = {
        "disponible": True,
        "classes_actives": actives,
        "classes_coupees": coupees,
        "n_coupees": len(coupees),
        "part_refuge": round(part_refuge, 4),
        "refuge": refuge_utilise,
    }
    return poids, diag


def all_weather_equity_daily(
    data: dict,
    *,
    init_cap: float = 10_000.0,
    lookback: int = 120,
    ma_window: int = 200,
    rebal_every: int = 21,
    cash_etf: str | None = "SGOV",
    classes: tuple[tuple[str, tuple[str, ...]], ...] = CLASSES_DEFAUT,
) -> dict[str, Any]:
    """Backtest causal quotidien du cœur All-Weather adaptatif (ERC + MM200 → refuge)."""
    min_b = max(lookback + 2, ma_window)
    syms: list[str] = []
    for _, cands in classes:
        s = _choisir_symbole(data, cands, min_b)
        if s and s not in syms:
            syms.append(s)
    if len(syms) < 2:
        return {"available": False, "motif": "moins de 2 classes All-Weather disponibles"}

    noms, dates, A = aligner_sans_trous(data, syms, len(syms))
    if len(noms) < 2 or A.shape[1] <= min_b:
        return {"available": False, "motif": "historique commun insuffisant"}

    # Rendements journaliers du refuge réel si présent dans `data` (sinon 0 % conservateur).
    refuge_r = np.zeros(A.shape[1], dtype=float)
    if cash_etf and data.get(cash_etf):
        rb_map = {b.ts.isoformat()[:10]: float(b.close) for b in data[cash_etf]
                  if getattr(b, "close", None) and b.close > 0}
        prev_px = None
        for idx, d in enumerate(dates):
            px = rb_map.get(d[:10])
            if px and prev_px and prev_px > 0:
                refuge_r[idx] = px / prev_px - 1.0
            if px:
                prev_px = px

    rets = A[:, 1:] / A[:, :-1] - 1.0
    n, T = A.shape
    w_cur = np.zeros(n, dtype=float)
    w_ref = 1.0
    eq = [float(init_cap)]
    eq_dates = [dates[min_b - 1]]
    step = max(1, int(rebal_every))

    for t in range(min_b - 1, T - 1):
        if (t - (min_b - 1)) % step == 0:
            win = rets[:, max(0, t - lookback) : t]
            cov, _, _ = cov_for_step(win, denoise=False)
            w_erc = np.asarray(equal_risk_contribution(cov), float)
            ma = np.mean(A[:, t - ma_window + 1 : t + 1], axis=1)
            actif = A[:, t] > ma
            w_cur = np.where(actif, w_erc, 0.0)
            w_ref = float(max(0.0, 1.0 - w_cur.sum()))
        r_jour = float(np.dot(w_cur, rets[:, t])) + w_ref * float(refuge_r[t + 1])
        eq.append(round(eq[-1] * (1.0 + r_jour), 4))
        eq_dates.append(dates[t + 1])

    cur_w, cur_diag = poids_all_weather(
        data, lookback=lookback, ma_window=ma_window, cash_etf=cash_etf, classes=classes
    )
    return {
        "available": True,
        "dates": eq_dates,
        "equity": eq,
        "current_weights": cur_w,
        "diag": cur_diag,
    }
