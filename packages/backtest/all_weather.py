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
