"""OpenAlex : recherche d'articles, domaines (sous-champs) des références, titres. Tout est mis en cache sur disque
(démo rejouable hors ligne). Clé optionnelle : variable OPENALEX_API_KEY (sans clé : budget gratuit partagé)."""
import hashlib, json, os, pathlib, urllib.parse, urllib.request

BASE = "https://api.openalex.org/works"
SELECT = "id,title,publication_year,doi,referenced_works,primary_topic,topics,authorships"
CACHE_DIR = os.getenv("BF_CACHE_DIR", "data/cache")


def _short(openalex_id: str | None) -> str | None:
    return openalex_id.rsplit("/", 1)[-1] if openalex_id else None


def _domain(primary_topic: dict | None) -> dict | None:
    sub = (primary_topic or {}).get("subfield") or {}
    field = (primary_topic or {}).get("field") or {}
    return ({"id": _short(sub.get("id")), "name": sub.get("display_name"), "field": field.get("display_name") or ""}
            if sub.get("id") else None)


def normalize(w: dict) -> dict:
    authors = []
    for a in w.get("authorships") or []:
        au = a.get("author") or {}
        if not au.get("id"):
            continue
        authors.append({
            "id": _short(au["id"]), "name": au.get("display_name") or "",
            "institutions": [{"id": _short(i["id"]), "name": i.get("display_name") or ""}
                             for i in a.get("institutions") or [] if i.get("id")],
        })
    wid = _short(w["id"])
    return {
        "id": wid, "title": w.get("title") or "(sans titre)", "year": w.get("publication_year"),
        "url": w.get("doi") or f"https://openalex.org/{wid}",
        "domain": _domain(w.get("primary_topic")),
        "topics": [t["display_name"] for t in w.get("topics") or [] if t.get("display_name")],
        "authors": authors, "cites": [_short(r) for r in w.get("referenced_works") or []],
    }


def _get(params: dict, cache_key: str, refresh: bool = False) -> dict:
    d = pathlib.Path(CACHE_DIR); d.mkdir(parents=True, exist_ok=True)
    cache = d / (hashlib.sha1(cache_key.encode()).hexdigest()[:14] + ".json")
    if cache.exists() and not refresh:
        return json.loads(cache.read_text())
    if os.getenv("OPENALEX_API_KEY"):
        params = {**params, "api_key": os.environ["OPENALEX_API_KEY"]}
    req = urllib.request.Request(BASE + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "bridgefinder-hackathon"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    cache.write_text(json.dumps(data, ensure_ascii=False))
    return data


def search(query: str, n: int = 20, domain_id: str | None = None, refresh: bool = False) -> list[dict]:
    """n articles pour `query`, éventuellement restreints à un domaine (sous-champ OpenAlex)."""
    params = {"search": query, "per-page": n, "select": SELECT}
    if domain_id:
        params["filter"] = f"primary_topic.subfield.id:{domain_id}"
    data = _get(params, f"search|{query}|{n}|{domain_id}", refresh)
    return [normalize(w) for w in data["results"]]


def fetch_domains(ids: list[str]) -> dict[str, dict]:
    """Domaine (sous-champ) de chaque article cité : {id: {id, name}} (lots de 50, avec cache)."""
    out = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        params = {"filter": "openalex:" + "|".join(batch), "per-page": 50, "select": "id,primary_topic"}
        for w in _get(params, "domains|" + "|".join(batch))["results"]:
            dom = _domain(w.get("primary_topic"))
            if dom:
                out[_short(w["id"])] = dom
    return out


def fetch_titles(ids: list[str]) -> dict[str, dict]:
    """Titre/URL d'articles par identifiant (références partagées affichées dans les chemins)."""
    out = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        params = {"filter": "openalex:" + "|".join(batch), "per-page": 50, "select": "id,title,doi"}
        for w in _get(params, "titles|" + "|".join(batch))["results"]:
            if w.get("title"):
                out[_short(w["id"])] = {"title": w["title"], "url": w.get("doi") or f"https://openalex.org/{_short(w['id'])}"}
    return out


def _abstract(inv: dict | None, limit: int = 900) -> str:
    """OpenAlex fournit le résumé sous forme d'index inversé {mot: [positions]} : on le remet dans l'ordre."""
    if not inv:
        return ""
    words = {pos: w for w, poss in inv.items() for pos in poss}
    return " ".join(words[i] for i in sorted(words))[:limit]


def fetch_abstracts(ids: list[str]) -> dict[str, str]:
    """Résumé (tronqué) d'articles par identifiant, pour ancrer la réponse sur le contenu des sources."""
    out = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        params = {"filter": "openalex:" + "|".join(batch), "per-page": 50, "select": "id,abstract_inverted_index"}
        for w in _get(params, "abstracts|" + "|".join(batch))["results"]:
            text = _abstract(w.get("abstract_inverted_index"))
            if text:
                out[_short(w["id"])] = text
    return out
