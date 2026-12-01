"""Alertes Telegram opt-in pour le robot de trading (zéro dépendance externe).

Configuration dans `.env` :
    TELEGRAM_BOT_TOKEN=123456:ABC...
    TELEGRAM_CHAT_ID=987654321

Sans ces variables, toutes les fonctions sont des no-op silencieux (ne bloquent jamais
l'exécution live). Timeout réseau court (5 s) et capture totale des erreurs.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any


def envoyer_telegram(message: str, *, timeout: float = 5.0) -> bool:
    """Envoie un message texte sur Telegram si configuré. Rend True si accepté."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id or not message.strip():
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({
        "chat_id": chat_id,
        "text": message[:3900],
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except Exception:  # noqa: BLE001 — alerte best-effort, ne casse jamais le bot
        return False


def notifier_passage_live(
    alp_cap: float,
    sent: int,
    opened: list[Any],
    sold: list[Any],
    reduce: float,
    fatal: list[str],
) -> bool:
    """Envoie un résumé concis d'un passage LIVE (paper) si action, réduction ou erreur."""
    if sent == 0 and reduce >= 1.0 and not fatal:
        return False
    lignes = [
        f"Quant Terminal (Paper) — Capital {alp_cap:,.0f} $",
        f"Ordres envoyés : {sent} (achats: {len(opened)} · ventes: {len(sold)})",
    ]
    if reduce < 1.0:
        lignes.append(f"⚠️ Réduction risque active : facteur ×{reduce:.2f}")
    if fatal:
        lignes.append("⛔ Incidents : " + " ; ".join(fatal[:3]))
    return envoyer_telegram("\n".join(lignes))
