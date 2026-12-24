#!/usr/bin/env python3
"""
Rapport de performance Keyania — Instagram + Page Facebook.

Interroge l'API Graph et ecrit state/rapport.md. Volontairement tolerant :
Meta renomme ses metriques regulierement, donc chaque mesure est demandee
separement et une mesure indisponible est signalee, jamais bloquante.
"""

import json
import os
import pathlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / "state" / "rapport.md"
TZ = ZoneInfo("Europe/Paris")

GRAPH = f"https://graph.facebook.com/{os.environ.get('GRAPH_VERSION', 'v26.0')}"
PAGE_ID = os.environ.get("FB_PAGE_ID", "").strip()
IG_ID = os.environ.get("IG_USER_ID", "").strip()
TOKEN = os.environ.get("META_PAGE_TOKEN", "").strip()

notes = []


_pt = {}


def page_token():
    """Derive a chaud le jeton de Page depuis le jeton stocke."""
    if "v" in _pt:
        return _pt["v"]
    res, _ = get(PAGE_ID, _token=TOKEN, fields="access_token")
    _pt["v"] = (res or {}).get("access_token") or TOKEN
    return _pt["v"]


def get(path, _token=None, **params):
    params["access_token"] = _token or TOKEN
    try:
        r = requests.get(f"{GRAPH}/{path.lstrip('/')}", params=params, timeout=60)
        p = r.json()
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    if "error" in p:
        return None, p["error"].get("message", "?")
    return p, None


def first_value(payload):
    try:
        v = payload["data"][0]["values"]
        return v[-1].get("value")
    except Exception:  # noqa: BLE001
        return None


def section(titre):
    return f"\n## {titre}\n\n"


def main():
    now = datetime.now(TZ)
    L = [f"# Rapport Keyania — {now:%A %d %B %Y}", "",
         f"_Genere le {now:%d/%m/%Y a %H:%M} (Paris)_", ""]

    # ---------------- Audience ----------------
    L.append(section("Audience").rstrip("\n"))
    prof, err = get(IG_ID, fields="username,followers_count,media_count")
    if prof:
        L.append(f"- Instagram @{prof.get('username','?')} : "
                 f"**{prof.get('followers_count','?')} abonnes**, "
                 f"{prof.get('media_count','?')} publications")
    else:
        notes.append(f"profil Instagram indisponible ({err})")

    page, err = get(PAGE_ID, fields="name,followers_count,fan_count")
    if page:
        L.append(f"- Page Facebook {page.get('name','?')} : "
                 f"**{page.get('followers_count', page.get('fan_count','?'))} abonnes**")
    else:
        notes.append(f"Page Facebook indisponible ({err})")

    # ---------------- Portee 7 jours ----------------
    L.append(section("Portee Instagram, 7 derniers jours").rstrip("\n"))
    since = int((now - timedelta(days=7)).timestamp())
    until = int(now.timestamp())
    trouve = False
    for metric in ("reach", "views", "profile_views"):
        data, err = get(f"{IG_ID}/insights", metric=metric, period="day",
                        since=since, until=until, metric_type="total_value")
        if not data:
            data, err = get(f"{IG_ID}/insights", metric=metric, period="day",
                            since=since, until=until)
        if data and data.get("data"):
            serie = data["data"][0].get("values", [])
            total = sum(v.get("value", 0) or 0 for v in serie) if serie else \
                data["data"][0].get("total_value", {}).get("value", 0)
            L.append(f"- {metric} : **{total}** sur 7 jours")
            trouve = True
    if not trouve:
        L.append("- Aucune donnee de portee encore disponible "
                 "(Meta exige quelques jours d'activite et un minimum d'audience).")

    # ---------------- Publications ----------------
    L.append(section("Publications Instagram recentes").rstrip("\n"))
    media, err = get(f"{IG_ID}/media",
                     fields="id,caption,timestamp,permalink,media_type,"
                            "like_count,comments_count",
                     limit=10)
    if media and media.get("data"):
        for m in media["data"]:
            try:
                quand = datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00")).astimezone(TZ)
                quand = f"{quand:%d/%m a %Hh%M}"
            except Exception:  # noqa: BLE001
                quand = m.get("timestamp", "?")
            titre = (m.get("caption") or "").split("\n")[0][:70]
            ligne = (f"- **{quand}** — {titre}…\n"
                     f"  {m.get('like_count', 0)} j'aime, "
                     f"{m.get('comments_count', 0)} commentaires")
            ins, _ = get(f"{m['id']}/insights", metric="reach")
            portee = first_value(ins) if ins else None
            if portee is not None:
                ligne += f", portee {portee}"
            ligne += f"\n  {m.get('permalink','')}"
            L.append(ligne)
    else:
        L.append("- Aucune publication Instagram pour le moment.")

    # ---------------- Jeton ----------------
    L.append(section("Jeton").rstrip("\n"))
    moi, err = get("me", fields="id,name")
    if moi:
        quoi = "Page" if str(moi.get("id")) == str(PAGE_ID) else "utilisateur ou autre"
        L.append(f"- Le jeton s'identifie comme : **{quoi}** — {moi.get('name','?')} "
                 f"(id {moi.get('id','?')})")
        L.append(f"- Identifiant de Page attendu : {PAGE_ID}")
    else:
        L.append(f"- Jeton illisible : {err}")

    perms, err = get(f"{PAGE_ID}/", fields="access_token")
    if perms and perms.get("access_token"):
        L.append("- Un jeton de Page est derivable depuis ce jeton (bon signe)")
    elif err:
        L.append(f"- Impossible de deriver un jeton de Page : {err}")

    # ---------------- Facebook ----------------
    L.append(section("Page Facebook").rstrip("\n"))
    jp = page_token()
    pub, err = get(f"{PAGE_ID}/published_posts", _token=jp,
                   fields="id,message,created_time,permalink_url", limit=5)
    if pub is None:
        pub, err = get(f"{PAGE_ID}/feed", _token=jp,
                       fields="id,message,created_time,permalink_url", limit=5)
    if pub and pub.get("data"):
        L.append(f"- **{len(pub['data'])} publications** visibles sur la Page :")
        for m in pub["data"]:
            try:
                q = datetime.fromisoformat(m["created_time"].replace("+0000", "+00:00")).astimezone(TZ)
                q = f"{q:%d/%m a %Hh%M}"
            except Exception:  # noqa: BLE001
                q = m.get("created_time", "?")
            txt = (m.get("message") or "").split("\n")[0][:60]
            L.append(f"  - {q} — {txt}…")
    elif pub is not None:
        L.append("- **Aucune publication visible sur la Page Facebook.**")
    else:
        notes.append(f"publications Facebook illisibles ({err})")

    sch, err = get(f"{PAGE_ID}/scheduled_posts", _token=jp,
                   fields="id,scheduled_publish_time", limit=50)
    if sch and sch.get("data") is not None:
        n = len(sch["data"])
        L.append(f"- **{n} publications en attente** chez Meta")
        if n:
            dates = sorted(int(x.get("scheduled_publish_time", 0)) for x in sch["data"])
            prochaine = datetime.fromtimestamp(dates[0], TZ)
            L.append(f"- Prochaine publication Facebook : **{prochaine:%d/%m a %Hh%M}**")
    else:
        notes.append(f"file Facebook illisible ({err})")

    # ---------------- Programme ----------------
    L.append(section("Programme").rstrip("\n"))
    try:
        sched = json.loads((ROOT / "schedule.json").read_text(encoding="utf-8"))
        state = json.loads((ROOT / "state" / "published.json").read_text(encoding="utf-8"))
        a_venir = [e for e in sched if datetime.strptime(
            e["scheduled_at"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ) > now]
        L.append(f"- **{len(a_venir)} publications** encore a venir dans le calendrier")
        if a_venir:
            p = min(a_venir, key=lambda e: e["scheduled_at"])
            L.append(f"- Prochaine : {p['scheduled_at']} — {p.get('titre', p['id'])}")
            dernier = max(a_venir, key=lambda e: e["scheduled_at"])
            L.append(f"- Stock epuise le **{dernier['scheduled_at'][:10]}**")
        erreurs = [k for k, v in state.items() if v.get("status") in ("error", "abandoned")]
        if erreurs:
            L.append(f"- **{len(erreurs)} entrees en echec** : {', '.join(erreurs[:5])}")
        else:
            L.append("- Aucun echec de publication")
    except Exception as exc:  # noqa: BLE001
        notes.append(f"calendrier illisible ({exc})")

    if notes:
        L.append(section("Points d'attention").rstrip("\n"))
        for n in notes:
            L.append(f"- {n}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
