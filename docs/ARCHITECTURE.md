# BridgeFinder architecture

BridgeFinder turns one question into a bounded investigation, records what it learns in a persistent
Neo4j Relate graph, and answers from that graph with citations. Every stage is deterministic
except the optional LLM synthesis, and that step is validated against the evidence.

```mermaid
flowchart LR
    Q[Question] --> P[QueryPlanner<br/>controlled topics + keywords<br/>+ LLM research directions, live]
    P --> M[Memory recall<br/>known entities, earlier investigations]
    M --> D[SourceDiscoverer<br/>OpenAlex + GitHub, bounded]
    D --> I[GraphIngestor<br/>MERGE + provenance + verify]
    I --> A[GraphAnalyst<br/>links, lineage, paths, bridges]
    A --> X[Discoveries<br/>persisted inferences]
    A --> S[Synthesizer<br/>evidence pack -> cited answer]
    S --> UI[Streamlit UI / CLI]
    I <--> G[(Relate store<br/>data/bridgefinder.rl)]
    A <--> G
    X --> G
    M <--> G
```

## Pipeline

| Stage | Module | What happens |
|---|---|---|
| Plan | `agents/investigator.py` `QueryPlanner` | Literal controlled-vocabulary matches in the question become focus topics (specific before generic, ordered by position); instruction words and question filler are removed from the keywords, and acronyms such as AI are kept unless a topic covers them. In live mode with an LLM configured, the model also proposes 2–4 research directions and the searches (`apply_llm_plan`): plain words only, capped in number and length, focus topics kept rule-based for memory recall, and the rule-based plan used if the output is unusable. Offline replay always plans by rules, so recorded requests replay exactly. At most 2 OpenAlex and 2 GitHub queries run. |
| Recall | `agents/analyst.py` `GraphAnalyst.recall` | Before fetching anything, the graph is asked which papers and repositories already carry the focus topics, and which completed investigations focused on them. |
| Discover | `agents/investigator.py` `SourceDiscoverer` | Searches (title/abstract, then full text) for papers and repositories. Reads READMEs of the top 10 repositories, then follows references: GitHub searches for READMEs citing the top papers' arXiv ids (kept only if the id is literally in the README), repository URLs written in paper records, papers cited by README DOIs/arXiv ids, and works cited by 2 or more retrieved papers. Every step has a fixed cap. |
| Ingest | `graph/ingestion.py` | One write transaction MERGEs papers, authors, institutions, repositories, owners, topics and evidence excerpts on stable keys. Explicit links and citations are then linked across the *whole* graph, and the write is read back and verified. |
| Analyze | `agents/analyst.py` + `graph/queries.py` | Bounded Cypher: explicit links, citation-lineage chains (`paper -CITES-> paper <-MENTIONS_PAPER- repo`), foundational and co-cited papers, shared authors, topic bridges, and shortest paths between top papers and repositories (sourced-fact relationships first, then thematic paths of 3+ hops). |
| Persist discoveries | `reasoning/discovery.py` | Inferences become `Discovery` nodes with method, confidence and supporting evidence. Ids are content-stable, so re-finding a connection re-confirms it (`times_confirmed`) instead of duplicating it. |
| Synthesize | `agents/synthesizer.py`, `llm/` | Builds an evidence pack (P papers, R repositories, L explicit links, B bridges, H paths, C citation facts, A researchers, M memory), then writes the answer deterministically or with an LLM, followed by validation. |
| Store | `orchestrator.py` | The investigation node keeps its plan, answer, evidence and stats; history can be reopened later and its connections recomputed against the current graph. |

## Relate connection management

These are the Relate facts the design rests on (verified against relate-db 1.6.0):

- **Embedded, single owner.** A writable store belongs to one process. A second `relate.connect()`
  on the same file fails with `storage locked`, even read-only, so scripts refuse to run while
  the app holds the store.
- **Thread-affine connections** (`threadsafety = 1`). Streamlit reruns run on different threads.
  `GraphStore` (`graph/connection.py`) therefore opens the connection inside a dedicated
  single-worker executor and runs every statement there, converting results to plain Python
  values before they leave the thread.
- **One connection per process.** `get_store(path)` keeps a process-wide singleton per path; the
  Streamlit app caches it with `st.cache_resource`, so reruns reuse it instead of opening
  competing connections. `atexit` closes it.
- **Transactions.** `write_transaction` sets `autocommit = False`, runs the statements, then
  commits, rolling back on any error. In relate-db 1.6.0, `execute("BEGIN")` is not accepted by
  the Python client.
- **Bounded, parameterized queries.** All values are bound as `$parameters`. The only inlined
  values are the variable-length bound and the relationship-type set of the shortest-path query,
  which Cypher cannot parameterize; both are validated against fixed choices.
- **Nulls.** Relate rejects `MERGE` with null properties, so properties are cleaned before writing.
- **Persistence** is verified by closing and reopening the store in `tests/integration/test_persistence.py`.
- **No destructive operations.** Nothing in BridgeFinder deletes or replaces a graph. Schema setup is
  `CREATE ... IF NOT EXISTS` only.

## Data sources

`connectors/http.py` is shared by both sources:

- Every successful response is cached on disk, keyed by URL plus request parameters. API keys
  and the OpenAlex contact email (`mailto`) are left out of both the key and the stored entry,
  so caches and snapshots hold no personal data and replay on any machine.
- Timeouts, 429 and 5xx responses are retried with exponential backoff, honouring `Retry-After`.
- GitHub's exhausted-quota 403 fails fast, with a message asking for a token.
- Offline mode replays a recorded snapshot and raises `OfflineCacheMiss` for anything not recorded.

Snapshots (`snapshot.py`, `scripts/record_snapshot.py`) are real responses trimmed to the
fields the parsers read. The recorder replays every snapshot in a fresh process with a different
hash seed and compares the results, which is how a request-ordering bug that depended on set
iteration order was caught and fixed.

## Normalization and provenance

- `extraction/normalization.py` holds about 50 controlled topics with aliases and acronyms.
  Acronyms match case-sensitively; ambiguous terms such as *cypher* are accepted only as
  explicit labels. Generic topics (LLM, AI, ML) are flagged and down-weighted, and generic
  topics cannot carry a multi-hop path.
- Every `HAS_TOPIC` edge records `source` (OpenAlex topic/keyword, GitHub topic, text),
  `method` (source label, alias map, normalized label, vocabulary match), `confidence`, and for
  text matches the excerpt.
- `extraction/references.py` extracts only literal arXiv ids, DOIs and `github.com/owner/repo`
  URLs.

## Synthesis and validation

`llm/provider.py` implements:

- **Anthropic** (Claude Opus 5.5 by default): structured JSON output via `output_config.format`, server-side refusal fallbacks, and typed SDK errors mapped to `LLMError`.
- **OpenAI**: JSON mode; requires an explicitly configured model.

Provider selection only checks whether a credential variable is present. Values are never
logged or shown.

`validate_answer` then:

- removes citation ids that are not in the evidence pack;
- drops findings left without a valid citation;
- downgrades `direct_evidence` to `graph_inference` when no cited item is direct;
- strips invalid ids from the summary.

The prompt forbids describing a shared topic as an implementation. The UI labels the answer as
LLM, deterministic, or deterministic fallback, and shows the fallback reason.

## UI

`ui/dashboard.py` is a single Streamlit page:

- **Ask**: an empty question box (Ctrl+Enter submits), example questions, and live stage progress;
- **History**: every past question from the graph, searchable, with what it found and what it built on; *Open* shows
  the stored answer (connections recomputed against today's graph) and *Ask again* re-runs it from memory;
- the answer header: research directions, the plan used, and memory chips (earlier questions built on, sources reused,
  discoveries re-confirmed);
- **Answer**: cited findings and an evidence list;
- **Knowledge graph**: PyVis with discovered paths highlighted and a neighbourhood explorer;
- **Connections & paths**: explicit links, citation lineages, multi-hop paths and topic bridges;
- **Sources**: papers and repositories, marked new or known earlier;
- **Memory & history**: what was reused and which earlier investigations relate.

The sidebar shows graph size (questions, discoveries, papers, repositories) and configuration status (without secrets).
`tests/integration/test_ui.py` drives the page headlessly with Streamlit's AppTest.

## Determinism and testing

Given the same source responses, the pipeline produces the same graph and answer. This is what
makes the fixture-backed tests and the benchmark reproducible:

- the planner, ranking and traversal are deterministic;
- request order avoids set iteration;
- discovery ids are content hashes.
