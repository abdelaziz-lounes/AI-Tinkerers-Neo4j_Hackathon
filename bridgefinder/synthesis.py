"""Réponse en langage naturel à la question, ancrée sur les ponts et les résumés des articles.

- Sans clé : synthèse déterministe à partir des chemins du graphe (aucun appel externe).
- Avec clé (Anthropic ou OpenAI) : un LLM répond à la question, mais UNIQUEMENT à partir des ponts et des résumés
  des articles fournis (il doit citer [pont n] ; une citation invalide fait rejeter la réponse).
La clé est passée en argument ou lue dans l'environnement ; elle n'est jamais écrite ni journalisée.
"""
import json
import os
import re
import urllib.request

from .bridges import KIND_LABEL

MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini"}
MAX_BRIDGES = 5


def _facts(bridges: list[dict]) -> list[str]:
    out = []
    for i, b in enumerate(bridges[:MAX_BRIDGES], 1):
        chain = " -> ".join(f"{KIND_LABEL.get(n['kind'], n['kind'])} « {n['name']} »" for n in b["chain"])
        out.append(f"[pont {i}] ({b['hops']} sauts, {'vérifié' if b['verified'] else 'non vérifié'}) {chain}")
    return out


def _excerpts(bridges: list[dict], abstracts: dict[str, str]) -> list[str]:
    """Extraits (résumés) des articles de chaque pont : la seule matière dont le LLM dispose sur le fond."""
    out = []
    for i, b in enumerate(bridges[:MAX_BRIDGES], 1):
        for n in b["chain"]:
            if n["kind"] == "Work" and abstracts.get(n["id"]):
                out.append(f"[pont {i}] « {n['name']} » : {abstracts[n['id']]}")
    return out


def _first(text: str, limit: int = 260) -> str:
    sent = re.split(r"(?<=[.!?])\s+", text.strip())[0]
    return sent if len(sent) <= limit else sent[:limit].rsplit(" ", 1)[0] + "…"


def template_summary(question: str, domains: str, bridges: list[dict], abstracts: dict[str, str] | None = None) -> str:
    """Sans LLM : pistes extraites telles quelles des résumés des articles des ponts (rien n'est reformulé)."""
    if not bridges:
        return f"Aucun lien indirect trouvé pour cette question avec ces articles."
    abstracts = abstracts or {}
    lines = [f"Pistes tirées des articles reliés à votre question. Ce sont des extraits de sources, "
             "à vérifier, pas des conclusions :"]
    for i, b in enumerate(bridges[:3], 1):
        a, z, mids = b["chain"][0], b["chain"][-1], b["chain"][1:-1]
        via = ", ".join(f"{KIND_LABEL.get(n['kind'], n['kind'])} « {n['name']} »" for n in mids)
        lines.append(f"- [pont {i}] « {a['name']} » et « {z['name']} » sont reliés par {via} ({b['hops']} sauts).")
        for n in (z, a):
            if abstracts.get(n["id"]):
                lines.append(f"    « {n['name']} » : {_first(abstracts[n['id']])}")
                break
    return "\n".join(lines)


def _prompt(question, domains, bridges, abstracts) -> tuple[str, str]:
    system = ("Tu es un assistant de recherche. Tu réponds à la question de l'utilisateur en t'appuyant UNIQUEMENT sur "
              "les titres et extraits d'articles fournis (ponts trouvés dans un graphe bibliographique). "
              "RÈGLES STRICTES : (1) n'emploie AUCUN terme technique (technologie, procédé, méthode, équipement) qui "
              "n'apparaît pas tel quel dans les titres ou extraits ; en cas de doute, reste général ; "
              "(2) n'ajoute ni chiffre, ni mécanisme, ni détail absent des extraits ; "
              "(3) mets entre guillemets les expressions reprises des sources ; "
              "(4) chaque phrase d'idée se termine par le pont dont elle vient, au format [pont n] ; "
              "(5) si les extraits ne permettent pas de répondre à un aspect, dis-le explicitement. "
              "Réponds en français, en 120 à 200 mots : une réponse directe en une ou deux phrases, puis 2 à 4 pistes "
              "(une phrase chacune), puis ce qu'il faut vérifier.")
    ex = _excerpts(bridges, abstracts)
    user = (f"Question : {question}\nDomaines explorés : {domains}\n\nPonts trouvés :\n" + "\n".join(_facts(bridges)) +
            "\n\nExtraits des articles :\n" + ("\n".join(ex) if ex else "(aucun résumé disponible : réponds seulement avec les titres)") +
            "\n\nRéponds à la question.")
    return system, user


def _post(url: str, headers: dict, body: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _llm(provider: str, key: str, system: str, user: str) -> str:
    if provider == "anthropic":
        r = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"},
                  {"model": MODELS[provider], "max_tokens": 900, "temperature": 0, "system": system,
                   "messages": [{"role": "user", "content": user}]})
        return "".join(c.get("text", "") for c in r["content"] if c.get("type") == "text")
    r = _post("https://api.openai.com/v1/chat/completions", {"authorization": f"Bearer {key}"},
              {"model": MODELS[provider], "max_tokens": 900, "temperature": 0,
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    return r["choices"][0]["message"]["content"]


def synthesize(question: str, domains: str, bridges: list[dict], provider: str | None = None,
               api_key: str | None = None, abstracts: dict[str, str] | None = None) -> dict:
    """-> {"text", "mode": "llm:<provider>" | "template", "note"?}. Retombe sur la synthèse déterministe si besoin."""
    provider = provider or os.getenv("LLM_PROVIDER", "anthropic")
    key = api_key or os.getenv("ANTHROPIC_API_KEY" if provider == "anthropic" else "OPENAI_API_KEY")
    abstracts = abstracts or {}
    fallback = template_summary(question, domains, bridges, abstracts)
    if not bridges or not key or provider not in MODELS:
        return {"text": fallback, "mode": "template"}
    try:
        text = _llm(provider, key, *_prompt(question, domains, bridges, abstracts)).strip()
    except Exception as e:  # réseau, clé refusée, quota : jamais bloquant, jamais de détail de la clé
        return {"text": fallback, "mode": "template", "note": f"LLM indisponible ({type(e).__name__}), synthèse automatique utilisée."}
    cited = {int(n) for n in re.findall(r"\[pont (\d+)\]", text)}
    if not text or any(not 1 <= n <= min(len(bridges), MAX_BRIDGES) for n in cited):
        return {"text": fallback, "mode": "template", "note": "Réponse du LLM rejetée (citation invalide), synthèse automatique utilisée."}
    return {"text": text, "mode": f"llm:{provider}"}
