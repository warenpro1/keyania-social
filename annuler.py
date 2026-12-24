#!/usr/bin/env python3
"""Annule les publications Facebook encore en attente chez Meta.

Ne touche qu'aux entrees '<id>::facebook' marquees 'scheduled' dont l'heure
est encore a venir : un post deja paru ne peut donc pas etre supprime.
Les visuels et les legendes restent dans le depot, rien n'est perdu.
"""
import json, os, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

TZ = ZoneInfo("Europe/Paris")
ROOT = Path(__file__).parent
STATE_FILE = ROOT / "state" / "published.json"
GRAPH = f"https://graph.facebook.com/{os.environ.get('GRAPH_VERSION','v26.0')}"
TOKEN = os.environ.get("META_PAGE_TOKEN", "").strip()
PAGE_ID = os.environ.get("FB_PAGE_ID", "").strip()
DRY_RUN = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")


def page_token():
    r = requests.get(f"{GRAPH}/me/accounts", params={"access_token": TOKEN}, timeout=30)
    r.raise_for_status()
    for p in r.json().get("data", []):
        if str(p.get("id")) == PAGE_ID:
            return p["access_token"]
    return TOKEN


def main():
    if not TOKEN or not PAGE_ID:
        print("ERREUR : META_PAGE_TOKEN ou FB_PAGE_ID absent.")
        return 1
    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    now = datetime.now(TZ)

    cibles = []
    for key, rec in state.items():
        if not key.endswith("::facebook") or rec.get("status") != "scheduled":
            continue
        quand = rec.get("scheduled_at")
        if not quand:
            continue
        if datetime.fromisoformat(quand) <= now:
            continue                      # deja paru : on n'y touche pas
        cibles.append((key, rec))

    if not cibles:
        print("Aucune publication Facebook en attente. Rien a annuler.")
        return 0

    print(f"{len(cibles)} publication(s) Facebook en attente a annuler :")
    for key, rec in cibles:
        print(f"  {key}  ->  {rec['scheduled_at']}")
    if DRY_RUN:
        print("Simulation : rien n'a ete supprime.")
        return 0

    jp = page_token()
    ok = ko = 0
    for key, rec in cibles:
        pid = rec.get("post_id")
        try:
            r = requests.delete(f"{GRAPH}/{pid}", params={"access_token": jp}, timeout=30)
            if r.status_code >= 400:
                raise RuntimeError(r.json().get("error", {}).get("message", r.text)[:200])
            state[key] = {**rec, "status": "cancelled",
                          "cancelled_at": now.isoformat(),
                          "note": "annule pour passage a un carrousel par jour"}
            ok += 1
            print(f"  OK  {key}")
        except Exception as exc:
            ko += 1
            print(f"  ECHEC {key} : {exc}")

    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    print(f"\n{ok} annulee(s), {ko} en echec.")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
