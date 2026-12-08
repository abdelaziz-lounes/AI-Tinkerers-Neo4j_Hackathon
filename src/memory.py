"""Mémoire persistante des agents dans Neo4j (Investigation / Finding / AgentTask)."""
import uuid

def start_investigation(driver, question: str) -> str:
    iid = str(uuid.uuid4())
    with driver.session() as s:
        s.run("CREATE (:Investigation {id:$id, question:$q, created:datetime()})", id=iid, q=question)
    return iid

def log_task(driver, iid: str, agent: str, description: str, depends_on: str | None = None) -> str:
    tid = str(uuid.uuid4())
    with driver.session() as s:
        s.run("""MATCH (i:Investigation {id:$iid})
                 MERGE (a:Agent {name:$agent})
                 CREATE (t:AgentTask {id:$tid, description:$d, created:datetime()})
                 CREATE (a)-[:PERFORMED]->(t), (i)-[:HAS_TASK]->(t)
                 WITH t MATCH (p:AgentTask {id:$dep}) CREATE (t)-[:DEPENDS_ON]->(p)""",
              iid=iid, agent=agent, tid=tid, d=description, dep=depends_on)
        if depends_on is None:  # la requête ci-dessus ne crée rien sans parent
            s.run("""MATCH (i:Investigation {id:$iid}) MERGE (a:Agent {name:$agent})
                     CREATE (t:AgentTask {id:$tid, description:$d, created:datetime()})
                     CREATE (a)-[:PERFORMED]->(t), (i)-[:HAS_TASK]->(t)""",
                  iid=iid, agent=agent, tid=tid, d=description)
    return tid

def save_finding(driver, iid: str, text: str, evidence_names: list[str]):
    with driver.session() as s:
        s.run("""MATCH (i:Investigation {id:$iid})
                 CREATE (f:Finding {text:$t, created:datetime()}), (i)-[:HAS_FINDING]->(f)
                 WITH f UNWIND $names AS n
                 MATCH (e) WHERE (e:Actor OR e:Organization) AND e.name = n
                 MERGE (f)-[:BASED_ON]->(e)""", iid=iid, t=text, names=evidence_names)

def recall(driver, keyword: str, limit: int = 5):
    with driver.session() as s:
        return [r.data() for r in s.run(
            """MATCH (i:Investigation)-[:HAS_FINDING]->(f:Finding)
               WHERE toLower(f.text) CONTAINS toLower($k) OR toLower(i.question) CONTAINS toLower($k)
               RETURN i.question AS question, f.text AS finding ORDER BY f.created DESC LIMIT $n""",
            k=keyword, n=limit)]
