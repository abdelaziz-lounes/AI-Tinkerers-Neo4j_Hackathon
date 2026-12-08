# BridgeFinder

**Discover the connections others miss.**

BridgeFinder is a graph-powered, multi-agent research assistant that discovers meaningful connections across scientific fields and turns them into evidence-backed insights.

## How it works

1. A user submits a complex research question.
2. **LangGraph** coordinates the research workflow and specialized agents.
3. The research agent retrieves relevant scholarly records from **OpenAlex**.
4. BridgeFinder extracts publications, authors, institutions, topics, and citation links, then stores them in **Neo4j**.
5. **Hybrid GraphRAG** combines semantic/vector retrieval with Cypher graph traversal to find indirect connections.
6. A critic/evidence step checks that proposed connections are supported by retrieved sources.
7. The system returns explainable findings, graph paths, and source references.

## Data sources

| Source | Role in BridgeFinder | MVP status |
|---|---|---|
| [OpenAlex](https://openalex.org/) · [API documentation](https://docs.openalex.org/) | Primary source for open scholarly metadata: works, abstracts where available, authors, institutions, topics, and citation relationships. | **Primary** |
| [Wikidata](https://www.wikidata.org/) · [SPARQL query service](https://query.wikidata.org/) | Optional enrichment for entities and links between research topics and real-world concepts. | Later / optional |
| [Crossref](https://www.crossref.org/) · [REST API](https://api.crossref.org/) | Optional DOI and publication-metadata enrichment or validation. | Later / optional |

The MVP should start with OpenAlex to keep ingestion focused and reproducible. External records should retain their source identifiers and URLs so that every insight can be traced back to its evidence. Availability of abstracts and other fields varies by record.

## Knowledge graph

The graph connects research outputs to the people, organizations, and concepts behind them. The initial schema is intentionally small and can be extended as the MVP develops.

### Core node types

- `Work` — scholarly publication; e.g. title, DOI, year, abstract, OpenAlex ID, source URL.
- `Author` — researcher; e.g. name and OpenAlex ID.
- `Institution` — university or research organization.
- `Topic` — research concept or topic assigned to a work.
- `Investigation` — a user's research question and its subtopics.
- `Insight` — a candidate connection or finding produced by the workflow.

### Relationships

- `(Author)-[:AUTHORED]->(Work)`
- `(Author)-[:AFFILIATED_WITH]->(Institution)`
- `(Work)-[:CITES]->(Work)`
- `(Work)-[:HAS_TOPIC]->(Topic)`
- `(Investigation)-[:TARGETS]->(Topic)`
- `(Insight)-[:SUPPORTED_BY]->(Work)`
- `(Insight)-[:CONNECTS]->(Topic)`

### Graph overview

```mermaid
flowchart LR
    A[Author] -->|AUTHORED| W[Work]
    A -->|AFFILIATED_WITH| I[Institution]
    W1[Work] -->|CITES| W2[Work]
    W -->|HAS_TOPIC| T[Topic]
    Q[Investigation] -->|TARGETS| T
    S[Insight] -->|SUPPORTED_BY| W
    S -->|CONNECTS| T
```

A typical discovery path might look like:

```mermaid
flowchart TD
    Q[Research question] --> T1[Data center waste heat]
    T1 --> W1[Data center research paper]
    W1 -->|shares topic / citation path| W2[District heating paper]
    W2 --> T2[Urban heat networks]
    T2 --> S[Evidence-backed interdisciplinary insight]
    W1 --> S
    W2 --> S
```

The second diagram illustrates the kind of bridge BridgeFinder aims to surface; it is an example workflow, not a claim about a preloaded result.

## Multi-agent workflow

- **Planner** — decomposes the question into searchable subtopics.
- **Researcher** — retrieves relevant works and metadata from OpenAlex.
- **Graph analyst** — explores graph neighborhoods and multi-hop paths in Neo4j.
- **Critic / evidence checker** — verifies that each proposed connection is supported by sources.
- **Synthesis** — produces a concise answer with explanations, graph paths, and references.

LangGraph manages shared state and the sequence of steps. Neo4j is the structured knowledge layer; vector retrieval helps find semantically relevant works, while graph traversal exposes relationships that keyword or vector search alone may miss.

## Technology

- **Python** — application and agent implementation
- **LangGraph** — multi-agent orchestration and state management
- **Neo4j** — knowledge graph and graph queries
- **Neo4j GraphRAG for Python** — hybrid vector and graph retrieval ([documentation](https://neo4j.com/docs/neo4j-graphrag-python/current/))
- **OpenAlex** — primary scholarly metadata source ([API documentation](https://docs.openalex.org/))
- **FastAPI** — backend API
- **Docker** — reproducible local development and deployment

## Getting started

The project is under active development. Installation steps, environment variables, and run commands will be added as the MVP is implemented. For the first demo, use a small, bounded OpenAlex query and keep a compact local sample dataset as a fallback if the live API is unavailable.

## Project goal

Turn fragmented knowledge into connected intelligence, helping people discover ideas and opportunities that traditional search systems overlook.

