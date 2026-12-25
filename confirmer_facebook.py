#!/usr/bin/env python3
"""
Confirme aupres de Meta que les publications Facebook programmees sont en ligne.

Lecture seule : ne publie rien, ne modifie ni schedule.json ni le registre.
Resultat dans state/facebook.json, lu par le calendrier :
  { "<id>::facebook": { "en_ligne": true, "lien": "...", "at": "..." } }
"""

import sys
from datetime import datetime, timedelta

from publish import (PAGE_ID, ROOT, STATE_FILE, SCHEDULE_FILE, TZ, PublishError,
                     api, load_json, log, page_token, parse_when, save_json)

OUT = ROOT / "state" / "facebook.json"
FENETRE = timedelta(days=7)


def en_ligne(kind, post_id):
    """(True/False, lien). Les videos et les posts n'ont pas les memes champs."""
    champ = "published" if kind in ("reel", "video") else "is_published"
    res = api("get", post_id, _token=page_token(), fields=f"{champ},permalink_url")
    lien = res.get("permalink_url") or ""
    return res.get(champ) is True, f"https://www.facebook.com{lien}" if lien.startswith("/") else lien


def main():
    now = datetime.now(TZ)
    registre, vus, change = load_json(STATE_FILE, {}), load_json(OUT, {}), False
    for e in load_json(SCHEDULE_FILE, []):
        cle = f"{e.get('id')}::facebook"
        rec = registre.get(cle, {})
        if cle in vus or rec.get("status") not in ("scheduled", "published") or not rec.get("post_id"):
            continue
        quand = parse_when(e["scheduled_at"])
        if not now - FENETRE <= quand <= now:
            continue
        try:
            ok, lien = en_ligne(e["type"], rec["post_id"])
        except PublishError as exc:
            log(f"Facebook '{e['id']}' : confirmation impossible ({exc})")
            continue
        log(f"Facebook '{e['id']}' : {'en ligne' if ok else 'pas encore en ligne'}")
        if ok:
            vus[cle] = {"en_ligne": True, "lien": lien, "at": now.isoformat()}
            change = True
    if change:
        save_json(OUT, vus)
    return 0


if __name__ == "__main__":
    # Controle ponctuel : python confirmer_facebook.py <type> <post_id>
    if len(sys.argv) == 3:
        print(sys.argv[2], en_ligne(sys.argv[1], sys.argv[2]))
        sys.exit(0)
    sys.exit(main())
