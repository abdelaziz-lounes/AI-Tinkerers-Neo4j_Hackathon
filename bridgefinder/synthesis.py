"""Synthèse en langage naturel des ponts trouvés.

- Sans clé : synthèse déterministe à partir des chemins du graphe (aucun appel externe).
- Avec clé (Anthropic ou OpenAI) : un LLM rédige la synthèse, mais UNIQUEMENT à partir des ponts fournis
  (il ne connaît que les titres : il doit présenter chaque lien comme une hypothèse et citer [pont n]).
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


def template_summary(domain_a: str, domain_b: str, bridges: list[dict]) -> str:
    if not bridges:
        return f"Aucun lien indirect trouvé entre « {domain_a} » et « {domain_b} » avec ces articles."
    lines = [f"{len(bridges)} lien(s) indirect(s) entre « {domain_a} » et « {domain_b} ». "
             "Ce sont des hypothèses de travail à vérifier dans les articles, pas des conclusions :"]
    for i, b in enumerate(bridges[:3], 1):
        a, z, mids = b["chain"][0], b["chain"][-1], b["chain"][1:-1]
        via = ", ".join(f"{KIND_LABEL.get(n['kind'], n['kind'])} « {n['name']} »" for n in mids)
        lines.append(f"- [pont {i}] « {a['name']} » et « {z['name']} » sont reliés par {via} ({b['hops']} sauts).")
    return "\n".join(lines)


def _prompt(domain_a, domain_b, bridges) -> tuple[str, str]:
    system = ("Tu es un assistant de recherche. Tu reçois des chemins trouvés dans un graphe bibliographique "
              "(articles, auteurs, institutions). Tu ne connais QUE les titres et les noms fournis : n'invente aucun "
              "contenu, résultat, chiffre ou affirmation sur le fond des articles. Présente chaque lien comme une "
              "hypothèse à vérifier, cite toujours [pont n], reste sous 180 mots, réponds en français.")
    user = (f"Domaine A : {domain_a}\nDomaine B : {domain_b}\n\nPonts trouvés :\n" + "\n".join(_facts(bridges)) +
            "\n\nRédige une courte synthèse : quels liens indirects relient ces deux domaines, et que vérifier ensuite.")
    return system, user


def _post(url: str, headers: dict, body: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _llm(provider: str, key: str, system: str, user: str) -> str:
    if provider == "anthropic":
        r = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"},
                  {"model": MODELS[provider], "max_tokens": 600, "system": system,
                   "messages": [{"role": "user", "content": user}]})
        return "".join(c.get("text", "") for c in r["content"] if c.get("type") == "text")
    r = _post("https://api.openai.com/v1/chat/completions", {"authorization": f"Bearer {key}"},
              {"model": MODELS[provider], "max_tokens": 600,
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    return r["choices"][0]["message"]["content"]


def synthesize(domain_a: str, domain_b: str, bridges: list[dict], provider: str | None = None,
               api_key: str | None = None) -> dict:
    """-> {"text", "mode": "llm:<provider>" | "template", "note"?}. Retombe sur la synthèse déterministe si besoin."""
    provider = provider or os.getenv("LLM_PROVIDER", "anthropic")
    key = api_key or os.getenv("ANTHROPIC_API_KEY" if provider == "anthropic" else "OPENAI_API_KEY")
    fallback = template_summary(domain_a, domain_b, bridges)
    if not bridges or not key or provider not in MODELS:
        return {"text": fallback, "mode": "template"}
    try:
        text = _llm(provider, key, *_prompt(domain_a, domain_b, bridges)).strip()
    except Exception as e:  # réseau, clé refusée, quota : jamais bloquant, jamais de détail de la clé
        return {"text": fallback, "mode": "template", "note": f"LLM indisponible ({type(e).__name__}), synthèse automatique utilisée."}
    cited = {int(n) for n in re.findall(r"\[pont (\d+)\]", text)}
    if not text or any(not 1 <= n <= min(len(bridges), MAX_BRIDGES) for n in cited):
        return {"text": fallback, "mode": "template", "note": "Réponse du LLM rejetée (citation invalide), synthèse automatique utilisée."}
    return {"text": text, "mode": f"llm:{provider}"}
