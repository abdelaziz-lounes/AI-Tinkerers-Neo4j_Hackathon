"""Récupération d'articles OpenAlex, normalisés + cache disque (démo reproductible sans réseau)."""
import hashlib, json, os, pathlib, urllib.parse, urllib.request

BASE = "https://api.openalex.org/works"
SELECT = "id,title,publication_year,doi,referenced_works,topics,authorships"


def _short(openalex_id: str | None) -> str | None:
    return openalex_id.rsplit("/", 1)[-1] if openalex_id else None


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
        "topics": [t["display_name"] for t in w.get("topics") or [] if t.get("display_name")],
        "authors": authors,
        "cites": [_short(r) for r in w.get("referenced_works") or []],
    }


def fetch(query: str, n: int = 25, cache_dir: str = "data/cache", refresh: bool = False) -> list[dict]:
    """n articles pour `query`. Clé OpenAlex optionnelle : variable OPENALEX_API_KEY."""
    pathlib.Path(cache_dir).mkdir(parents=True, exist_ok=True)
    cache = pathlib.Path(cache_dir) / (hashlib.sha1(f"{query}|{n}".encode()).hexdigest()[:12] + ".json")
    if cache.exists() and not refresh:
        return json.loads(cache.read_text())
    params = {"search": query, "per-page": n, "select": SELECT}
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    req = urllib.request.Request(BASE + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": "bridgefinder-hackathon"})
    with urllib.request.urlopen(req, timeout=30) as r:
        works = [normalize(w) for w in json.load(r)["results"]]
    cache.write_text(json.dumps(works, ensure_ascii=False, indent=1))
    return works


def fetch_titles(ids: list[str], cache_dir: str = "data/cache") -> dict[str, dict]:
    """Titres/URL d'articles par identifiant (1 requête par lot de 50, avec cache)."""
    out = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        cache = pathlib.Path(cache_dir) / ("titles_" + hashlib.sha1("|".join(batch).encode()).hexdigest()[:12] + ".json")
        pathlib.Path(cache_dir).mkdir(parents=True, exist_ok=True)
        if cache.exists():
            out.update(json.loads(cache.read_text())); continue
        params = {"filter": "openalex:" + "|".join(batch), "per-page": 50, "select": "id,title,doi"}
        if os.getenv("OPENALEX_API_KEY"):
            params["api_key"] = os.environ["OPENALEX_API_KEY"]
        req = urllib.request.Request(BASE + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "bridgefinder-hackathon"})
        with urllib.request.urlopen(req, timeout=30) as r:
            got = {_short(w["id"]): {"title": w.get("title") or "", "url": w.get("doi") or f"https://openalex.org/{_short(w['id'])}"}
                   for w in json.load(r)["results"] if w.get("title")}
        cache.write_text(json.dumps(got, ensure_ascii=False)); out.update(got)
    return out
