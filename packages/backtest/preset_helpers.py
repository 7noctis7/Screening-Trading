"""Helpers pour preset_backtest — optimisation, régime, risque. Extracteur de 867→400."""

from __future__ import annotations

import numpy as np


def regime_mult(mkt: np.ndarray, t: int, *, dd_hard: float = -0.15,
                dd_soft: float = -0.10, g_dist: float = 0.6,
                g_below: float = 0.2, dd_window: int = 252,
                dd_crash: float = -0.25) -> float:
    """#5 porte de régime + #6 frein de drawdown sur l'indice marché.

    Le plus haut est mesuré sur une fenêtre glissante (`dd_window` = 252 séances ≈ 1 an,
    <= 0 pour tout l'historique) : un pic vieux de plusieurs années ne doit pas figer
    définitivement le satellite à 0 % (même principe que l'ADR-0223 sur le kill-switch).

    Coupure dure à 0.0 :
    - si `dd < dd_crash` (-25 %), quelle que soit la MM200 (krach brutal) ;
    - si `dd < dd_hard` (-15 %) ET `mkt[t] <= ma` (tendance baissière confirmée).
    En pullback au-dessus de la MM200 (-15 % à -25 %), `dd < dd_soft` divise déjà
    l'exposition par 2 sans couper le satellite à 0 % en plein marché haussier."""
    if t < 25:
        return 1.0
    hist = mkt[:t + 1]
    ma = hist[-200:].mean()
    slope = mkt[t] / mkt[t - 20] - 1.0
    peak_hist = hist[-dd_window:] if dd_window > 0 else hist
    peak = float(np.maximum.accumulate(peak_hist)[-1])
    dd = mkt[t] / peak - 1.0 if peak > 0 else 0.0
    if dd < dd_crash or (dd < dd_hard and mkt[t] <= ma):
        return 0.0
    g = 1.0 if (mkt[t] > ma and slope > 0) else (g_dist if mkt[t] > ma else g_below)
    if dd < dd_soft:
        g *= 0.5
    return g


def mom_tilt(A: np.ndarray, t: int, w: np.ndarray, gamma: float = 1.0,
             skip: int | None = None) -> np.ndarray:
    """#4 incline vers leaders (momentum 12m, ou 12-1 si `skip=21` / `QUANT_MOM_SKIP=21`),
    tolérant aux NaN (titres non cotés)."""
    import os
    sk = (max(0, int(os.environ.get("QUANT_MOM_SKIP", "0") or 0))
          if skip is None else max(0, int(skip)))
    b0 = max(0, t - 252)
    t_end = max(b0, t - sk) if t - sk > b0 else t
    base = A[:, b0]
    cur = A[:, t_end]
    ok = np.isfinite(cur) & np.isfinite(base) & (base > 0)
    mom = np.where(ok, np.divide(cur, np.where(ok, base, 1.0)) - 1.0, 0.0)
    tilt = np.clip(mom, 0.0, None) ** gamma
    if float(tilt.sum()) <= 0:
        return w
    mean_tilt = float(tilt[ok].mean()) if ok.any() else 0.0
    if mean_tilt <= 0:
        return w
    f = np.where(ok, 0.5 + 0.5 * tilt / (mean_tilt + 1e-9), 1.0)
    w2 = w * f
    s = float(w2.sum())
    return w2 / s if s > 0 else w


def breadth(A: np.ndarray, t: int) -> float:
    """#8 ampleur de marché : fraction des titres COTÉS au-dessus de leur MM200."""
    if t < 25:
        return 1.0
    lo = max(0, t - 200)
    if t - lo <= 5:
        return 1.0
    above = []
    for i in range(A.shape[0]):
        cur = A[i, t]
        if not np.isfinite(cur):
            continue
        win = A[i, lo:t]
        fin = win[np.isfinite(win)]
        if len(fin) > 5:
            above.append(cur > float(fin.mean()))
    return float(np.mean(above)) if above else 1.0


def cap_weights(w: np.ndarray, max_weight: float) -> np.ndarray:
    """Plafond de concentration itéré (sans mutation en place ; borne faisable si n*cap < 1)."""
    w = np.asarray(w, dtype=float).copy()
    n_pos = int((w > 0).sum())
    if n_pos == 0:
        return w
    if max_weight <= 1.0 / n_pos + 1e-12:
        return np.where(w > 0, 1.0 / n_pos, 0.0)
    for _ in range(5):
        over = w > max_weight
        if not over.any():
            break
        excess = float((w[over] - max_weight).sum())
        w[over] = max_weight
        free = ~over & (w > 0)
        if free.any():
            w[free] += excess * w[free] / float(w[free].sum())
        else:
            break
    s = float(w.sum())
    return w / s if s > 0 else w


def adaptive_cap(cov: np.ndarray, max_weight: float, corr_tighten: bool,
                 stress_corr: float = 0.60, tighten: float = 0.5,
                 floor: float = 0.05) -> float:
    """Plafond resserré si corrélation monte."""
    if not corr_tighten or cov.shape[0] < 3:
        return max_weight
    d = np.sqrt(np.clip(np.diag(cov), 1e-12, None))
    corr = cov / np.outer(d, d)
    n = corr.shape[0]
    avg = float((corr.sum() - n) / (n * (n - 1)))
    return max(floor, round(max_weight * tighten, 4)) if avg > stress_corr else max_weight


def select_rolling_universe(M: dict, t: int, top_k: int, lookback: int) -> list:
    """Top-K actifs par momentum à l'instant t (point-in-time, pas de fuite)."""
    if len(M) < 5:
        return list(M.keys())[:top_k]
    _s0 = max(lookback, 50)
    if t < _s0:
        return list(M.keys())[:top_k]
    _b0 = max(0, t - 252 - 1)
    sel = {s: float(M[s][t - 1] / M[s][_b0] - 1)
           for s in M
           if len(M[s]) > t and np.isfinite(M[s][t - 1])
           and np.isfinite(M[s][_b0]) and M[s][_b0] > 0}
    return (sorted(sel, key=lambda s: sel[s], reverse=True)[:top_k]
            if len(sel) >= 5 else list(M.keys())[:top_k])


def regime_detail(mkt: np.ndarray, t: int, *, dd_window: int = 252) -> str:
    """Les CHIFFRES derrière `regime_mult` — drawdown, pic, MM200, pente.

    Trois hypothèses fausses ont été émises sur un `régime = 0.000` faute de savoir
    QUELLE branche l'annulait. Le multiplicateur seul ne le dit pas : 0,0 ne peut venir
    que du drawdown dur, mais 0,2 et 0,6 se ressemblent, et rien n'indique si le niveau
    est légitime. Cette fonction n'entre dans AUCUN calcul ; elle décrit.
    """
    if t < 25:
        return "moins de 25 barres → porte neutralisée (1,0)"
    hist = mkt[:t + 1]
    peak_hist = hist[-dd_window:] if dd_window > 0 else hist
    offset = len(hist) - len(peak_hist)
    peak_i = offset + int(np.argmax(np.maximum.accumulate(peak_hist)[-1] == peak_hist))
    peak = float(hist[peak_i])
    dd = mkt[t] / peak - 1.0 if peak > 0 else 0.0
    ma = float(hist[-200:].mean())
    slope = float(mkt[t] / mkt[t - 20] - 1.0)
    recul = t - peak_i
    return (f"DD {dd:+.1%} (pic il y a {recul} barres) · "
            f"niveau {mkt[t]:.2f} vs MM200 {ma:.2f} · pente 20j {slope:+.1%}")


def indice_marche(A: np.ndarray) -> np.ndarray:
    """Indice ÉQUIPONDÉRÉ chaîné sur les rendements quotidiens — base 1,0 (QML-009).

    Remplace `A.mean(axis=0)`, moyenne de COURS BRUTS où un titre à 500 $ pesait 25 fois un
    titre à 20 $. Chaque jour, le rendement de l'indice est la moyenne des rendements des
    titres cotés la veille ET le jour même (un titre pas encore introduit ou déjà radié ne
    compte pas). Les portes (`regime_mult`) ne lisent que des rapports — pic, MM200, pente —
    donc la base est sans effet ; seule compte la PONDÉRATION, désormais égale."""
    A = np.asarray(A, dtype=float)
    if A.ndim != 2 or A.shape[1] == 0:
        return np.ones(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = A[:, 1:] / A[:, :-1] - 1.0
    r = np.where(np.isfinite(r), r, np.nan)
    cotes = np.isfinite(r).sum(axis=0)
    somme = np.nansum(r, axis=0)
    moyenne = np.divide(somme, cotes, out=np.zeros_like(somme), where=cotes > 0)
    return np.concatenate([[1.0], np.cumprod(1.0 + moyenne)])
