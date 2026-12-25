#!/usr/bin/env python3
"""
Keyania - publication automatique Instagram + Facebook via l'API Graph de Meta.

Principe :
  - Facebook : l'API accepte une programmation native (scheduled_publish_time).
    Le post est confie a Meta des qu'il est vu, meme plusieurs jours a l'avance.
    Il part a l'heure exacte meme si cet exécuteur ne tourne pas ce jour-la.
  - Instagram : l'API n'a AUCUNE programmation native. Le post est publie
    par cet exécuteur au moment ou il passe apres l'heure prevue.

Anti-doublon : chaque couple (id de contenu, reseau) est inscrit dans
state/published.json. Une entree deja traitee n'est jamais rejouee.
"""

import json
import os
import pathlib
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

ROOT = pathlib.Path(__file__).resolve().parent
SCHEDULE_FILE = ROOT / "schedule.json"
STATE_FILE = ROOT / "state" / "published.json"
LOG_FILE = ROOT / "state" / "journal.md"

GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v26.0")
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"

PAGE_ID = os.environ.get("FB_PAGE_ID", "").strip()
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
TOKEN = os.environ.get("META_PAGE_TOKEN", "").strip()
MEDIA_BASE_URL = os.environ.get("MEDIA_BASE_URL", "").strip().rstrip("/")

TZ = ZoneInfo("Europe/Paris")

# Facebook refuse une programmation a moins de 10 minutes.
FB_MIN_LEAD = timedelta(minutes=10)
# Au-dela de ce retard, un contenu Instagram est considere perime : on ne le
# publie pas a contretemps, on le signale.
IG_GRACE = timedelta(hours=6)
# Nombre d'echecs consecutifs avant abandon definitif d'une entree.
MAX_ATTEMPTS = 8

DRY_RUN = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")


class PublishError(Exception):
    pass


# --------------------------------------------------------------------------
# Utilitaires
# --------------------------------------------------------------------------

def log(msg):
    print(f"[{datetime.now(TZ):%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def load_json(path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as fh:
        content = fh.read().strip()
    return json.loads(content) if content else default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def parse_when(value):
    """'2026-12-22 18:30' (heure de Paris) -> datetime conscient du fuseau."""
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=TZ)
        except ValueError:
            continue
    raise PublishError(f"Date illisible : {value!r} (attendu 'AAAA-MM-JJ HH:MM')")


def media_url(name):
    """Transforme un nom de fichier en URL publique, requise par Meta."""
    if name.startswith(("http://", "https://")):
        return name
    if not MEDIA_BASE_URL:
        raise PublishError(
            "MEDIA_BASE_URL absent : Meta exige une URL publique pour chaque visuel."
        )
    return f"{MEDIA_BASE_URL}/{name.lstrip('/')}"


_page_token_cache = {}


def page_token():
    """Les operations sur la Page exigent un jeton de Page. Le jeton stocke
    peut etre un jeton utilisateur : on en derive celui de la Page a chaud,
    ce qui rend le systeme insensible aux changements d'administrateur."""
    if "v" in _page_token_cache:
        return _page_token_cache["v"]
    jeton = TOKEN
    try:
        res = api("get", PAGE_ID, fields="access_token", _token=TOKEN)
        if res.get("access_token"):
            jeton = res["access_token"]
            log("  jeton de Page derive du jeton stocke")
    except Exception as exc:  # noqa: BLE001
        log(f"  derivation du jeton de Page impossible : {exc}")
    _page_token_cache["v"] = jeton
    return jeton


def api(method, path, _token=None, **params):
    params["access_token"] = _token or TOKEN
    url = f"{GRAPH}/{path.lstrip('/')}"
    if DRY_RUN and method.lower() == "post":
        log(f"  [SIMULATION] POST {path} {dict((k, v) for k, v in params.items() if k != 'access_token')}")
        return {"id": "SIMULATION"}
    resp = requests.request(method, url, data=params if method.lower() == "post" else None,
                            params=None if method.lower() == "post" else params, timeout=120)
    try:
        payload = resp.json()
    except ValueError:
        raise PublishError(f"Reponse illisible de Meta ({resp.status_code}) : {resp.text[:300]}")
    if "error" in payload:
        err = payload["error"]
        raise PublishError(
            f"Meta a refuse : {err.get('message', '?')} "
            f"(code {err.get('code')}, sous-code {err.get('error_subcode')})"
        )
    return payload


# --------------------------------------------------------------------------
# Facebook - programmation native
# --------------------------------------------------------------------------

def fb_publish(entry, when, publish_now):
    """Confie le post a Facebook. Meta le garde jusqu'a l'heure prevue."""
    kind = entry["type"]
    caption = entry.get("caption", "")
    files = entry.get("media", [])

    timing = {}
    if not publish_now:
        timing = {"published": "false",
                  "scheduled_publish_time": int(when.timestamp())}

    jp = page_token()

    if kind == "image" and len(files) == 1:
        res = api("post", f"{PAGE_ID}/photos", _token=jp,
                  url=media_url(files[0]), caption=caption, **timing)

    elif kind == "carousel":
        fbids = []
        for name in files:
            child = api("post", f"{PAGE_ID}/photos", _token=jp,
                        url=media_url(name), published="false", temporary="false")
            fbids.append(child["id"])
        attached = {f"attached_media[{i}]": json.dumps({"media_fbid": fid})
                    for i, fid in enumerate(fbids)}
        res = api("post", f"{PAGE_ID}/feed", _token=jp, message=caption, **attached, **timing)

    elif kind in ("reel", "video"):
        res = api("post", f"{PAGE_ID}/videos", _token=jp,
                  file_url=media_url(files[0]), description=caption, **timing)

    elif kind == "story":
        raise PublishError(
            "Les stories Facebook ne sont pas programmables par l'API. "
            "Retire 'facebook' des targets de cette story."
        )

    elif kind == "text":
        res = api("post", f"{PAGE_ID}/feed", _token=jp, message=caption, **timing)

    else:
        raise PublishError(f"Type inconnu pour Facebook : {kind!r}")

    return res.get("post_id") or res.get("id")


# --------------------------------------------------------------------------
# Instagram - file d'attente maison
# --------------------------------------------------------------------------

def ig_wait_container(container_id, limit=300):
    """Attend que Meta ait fini de traiter le media (surtout pour la video)."""
    if DRY_RUN:
        return
    waited = 0
    pause = 15
    while waited < limit:
        status = api("get", container_id, fields="status_code,status")
        code = status.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Conteneur Instagram {code} : {status.get('status')}")
        time.sleep(pause)
        waited += pause
    raise PublishError("Instagram n'a pas fini de traiter le media (delai depasse).")


def ig_deja_publie(caption):
    """Garde-fou : un envoi peut reussir puis renvoyer une erreur (quota).
    Avant toute reprise, on verifie si le contenu est deja en ligne."""
    if DRY_RUN or not caption.strip():
        return None
    try:
        recents = api("get", f"{IG_USER_ID}/media",
                      fields="id,caption,permalink", limit=5)
    except PublishError:
        return None
    debut = caption.strip()[:60]
    for m in recents.get("data", []):
        if (m.get("caption") or "").strip()[:60] == debut:
            return m
    return None


def ig_publish(entry):
    kind = entry["type"]
    caption = entry.get("caption", "")
    files = entry.get("media", [])

    deja = ig_deja_publie(caption)
    if deja:
        log(f"  deja en ligne, aucune republication : {deja.get('permalink','')}")
        return deja["id"]

    if kind == "image":
        container = api("post", f"{IG_USER_ID}/media",
                        image_url=media_url(files[0]), caption=caption)["id"]

    elif kind == "carousel":
        children = []
        for name in files:
            child = api("post", f"{IG_USER_ID}/media",
                        image_url=media_url(name), is_carousel_item="true")["id"]
            children.append(child)
        for child in children:
            ig_wait_container(child, limit=60)
        container = api("post", f"{IG_USER_ID}/media", media_type="CAROUSEL",
                        children=",".join(children), caption=caption)["id"]

    elif kind in ("reel", "video"):
        container = api("post", f"{IG_USER_ID}/media", media_type="REELS",
                        video_url=media_url(files[0]), caption=caption)["id"]

    elif kind == "story":
        name = files[0]
        key = "video_url" if name.lower().endswith((".mp4", ".mov")) else "image_url"
        container = api("post", f"{IG_USER_ID}/media", media_type="STORIES",
                        **{key: media_url(name)})["id"]

    else:
        raise PublishError(f"Type inconnu pour Instagram : {kind!r}")

    # Les Reels en pleine qualite (pres de 100 Mo) demandent plus de temps a Meta.
    ig_wait_container(container, limit=1200 if kind in ("reel", "video") else 300)
    res = api("post", f"{IG_USER_ID}/media_publish", creation_id=container)
    return res["id"]


# --------------------------------------------------------------------------
# Verification post-publication
# --------------------------------------------------------------------------

def verify(platform, post_id):
    """Confirme aupres de Meta que la publication existe bien."""
    if DRY_RUN or not post_id or post_id == "SIMULATION":
        return "simulation"
    try:
        if platform == "instagram":
            res = api("get", post_id, fields="id,permalink,timestamp")
            return res.get("permalink", "ok")
        res = api("get", post_id, _token=page_token(),
                  fields="id,created_time,scheduled_publish_time,is_published")
        if res.get("is_published") is False and res.get("scheduled_publish_time"):
            quand = datetime.fromtimestamp(int(res["scheduled_publish_time"]), TZ)
            return f"en attente chez Meta pour le {quand:%d/%m/%Y a %H:%M}"
        return "publie"
    except PublishError as exc:
        return f"verification impossible : {exc}"


# --------------------------------------------------------------------------
# Boucle principale
# --------------------------------------------------------------------------

def main():
    missing = [n for n, v in (("FB_PAGE_ID", PAGE_ID), ("IG_USER_ID", IG_USER_ID),
                              ("META_PAGE_TOKEN", TOKEN)) if not v]
    if missing and not DRY_RUN:
        log(f"ERREUR : secrets manquants -> {', '.join(missing)}")
        return 1

    schedule = load_json(SCHEDULE_FILE, [])
    state = load_json(STATE_FILE, {})
    now = datetime.now(TZ)
    changed = False
    report = []

    seen_ids = set()
    for entry in schedule:
        entry_id = entry.get("id")
        if not entry_id:
            log("ERREUR : une entree du calendrier n'a pas d'id, ignoree.")
            continue
        if entry_id in seen_ids:
            log(f"DOUBLON dans le calendrier : id '{entry_id}' en double, seconde occurrence ignoree.")
            continue
        seen_ids.add(entry_id)

        try:
            when = parse_when(entry["scheduled_at"])
        except (PublishError, KeyError) as exc:
            log(f"ERREUR sur '{entry_id}' : {exc}")
            continue

        for platform in entry.get("targets", []):
            key = f"{entry_id}::{platform}"
            record = state.get(key, {})

            if record.get("status") in ("published", "scheduled", "abandoned"):
                continue
            if record.get("attempts", 0) >= MAX_ATTEMPTS:
                continue

            # Instagram : on n'agit qu'a l'heure dite.
            if platform == "instagram":
                if now < when:
                    continue
                if now > when + IG_GRACE:
                    state[key] = {"status": "abandoned", "post_id": None,
                                  "error": f"heure depassee de plus de {IG_GRACE}",
                                  "at": now.isoformat()}
                    changed = True
                    log(f"ABANDON instagram '{entry_id}' : creneau manque de plus de {IG_GRACE}.")
                    report.append(f"- ABANDON Instagram `{entry_id}` : creneau manque.")
                    continue

            try:
                if platform == "facebook":
                    publish_now = when <= now + FB_MIN_LEAD
                    post_id = fb_publish(entry, when, publish_now)
                    status = "published" if publish_now else "scheduled"
                elif platform == "instagram":
                    post_id = ig_publish(entry)
                    status = "published"
                else:
                    raise PublishError(f"Reseau inconnu : {platform!r}")

                check = verify(platform, post_id)
                state[key] = {"status": status, "post_id": post_id,
                              "scheduled_at": when.isoformat(),
                              "verified": check, "at": now.isoformat()}
                changed = True
                verbe = "programme" if status == "scheduled" else "publie"
                log(f"OK {platform} '{entry_id}' {verbe} -> {post_id} ({check})")
                report.append(f"- {platform.capitalize()} `{entry_id}` {verbe} — {check}")

            except Exception as exc:  # noqa: BLE001
                attempts = record.get("attempts", 0) + 1
                state[key] = {"status": "error", "attempts": attempts,
                              "error": str(exc), "at": now.isoformat()}
                changed = True
                log(f"ECHEC {platform} '{entry_id}' (essai {attempts}/{MAX_ATTEMPTS}) : {exc}")
                report.append(f"- ECHEC {platform} `{entry_id}` (essai {attempts}) : {exc}")

    if changed:
        save_json(STATE_FILE, state)
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"\n## {now:%Y-%m-%d %H:%M} (Paris)\n" + "\n".join(report) + "\n")
    else:
        log("Rien a faire sur ce passage.")

    return 0


def confirmer_facebook():
    """Lecture seule, pour le calendrier : une erreur ici ne bloque jamais rien."""
    if DRY_RUN:
        return
    try:
        import confirmer_facebook as c
        c.main()
    except Exception as exc:  # noqa: BLE001
        log(f"Confirmation Facebook ignoree : {exc}")


if __name__ == "__main__":
    code = main()
    confirmer_facebook()
    sys.exit(code)
