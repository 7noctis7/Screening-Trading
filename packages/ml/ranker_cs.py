"""Classement transversal ML (`CSRanker`) — LightGBM LambdaRank + repli Ridge numpy.

CONCEPTION (veille 2025-2026 : Qlib + AFML).
1. Features normalisées en RANGS TRANSVERSAUX ∈ [0, 1] à chaque date `t` (stationnaires,
   insensibles aux changements d'échelle), incluant le seul signal prouvé du dépôt :
   le momentum 12-1 et sa version ajustée de la volatilité.
2. Objectif de CLASSEMENT (LambdaRank si `lightgbm` est installé, sinon régression Ridge
   sur rangs futurs en numpy pur), fortement régularisé pour éviter le sur-apprentissage.
3. Évaluation OOS strictement causale (walk-forward purgé : entraînement sur `<= t - horizon`).
4. Modulation douce du sizing (`tailler_par_confiance`) plutôt qu'un filtre binaire brutal.
"""

from __future__ import annotations

from typing import Any

import numpy as np

NOMS_FEATURES = (
    "mom_12_1",
    "mom_12_1_vol",
    "mom_resid_12_1",
    "mom_3m",
    "dist_high_52w",
    "vol_20",
    "vol_60",
    "dist_ma200",
)


def construire_panel_large(
    data: dict,
    syms: list[str] | None = None,
    *,
    min_barres: int = 300,
    max_titres: int = 300,
) -> tuple[list[str], list[str], np.ndarray]:
    """Panel dynamique tolérant les NaN (entrées/sorties par date) jusqu'à `max_titres`.

    Contrairement à `aligner_sans_trous` (qui rétrécissait l'univers à 20 noms), ce panel
    conserve 150-300 titres sans look-ahead : `features_coupe` masque les NaN date par date."""
    cands = syms if syms is not None else sorted(data)
    retenus = [s for s in cands if data.get(s) and len(data[s]) >= min_barres]
    retenus.sort(key=lambda s: -len(data[s]))
    retenus = retenus[:max_titres]
    if not retenus:
        return [], [], np.zeros((0, 0), dtype=float)

    maps: list[dict[str, float]] = []
    toutes_dates: set[str] = set()
    for s in retenus:
        m: dict[str, float] = {}
        for b in data[s]:
            c = getattr(b, "close", None)
            ts = getattr(b, "ts", None)
            if c is not None and c == c and c > 0 and ts is not None:
                j = ts.isoformat()[:10]
                m[j] = float(c)
                toutes_dates.add(j)
        maps.append(m)

    dates = sorted(toutes_dates)
    idx_date = {d: i for i, d in enumerate(dates)}
    A = np.full((len(retenus), len(dates)), np.nan, dtype=float)
    for row, m in enumerate(maps):
        for d, px in m.items():
            A[row, idx_date[d]] = px
    return retenus, dates, A


def cs_rank(vals: np.ndarray) -> np.ndarray:
    """Rangs transversaux ∈ [0, 1] sur les valeurs finies (NaN → 0.5 neutre)."""
    arr = np.asarray(vals, dtype=float)
    out = np.full(arr.shape, 0.5, dtype=float)
    ok = np.isfinite(arr)
    n = int(ok.sum())
    if n < 2:
        return out
    order = np.argsort(arr[ok], kind="mergesort")
    ranks = np.empty(n, dtype=float)
    ranks[order] = np.linspace(0.0, 1.0, n)
    out[ok] = ranks
    return out


def features_coupe(A: np.ndarray, t: int) -> tuple[np.ndarray, np.ndarray]:
    """Matrice (n_actifs, 7) de features CS-Rank causales à la date `t`, et masque `valide`.

    Ne lit STRICTEMENT que `A[:, :t + 1]` (zéro fuite)."""
    n = A.shape[0]
    if t < 252 or n == 0:
        return np.zeros((n, len(NOMS_FEATURES))), np.zeros(n, dtype=bool)
    cur = A[:, t]
    p21 = A[:, t - 21]
    p252 = A[:, t - 252]
    p5 = A[:, t - 5]
    p63 = A[:, t - 63]
    valide = (
        np.isfinite(cur) & np.isfinite(p21) & np.isfinite(p252)
        & (cur > 0) & (p21 > 0) & (p252 > 0)
    )
    with np.errstate(invalid="ignore", divide="ignore"):
        mom_12_1 = np.where(valide, p21 / p252 - 1.0, np.nan)
        mom_3m = np.where(valide & (p63 > 0) & (p5 > 0), p5 / p63 - 1.0, np.nan)
        win252 = A[:, t - 252 : t + 1]
        hi52 = np.nanmax(win252, axis=1)
        dist_hi = np.where(valide & (hi52 > 0), cur / hi52 - 1.0, np.nan)
        ma200 = np.nanmean(A[:, t - 199 : t + 1], axis=1)
        dist_ma = np.where(valide & (ma200 > 0), cur / ma200 - 1.0, np.nan)
        r60 = A[:, t - 59 : t + 1] / A[:, t - 60 : t] - 1.0
        vol_60 = np.nanstd(r60, axis=1) * np.sqrt(252.0)
        vol_20 = np.nanstd(r60[:, -20:], axis=1) * np.sqrt(252.0)
        mom_vol = np.where(valide & (vol_60 > 1e-6), mom_12_1 / vol_60, np.nan)
        # Momentum résiduel (alpha idiosyncratique net du bêta marché 60j)
        mkt_r60 = np.nanmedian(r60, axis=0)
        mkt_var = float(np.nanvar(mkt_r60)) if np.isfinite(mkt_r60).any() else 0.0
        if mkt_var > 1e-10 and np.isfinite(mom_12_1).any():
            mc = mkt_r60 - np.nanmean(mkt_r60)
            rc = r60 - np.nanmean(r60, axis=1, keepdims=True)
            cov_m = np.nanmean(rc * mc[None, :], axis=1)
            beta = np.clip(cov_m / mkt_var, 0.0, 3.0)
            mom_resid = np.where(valide, mom_12_1 - beta * float(np.nanmedian(mom_12_1)), np.nan)
        else:
            mom_resid = mom_12_1

    brut = [mom_12_1, mom_vol, mom_resid, mom_3m, dist_hi, -vol_20, -vol_60, dist_ma]
    X = np.column_stack([cs_rank(col) for col in brut])
    return X, valide


class CSRanker:
    """Ranker transversal : LightGBM `lambdarank` si installé et N >= 300, sinon Ridge sur rangs."""

    def __init__(self, alpha_ridge: float = 25.0, min_samples_lgb: int = 300) -> None:
        self.alpha_ridge = float(alpha_ridge)
        self.min_samples_lgb = int(min_samples_lgb)
        self.backend = "ridge_numpy"
        self._lgb: Any = None
        self._coef: np.ndarray | None = None

    def fit(self, X: np.ndarray, y_ranks: np.ndarray, groups: list[int]) -> "CSRanker":
        X = np.asarray(X, dtype=float)
        y = np.asarray(y_ranks, dtype=float)
        if len(X) >= self.min_samples_lgb:
            try:
                import lightgbm as lgb  # type: ignore
                # Cible entière 0..4 (quintiles transversaux) requise par LambdaRank
                y_int = np.clip(np.floor(y * 5.0).astype(int), 0, 4)
                model = lgb.LGBMRanker(
                    objective="lambdarank",
                    n_estimators=120,
                    learning_rate=0.03,
                    max_depth=4,
                    num_leaves=15,
                    min_child_samples=max(20, min(50, len(X) // 10)),
                    subsample=0.7,
                    colsample_bytree=0.7,
                    random_state=42,
                    verbose=-1,
                )
                model.fit(X, y_int, group=groups)
                self._lgb = model
                self.backend = "lightgbm"
                return self
            except Exception:  # noqa: BLE001 — repli Ridge numpy pur si lightgbm absent
                pass

        Xc = X - 0.5
        yc = y - 0.5
        k = Xc.shape[1]
        self._coef = np.linalg.solve(Xc.T @ Xc + self.alpha_ridge * np.eye(k), Xc.T @ yc)
        self.backend = "ridge_numpy"
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        if self._lgb is not None:
            return np.asarray(self._lgb.predict(X), dtype=float)
        if self._coef is None:
            return np.zeros(len(X), dtype=float)
        return (X - 0.5) @ self._coef


def tailler_par_confiance(w_base: np.ndarray, scores: np.ndarray,
                          amplitude: float = 0.4) -> np.ndarray:
    """Modulation douce du sizing ∈ [1 - amplitude, 1 + amplitude] préservant la somme."""
    w = np.asarray(w_base, dtype=float).copy()
    tot = float(w.sum())
    if tot <= 0 or len(w) < 2:
        return w
    amp = max(0.0, min(0.8, float(amplitude)))
    r = cs_rank(scores)                                # ∈ [0, 1], centré à 0.5
    mult = 1.0 + amp * (2.0 * r - 1.0)                 # ∈ [1 - amp, 1 + amp]
    w2 = np.clip(w * mult, 0.0, None)
    s = float(w2.sum())
    return w2 * (tot / s) if s > 0 else w


def evaluer_ranker_oos(
    A: np.ndarray,
    *,
    horizon: int = 21,
    step: int = 21,
    min_train_steps: int = 12,
) -> dict[str, Any]:
    """Walk-forward purgé (entraînement strictement ≤ t - horizon). Rend RankIC OOS & t-stat."""
    T = A.shape[1]
    coupes: list[tuple[int, np.ndarray, np.ndarray]] = []
    for t in range(252, T - horizon, max(1, step)):
        X, ok = features_coupe(A, t)
        fut = np.where(ok & np.isfinite(A[:, t + horizon]) & (A[:, t] > 0),
                       A[:, t + horizon] / np.where(A[:, t] > 0, A[:, t], 1.0) - 1.0, np.nan)
        ok2 = ok & np.isfinite(fut)
        if int(ok2.sum()) >= 5:
            coupes.append((t, X[ok2], cs_rank(fut[ok2])))

    if len(coupes) <= min_train_steps:
        return {"disponible": False, "motif": "historique insuffisant"}

    ics: list[float] = []
    backend = "ridge_numpy"
    for i in range(min_train_steps, len(coupes)):
        t_cur, X_te, y_te = coupes[i]
        tr = [(X, y) for (t_tr, X, y) in coupes[:i] if t_tr <= t_cur - horizon]
        if len(tr) < 5:
            continue
        X_tr = np.vstack([x for x, _ in tr])
        y_tr = np.concatenate([y for _, y in tr])
        groups = [len(x) for x, _ in tr]
        rk = CSRanker().fit(X_tr, y_tr, groups)
        backend = rk.backend
        pred = cs_rank(rk.predict(X_te))
        if np.std(pred) > 1e-9 and np.std(y_te) > 1e-9:
            ics.append(float(np.corrcoef(pred, y_te)[0, 1]))

    if not ics:
        return {"disponible": False, "motif": "aucune coupe OOS évaluable"}
    arr = np.asarray(ics, float)
    mean_ic = float(arr.mean())
    sd = float(arr.std(ddof=1)) if len(arr) > 1 else 0.0
    t_stat = float(mean_ic / (sd / np.sqrt(len(arr)))) if sd > 0 else 0.0
    return {
        "disponible": True,
        "backend": backend,
        "n_coupes_oos": len(ics),
        "rank_ic_mean": round(mean_ic, 4),
        "t_stat": round(t_stat, 2),
    }


def moduler_poids_par_ranker(
    A: np.ndarray,
    w_base: np.ndarray,
    *,
    amplitude: float = 0.35,
    horizon: int = 21,
    step: int = 21,
    min_train_steps: int = 10,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Auto-gating causal : module `w_base` via `CSRanker` uniquement si RankIC OOS > 0."""
    w = np.asarray(w_base, dtype=float)
    if A.ndim != 2 or A.shape[0] < 5 or A.shape[1] < 260 + horizon or len(w) != A.shape[0]:
        return w, {"actif": False, "motif": "panel insuffisant"}

    oos = evaluer_ranker_oos(A, horizon=horizon, step=step, min_train_steps=min_train_steps)
    if not oos.get("disponible") or float(oos.get("rank_ic_mean", 0.0)) <= 0.0:
        return w, {
            "actif": False,
            "motif": "RankIC OOS <= 0 (garde-fou actif)",
            "rank_ic_oos": oos.get("rank_ic_mean"),
            "t_stat": oos.get("t_stat"),
        }

    T = A.shape[1]
    X_list: list[np.ndarray] = []
    y_list: list[np.ndarray] = []
    groups: list[int] = []
    for t in range(252, T - horizon, max(1, step)):
        Xt, ok = features_coupe(A, t)
        fut = np.where(ok & np.isfinite(A[:, t + horizon]) & (A[:, t] > 0),
                       A[:, t + horizon] / np.where(A[:, t] > 0, A[:, t], 1.0) - 1.0, np.nan)
        ok2 = ok & np.isfinite(fut)
        if int(ok2.sum()) >= 5:
            X_list.append(Xt[ok2])
            y_list.append(cs_rank(fut[ok2]))
            groups.append(int(ok2.sum()))

    if not X_list:
        return w, {"actif": False, "motif": "aucune coupe d'entraînement"}

    rk = CSRanker().fit(np.vstack(X_list), np.concatenate(y_list), groups)
    X_now, ok_now = features_coupe(A, T - 1)
    if int(ok_now.sum()) < 3:
        return w, {"actif": False, "motif": "coupe courante invalide"}

    scores = np.where(ok_now, rk.predict(X_now), np.nan)
    w_mod = tailler_par_confiance(w, scores, amplitude=amplitude)
    return w_mod, {
        "actif": True,
        "backend": rk.backend,
        "rank_ic_oos": oos["rank_ic_mean"],
        "t_stat": oos["t_stat"],
        "n_coupes_oos": oos["n_coupes_oos"],
        "amplitude": amplitude,
    }
