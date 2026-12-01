"""API FastAPI — sert les payloads au front (aucune logique de trading ici).

Requiert fastapi + uvicorn (ton env). Lancer :  uvicorn apps.api.main:app --reload
En offline, les routes renvoient le snapshot synthétique ; en prod, brancher l'état live.
"""

from __future__ import annotations

import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from apps.api.snapshot import build_snapshot

# --- Journalisation fichier (logs/app.log, rotation 2 Mo × 5) pour suivi & investigation ---
_LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
_LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s : %(message)s",
    handlers=[RotatingFileHandler(_LOG_DIR / "app.log", maxBytes=2_000_000, backupCount=5),
              logging.StreamHandler()],
)
log = logging.getLogger("quant.api")
for _noisy in ("watchfiles", "watchfiles.main"):   # silence le rechargeur (logs propres)
    logging.getLogger(_noisy).setLevel(logging.WARNING)

app = FastAPI(title="Quant Trading API", version="0.1.0")
# CORS verrouillé par défaut sur localhost (l'API n'a pas d'auth). Élargir EXPLICITEMENT via
# QUANT_CORS_ORIGINS="https://mon-domaine" si tu exposes l'API (jamais "*" sur réseau ouvert).
# 3001 est autorisé au même titre que 3000 : Next bascule tout seul sur 3001 quand 3000 est
# pris, et l'omettre transformait un simple décalage de port en panne totale et muette — page
# affichée, requêtes refusées par le CORS avant d'être émises, navigateur rapportant une panne
# réseau anonyme (07/09). On reste strictement en localhost : aucune surface réseau ajoutée.
_cors_env = os.environ.get("QUANT_CORS_ORIGINS",
                           "http://localhost:3000,http://127.0.0.1:3000,"
                           "http://localhost:3001,http://127.0.0.1:3001,"
                           "http://localhost:8080")
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] or ["http://localhost:3000"]
app.add_middleware(CORSMiddleware, allow_origins=_cors_origins, allow_methods=["*"],
                   allow_headers=["*"])

# Jeton partagé pour les endpoints en écriture (webhook). Si non défini → accès LOCALHOST uniquement.
_WEBHOOK_TOKEN = os.environ.get("QUANT_WEBHOOK_TOKEN", "")


def _webhook_authorized(request: Request) -> bool:
    if _WEBHOOK_TOKEN:
        # Comparaison à temps constant : `==` s'arrête au premier caractère différent. En
        # OCTETS : sur deux `str`, `compare_digest` lève TypeError dès qu'un caractère n'est
        # pas ASCII — un en-tête hostile donnerait une 500 au lieu d'un refus (revue #468).
        import hmac
        recu = request.headers.get("X-Webhook-Token", "").encode("utf-8", "surrogateescape")
        return hmac.compare_digest(recu, _WEBHOOK_TOKEN.encode("utf-8", "surrogateescape"))
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1", "localhost")


@app.middleware("http")
async def _log_requests(request: Request, call_next):
    """Journalise chaque requête (chemin, statut, durée) et capture les erreurs."""
    t0 = time.time()
    try:
        resp = await call_next(request)
    except Exception as e:  # noqa: BLE001
        log.exception("ERREUR %s %s : %s", request.method, request.url.path, e)
        return JSONResponse(status_code=500, content={"error": "erreur interne du serveur"})
    dt = (time.time() - t0) * 1000
    lvl = logging.WARNING if resp.status_code >= 400 else logging.INFO
    log.log(lvl, "%s %s → %s (%.0f ms)", request.method, request.url.path, resp.status_code, dt)
    return resp

import threading
from datetime import UTC

_CACHE: dict | None = None
_CACHE_TS: float = 0.0
_TTL_S = 900  # 15 min : aligne le rafraîchissement serveur sur le flux différé
_BUILDING = False
_BUILD_STARTED_TS: float = 0.0
_BUILD_TIMEOUT_S = max(60, int(os.environ.get("QUANT_SNAPSHOT_TIMEOUT_S", "420")))
_BUILD_LOCK = threading.Lock()
_SNAP_FILE = Path(__file__).resolve().parents[2] / ".cache" / "snapshot.pkl"


def _building_actif() -> bool:
    """True si une reconstruction tourne activement ; libère automatiquement un verrou figé."""
    global _BUILDING, _BUILD_STARTED_TS
    if not _BUILDING:
        return False
    if _BUILD_STARTED_TS > 0 and (time.time() - _BUILD_STARTED_TS) > _BUILD_TIMEOUT_S:
        log.warning("snapshot watchdog : build figé > %ds → verrou libéré", _BUILD_TIMEOUT_S)
        _BUILDING = False
        _BUILD_STARTED_TS = 0.0
        return False
    return True
# Version du cache = HASH du code qui construit le snapshot (snapshot.py + payloads.py). Auto-calculé →
# tout changement de code invalide le cache disque, sans bump manuel (fin du risque humain). Repli
# horodaté si la lecture des sources échoue.
def _snap_version() -> str:
    import hashlib
    h = hashlib.sha256()
    here = Path(__file__).resolve().parent
    for fn in ("snapshot.py", "payloads.py"):
        try:
            h.update((here / fn).read_bytes())
        except OSError:
            return "fallback-no-source"
    return "auto-" + h.hexdigest()[:12]


_SNAP_VERSION = _snap_version()


def _load_disk() -> tuple[dict | None, float]:
    try:
        from packages.common import safe_pickle
        d = safe_pickle.load(_SNAP_FILE)                # durci : anti-symlink + perms + hash optionnel
        if d.get("version") != _SNAP_VERSION:           # code changé → ignore l'ancien cache
            return None, 0.0
        return d["snap"], float(d["ts"])
    except Exception:  # noqa: BLE001
        return None, 0.0


def _persist(snap: dict, ts: float) -> None:
    try:
        from packages.common import safe_pickle
        safe_pickle.dump({"snap": snap, "ts": ts, "version": _SNAP_VERSION}, _SNAP_FILE)  # + sidecar .sha256
    except Exception:  # noqa: BLE001
        pass


def _rebuild() -> None:
    """Reconstruit le snapshot en arrière-plan et remplace le cache (+ persiste)."""
    global _CACHE, _CACHE_TS, _BUILDING, _BUILD_STARTED_TS
    _BUILD_STARTED_TS = time.time()
    try:
        s = build_snapshot()
        ts = time.time()
        _CACHE, _CACHE_TS = s, ts
        _persist(s, ts)
        log.info("snapshot rebuilt (%.0fs ttl)", _TTL_S)
    except Exception as e:  # noqa: BLE001
        log.exception("snapshot rebuild failed: %s", e)
    finally:
        _BUILDING = False
        _BUILD_STARTED_TS = 0.0


def _lancer_rebuild_fond() -> bool:
    """Démarre un rebuild en arrière-plan s'il n'y en a pas déjà un actif."""
    global _BUILDING, _BUILD_STARTED_TS
    if _building_actif():
        return False
    with _BUILD_LOCK:
        if _building_actif():
            return False
        _BUILDING = True
        _BUILD_STARTED_TS = time.time()
        threading.Thread(target=_rebuild, daemon=True).start()
        return True


def _snap() -> dict:
    """Snapshot servi INSTANTANÉMENT depuis le cache (mémoire→disque), rafraîchi en arrière-plan
    (stale-while-revalidate) → plus jamais d'attente d'1-2 min après un redémarrage."""
    global _CACHE, _CACHE_TS, _BUILDING, _BUILD_STARTED_TS
    if _CACHE is None:                                   # 1er accès du process : tente le disque
        s, ts = _load_disk()
        if s is not None:
            _CACHE, _CACHE_TS = s, ts
    if _CACHE is None:                                   # aucun cache → build synchrone UNIQUE (verrou)
        with _BUILD_LOCK:                                # empêche 2 builds concurrents = 2× mémoire (OOM)
            if _CACHE is None:                           # double-check : un autre thread a pu finir
                _BUILDING = True
                _BUILD_STARTED_TS = time.time()
                try:
                    s = build_snapshot()
                    _CACHE, _CACHE_TS = s, time.time()
                    _persist(_CACHE, _CACHE_TS)
                finally:
                    _BUILDING = False
                    _BUILD_STARTED_TS = 0.0
        return _CACHE
    if (time.time() - _CACHE_TS) > _TTL_S and not _building_actif():
        _lancer_rebuild_fond()
    return _CACHE


@app.on_event("startup")
def _warm() -> None:
    """Au démarrage : charge le dernier snapshot du disque (service instantané) et déclenche un
    rafraîchissement en arrière-plan → le 1er chargement du site est immédiat."""
    global _CACHE, _CACHE_TS
    s, ts = _load_disk()
    if s is not None:                                    # cache valide → sert + rafraîchit en fond
        _CACHE, _CACHE_TS = s, ts
        _lancer_rebuild_fond()
    # sinon : PAS de cache → on NE lance PAS de build de fond ; la 1re requête le construira UNE
    # seule fois (sous verrou) → évite 2 builds simultanés = 2× mémoire = OOM sur grosses données.


@app.get("/health")
def health() -> dict:
    """Vivante, ET capable de servir une page MAINTENANT ? Deux questions distinctes.

    Cette route rendait `{"status": "ok"}`, une constante : le « ✓ API 200 » de `make up`
    ne distinguait pas une API prête d'une API dont la première requête va déclencher une
    construction de snapshot de une à trois minutes — pendant laquelle chaque page reste
    sur ses squelettes et l'utilisateur lit « ça ne se charge pas ».

    NE DÉCLENCHE AUCUNE CONSTRUCTION, et c'est la propriété qui compte : elle lit l'état
    du cache, elle n'appelle NI `_snap()` NI `build_snapshot()`. Un contrôle de santé qui
    provoquerait le travail qu'il mesure serait le voyant qui allume l'incendie qu'il
    signale — un test d'AST l'interdit désormais.
    """
    from apps.api.sante import sante
    pret = _CACHE is not None
    en_cours = _BUILDING and _building_actif()
    return sante(pret, en_cours,
                 age_s=round(time.time() - _CACHE_TS, 1) if pret else None,
                 ttl_s=_TTL_S)


@app.post("/api/refresh")
def trigger_refresh(request: Request) -> dict:
    """Déclenche manuellement un rafraîchissement du snapshot en arrière-plan (sans SSH)."""
    if not _authorized(request):
        return JSONResponse(status_code=403, content={"error": "non autorisé"})
    started = _lancer_rebuild_fond()
    return {
        "started": started,
        "building": _building_actif(),
        "age_s": round(time.time() - _CACHE_TS, 1) if _CACHE is not None else None,
    }


@app.get("/api/meta")
def meta() -> dict:
    return _snap()["meta"]


@app.get("/api/dashboard")
def dashboard() -> dict:
    d = dict(_snap()["dashboard"])
    d.pop("chart_series", None)      # lourd & inutile ici (utilisé par Positions/Trades/Live)
    # ÂGE DU SNAPSHOT, MESURÉ CÔTÉ SERVEUR. Le front ne peut pas le déduire :
    # il ne connaît que l'instant de SA requête, et l'API répond depuis un cache
    # vieux d'au plus `_TTL_S`. Sans ce champ, le bandeau « LIVE » mesurait
    # l'aller-retour réseau et affichait « il y a 1s » sur des positions vendues
    # un quart d'heure plus tôt.
    #
    # Âge RELATIF, jamais un horodatage absolu : un epoch obligerait le navigateur
    # à croire sa propre horloge, qui dérive. Le front ajoute le temps écoulé
    # depuis la réponse — aucune synchronisation requise.
    d["snapshot_age_s"] = max(0.0, round(time.time() - _CACHE_TS, 1))
    d["snapshot_ttl_s"] = _TTL_S
    # « PÉRIMÉ » ET « EN TRAIN D'ÊTRE REFAIT » NE SONT PAS LA MÊME CHOSE. Sans ce champ,
    # le bandeau affichait DIFFÉRÉ pendant les deux minutes où le serveur reconstruisait
    # justement — un mot alarmant sur une situation normale. Or l'alarme a un coût : à
    # force de crier au loup sur le cas ordinaire, elle cesse d'être lue le jour où la
    # reconstruction ÉCHOUE vraiment. Mesuré le 22/09 : trois quarts d'heure de DIFFÉRÉ
    # sans un seul `snapshot rebuild failed` au journal.
    #
    # La reconstruction n'étant déclenchée QUE par une requête, « périmé ET aucun
    # rebuild en cours » devient un état qui ne devrait pas exister — donc un signal.

    # Vocabulaire repris de `apps.api.sante`, pour que /health et le bandeau ne
    # décrivent pas le même serveur avec deux mots différents.
    from apps.api.sante import etat
    d["snapshot_etat"] = etat(cache_present=True, construction=_BUILDING)
    return d


_PF_CACHE: dict | None = None
_PF_TS: float = 0.0


def _compte_courtier(nom: str, configure: bool, fabrique) -> dict:
    """DEUX appels et pas un de plus : `equity` et `positions_detailed`.

    Le snapshot en fait cinq par courtier (ordres, ordres ouverts, historique d'equity,
    OHLCV crypto) — utiles pour les pages Trades et Crypto, inutiles pour savoir où en
        est le portefeuille MAINTENANT. C'est ce qui rend cette route assez légère
    pour être
    appelée toutes les 30 s alors que le snapshot demande 30 à 60 s.

    Un courtier qui lève rend `ok=False` AVEC son motif : l'agrégation en fera un total
    marqué incomplet, jamais un compte à zéro."""
    d = {"nom": nom, "configure": configure, "ok": False,
         "equity": None, "positions": [], "error": None}
    if not configure:
        d["error"] = "clés absentes (.env)"
        return d
    try:
        b = fabrique()
        d["equity"] = round(float(b.equity()), 2)
        d["positions"] = b.positions_detailed()
        d["ok"] = True
    except Exception as e:  # noqa: BLE001 — un courtier muet ne prive pas l'autre
        d["error"] = str(e)[:160]
    return d


def _lire_courtiers() -> list[dict]:
    """Lecture directe des deux places. Aucun snapshot, aucune base de prix."""
    import os

    from packages.execution.venues import venue_crypto

    def _alpaca():
        from packages.execution.alpaca_broker import AlpacaBroker
        return AlpacaBroker(paper=True)
    vc = venue_crypto()
    cles_alp = bool(os.environ.get("ALPACA_API_KEY")
                    and os.environ.get("ALPACA_API_SECRET"))
    return [_compte_courtier("Alpaca", cles_alp, _alpaca),
            _compte_courtier(vc.nom, vc.configuree(), lambda: vc.broker(dry_run=False))]


@app.get("/api/portefeuille")
def portefeuille() -> dict:
    """Le portefeuille RÉEL, lu chez le courtier — SANS jamais construire le snapshot.

    C'est tout l'intérêt de la route, et c'est un invariant testé : `_snap()` déclenche
        une construction de 30 à 60 s, ce qui interdirait tout rafraîchissement
    court. Ici la
    fraîcheur est bornée par `FRAICHEUR_S` (20 s), partagée entre tous les onglets pour
    que dix pages ouvertes ne fassent pas dix fois les appels courtier.

        `age_s` est rendu comme dans `/api/dashboard` : un ÂGE relatif, jamais un
    horodatage
    absolu — le navigateur n'a pas à croire sa propre horloge, qui dérive.
    """
    global _PF_CACHE, _PF_TS
    from apps.api.portefeuille import FRAICHEUR_S, agreger, bloc_bot, message
    from packages.execution.bots_tiers import lire_tous
    age = time.time() - _PF_TS
    if _PF_CACHE is None or age > FRAICHEUR_S:
        # Bots TIERS (« XIII indic ») : une clé À PART, jamais dans le total du robot.
        _PF_CACHE = {**agreger(_lire_courtiers()),
                     "bots": [bloc_bot(b) for b in lire_tous(historique=False)]}
        _PF_TS, age = time.time(), 0.0
    return {**_PF_CACHE, "age_s": max(0.0, round(age, 1)),
            "fraicheur_s": FRAICHEUR_S, "resume": message(_PF_CACHE)}


@app.get("/api/intro")
def intro() -> dict:
    """Chiffres du rideau d'entrée — dérivés du snapshot, jamais saisis.

    Exposé comme une route pour une raison : `dump_static.py` fige chaque route en JSON,
    donc le site statique reçoit les mêmes chiffres que le local, rafraîchis par
    la même construction quotidienne. Ni second pipeline, ni fichier à la main.
    """
    return _snap().get("intro") or {"disponible": False, "motif": "section absente"}


@app.get("/api/screener")
def screener() -> dict:
    return _snap()["screener"]


@app.get("/api/screen")
def screen() -> dict:
    return _snap()["screen"]


@app.get("/api/crypto_cockpit")
def crypto_cockpit() -> dict:
    return _snap().get("crypto_cockpit", {"available": False})


@app.get("/api/ticker")
def ticker() -> dict:
    return _snap().get("ticker", {"available": False})


def _dernier_mot(recs: list[dict]) -> list[dict]:
    """Un enregistrement par facteur : le plus récent. Les lignes sans facteur passent
    telles quelles — elles ne prétendent pas décrire un état, juste un essai."""
    dernier: dict[str, dict] = {}
    autres: list[dict] = []
    for r in recs:
        facteur = r.get("facteur")
        if not facteur:
            autres.append(r)
            continue
        connu = dernier.get(str(facteur))
        if connu is None or str(r.get("date") or "") >= str(connu.get("date") or ""):
            dernier[str(facteur)] = r
    return [*dernier.values(), *autres]


@app.get("/api/failures")
def failures() -> dict:
    """Registre des négatifs (Negative Results Registry) — lu directement du ledger.

    Autorité par la transparence : chaque hypothèse rejetée est citable/reproductible.
    """
    from collections import Counter

    from packages.research.ledger import read_records
    recs = read_records()
    # LE LEDGER EST APPEND-ONLY : rouvrir une hypothèse s'y écrit en AJOUTANT une ligne,
    # jamais en corrigeant l'ancienne — c'est la trace qui fait sa valeur. Mais le
    # registre des négatifs doit montrer l'ÉTAT COURANT : sans ce dédoublonnage, une
    # hypothèse rejetée puis rouverte resterait affichée comme rejetée pour toujours.
    # Vu le 09/09 sur `allocation_mean_cvar`, dont le rejet reposait sur des séries de
    # prix depuis réparées. Le dernier mot par facteur, l'historique reste au fichier.
    rejected = [r for r in _dernier_mot(recs) if r.get("statut") == "rejete"]
    # LES DEUX CÔTÉS DU REGISTRE — on ne peut pas juger un taux de réussite en n'en
    # voyant qu'un. Publier « 6 rejetées » sans dire combien ont été essayées laisse
    # croire soit à une rigueur écrasante, soit à un projet qui ne trouve jamais rien :
    # les deux lectures sont fausses, et rien ne permettait de trancher.
    # `items` reste les seuls rejets (c'est le contrat de /echecs) ; le décompte
    # complet part à côté, et /methode l'affiche en entier.
    # ÉTAT COURANT aussi pour les promus (06/10) : compter toutes les lignes affichait
    # encore « promu » trois facteurs requalifiés « rejete » (DSR 0,0 à 0,01).
    courant = _dernier_mot(recs)
    par_statut = Counter(str(r.get("statut") or "inconnu") for r in courant)
    promus = [r for r in courant if r.get("statut") == "promu"]
    return {"available": bool(rejected), "n_total": len(recs),
            "n_rejected": len(rejected), "items": rejected,
            "par_statut": dict(par_statut),
            "n_promus": len(promus), "promus": promus}


@app.get("/api/preset_ledger")
def preset_ledger() -> dict:
    """Journal détaillé du preset (trades + P&L réel) qui justifie la perf du dashboard."""
    return _snap().get("preset_ledger", {"available": False})


@app.get("/api/portfolio")
def portfolio() -> dict:
    return _snap()["portfolio"]


class PortfolioAnalysisPosition(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    weight: float = Field(gt=0, le=1)


class PortfolioAnalysisRequest(BaseModel):
    positions: list[PortfolioAnalysisPosition] = Field(min_length=1, max_length=40)
    years: int = Field(default=5, ge=1, le=15)


@app.post("/api/portfolio/analyze")
def analyze_user_portfolio(body: PortfolioAnalysisRequest, request: Request) -> dict:
    """Analyse locale read-only ; aucune persistance et aucun chemin d'exécution."""
    if not _webhook_authorized(request):
        return {"available": False, "reason": "endpoint local uniquement"}
    from packages.portfolio.user_analysis import analyze
    rows = [{"symbol": row.symbol, "weight": row.weight} for row in body.positions]
    series = ((_snap().get("dashboard") or {}).get("chart_series") or {})
    return analyze(rows, years=body.years, series_by_symbol=series)


class PortfolioSentimentRequest(BaseModel):
    positions: list[PortfolioAnalysisPosition] = Field(min_length=1, max_length=40)


@app.post("/api/portfolio/sentiment")
def portfolio_sentiment(body: PortfolioSentimentRequest, request: Request) -> dict:
    """Sentiment & news du portefeuille FOURNI, pondéré par ses poids. Read-only.

    Même contrat que `/analyze` : rien n'est conservé, aucun chemin d'exécution. En
    particulier l'historique de sentiment est LU et jamais écrit (`history.delta`) —
    un portefeuille de passage n'a pas à déplacer la référence du robot.
    """
    if not _webhook_authorized(request):
        return {"available": False, "reason": "endpoint local uniquement"}
    import os

    from packages.portfolio.user_analysis import charger_series
    from packages.sentiment.portefeuille import analyse

    rows = [{"symbol": p.symbol.upper(), "weight": p.weight} for p in body.positions]
    symboles = [r["symbol"] for r in rows]
    try:                                   # séries = repli momentum quand aucune news
        series, _alias, _manquants = charger_series(symboles, years=1)
    except Exception:  # noqa: BLE001
        series = {}
    return analyse(rows, use_news=os.environ.get("QUANT_NEWS") == "1", series=series)


class ProfilInvestisseur(BaseModel):
    """Réponses du questionnaire, transmises À CHAQUE APPEL et jamais conservées.

    Même contrat que `/api/profil` : le front garde le profil dans son navigateur, l'API
    ne fait qu'un calcul avec ce qu'on lui passe. Aucune écriture, aucune session.
    """
    horizon_annees: float = Field(ge=0, le=60)
    perte_max_toleree: float = Field(ge=0.01, le=0.9)
    part_du_patrimoine: float = Field(ge=0, le=1)
    besoin_liquidite: float = Field(default=0.0, ge=0, le=1)
    revenus_stables: bool = True
    experience_annees: float = Field(default=0.0, ge=0, le=60)


class RecommendationRequest(BaseModel):
    n: int = Field(default=15, ge=3, le=30)
    years: int = Field(default=5, ge=1, le=15)
    max_weight: float = Field(default=0.20, gt=0, le=1)
    profil: ProfilInvestisseur | None = None
    # 0 = filtre désactivé. La valeur par défaut suit le gate QUANT_EARNINGS du snapshot :
    # deux réglages concurrents pour la même source finiraient par diverger.
    blackout_resultats: int | None = Field(default=None, ge=0, le=30)
    # Positions détenues : servent UNIQUEMENT au chemin de moindre effort (quels mouvements
    # achètent le plus de risque évité). Elles n'influencent pas la sélection.
    positions: list[PortfolioAnalysisPosition] | None = None
    # Préférences sectorielles : des CONTRAINTES personnelles (exclure, planchers,
    # plafonds). Transmises à chaque appel comme le profil, jamais conservées.
    preferences: dict | None = None


@app.post("/api/portfolio/recommend")
def recommend_universe(body: RecommendationRequest, request: Request) -> dict:
    """Univers RECOMMANDÉ : sélection issue du screening du jour, poids par les moteurs de risque.

    Distinct de `optimal_allocation`, qui répartit le risque sur les lignes DÉJÀ détenues
    (`snapshot.py` : `corr_syms = held[:12]`) et ne peut donc rien proposer de nouveau.
    Read-only, aucune persistance, aucun chemin d'exécution — comme `/analyze`.
    """
    if not _webhook_authorized(request):
        return {"available": False, "reason": "endpoint local uniquement"}
    from packages.portfolio.filtre_resultats import FENETRE_DEFAUT
    from packages.portfolio.recommendation import recommander
    defaut = FENETRE_DEFAUT if os.environ.get("QUANT_EARNINGS") == "1" else 0
    fenetre = defaut if body.blackout_resultats is None else body.blackout_resultats
    snap = _snap()
    ml = snap.get("ml") or {}
    # Le régime module l'EXPOSITION (jamais le choix des titres) et seulement vers le bas ;
    # le score ML n'entre que dans « Conviction », pondéré par son AUC converti en IC.
    return recommander(snap.get("screen") or {}, n=body.n, years=body.years,
                       plafond=body.max_weight,
                       profil=body.profil.model_dump() if body.profil else None,
                       blackout_resultats=fenetre,
                       regime=(snap.get("regime") or {}).get("macro_real") or snap.get("regime"),
                       ml_scores={r.get("symbol"): r.get("ml_score") or r.get("ml")
                                  for r in (ml.get("rows") or [])},
                       ml_auc=ml.get("auc") if ml.get("edge_ok") else None,
                       positions={p.symbol.upper(): p.weight for p in (body.positions or [])},
                       preferences=body.preferences)


def _realise(_real: dict) -> dict:
    """Le réalisé du compte, à côté du latent. Indisponible ⇒ on le DIT.

    Un panneau muet se lirait « zéro réalisé », c'est-à-dire « aucun trade soldé » —
    faux, et dans le sens rassurant.
    """
    try:
        from apps.api.journal_payload import realise_compte
        from packages.storage import SqliteTradeJournal
        return {"disponible": True, **realise_compte(SqliteTradeJournal())}
    except Exception as e:  # noqa: BLE001
        return {"disponible": False, "motif": str(e)[:80]}


@app.get("/api/execution_status")
def execution_status() -> dict:
    """Cockpit d'exécution temps réel : marché NYSE, cadence, 5 garde-fous, poches et secteurs."""
    from apps.api.execution_status import construire_execution_status
    return construire_execution_status(_snap())


@app.get("/api/positions")
def positions() -> dict:
    from packages.execution.live_guards import etat_courant
    snap = _snap()
    dash = snap["dashboard"]
    real = snap["live"]["real"]
    try:
        from packages.storage import SqliteTradeJournal
        realized = SqliteTradeJournal().realized_summary()
    except Exception as exc:  # noqa: BLE001
        realized = {"n_closed": 0, "pnl": None, "error": str(exc)[:80]}
    return {"real_positions": real.get("positions", []),    # positions RÉELLES (tous comptes)
            "realise": _realise(real),                      # encaissé, à côté du latent
            "connected": real.get("connected", False),
            "accounts": {"alpaca": real.get("alpaca", {}), "crypto": real.get("crypto", {})},
            "realized": realized,                            # journal complet, lots clos
            "min_position": dash.get("min_position"),        # plancher de ligne → affiché par le front
            "alloc_capital": dash.get("alloc_capital", {}),
            "preset_allocation": dash.get("preset_allocation", []),  # cible modèle → écart de réplication
            "preset_diagnostic": dash.get("preset_diagnostic"),      # portes régime/ampleur/DD-target
            "as_of": dash.get("as_of"),                              # fraîcheur du snapshot modèle
            "earnings_risk": dash.get("earnings_risk", []),          # résultats imminents (risque binaire)
            "series": dash.get("chart_series", {}),
            "markers": dash.get("real_markers", {}),
            "kill_switch": etat_courant()}               # même règle que le run (live_guards)


@app.get("/api/performance")
def performance() -> dict:
    """Courbe d'equity RÉELLE vs S&P 500 / Nasdaq 100 / Bitcoin, replacés sur le capital
    de départ (donc lisibles en dollars). Une référence introuvable dans les bases est
    NOMMÉE dans `ecartees`, jamais simulée : on ne compare pas un compte réel à
    un indice inventé."""
    from apps.api.performance import payload
    return payload()


@app.get("/api/object/{obj_type}/{obj_id}")
def object_360(obj_type: str, obj_id: str) -> dict:
    """Endpoint ONTOLOGIQUE générique : un objet métier + ses relations résolues.

    (instrument/NVDA → screen+ranking+fondamentaux+sentiment+position+cible ;
    portfolio/main → cible vs réel + risque + régime.) Pure projection du snapshot
    en cache — aucun recalcul. Type/id inconnu → available: False (jamais 500)."""
    from packages.ontology import resolve
    obj = resolve(_snap(), obj_type, obj_id)
    return obj if obj is not None else {
        "available": False, "type": obj_type, "id": obj_id,
        "reason": "objet inconnu (type non enregistré ou id absent du snapshot)"}


def _snap_si_pret() -> dict | None:
    """Le snapshot s'il est DÉJÀ en cache — JAMAIS construit à la demande.

    Même principe que `/health` : une lecture ne doit pas déclencher le travail qu'elle
    observe. `/api/journal` ne vit que dans SQLite ; lui faire attendre une construction
    de snapshot d'une à trois minutes pour enrichir son latent rendrait la page
    indisponible pour un agrément. Sans cache, les prix manquent et les lots partent en
    « sans prix » — ce que le payload DIT plutôt que de les valoriser au hasard.
    """
    return _CACHE


def _positions_reelles(bloquant: bool) -> list[dict]:
    """Les positions du courtier, à plat. `bloquant=False` n'attend aucune construction."""
    snap = _snap() if bloquant else _snap_si_pret()
    if snap is None:
        return []
    real = (snap.get("live") or {}).get("real") or {}
    return [pos for compte in ("alpaca", "crypto")
            for pos in ((real.get(compte) or {}).get("positions", []) or [])]


def _prix_courants(bloquant: bool = True) -> dict:
    """Derniers prix connus, par symbole, depuis les positions RÉELLES du courtier.

    Ce sont les seuls prix dont on ait besoin : on ne valorise que ce qu'on détient. En
    cas d'échec (courtier injoignable, snapshot indisponible) on renvoie un dict VIDE —
    les lots partent alors en « sans prix » et sont exclus, plutôt que valorisés au
    hasard.
    """
    try:
        out: dict[str, float] = {}
        for pos in _positions_reelles(bloquant):
            px = pos.get("last") or pos.get("price")
            if pos.get("symbol") and px:
                out[pos["symbol"]] = float(px)
        return out
    except Exception:  # noqa: BLE001
        return {}


def _qtes_courtier(bloquant: bool = True) -> dict:
    """Quantités RÉELLEMENT détenues, par symbole, telles que le courtier les rapporte."""
    try:
        out: dict[str, float] = {}
        for pos in _positions_reelles(bloquant):
            if pos.get("symbol"):
                out[pos["symbol"]] = float(pos.get("qty") or 0.0)
        return out
    except Exception:  # noqa: BLE001
        return {}


@app.get("/api/journal")
def journal_roundtrips() -> dict:
    """Le journal, sur ses DEUX périmètres — le robot, et tout l'historique du compte.

    RÉCONCILIATION DU 21/09. Deux implémentations coexistaient : l'une rendait
    l'historique local COMPLET (imports Alpaca compris) avec un champ d'origine, l'autre
    le seul périmètre du ROBOT avec latent, frais et matérialité. Elles ne répondaient
    pas à la même question — « qu'a fait ce compte » et « qu'a fait mon robot » — et
    choisir entre les deux aurait supprimé une réponse légitime.

    Les deux sont donc publiées : `rows` reste le périmètre ROBOT (tous les taux et
    espérances de la page s'y rapportent, inchangés), `rows_tous` porte l'historique
    entier, chaque ligne étiquetée par son ORIGINE. Le total de chaque périmètre est
    dans `stats.perimetre`.

    Lecture SQLite seulement : cette route ne contacte aucun courtier et ne construit
    JAMAIS le snapshot lourd — elle doit répondre même si Alpaca est lent ou muet.
    """
    try:
        from apps.api.journal_payload import construire
        from packages.storage import SqliteTradeJournal
        # NON BLOQUANT : le latent est un agrément, la disponibilité de la page est un
        # contrat. Sans snapshot en cache, les lots partent « sans prix » et le payload
        # le dit — il ne les valorise pas au hasard, et il ne fait pas attendre.
        return construire(SqliteTradeJournal(),
                          _prix_courants(bloquant=False), _qtes_courtier(bloquant=False))
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": str(e)[:80], "rows": [],
                "ouverts": [], "stats": {}}


@app.get("/api/trades")
def trades() -> dict:
    snap = _snap()
    d = snap["dashboard"]
    real = snap["live"]["real"]
    return {"real_trades": real.get("trades", []),          # ordres RÉELS exécutés (Alpaca + Bitmart)
            "real_open_orders": real.get("open_orders", []),  # ordres RÉELS en attente d'exécution (non remplis)
            "connected": real.get("connected", False),
            "accounts": {"alpaca": real.get("alpaca", {}), "crypto": real.get("crypto", {})},
            "series": d.get("chart_series", {}),
            "markers": d.get("real_markers", {})}


@app.get("/api/sentiment")
def sentiment() -> dict:
    return _snap()["sentiment"]


@app.get("/api/fundamentals")
def fundamentals() -> dict:
    return _snap()["fundamentals"]


@app.get("/api/universe")
def universe() -> dict:
    return _snap()["universe"]


@app.get("/api/data")
def data() -> dict:
    return _snap()["data"]


@app.get("/api/themes")
def themes() -> dict:
    return _snap()["themes"]


@app.get("/api/ml")
def ml() -> dict:
    return _snap()["ml"]


@app.get("/api/live")
def live() -> dict:
    snap = _snap()
    return {**snap["live"], "series": snap["dashboard"].get("chart_series", {})}


@app.get("/api/conviction")
def conviction() -> dict:
    return _snap()["conviction"]


@app.get("/api/investors")
def investors() -> dict:
    return _snap()["investors"]


_MACRO: dict | None = None
_MACRO_TS: float = 0.0


@app.get("/api/macro")
def macro() -> dict:
    """Données macro chiffrées (FRED) — cache 6 h (séries publiées quotidiennement au plus)."""
    global _MACRO, _MACRO_TS
    if _MACRO is None or (time.time() - _MACRO_TS) > 21600:
        from packages.macro import macro_snapshot
        from packages.macro.imf import imf_projections
        _MACRO = {"fred": macro_snapshot(), "imf": imf_projections()}
        _MACRO_TS = time.time()
    return _MACRO


_EVENTS: dict | None = None
_EVENTS_TS: float = 0.0


@app.get("/api/events")
def events() -> dict:
    """Calendrier d'événements RÉELS : résultats trimestriels (BPA/revenu estimés & annoncés) des
    sociétés de la base + positions réelles, et IPOs US (S-1/S-1/A SEC EDGAR + FMP). Cache 6 h."""
    global _EVENTS, _EVENTS_TS
    if _EVENTS is None or (time.time() - _EVENTS_TS) > 21600:
        import os
        from datetime import datetime

        from packages.events import earnings_for, upcoming_ipos
        snap = _snap()
        names: dict[str, str] = {}
        for r in (snap.get("conviction", {}).get("rows", []) + snap.get("fundamentals", {}).get("rows", [])
                  + snap.get("investors", {}).get("rows", [])):
            if r.get("symbol") and r.get("name"):
                names.setdefault(r["symbol"], r["name"])

        def _top_syms(pairs, pct=0.05, n_min=3) -> set:
            """Top 5 % (au moins n_min) d'une liste (symbole, score) — meilleurs scores d'abord."""
            p = sorted([(s, v) for s, v in pairs if s and v is not None], key=lambda x: x[1], reverse=True)
            return {s for s, _ in p[:max(n_min, round(len(p) * pct))]}

        _conv = snap.get("conviction", {}).get("rows", [])
        _scr = snap.get("screener", {}).get("rows", [])
        # TOP 5 % par lentille (ML, fondamentaux, investisseurs) + meilleures convictions globales
        top_ml = _top_syms([(r["symbol"], r.get("ml")) for r in _conv]
                           + [(r["symbol"], r.get("ml_score")) for r in _scr])
        top_fund = _top_syms([(r["symbol"], r.get("combined_score")) for r in snap.get("fundamentals", {}).get("rows", [])]
                             + [(r["symbol"], r.get("fundamental")) for r in _conv])
        top_inv = _top_syms([(r["symbol"], r.get("overall")) for r in snap.get("investors", {}).get("rows", [])]
                            + [(r["symbol"], r.get("investor")) for r in _conv])
        top_conv = _top_syms([(r["symbol"], r.get("conviction")) for r in _conv])
        # ÉTIQUETTES (pourquoi une société est suivie) — positions réelles + top scores
        tags: dict[str, list] = {}
        real_eq = {p.get("symbol") for p in snap.get("live", {}).get("real", {}).get("positions", [])
                   if p.get("symbol") and (p.get("asset_class") or "equity") in ("equity", "etf")}
        for s in real_eq:
            tags.setdefault(s, []).append("position")
        for s in top_conv:
            tags.setdefault(s, []).append("conviction")
        for s in top_ml:
            tags.setdefault(s, []).append("ML")
        for s in top_fund:
            tags.setdefault(s, []).append("fond.")
        for s in top_inv:
            tags.setdefault(s, []).append("invest.")
        # univers : on met EN TÊTE les positions + top scores (pour passer le plafond yfinance à 40)
        eq: list[str] = list(dict.fromkeys(list(tags)))
        for r in snap.get("universe", {}).get("instruments", []):
            sym = r.get("symbol"); ac = (r.get("asset_class") or "equity")
            if sym and ac in ("equity", "etf"):
                eq.append(sym); names.setdefault(sym, r.get("name", "") or "")
        eq = list(dict.fromkeys(eq))
        try:
            earn = earnings_for(eq)
        except Exception as e:  # noqa: BLE001
            log.warning("earnings_for failed: %s", e); earn = []
        for ev in earn:
            sym = ev.get("symbol", "")
            ev["name"] = names.get(sym, "")
            ev["tags"] = tags.get(sym, [])
        try:
            ipos = upcoming_ipos()
        except Exception as e:  # noqa: BLE001
            log.warning("upcoming_ipos failed: %s", e); ipos = []
        # FENÊTRE D'EXCLUSION — publiée pour que le calendrier puisse la DIRE.
        #
        # La recommandation écarte déjà les candidats dont les résultats tombent dans les
        # jours qui viennent : un résultat trimestriel est un tirage binaire, pas un signal.
        # Mais le lien n'était visible d'aucun côté — le calendrier ne disait pas « ce titre
        # est en ce moment écarté des recommandations », et la recommandation ne disait pas
        # « écarté à cause d'une publication mardi ». On publie donc LA MÊME constante, pas
        # une copie : deux nombres qui dériveraient l'un de l'autre seraient pires que rien.
        from packages.portfolio.filtre_resultats import (
            FENETRE_DEFAUT as _fenetre_blackout,
        )
        _EVENTS = {"available": bool(earn or ipos), "earnings": earn, "ipos": ipos,
                   "blackout_jours": _fenetre_blackout,
                   "n_symbols": len(eq), "fmp": bool(os.environ.get("FMP_API_KEY")),
                   "fmp_earnings": any(e.get("source") == "FMP" for e in earn),
                   "fmp_ipos": any(p.get("source") == "FMP" for p in ipos),
                   "as_of": datetime.now(UTC).isoformat()}
        _EVENTS_TS = time.time()
    return _EVENTS


@app.get("/api/overlays")
def overlays(ticker: str = "") -> dict:
    """Overlays graphiques (marqueurs ▲▼, cônes de risque, blackouts) écrits par le serveur MCP
    TradingView → lus par lightweight-charts. Display-only (jamais utilisé par backtest/ML)."""
    from packages.mcp_tradingview.store import OverlayStore
    st = OverlayStore()
    return st.get(ticker) if ticker else st.all()


@app.post("/api/tv/webhook")
async def tv_webhook(request: Request) -> dict:
    """Webhook entrant des alertes TradingView (Pine/indicateur) → drop pour le risk-engine (veto).
    Protégé : jeton X-Webhook-Token si QUANT_WEBHOOK_TOKEN est défini, sinon localhost uniquement."""
    if not _webhook_authorized(request):
        return JSONResponse(status_code=401, content={"ok": False, "error": "non autorisé"})
    from packages.mcp_tradingview.alerts import append_alert
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    a = append_alert(body if isinstance(body, dict) else {})
    return {"ok": a is not None, "alert": a.to_dict() if a else None}


@app.get("/api/analytics")
def analytics() -> dict:
    """Reporting de performance (Sortino/Calmar/Alpha/Beta vs QQQ, MaxDD) — net de frais.
    Renvoie métriques + un snippet HTML prêt pour le front. Tolérant : {available:false} si indispo."""
    from packages.reporting.analytics import PerformanceAnalytics
    cur = _snap().get("index_core_curves", {}) or {}
    preset, qqq = cur.get("preset") or [], cur.get("qqq") or []
    if len(preset) < 30:
        return {"available": False}
    # Les DEUX calendriers voyagent avec les courbes : le preset suit l'univers
    # négociable, QQQ suit les indices. Par position : bêta 0,037 (cf. `from_curves`).
    pa = PerformanceAnalytics.from_curves(preset, qqq, dates=cur.get("dates") or [],
                                          benchmark_dates=cur.get("qqq_dates") or [])
    return {"available": True, "metrics": pa.metrics().to_dict(),
            "attribution": pa.attribution(),
            "html": pa.to_html_snippet("Preset vs QQQ (net de frais)")}


def _sma(values: list[float], n: int) -> float | None:
    return sum(values[-n:]) / n if len(values) >= n else None


def _rsi(values: list[float], n: int = 14) -> float | None:
    if len(values) < n + 1:
        return None
    gains = losses = 0.0
    for i in range(-n, 0):
        d = values[i] - values[i - 1]
        gains += max(0.0, d); losses += max(0.0, -d)
    if losses == 0:
        return 100.0
    rs = (gains / n) / (losses / n)
    return round(100 - 100 / (1 + rs), 1)


def _company_closes(sym: str) -> tuple[list[float], list[str]]:
    """Clôtures RÉELLES + dates d'un titre (market.db puis crypto.db). ([],[]) si absent."""
    try:
        from packages.data.engine import read_prices_rows
        rows = read_prices_rows("market.db", symbols=[sym]) or read_prices_rows("crypto.db", symbols=[sym])
        rows = [r for r in sorted(rows, key=lambda r: r.get("ts") or "") if r.get("close") is not None]
        return [float(r["close"]) for r in rows], [str(r.get("ts") or "")[:10] for r in rows]
    except Exception:  # noqa: BLE001
        return [], []


def _company_technical(sym: str, closes: list[float] | None = None) -> dict | None:
    """Résumé technique d'un titre depuis la base de prix RÉELLE (tendance, RSI, MACD, position vs
    moyennes mobiles, plage 52 sem.). Pur-Python, best-effort → None si indisponible."""
    try:
        closes = closes if closes is not None else _company_closes(sym)[0]
        if len(closes) < 60:
            return None
        last = closes[-1]
        s50 = _sma(closes, 50); s200 = _sma(closes, 200)
        ema12 = _ema(closes, 12); ema26 = _ema(closes, 26)
        macd = (ema12 - ema26) if (ema12 is not None and ema26 is not None) else None
        win = closes[-252:] if len(closes) >= 252 else closes
        trend = "haussière" if (s50 and last > s50 and (not s200 or last > s200)) else (
            "baissière" if (s50 and last < s50) else "neutre")
        return {"trend": trend, "rsi": _rsi(closes),
                "macd_signal": ("haussier" if (macd or 0) > 0 else "baissier") if macd is not None else None,
                "vs_sma50": (last / s50 - 1) if s50 else None,
                "vs_sma200": (last / s200 - 1) if s200 else None,
                "low_52w": min(win), "high_52w": max(win)}
    except Exception:  # noqa: BLE001
        return None


def _ema(values: list[float], n: int) -> float | None:
    if len(values) < n:
        return None
    k = 2 / (n + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1 - k)
    return e


def _company_macro() -> dict | None:
    """Contexte macro courant (régime, VIX, exposition conseillée) depuis le snapshot."""
    try:
        snap = _snap()
        d = snap.get("dashboard", {})
        reg = d.get("regime", {}) or {}
        label = reg.get("label") or reg.get("regime") or reg.get("risk_mode") or reg.get("cycle")
        # Complétude obligatoire (pas de "—") : exposition dérivée du régime si absente
        exp = reg.get("exposure")
        if exp is None:
            exp = {"risk_on": 1.0, "neutral": 0.6, "risk_off": 0.3, "panic": 0.3}.get(
                str(reg.get("risk_mode") or label).lower(), 0.6)
        # taux 10 ans : section macro du snapshot, sinon dernier repli connu
        rate_10y = None
        try:
            mac = snap.get("macro", {}) or {}
            for k in ("us10y", "rate_10y", "ten_year", "dgs10"):
                v = (mac.get(k) if isinstance(mac, dict) else None)
                if isinstance(v, (int, float)):
                    rate_10y = float(v) / (100.0 if v > 1.5 else 1.0)
                    break
        except Exception:  # noqa: BLE001
            pass
        if rate_10y is None:
            rate_10y = 0.043     # repli : dernier 10Y US connu (évite une valeur vide)
        return {"regime": label or "neutre", "vix": d.get("vix") or 18.0,
                "exposure": exp, "rate_10y": rate_10y}
    except Exception:  # noqa: BLE001
        return None


def _company_peers(sym: str) -> list[dict] | None:
    """Pairs sectoriels (mêmes métriques) depuis la section fondamentaux du snapshot, pour le
    positionnement vs secteur. None si indisponible."""
    try:
        rows = (_snap().get("fundamentals", {}) or {}).get("rows", []) or []
        sec = next((r.get("sector") for r in rows if r.get("symbol") == sym), None)
        if not sec:
            return None
        peers = [{"net_margin": r.get("net_margin"), "roe": r.get("roe"), "roic": r.get("roic"),
                  "gross_margin": r.get("gross_margin"), "per": r.get("per"),
                  "ev_ebitda": r.get("ev_ebitda")}
                 for r in rows if r.get("sector") == sec]
        return peers if len(peers) >= 3 else None
    except Exception:  # noqa: BLE001
        return None


def _company_financial_history(sym: str) -> list[dict] | None:
    """Historique financier 5-6 ans RÉEL via SEC EDGAR (CA/résultat/BPA par exercice). None si
    émetteur non-SEC (le builder dérivera alors N-1/N). Best-effort."""
    try:
        from packages.fundamentals.sec_provider import financial_history
        h = financial_history(sym, years=6)
        return h or None
    except Exception:  # noqa: BLE001
        return None


def _company_quarterly(sym: str) -> list[dict] | None:
    """4 derniers TRIMESTRES : yfinance d'abord, repli SEC EDGAR (10-Q). CA, résultat net, BPA, marge."""
    yq = _quarterly_yf(sym)
    if yq and len([x for x in yq if x.get("revenue")]) >= 2:
        return yq
    try:                                                    # repli SEC EDGAR (officiel, gratuit)
        from packages.fundamentals.sec_provider import quarterly_history
        sq = quarterly_history(sym, n=4)
        if sq and len([x for x in sq if x.get("revenue")]) >= 2:
            return sq
    except Exception:  # noqa: BLE001
        pass
    return yq


def _quarterly_yf(sym: str) -> list[dict] | None:
    """4 derniers trimestres via yfinance (quarterly_income_stmt)."""
    try:
        import yfinance as yf
        df = yf.Ticker(sym).quarterly_income_stmt
        if df is None or getattr(df, "empty", True):
            return None

        def _row(*names):
            for n in names:
                if n in df.index:
                    return df.loc[n]
            return None
        rev = _row("Total Revenue", "TotalRevenue")
        ni = _row("Net Income", "NetIncome", "Net Income Common Stockholders")
        eps = _row("Diluted EPS", "Basic EPS")
        out = []
        for col in list(df.columns)[:4]:
            def _v(s):
                try:
                    return float(s[col]) if s is not None and s[col] == s[col] else None
                except Exception:  # noqa: BLE001
                    return None
            rv, nv = _v(rev), _v(ni)
            out.append({"period": f"{col.year}-T{getattr(col, 'quarter', '?')}",
                        "revenue": rv, "net_income": nv, "eps": _v(eps),
                        "net_margin": (nv / rv if (rv and nv is not None) else None)})
        out.reverse()                                   # plus ancien → plus récent
        return out or None
    except Exception:  # noqa: BLE001
        return None


def _company_holders(sym: str, shares_out: float | None = None) -> dict | None:
    """Top 5 INSTITUTIONNELS + top 5 INSIDERS (yfinance), en % du capital. Best-effort réseau."""
    try:
        import yfinance as yf
        t = yf.Ticker(sym)
        so = shares_out if (shares_out and shares_out > 0) else None
        if so is None:                                     # actions en circulation pour convertir les insiders
            try:
                so = float(t.fast_info.get("shares") or t.fast_info.get("sharesOutstanding") or 0) or None
            except Exception:  # noqa: BLE001
                so = None
        inst, ins = [], []
        try:
            df = t.institutional_holders
            if df is not None and not getattr(df, "empty", True):
                for _, row in df.head(5).iterrows():
                    pct = row.get("pctHeld") if "pctHeld" in row else row.get("% Out")
                    p = float(pct) if (pct is not None and pct == pct) else None
                    inst.append({"name": str(row.get("Holder", "")), "pct": p})
        except Exception:  # noqa: BLE001
            pass
        try:
            df = t.insider_roster_holders
            if df is not None and not getattr(df, "empty", True):
                col = next((c for c in ("Shares Owned Directly", "Shares Owned Indirectly",
                                        "Position Direct") if c in df.columns), None)
                for _, row in df.head(5).iterrows():
                    sh = float(row.get(col)) if (col and row.get(col) == row.get(col)) else None
                    pct = (sh / so) if (sh and so) else None    # insider en % du capital
                    ins.append({"name": str(row.get("Name", "")), "pct": pct, "shares": sh})
        except Exception:  # noqa: BLE001
            pass
        if not inst and not ins:
            return None
        return {"institutional": inst, "insiders": ins}
    except Exception:  # noqa: BLE001
        return None


def _company_earnings(sym: str) -> dict | None:
    """Prochaine date de résultats + BPA/revenu estimés & annoncés (réels) pour un titre."""
    try:
        from packages.events import earnings_for
        rows = earnings_for([sym]) or []
        if not rows:
            return None
        row = sorted(rows, key=lambda r: r.get("date") or "")[-1]   # le plus récent/à venir
        return {"next_date": row.get("date"), "eps_estimate": row.get("eps_estimate"),
                "eps_actual": row.get("eps_actual"), "revenue_estimate": row.get("revenue_estimate"),
                "revenue_actual": row.get("revenue_actual")}
    except Exception:  # noqa: BLE001
        return None


# Cache des notes par société, INVALIDÉ PAR LES RÉSULTATS TRIMESTRIELS : la clé inclut la date
# du dernier résultat publié → dès qu'une société publie un nouveau trimestre, la note se régénère
# automatiquement (et reste servie depuis le cache entre deux publications, sans recalcul).
_REPORT_CACHE: dict[str, tuple[str, dict]] = {}
_REPORT_CACHE_MAX = 256


def _build_company_report_cached(sym: str) -> tuple[dict | None, str | None]:
    """Construit (ou ressort du cache) la note. Renvoie (report, error). Cache clé = ticker +
    signature de résultats (date + BPA/revenu annoncés) → régénération à chaque nouvelle publication."""
    from apps.api.snapshot import _seed_universe, fetch_financials_chain
    from packages.reporting import build_company_report
    earnings = _company_earnings(sym)
    sig = "|".join(str(x) for x in [
        (earnings or {}).get("date") or (earnings or {}).get("next_date"),
        (earnings or {}).get("eps_actual"), (earnings or {}).get("revenue_actual")])
    cached = _REPORT_CACHE.get(sym)
    if cached and cached[0] == sig:
        return cached[1], None
    f, prior, src = fetch_financials_chain(sym)
    if f is None:
        return None, f"aucune donnée pour {sym}"
    f_recon = f                                            # financials AVANT conversion (devise de dépôt)
    # CONVERSION DEVISE (ADR) : comptes en devise locale ≠ cours → on convertit pour une valorisation
    # correcte (au lieu de masquer). Best-effort : si pas de taux (hors-ligne), la gate masquera.
    fx_note = None
    if f.currency and f.price_currency and f.currency != f.price_currency:
        try:
            from packages.data.fx import rate
            from packages.fundamentals.corporate_finance import convert_financials
            fx = rate(f.currency, f.price_currency)
            if fx and fx > 0:
                f = convert_financials(f, fx)
                if prior is not None:
                    prior = convert_financials(prior, fx)
                fx_note = f"comptes convertis en {f.price_currency} (taux {fx:.4f})"
        except Exception:  # noqa: BLE001
            pass
    # nom : raison sociale de la source (yfinance/SEC) > univers seed > ticker ; sinon SEC name map
    name = getattr(f, "name", None) or next(
        (m.get("name") for m in _seed_universe() if m.get("symbol") == sym), None)
    if not name or name == sym:
        try:
            from packages.fundamentals.sec_provider import company_name
            name = company_name(sym) or name or sym
        except Exception:  # noqa: BLE001
            name = name or sym
    beta, ml_score = 1.0, None
    try:
        snap = _snap()
        rm = snap.get("portfolio", {}).get("analysis", {}).get("risk", {})
        beta = float(rm.get("beta") or 1.0)
        ml_score = (snap.get("ml", {}).get("scores", {}) or {}).get(sym)   # proba ML du titre
    except Exception:  # noqa: BLE001
        pass
    closes, dates = _company_closes(sym)
    fin_hist = _company_financial_history(sym)
    report = build_company_report(f, name=name, prior=prior, beta=beta,
                                  technical=_company_technical(sym, closes), macro=_company_macro(),
                                  earnings=earnings, ml_score=ml_score, price_series=closes,
                                  price_dates=dates, financial_history=fin_hist, peers=_company_peers(sym))
    report["source"] = src
    report["earnings_signature"] = sig
    # mode LITE (builds batch site/CI) : on saute les appels yfinance lents (actionnariat, trimestriel)
    if os.environ.get("QUANT_REPORT_LITE") != "1":
        holders = _company_holders(sym, getattr(f, "shares", None))
        if holders:
            report["holders"] = holders
        quarterly = _company_quarterly(sym)
        if quarterly:
            report["quarterly"] = quarterly
    if fx_note:
        report["fx_conversion"] = fx_note
        report.setdefault("audit", {}).setdefault("findings", []).append(
            {"severity": "warning", "detail": fx_note})
    _enrich_cross_source(report, f_recon, sym)         # réconciliation en devise de dépôt (EUR vs EUR)
    _enrich_ai_memo(report)                             # mémo IA local si dispo (sinon règles)
    if len(_REPORT_CACHE) >= _REPORT_CACHE_MAX:
        _REPORT_CACHE.pop(next(iter(_REPORT_CACHE)))
    _REPORT_CACHE[sym] = (sig, report)
    return report, None


def _enrich_cross_source(report: dict, f: Any, sym: str) -> None:
    """VENTILATION GAAP vs NON-GAAP : compare CA & résultat net de la source primaire (souvent TTM/
    ajusté = « non-GAAP ») au dépôt SEC EDGAR (10-K, GAAP). Construit la table de réconciliation et,
    si un écart > 10 % sur CA OU RN, lève une BLOCKING ALERT (protocole PwC). Best-effort."""
    try:
        from packages.fundamentals.sec_provider import (
            financial_history,
            quarterly_history,
        )
        # PÉRIODE ALIGNÉE : la source primaire (yfinance) est en TTM → on compare au TTM SEC (somme des
        # 4 derniers trimestres 10-Q), pas au dernier exercice annuel (sinon faux écarts énormes).
        period = "TTM"
        q = quarterly_history(sym, n=4)
        qrev = [x.get("revenue") for x in q if x.get("revenue") is not None]
        qni = [x.get("net_income") for x in q if x.get("net_income") is not None]
        if len(q) >= 4 and len(qrev) == 4 and len(qni) == 4:
            sec = {"revenue": sum(qrev), "net_income": sum(qni)}
        else:                                              # repli : exercice annuel (périodes non alignées)
            hist = financial_history(sym, years=1)
            if not hist:
                return
            sec = hist[-1]; period = "annuel"
        rows, max_gap = [], 0.0
        for label, reported, gaap in (("Chiffre d'affaires", f.revenue, sec.get("revenue")),
                                      ("Résultat net", f.net_income, sec.get("net_income"))):
            if gaap is None or not gaap:
                continue
            gap = abs((reported or 0) - gaap) / abs(gaap)
            max_gap = max(max_gap, gap)
            status = "réconcilié" if gap <= 0.10 else ("écart majeur" if gap <= 0.25 else "écart critique")
            rows.append({"metric": label, "reported": reported, "gaap": gaap,
                         "gap": round(gap, 3), "status": status})
        if not rows:
            return
        report["reconciliation"] = {
            "rows": rows, "max_gap": round(max_gap, 3), "period": period,
            "note": (f"Comparaison en DEVISE DE DÉPÔT (avant conversion de change). "
                     f"« Reporté » = source primaire (yfinance, TTM) · « GAAP » = SEC EDGAR "
                     f"({'TTM, somme des 4 derniers 10-Q' if period=='TTM' else 'dernier 10-K'}, "
                     f"source de vérité comptable).")}
        report["cross_source_gap"] = round(max_gap, 3)
        audit = report.setdefault("audit", {})
        audit["counts"] = audit.get("counts", {})
        # Protocole PwC : > 10 % d'écart CA OU RN inter-sources → BLOCKING ALERT (gèle l'ordre)
        if max_gap > 0.10:
            sev = "critical" if max_gap > 0.25 else "warning"
            worst = max(rows, key=lambda x: x["gap"])
            audit.setdefault("findings", []).append({
                "severity": sev,
                "detail": (f"écart {worst['metric']} GAAP vs source {worst['gap']*100:.0f}% "
                           f"({_b(worst['reported'])} vs SEC {_b(worst['gaap'])}) — réconciliation requise")})
            audit["counts"][sev] = audit["counts"].get(sev, 0) + 1
            report.setdefault("flags", {})["blocking_alert"] = True
            report["score"]["verdict_status"] = "CONTRÔLE REQUIS"
            report["score"]["recommendation"] = "Contrôle requis"
    except Exception:  # noqa: BLE001
        pass


def _b(x) -> str:
    try:
        a = abs(float(x))
        for d, s in ((1e12, "T"), (1e9, "Md"), (1e6, "M")):
            if a >= d:
                return f"{float(x)/d:.1f}{s}"
        return f"{float(x):.0f}"
    except (TypeError, ValueError):
        return "—"


def _enrich_ai_memo(report: dict) -> None:
    """Remplace le mémo par une synthèse IA locale (LM Studio/Ollama) si un serveur répond. Sinon
    conserve la synthèse à base de règles. Jamais bloquant, rien ne sort de la machine."""
    if os.environ.get("QUANT_NO_LLM") == "1":      # builds batch (site/CI) : pas d'appel LLM (évite les blocages)
        return
    try:
        from packages.llm import smart_text
        idy, sc = report.get("identity", {}), report.get("score", {})
        v = report.get("verdict", {})
        facts = (f"Société: {idy.get('name')} ({idy.get('symbol')}), secteur {idy.get('sector')}. "
                 f"Score {sc.get('global')}/100 (fond {sc.get('fundamental')}, tech {sc.get('technical')}, "
                 f"ml {sc.get('ml')}), reco {sc.get('recommendation')}. "
                 f"Vernimmen: ROCE {report.get('vernimmen',{}).get('roce_after_tax')} vs WACC "
                 f"{report.get('vernimmen',{}).get('wacc')}. DCF base marge de sécurité "
                 f"{report.get('damodaran',{}).get('dcf',{}).get('margin_of_safety')}. "
                 f"Forces: {', '.join(v.get('strengths', [])[:3])}. Vigilance: {', '.join(v.get('watch', [])[:3])}.")
        # Tâche SIMPLE (synthèse) → routeur FinOps : Gemma local (gratuit) d'abord, repli LM Studio.
        memo = smart_text(
            "Rédige une synthèse d'investisseur en 3 phrases maximum, factuelle et nuancée, à partir "
            "de ces données. Pas de conseil financier explicite.\n\n" + facts,
            system="Tu es un analyste financier senior (style Damodaran/Vernimmen). Concis, précis, français.")
        if memo and len(memo.strip()) > 30:
            # Garde anti-hallucination : aucun chiffre absent des `facts` ne peut subsister.
            from packages.llm.guard import guard_numbers
            clean, violations = guard_numbers(memo.strip(), facts, policy="redact")
            # Trop de chiffres fabriqués → on rejette l'IA et on garde le mémo à base de règles.
            if len(violations) > 2:
                return
            report["memo"] = clean
            report["memo_source"] = "IA locale" + (" (chiffres contrôlés)" if violations else "")
    except Exception:  # noqa: BLE001
        pass


@app.get("/api/company_report")
def company_report(ticker: str, format: str = "html", theme: str = "dark") -> Any:
    """Note d'analyse fondamentale par société (Vernimmen + Damodaran, intrants contrôlés).
    `format` : html (page autonome), json (données), pdf (weasyprint/reportlab si présent, sinon HTML).
    `theme` : dark (défaut) | light. Sources gratuites réelles (yfinance→FMP→SEC EDGAR), repli
    synthétique hors-ligne. Note mise en cache et REGÉNÉRÉE à chaque nouveau résultat trimestriel."""
    from fastapi.responses import FileResponse, HTMLResponse

    from packages.reporting import company_report_html, company_report_pdf
    sym = (ticker or "").strip().upper()
    if not sym:
        return JSONResponse({"available": False, "error": "ticker requis"}, status_code=400)
    report, err = _build_company_report_cached(sym)
    if report is None:
        return JSONResponse({"available": False, "error": err}, status_code=404)
    th = "light" if theme == "light" else "dark"
    if format == "json":
        return report
    if format == "pdf":
        out = Path(_LOG_DIR).parent / "out" / f"note_{sym}.pdf"
        pdf = company_report_pdf(report, out, theme=th)
        if pdf and pdf.exists():
            return FileResponse(str(pdf), media_type="application/pdf", filename=f"note_{sym}.pdf")
        # repli : pas de moteur PDF → on sert le HTML imprimable
    return HTMLResponse(company_report_html(report, theme=th))


_NOTES_DIR = Path(_LOG_DIR).parent / "out" / "notes"


@app.get("/api/notes")
def notes_list() -> dict:
    """Liste les notes d'analyse ARCHIVÉES (pré-générées par le cron) → out/notes/AAAA-MM-JJ/.
    Renvoie {dates:[...], notes:[{date, symbol, html, pdf}]} (récent d'abord)."""
    out: list[dict] = []
    try:
        if _NOTES_DIR.exists():
            for day in sorted(_NOTES_DIR.iterdir(), reverse=True):
                if not day.is_dir():
                    continue
                syms: dict[str, dict] = {}
                for fp in day.glob("note_*.*"):
                    if fp.suffix not in (".html", ".pdf"):
                        continue
                    sym = fp.stem.replace("note_", "")
                    syms.setdefault(sym, {"date": day.name, "symbol": sym})
                    syms[sym][fp.suffix[1:]] = f"/api/note_file?date={day.name}&symbol={sym}&ext={fp.suffix[1:]}"
                out.extend(syms.values())
    except Exception:  # noqa: BLE001
        pass
    dates = sorted({n["date"] for n in out}, reverse=True)
    return {"available": bool(out), "dates": dates, "notes": out}


@app.get("/api/note_file")
def note_file(date: str, symbol: str, ext: str = "html") -> Any:
    """Sert une note archivée (validation stricte du chemin sous out/notes — anti-traversal)."""
    from fastapi.responses import FileResponse, HTMLResponse
    safe_date = "".join(c for c in date if c.isdigit() or c == "-")
    safe_sym = "".join(c for c in symbol.upper() if c.isalnum() or c in ".-")
    ext = "pdf" if ext == "pdf" else "html"
    fp = (_NOTES_DIR / safe_date / f"note_{safe_sym}.{ext}").resolve()
    if not str(fp).startswith(str(_NOTES_DIR.resolve())) or not fp.exists():
        return JSONResponse({"error": "note introuvable"}, status_code=404)
    if ext == "pdf":
        return FileResponse(str(fp), media_type="application/pdf", filename=f"note_{safe_sym}.pdf")
    return HTMLResponse(fp.read_text(encoding="utf-8"))


def _cfg_llm(request: Request):
    """Config IA transmise par l'appelant, via en-têtes. Priorité sur l'environnement.

    La clé traverse la requête et s'arrête là : elle n'est ni écrite sur disque, ni journalisée,
    ni renvoyée dans une réponse. Une clé qu'on n'écrit jamais ne peut pas être commitée par
    erreur — c'est la raison du choix, sur un dépôt public.

    L'API n'écoute que localhost par défaut (QUANT_CORS_ORIGINS) : sur une instance
    auto-hébergée, l'en-tête ne quitte pas la machine.
    """
    from packages.llm.client import Config
    h = request.headers
    return Config(base=h.get("x-llm-base", ""), key=h.get("x-llm-key", ""),
                  model=h.get("x-llm-model", ""))


@app.get("/api/profil")
def profil(horizon_annees: float = 10.0, perte_max_toleree: float = 0.25,
           part_du_patrimoine: float = 0.5, besoin_liquidite: float = 0.0,
           revenus_stables: bool = True, experience_annees: float = 0.0) -> dict:
    """Profil d'investisseur → CONTRAINTES chiffrées. Ne conseille pas, contraint.

    Pur calcul : rien n'est stocké côté serveur. Les réponses de l'utilisateur restent chez lui
    (le front les garde dans son navigateur) et ne servent qu'à borner SON propre outil.
    """
    from packages.profile.investor import (
        Profil,
        allocation_strategique,
        budget_perte,
        risque_retenu,
    )
    from packages.profile.tilts import force_preuve, incliner, vues_depuis_regime

    pr = Profil(horizon_annees=horizon_annees, perte_max_toleree=perte_max_toleree,
                part_du_patrimoine=part_du_patrimoine, besoin_liquidite=besoin_liquidite,
                revenus_stables=revenus_stables, experience_annees=experience_annees)
    strat = allocation_strategique(pr)

    # Inclinaison tactique : la DIRECTION vient du régime macro réel du snapshot, l'AMPLITUDE de
    # la force de la preuve. Sharpe déflaté proche de zéro → inclinaison quasi nulle, et c'est
    # exactement ce que le site publie par ailleurs.
    tact: dict = {"applique": False, "note": "régime indisponible"}
    try:
        d = _snap()["dashboard"]
        reg = d.get("regime", {})
        hon = d.get("honesty", {})
        pv = force_preuve(t_stat=hon.get("t_stat"), n_obs=hon.get("n_obs"),
                          dsr=hon.get("dsr"))
        tact = {**incliner(strat["poids"], vues_depuis_regime(reg.get("cycle"),
                                                              reg.get("risk_mode")),
                           pv["force"], pr),
                "preuve": pv, "cycle": reg.get("cycle"), "risk_mode": reg.get("risk_mode")}
    except Exception as e:  # noqa: BLE001 — le profil doit répondre même sans snapshot
        tact = {"applique": False, "note": f"contexte macro indisponible ({str(e)[:60]})"}

    return {"available": True, "risque": risque_retenu(pr), "budget_perte": budget_perte(pr),
            "strategique": strat, "tactique": tact,
            # « CONTRAIGNENT votre outil » était FAUX : `quant.profil` n'est lu
            # QUE par la page qui l'écrit, et aucun autre écran ni la chaîne
            # d'exécution ne consulte cette route. Un avertissement qui promet
            # une contrainte inexistante est pire qu'un silence : il fait croire
            # à un garde-fou. On dit ce que le code fait.
            "avertissement": ("Calcul de RÉFÉRENCE : ces chiffres ne contraignent "
                              "aujourd'hui ni le screener, ni le dimensionnement, "
                              "ni le rebalancement paper. Ils ne constituent pas "
                              "une recommandation personnalisée.")}


@app.get("/api/ai/diagnostic")
def ai_diagnostic(request: Request) -> dict:
    """Teste la connexion au fournisseur et DIT pourquoi elle échoue.

    Un « indisponible » sans motif laisse l'utilisateur deviner s'il s'est trompé d'URL, de clé,
    ou si son modèle local n'est pas lancé. La réponse ne contient jamais la clé.
    """
    from packages.llm.client import diagnostic
    return diagnostic(_cfg_llm(request))


class AIChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=600)
    scope: str = "overview"
    include_details: bool = False


@app.post("/api/ai/chat")
def ai_chat(body: AIChatRequest, request: Request) -> dict:
    """Copilote read-only : outils bornés, citations, aucun accès DB ou exécution.

    Même garde que les autres POST : appelée depuis l'extérieur (`make api-lan`,
    Docker sur 0.0.0.0), la route consommerait la clé LLM de l'environnement."""
    if not _webhook_authorized(request):
        return {"available": False, "reason": "endpoint local uniquement"}
    from packages.llm.assistant import answer_question

    try:
        return answer_question(body.question, body.scope, _snap(), _cfg_llm(request),
                               include_details=body.include_details)
    except ValueError as exc:
        return JSONResponse({"available": False, "reason": str(exc)}, status_code=400)


@app.get("/api/ai/metrics")
def ai_metrics() -> dict:
    """Observabilité de la garde anti-hallucination : ce qu'on a refusé de dire.

    La chaîne NLP locale y figurait aussi jusqu'au 16/09 ; elle a été retirée avec le
    reste du classificateur local (ADR-0170).
    """
    from packages.llm.assistant import assistant_metrics

    charge = dict(assistant_metrics())
    return charge


@app.get("/api/ai/modeles")
def ai_modeles() -> dict:
    """Le modèle EN PRODUCTION, ses candidats, ses archives — lus dans le registre.

    Une version écrite en dur dans le front se détache de ce qu'elle désigne : c'est
    exactement la leçon des chiffres de la landing (ADR-0154). Ici tout vient du registre,
    y compris le fait qu'un modèle ait été entraîné depuis un arbre git modifié — donc
    qu'il ne soit PAS reproductible depuis ce commit.
    """
    from packages.mlops.etat import etat_modeles

    return etat_modeles()


@app.get("/api/social/x/posts")
def social_x_posts(accounts: str = "", account: str = "", q: str = "",
                   classification: str = "", direction: str = "",
                   symbol: str = "", ticker: str = "",
                   limit: int = 200) -> dict:
    """Publications X filtrées. Tous les critères sont facultatifs et se combinent.

    `?accounts=astekz,trendspider&q=BTC&direction=LONG`. `account` au singulier est
    accepté et fusionné : une URL écrite de mémoire ne doit pas rendre une page vide
    sans rien dire.

    Un paramètre absent ne filtre RIEN — jamais l'inverse. C'est ce défaut qui décide
    de ce qu'on voit en arrivant sur la page, et le lire à l'envers donnerait un écran
    vide indiscernable d'un flux en panne.
    """
    from apps.api.social_x import construire_filtre, publications

    tous = ",".join(x for x in (accounts, account) if x.strip())
    f = construire_filtre(accounts=tous, q=q, classification=classification,
                          direction=direction, symbol=symbol, ticker=ticker)
    return publications(f, limite=max(1, min(int(limit), 1000)))
