"""Pipeline multi-agents d'une enquête. Une seule question en entrée ; chaque agent écrit sa tâche dans le graphe
(mémoire partagée) et le générateur émet des événements pour l'interface en direct.

Agents : Planificateur (découpe la question en domaines voisins) -> Chercheur (OpenAlex) ->
Analyste du graphe (chemins dans Relate) -> Critique (vérification à règles) -> Synthèse.
"""
import json
import re
import time
import uuid
from collections import Counter

from . import openalex
from .bridges import find_bridges
from .db import Graph
from .load import start_investigation
from .synthesis import synthesize

SEED_N, NEIGHBOR_N, MAX_REFS, MAX_NEIGHBORS = 20, 12, 150, 3


def _task(graph: Graph, inv: str, agent: str, desc: str, after: str | None = None) -> str:
    tid = uuid.uuid4().hex[:10]
    graph.run("""MATCH (i:Investigation {id:$i}) MERGE (a:Agent {name:$a})
                 CREATE (t:AgentTask {id:$t, description:$d, created:datetime()})
                 CREATE (a)-[:PERFORMED]->(t), (i)-[:HAS_TASK]->(t)""", i=inv, a=agent, t=tid, d=desc)
    if after:
        graph.run("MATCH (t:AgentTask {id:$t}), (p:AgentTask {id:$p}) CREATE (t)-[:DEPENDS_ON]->(p)", t=tid, p=after)
    return tid


def plan(question: str):
    """Planificateur sans LLM : le domaine du sujet = sous-champ dominant des articles trouvés ; les domaines voisins =
    sous-champs les plus fréquents parmi les références de ces articles. -> (seed, domaine_sujet, voisins)."""
    seed = openalex.search(question, SEED_N)
    doms = Counter(w["domain"]["id"] for w in seed if w.get("domain"))
    if len(seed) < 3 or not doms:
        return seed, None, []
    names = {w["domain"]["id"]: w["domain"]["name"] for w in seed if w.get("domain")}
    seed_id = doms.most_common(1)[0][0]
    refs = [r for r, _ in Counter(c for w in seed for c in w["cites"]).most_common(MAX_REFS)]
    ref_doms = openalex.fetch_domains(refs)
    count = Counter(d["id"] for d in ref_doms.values() if d["id"] != seed_id)
    fields = {w["domain"]["id"]: w["domain"].get("field", "") for w in seed if w.get("domain")}
    for d in ref_doms.values():
        names[d["id"]] = d["name"]
        fields[d["id"]] = d.get("field", "")
    # Voisins les plus cités, en privilégiant des CHAMPS différents (et différents de celui du sujet) pour des ponts moins évidents.
    ranked = [(i, n) for i, n in count.most_common() if n >= 2]
    picked, used_fields = [], {fields.get(seed_id, "")}
    for i, n in ranked:
        if fields.get(i, "") not in used_fields and len(picked) < MAX_NEIGHBORS:
            picked.append((i, n)); used_fields.add(fields.get(i, ""))
    for i, n in ranked:  # complète si pas assez de champs distincts
        if (i, n) not in picked and len(picked) < MAX_NEIGHBORS:
            picked.append((i, n))
    neighbors = [{"id": i, "name": names[i], "field": fields.get(i, ""), "refs": n} for i, n in picked]
    return seed, {"id": seed_id, "name": names[seed_id], "field": fields.get(seed_id, "")}, neighbors


def investigate(question: str, graph: Graph, provider: str | None = None, api_key: str | None = None,
                pace: float = 0.0):
    """Générateur d'événements {type: step|domains|bridge|summary|done|error, ...}."""
    def step(agent, status, msg, **extra):
        if pace and status == "start":
            time.sleep(pace)
        return {"type": "step", "agent": agent, "status": status, "msg": msg, **extra}

    try:
        yield step("Planificateur", "start", "Je cherche les articles du sujet et les domaines voisins qu'ils citent…")
        seed, subject, neighbors = plan(question)
        if not subject or not neighbors:
            yield {"type": "error", "msg": "Pas assez de résultats pour cette question. Essaie une formulation plus précise (en anglais de préférence)."}
            return
        yield {"type": "domains", "subject": subject, "neighbors": neighbors}
        yield step("Planificateur", "done", f"Sujet : {subject['name']}. Domaines voisins : " + ", ".join(n["name"] for n in neighbors))

        yield step("Chercheur", "start", "Je récupère des articles OpenAlex dans chaque domaine voisin…")
        explored = {n["name"]: openalex.search(question, NEIGHBOR_N, domain_id=n["id"]) for n in neighbors}
        explored = {k: v for k, v in explored.items() if v}
        total = len(seed) + sum(len(v) for v in explored.values())
        inv = start_investigation(graph, question, seed, explored)
        graph.run("MATCH (i:Investigation {id:$i}) SET i.domains=$d", i=inv,
                  d=json.dumps({"subject": subject, "neighbors": neighbors}, ensure_ascii=False))
        t0 = _task(graph, inv, "Planificateur", f"Découpe : {subject['name']} + {len(neighbors)} domaines voisins")
        t1 = _task(graph, inv, "Chercheur", f"{total} articles chargés dans le graphe", t0)
        yield step("Chercheur", "done", f"{total} articles chargés dans le graphe Relate.")

        yield step("Analyste du graphe", "start", "Je cherche des chemins indirects dans le graphe (≤ 4 sauts)…")
        bridges = find_bridges(graph, inv, resolve_titles=openalex.fetch_titles)
        t2 = _task(graph, inv, "Analyste du graphe", f"{len(bridges)} chemins trouvés", t1)
        yield step("Analyste du graphe", "done", f"{len(bridges)} chemins indirects trouvés.")

        yield step("Critique", "start", "Je vérifie que chaque chemin est complet et nommé…")
        ok = [b for b in bridges if b["verified"]]
        t3 = _task(graph, inv, "Critique", f"{len(ok)}/{len(bridges)} ponts vérifiés", t2)
        insight_ids = []
        for i, b in enumerate(bridges):
            insight_ids.append(_save_insight(graph, inv, b, {n["name"]: n["id"] for n in neighbors}, i))
            yield {"type": "bridge", "index": i, **b}
        yield step("Critique", "done", f"{len(ok)} pont(s) vérifié(s) sur {len(bridges)}.")

        yield step("Synthèse", "start", "Je réponds à la question à partir des ponts et des résumés des articles…")
        wanted = sorted({n["id"] for b in bridges[:5] for n in b["chain"] if n["kind"] == "Work"})
        try:
            abstracts = openalex.fetch_abstracts(wanted)  # contenu des sources : sans lui, aucune réponse sur le fond
        except Exception:
            abstracts = {}
        syn = synthesize(question, ", ".join(n["name"] for n in neighbors), bridges, provider=provider, api_key=api_key,
                         abstracts=abstracts)
        _task(graph, inv, "Synthèse", f"Réponse ({syn['mode']})", t3)
        _save_answer(graph, inv, syn, insight_ids)
        yield {"type": "summary", **syn}
        yield step("Synthèse", "done", "Réponse prête.")
        yield {"type": "done", "investigation": inv, "articles": total, "bridges": len(bridges), "verified": len(ok),
               "xp": sum(b["xp"] for b in bridges)}
    except Exception as e:  # réseau / quota OpenAlex, etc. : message clair, pas de trace côté utilisateur
        yield {"type": "error", "msg": f"Échec de l'enquête ({type(e).__name__}). Réessaie ; si OpenAlex est saturé, utilise une question déjà en cache."}


def _save_insight(graph: Graph, inv: str, b: dict, domain_ids: dict[str, str], idx: int = 0) -> str:
    iid = uuid.uuid4().hex[:10]
    first, last = b["chain"][0]["name"], b["chain"][-1]["name"]
    graph.run("""MATCH (i:Investigation {id:$inv})
                 CREATE (s:Insight {id:$id, text:$t, hops:$h, verified:$v, domain:$d, idx:$x, payload:$p, created:datetime()}),
                        (i)-[:HAS_INSIGHT]->(s)""", inv=inv, id=iid, t=f"{first} ↔ {last}", h=b["hops"], v=b["verified"],
              d=b["domain"], x=idx, p=json.dumps(b, ensure_ascii=False))
    for n in b["chain"]:
        if n["kind"] == "Work":
            graph.run("MATCH (s:Insight {id:$s}), (w:Work {id:$w}) MERGE (s)-[:SUPPORTED_BY]->(w)", s=iid, w=n["id"])
            if n["name"] != n["id"]:  # titre résolu après coup : on le garde dans le graphe pour la relecture
                graph.run("MATCH (w:Work {id:$w}) WHERE w.title IS NULL OR w.title = $w SET w.title=$t, w.url=$u",
                          w=n["id"], t=n["name"], u=n.get("url"))
    if b["domain"] in domain_ids:
        graph.run("MATCH (s:Insight {id:$s}), (d:Domain {id:$d}) MERGE (s)-[:CONNECTS]->(d)", s=iid, d=domain_ids[b["domain"]])
    return iid


def _save_answer(graph: Graph, inv: str, syn: dict, insight_ids: list[str]) -> None:
    """La réponse est un nœud du graphe, relié à l'enquête et aux ponts qu'elle cite : mémoire rejouable."""
    aid = uuid.uuid4().hex[:10]
    graph.run("""MATCH (i:Investigation {id:$i})
                 CREATE (a:Answer {id:$a, text:$t, mode:$m, note:$n, created:datetime()}), (i)-[:HAS_ANSWER]->(a)""",
              i=inv, a=aid, t=syn["text"], m=syn["mode"], n=syn.get("note") or "")
    for n in {int(x) for x in re.findall(r"\[pont (\d+)\]", syn["text"])}:
        if 1 <= n <= len(insight_ids):
            graph.run("MATCH (a:Answer {id:$a}), (s:Insight {id:$s}) MERGE (a)-[:CITES]->(s)", a=aid, s=insight_ids[n - 1])


def load_investigation(graph: Graph, inv_id: str) -> dict | None:
    """Rouvre une enquête depuis le graphe (sans rien relancer) : domaines, ponts dans l'ordre, réponse."""
    head = graph.run("MATCH (i:Investigation {id:$i}) RETURN i.question AS q, i.domains AS d", i=inv_id)
    if not head:
        return None
    rows = graph.run("""MATCH (:Investigation {id:$i})-[:HAS_INSIGHT]->(s:Insight)
                        RETURN s.payload AS p, s.idx AS x ORDER BY x""", i=inv_id)
    ans = graph.run("""MATCH (:Investigation {id:$i})-[:HAS_ANSWER]->(a:Answer)
                       RETURN a.text AS text, a.mode AS mode, a.note AS note LIMIT 1""", i=inv_id)
    doms = json.loads(head[0]["d"]) if head[0]["d"] else None
    return {"id": inv_id, "question": head[0]["q"], "domains": doms,
            "bridges": [json.loads(r["p"]) for r in rows if r["p"]],
            "answer": ({"text": ans[0]["text"], "mode": ans[0]["mode"], "note": ans[0]["note"] or None} if ans else None)}


def history(graph: Graph, limit: int = 20) -> list[dict]:
    rows = graph.run("""MATCH (i:Investigation)
                        OPTIONAL MATCH (i)-[:HAS_INSIGHT]->(s:Insight)
                        RETURN i.id AS id, i.question AS question, i.created AS created, count(s) AS bridges
                        ORDER BY created DESC LIMIT $n""", n=limit)
    return [{"id": r["id"], "question": r["question"], "bridges": r["bridges"]} for r in rows]
