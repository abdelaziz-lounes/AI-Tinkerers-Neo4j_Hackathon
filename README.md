[README - Lorenzo.md](https://github.com/user-attachments/files/36046612/README.-.Lorenzo.md)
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


## Proposed extension: Research Gap Discovery

**Map the knowledge. Find the gap.**

BridgeFinder should not only discover existing connections between scientific papers, but also identify promising connections that have not yet been sufficiently explored. The purpose of mapping scientific knowledge is to reveal where new knowledge could emerge.

### Theoretical foundation: Structural Holes

In sociology, Ronald Burt's concept of **structural holes** describes gaps between otherwise connected social groups. Applied to scientific knowledge, this suggests looking for research communities that are internally well connected and conceptually related, but rarely interact or cite one another.

This also builds on Don R. Swanson's **literature-based discovery**, which explores how connecting previously disconnected bodies of literature can generate new scientific hypotheses.

```mermaid
flowchart LR
    subgraph A[Research community A]
        A1((Paper A1)) --- A2((Paper A2))
        A2 --- A3((Paper A3))
        A3 --- A1
    end
    subgraph B[Research community B]
        B1((Paper B1)) --- B2((Paper B2))
        B2 --- B3((Paper B3))
        B3 --- B1
    end
    A2 -.- G{Potential structural hole}
    G -.- B2
    G --> H[New research hypothesis]
    classDef fieldA fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef fieldB fill:#d1fae5,stroke:#059669,color:#064e3b
    classDef gap fill:#fef3c7,stroke:#d97706,color:#78350f
    class A1,A2,A3 fieldA
    class B1,B2,B3 fieldB
    class G gap
```

The dashed links represent a candidate connection, not an established scientific relationship. A structural gap alone does not demonstrate a genuine research gap.

### Three types of research gaps

| Gap type | Discovery opportunity |
|---|---|
| Disciplinary | Related research communities that rarely exchange knowledge. |
| Methodological | A method from one field that could address a problem in another. |
| Theoretical | Existing theories that could be combined into a new testable hypothesis. |

### Quantifying the gap: Gap Score

Neo4j makes it possible to estimate the structural separation between research communities, while vector retrieval estimates their semantic proximity. Combining these signals can help prioritize candidate bridges.

| Component | Proposed measurement | Weight |
|---|---|---:|
| Semantic similarity (S) | Embedding similarity between relevant works or topic representations | 35% |
| Disciplinary distance (D) | Distance between fields in the topic hierarchy or research communities | 20% |
| Cross-field connectivity (C) | Observed cross-community citations relative to expected connectivity, accounting for field size and publication year | 25% |
| Evidence strength (E) | Relevance and adequacy of retrieved sources supporting the proposed connection | 20% |

With all components normalized to [0, 1], a proposed heuristic is:

```text
Gap Score = 100 × (0.35 × S + 0.20 × D + 0.25 × (1 − C) + 0.20 × E)
```

Only candidates meeting minimum semantic relevance and evidence thresholds should be ranked. Missing or incomplete data should be flagged rather than treated as zero connectivity. The score is a prioritization heuristic, not a validated measure of scientific novelty or discovery probability. Weights and thresholds require calibration.

### Integration with the existing multi-agent workflow

```mermaid
flowchart LR
    R[Researcher] --> N[(Neo4j)]
    N --> G[Graph analyst]
    V[Vector retrieval] --> G
    G --> H[Candidate gaps and Gap Score]
    H --> C[Critic / evidence checker]
    C --> S[Research Opportunity Card]
```

The **Graph analyst** identifies candidate structural holes and ranks them using the Gap Score. The **Critic** distinguishes documented connections, evidence-supported inferences, and speculative hypotheses. The **Synthesis** step turns the strongest candidates into actionable research opportunities, with graph paths, references, limitations and a proposed research question.

For the MVP, this can be implemented with the existing graph schema: compare pairs of topics using their associated works and citation relationships, then store candidate bridges as `Insight` nodes. No additional agent or database is required for the initial experiment.

### Example output: Research Opportunity Card

| Field | Illustrative output |
|---|---|
| Research fields | Mechanistic Interpretability × Sociology of Knowledge |
| Gap type | Methodological |
| Research question | Can mechanistic interpretability methods help investigate how social representations are encoded in language models? |
| Proposed approach | Combine activation analysis with sociological coding of social representations. |
| Gap Score | To be computed from the retrieved graph and evidence. |
| Evidence status | Hypothesis — requires validation. |
| References | Relevant works and graph paths to be retrieved from OpenAlex. |

This is a hypothetical example, not a verified gap or an actual system output.

## Proposed evaluation: GraphRAG vs. Vector RAG

The value of the graph should be demonstrated empirically, not assumed. Compare a standard vector-based RAG baseline with BridgeFinder's hybrid GraphRAG using the **same corpus, research questions, embedding model, LLM, generation instructions, retrieval budget and context budget**. Only the retrieval strategy should differ in the controlled comparison.

```mermaid
flowchart TD
    Q[Same questions and corpus] --> V[Vector RAG]
    Q --> G[Hybrid GraphRAG]
    V --> A[Generated answer and retrieved sources]
    G --> B[Generated answer and retrieved sources]
    A --> E[Common evaluation metrics]
    B --> E
```

| Metric | What it measures | Direction |
|---|---|---|
| Precision@K | Fraction of the top K retrieved works that are relevant | Higher |
| Recall@K | Fraction of known relevant works retrieved | Higher |
| Faithfulness | Fraction of verifiable answer claims supported by retrieved sources | Higher |
| Bridge Discovery Rate | Fraction of pre-annotated reference bridges identified correctly | Higher |
| Novelty | Expert-rated originality of proposed connections, relative to the available literature | Higher |
| Latency | End-to-end response time | Lower |
| Cost | API and compute cost per query | Lower |

Precision, Recall and Faithfulness are shared RAG evaluation metrics. Bridge Discovery Rate is a proposed task-specific metric. Novelty requires a consistent human evaluation rubric and is not established by low citation connectivity alone.

**MVP benchmark:** use a small set of manually annotated interdisciplinary questions, including multi-hop cases and negative controls. Evaluate both systems against the same reference works and bridges, ideally with blinded human assessment. Report retrieval and response costs alongside accuracy; report graph construction cost separately. No benchmark results are claimed until the experiment has been run.

### Future research: Historical backtesting

Build a graph using only publications and citation information available before a chosen historical cut-off. Ask both systems to identify potential interdisciplinary bridges, then compare their predictions with connections observed in later publications. This tests whether the method can anticipate emerging research connections rather than merely reconstruct known ones.

Control for temporal leakage, including knowledge already present in the LLM and retrospective metadata. Later publications indicate subsequent exploration, not necessarily a validated scientific discovery. Scientific link prediction and larger-scale community detection are possible future extensions.

### MVP priorities and future roadmap

| MVP proposal | Future extension |
|---|---|
| Topic-level structural hole discovery | Large-scale research community detection |
| Simple, explainable Gap Score | Calibrated scoring and scientific link prediction |
| Evidence-aware Research Opportunity Card | Historical backtesting and expert validation |
| Small GraphRAG vs. Vector RAG benchmark | Larger reproducible benchmark |

**Traditional RAG retrieves knowledge. GraphRAG connects knowledge. BridgeFinder identifies where new knowledge could emerge.**

### Theoretical references

- Burt, R. S. (1992). *Structural Holes: The Social Structure of Competition*. Harvard University Press.
- Swanson, D. R. (1986). Fish oil, Raynaud's syndrome, and undiscovered public knowledge. *Perspectives in Biology and Medicine*, 30(1), 7–18.
