"""Mémoire persistante des agents dans le graphe (Investigation / Finding / AgentTask)."""
import uuid


def start_investigation(graph, question: str) -> str:
    iid = str(uuid.uuid4())
    graph.run("CREATE (:Investigation {id:$id, question:$q, created:datetime()})", id=iid, q=question)
    return iid


def log_task(graph, iid: str, agent: str, description: str, depends_on: str | None = None) -> str:
    tid = str(uuid.uuid4())
    graph.run(
        """MATCH (i:Investigation {id:$iid}) MERGE (a:Agent {name:$agent})
           CREATE (t:AgentTask {id:$tid, description:$d, created:datetime()})
           CREATE (a)-[:PERFORMED]->(t), (i)-[:HAS_TASK]->(t)""",
        iid=iid, agent=agent, tid=tid, d=description)
    if depends_on:
        graph.run("MATCH (t:AgentTask {id:$t}), (p:AgentTask {id:$p}) CREATE (t)-[:DEPENDS_ON]->(p)",
                  t=tid, p=depends_on)
    return tid


def save_finding(graph, iid: str, text: str, evidence_names: list[str]):
    graph.run(
        """MATCH (i:Investigation {id:$iid})
           CREATE (f:Finding {text:$t, created:datetime()}), (i)-[:HAS_FINDING]->(f)
           WITH f UNWIND $names AS n
           MATCH (e) WHERE (e:Actor OR e:Organization) AND e.name = n
           MERGE (f)-[:BASED_ON]->(e)""",
        iid=iid, t=text, names=evidence_names)


def recall(graph, keyword: str, limit: int = 5) -> list[dict]:
    return graph.run(
        """MATCH (i:Investigation)-[:HAS_FINDING]->(f:Finding)
           WHERE toLower(f.text) CONTAINS toLower($k) OR toLower(i.question) CONTAINS toLower($k)
           RETURN i.question AS question, f.text AS finding ORDER BY f.created DESC LIMIT $n""",
        k=keyword, n=limit)
