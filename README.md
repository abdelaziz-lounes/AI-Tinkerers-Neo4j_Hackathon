
# BridgeFinder

### Discover the connections others miss.

BridgeFinder is a graph-powered, multi-agent research assistant that discovers meaningful connections across scientific disciplines.

Traditional research tools retrieve documents related to a question. BridgeFinder goes further: it connects publications, concepts, authors, and research areas to uncover relationships that may be overlooked by conventional search.

**Our idea:** Move from document retrieval to interdisciplinary knowledge discovery using multi-agent AI and Relate by Neo4j.

---

## 1. The Problem

Complex challenges rarely belong to a single discipline.

Researchers, founders, and innovation teams struggle to connect fragmented knowledge, identify meaningful relationships across scientific fields, and distinguish valuable research opportunities from superficial similarities.

Traditional RAG systems are effective at retrieving semantically similar documents, but they may miss indirect relationships between research areas.

BridgeFinder addresses this limitation by making the knowledge graph an active component of the research and reasoning process.

## 2. Application Scenarios

BridgeFinder supports three application scenarios. The first is the primary scenario for our four-hour hackathon MVP.

### Scenario 1 — Interdisciplinary Discovery

**Primary hackathon demonstration**

**User:** Researchers, students, founders, and innovation teams.

**Question:**

> Can AI data centers contribute to the decarbonization of urban heating?

This question involves several disciplines:

- Data center cooling and energy consumption
- Waste heat recovery
- Heat pumps and thermal storage
- District heating and urban energy systems

**Application workflow:**

1. The user submits the research question.
2. The Planner Agent decomposes it into research directions.
3. The Research Agent retrieves scientific publications from OpenAlex.
4. BridgeFinder builds a knowledge graph using Relate.
5. The Graph Analyst explores relationships between research topics and publications.
6. The system identifies promising interdisciplinary connections.
7. The Critic checks the supporting evidence.
8. The Synthesis Agent generates findings with source references and graph paths.

**Expected output:**

- Interdisciplinary insights.
- Connected scientific publications.
- Visual knowledge graph showing discovered relationships.
- Evidence supporting each proposed connection.
- New research questions and opportunities.

**Example candidate connection:**

`Data Center Waste Heat → Heat Pump Technology → District Heating Networks → Urban Energy Systems`

This is a research direction to investigate, not an assumed scientific conclusion.

### Scenario 2 — Research Gap and Opportunity Discovery

**Question:**

> What research opportunities exist at the intersection of robotics and sustainable agriculture?

BridgeFinder investigates publications across robotics, precision agriculture, computer vision, and sustainability.

The Graph Analyst explores how these research areas connect and identifies potentially underexplored intersections.

**Expected output:**

- Connected research areas.
- Potential research opportunities.
- Supporting publications.
- Hypotheses for further investigation.

A weak graph connection is not proof of a scientific research gap. Findings must be presented as opportunities requiring further literature review.

### Scenario 3 — Research Evolution and Knowledge Exploration

**Question:**

> How has reinforcement learning influenced research in robotics and autonomous systems?

BridgeFinder explores publication, citation, author, and topic relationships to illustrate how ideas evolve and spread across disciplines.

**Expected output:**

- Research trajectories.
- Related scientific publications.
- Influential topics and authors.
- Connections between research disciplines.
- Visual knowledge paths.

---

## 3. Main Solution Architecture

The main demonstration focuses on Scenario 1.

```mermaid
flowchart TD
    U["User Research Question"] --> P["Planner Agent"]
    P --> R["Research Agent"]
    R --> OA["OpenAlex API"]
    OA --> N["Normalize and Deduplicate"]
    N --> G["Relate Knowledge Graph"]
    G --> H["Hybrid Retrieval"]
    H --> A["Graph Analyst Agent"]
    A --> B["Multi-hop Connection Discovery"]
    B --> C["Candidate Bridge Ranking"]
    C --> V["Critic / Evidence Agent"]
    V --> S["Synthesis Agent"]
    S --> O["Insights + Sources + Graph Visualization"]
```

### Multi-Agent Workflow

| Component | Responsibility |
|---|---|
| Planner Agent | Decomposes the research question into topics, disciplines, and subquestions. |
| Research Agent | Generates search queries and retrieves scholarly publications from OpenAlex. |
| Graph Builder | Normalizes records and creates graph nodes and relationships in Relate. |
| Graph Analyst | Performs graph traversal and identifies candidate interdisciplinary paths. |
| Critic / Evidence Agent | Checks that proposed connections are supported by retrieved publications. |
| Synthesis Agent | Explains findings and presents evidence, graph paths, and research opportunities. |

**LangGraph** orchestrates the workflow, manages shared state, and controls execution order and conditional routing.

Deterministic operations such as API requests, record normalization, graph writes, and path retrieval should use Python functions rather than unnecessary autonomous agents.

---

## 4. Relate by Neo4j — Core Graph Database

**Relate is the primary graph database for BridgeFinder.**

Relate is an embedded Cypher graph database that runs directly inside the Python application. It avoids deploying a separate graph database server and supports persistent storage in a single `.rl` file or a directory.

For this hackathon, we use Relate instead of deploying Neo4j Aura or a separate Neo4j server.

### Why Relate?

- Embedded graph database: no separate database server to deploy.
- Native Python integration through `relate-db`.
- Cypher queries for graph creation and traversal.
- Persistent graph storage in a `.rl` file.
- Vector search and full-text search capabilities.
- Lightweight setup suited to rapid prototyping and local agent workflows.

### How BridgeFinder Uses Relate

Relate acts as the shared knowledge layer for the research workflow:

1. Store retrieved scientific publications as graph nodes.
2. Connect publications to authors, institutions, topics, and citations.
3. Store investigation context and candidate insights.
4. Execute Cypher queries to explore multi-hop relationships.
5. Use vector and full-text retrieval to find relevant publications.
6. Return graph paths and supporting records to the agents.

### Python Installation

```bash
pip install relate-db
```

### Basic Python Example

```python
import relate

with relate.connect("./bridgefinder.rl") as db:
    db.execute("""
        MERGE (w:Work {openalex_id: $id})
        SET w.title = $title,
            w.year = $year,
            w.url = $url
    """, {
        "id": "W123456",
        "title": "Example scientific publication",
        "year": 2025,
        "url": "https://openalex.org/works/W123456"
    })
```

The persistent `bridgefinder.rl` file contains the graph and can be reopened by the application.

### Relate and LangGraph

LangGraph manages the multi-agent workflow. Relate stores the research knowledge graph and can also support persistent investigation memory.

Agents access Relate through Python functions or tools that execute Cypher queries.

The responsibilities remain separate:

- **LangGraph:** workflow orchestration, state and conditional execution.
- **Relate:** graph persistence, relationships, queries and retrieval.
- **LLM:** question interpretation, candidate analysis and synthesis.

For the MVP, use the embedded Python integration rather than introducing unnecessary database services.

**Official documentation:**

- Relate: https://relatedb.ai/docs/
- Python integration: https://relatedb.ai/docs/get-started/python/
- Python client: https://relatedb.ai/docs/guides/embed/python/
- LangGraph integration: https://relatedb.ai/docs/guides/integrations/langgraph/
- GitHub: https://github.com/relatedb/relate

---

## 5. Knowledge Graph Design

The graph represents scientific knowledge and the investigations being performed.

### Node Types

| Node | Description |
|---|---|
| `Work` | Scientific publication, including title, abstract, DOI, year, and OpenAlex ID. |
| `Author` | Researcher associated with publications. |
| `Institution` | University or research organization. |
| `Topic` | Research concept assigned to a publication. |
| `Subfield` | Mid-level research classification. |
| `Field` | Broad scientific discipline. |
| `Investigation` | User research question and its subtopics. |
| `Insight` | Candidate or validated interdisciplinary connection. |

### Relationships

```text
(Author)-[:AUTHORED]->(Work)

(Author)-[:AFFILIATED_WITH]->(Institution)

(Work)-[:CITES]->(Work)

(Work)-[:HAS_TOPIC]->(Topic)

(Topic)-[:IN_SUBFIELD]->(Subfield)

(Subfield)-[:IN_FIELD]->(Field)

(Investigation)-[:TARGETS]->(Topic)

(Insight)-[:SUPPORTED_BY]->(Work)

(Insight)-[:CONNECTS]->(Topic)
```

### Graph Overview

```mermaid
flowchart LR
    A["Author"] -->|AUTHORED| W["Work"]
    A -->|AFFILIATED_WITH| I["Institution"]
    W1["Work A"] -->|CITES| W2["Work B"]
    W -->|HAS_TOPIC| T["Topic"]
    T -->|IN_SUBFIELD| SF["Subfield"]
    SF -->|IN_FIELD| F["Field"]
    Q["Investigation"] -->|TARGETS| T
    S["Insight"] -->|SUPPORTED_BY| W
    S -->|CONNECTS| T
```

### Example: Discovering a Knowledge Bridge

```mermaid
flowchart LR
    T1["Data Center Waste Heat"]
    W1["Research Paper A"]
    W2["Research Paper B"]
    T2["Heat Pump Technology"]
    T3["District Heating"]

    T1 --> W1
    W1 -->|CITES| W2
    W2 --> T2
    T2 --> T3
```

This is an illustrative graph pattern. Actual paths must be discovered from retrieved publications and verified relationships.

---

## 6. Data Sources

### Primary Source — OpenAlex

https://openalex.org/

Documentation: https://docs.openalex.org/

OpenAlex provides scholarly metadata, including:

- Scientific works and publication metadata.
- Authors and institutions.
- Research topics and classifications.
- Citation and reference relationships where available.
- Abstracts where available.

Useful endpoints:

- `/works`
- `/authors`
- `/institutions`
- `/topics`
- `/subfields`
- `/fields`

Example request:

```text
https://api.openalex.org/works?search=machine%20learning&per-page=5
```

### Optional Sources

| Source | Potential use |
|---|---|
| Wikidata | Enrich entities and connect research concepts to real-world knowledge. |
| Crossref | DOI validation and publication metadata enrichment. |

Wikidata: https://query.wikidata.org/

Crossref: https://api.crossref.org/

**MVP strategy:** Start with OpenAlex only. Wikidata and Crossref are future extensions, not requirements for the first demonstration.

---

## 7. How BridgeFinder Discovers Connections

BridgeFinder combines three complementary retrieval techniques.

### 1. Semantic / Vector Retrieval

Find publications whose titles and abstracts are conceptually related to the user's question.

### 2. Full-Text Retrieval

Find publications containing domain-specific terminology and exact scientific concepts.

### 3. Graph Traversal

Explore relationships between papers, topics, authors, and research areas using Cypher queries in Relate.

The combination helps identify paths that a simple list of semantically similar documents may not expose.

### Candidate Bridge Ranking

Candidate connections can be ranked using:

- Relevance to the original question.
- Strength of the graph path.
- Cross-disciplinary value.
- Number and quality of supporting publications.
- Unsupported assumptions.

The final ranking should prioritize relevance and evidence over novelty alone.

### Evidence Validation

The Critic Agent distinguishes:

- **Direct evidence:** sources explicitly discuss the relationship.
- **Indirect evidence:** multiple sources create a traceable connection.
- **Research hypothesis:** a promising connection that requires further investigation.

Each insight should include supporting publications, graph relationships, limitations, and source URLs.

---

## 8. Four-Hour Hackathon MVP

The objective is to demonstrate one complete research journey rather than build a general-purpose scientific discovery engine.

### Must-Have Features

- Research question input.
- Planner-generated research directions.
- OpenAlex data retrieval.
- Relate graph construction.
- Publications and topic relationships.
- Multi-hop Cypher graph traversal.
- Candidate interdisciplinary connections.
- Basic evidence validation.
- Result presentation with graph visualization and source links.

### Development Schedule

| Time | Deliverable |
|---|---|
| 00:00–00:30 | Environment setup, Relate integration, and demo question |
| 00:30–01:15 | OpenAlex retrieval and graph construction |
| 01:15–02:00 | Cypher traversal and connection discovery |
| 02:00–02:45 | LangGraph workflow and evidence validation |
| 02:45–03:30 | Basic frontend and graph visualization |
| 03:30–04:00 | End-to-end testing and final presentation |

### Scope Restrictions

To stay within four hours:

- Do not ingest a massive scientific corpus.
- Do not download and process full-text PDFs.
- Do not integrate several external data providers.
- Do not build unnecessary autonomous agents.
- Do not implement complex authentication or user management.

Prepare a small local dataset as a fallback if the live OpenAlex API is unavailable.

Keep the Relate graph bounded and its working set manageable for the embedded database.

---

## 9. Demo Strategy

The most compelling demonstration compares a conventional RAG approach with BridgeFinder.

| Traditional RAG | BridgeFinder |
|---|---|
| Retrieves semantically similar papers. | Retrieves papers and explores their relationships. |
| Produces a list of documents. | Produces candidate interdisciplinary paths. |
| Focuses on document relevance. | Focuses on connected knowledge and evidence. |
| May overlook indirect connections. | Uses graph traversal to expose indirect relationships. |

**The key demonstration:** Show how a research question about data centers leads to a traceable connection with urban heating research, including the publications and graph paths that support the proposed relationship.

---

## 10. Technology Stack

| Technology | Purpose |
|---|---|
| Python | Main application and data processing |
| LangGraph | Multi-agent orchestration |
| Relate by Neo4j | Embedded graph database and Cypher queries |
| OpenAlex | Scientific metadata retrieval |
| Embedding model | Generate semantic representations of publications |
| FastAPI | Optional backend API |
| Streamlit or lightweight frontend | Demo interface |
| Graph visualization library | Display connected nodes and relationships |
| Docker | Optional environment packaging |

---

## 11. Project Goal

BridgeFinder transforms fragmented research into connected intelligence.

By combining multi-agent reasoning, scientific metadata, and Relate by Neo4j, we aim to help researchers and innovators discover meaningful connections that traditional document retrieval systems may overlook.

---

## Prototype (branche `anass/bridgefinder`) — graphe Relate + ponts entre domaines

Fonctionne **sans clé API** : OpenAlex (sans clé, budget gratuit partagé ; clé optionnelle dans `OPENALEX_API_KEY`) + Relate (embarqué, aucun serveur).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python tests/test_bridges.py                                   # test sans réseau (données fictives)
python -m bridgefinder "data center waste heat recovery" "district heating networks"
```
**Interface Streamlit** : `streamlit run app.py` (l'exemple data center ↔ réseaux de chaleur est présélectionné ; chaque pont est affiché en chemin dessiné avec liens vers les articles).

Les réponses OpenAlex sont mises en cache dans `data/cache/` (démo rejouable hors ligne).

**Ce que ça fait** : récupère des articles pour deux domaines A et B, les charge dans un graphe Relate (`Work`, `Author`, `Institution`, `Topic`, relations `AUTHORED`, `AFFILIATED_WITH`, `CITES`, `HAS_TOPIC`), puis cherche en Cypher (`shortestPath`) des **liens indirects** (référence partagée, co-auteur, institution commune) entre un article de A et un article de B qui ne se citent pas directement. Un contrôle à règles marque chaque pont « vérifié » si tous les maillons sont des entités nommées du graphe.

**Limites connues** : A et B proches donnent des ponts via quelques articles-hubs (une limite de 2 ponts par hub est appliquée) ; l'enchaînement d'agents LangGraph n'est pas encore fait ; pas de recherche vectorielle.

**Synthèse** : sans clé, texte automatique construit à partir des chemins du graphe. Avec une clé (champ « Clé API » de l'interface, ou `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` + `LLM_PROVIDER`), un LLM rédige la synthèse **uniquement à partir des ponts trouvés** (titres seulement, liens présentés comme hypothèses, citations `[pont n]` vérifiées ; sinon retour à la synthèse automatique). Modèles : `claude-sonnet-5-5` (Anthropic) ou `gpt-4o-mini` (OpenAI). Le chemin LLM est testé avec des appels simulés, pas encore avec une vraie clé.
