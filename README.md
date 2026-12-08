# BridgeFinder

**Discover the connections others miss.**

BridgeFinder is a graph-powered investigation agent that connects academic research with the
open-source code that builds on it. You type your own question; BridgeFinder turns it into research
directions and searches, retrieves papers (OpenAlex) and repositories (GitHub), writes them into a
persistent **Neo4j Relate** knowledge graph with provenance, traverses that graph for explicit
references, citation lineages and multi-hop paths, and answers with citations to the evidence.

Every question is kept in your history with its sources and answer. You can reopen it, search it or
ask it again, and each new question starts from what the earlier ones found: known papers and
repositories are reused, and connections found before are re-confirmed instead of duplicated.

The original concept is in [docs/BRIDGEFINDER_CONCEPT.md](docs/BRIDGEFINDER_CONCEPT.md).

Built for AI Tinkerers × Neo4j 2026.

## The Research-to-Reality bridge

The question BridgeFinder is built to answer is: *which code is actually connected to this
research, and how do we know?* It keeps three kinds of connection strictly apart:

| Connection | How it is established | Stored as |
|---|---|---|
| **Explicit reference** | A README literally contains a paper's arXiv id or DOI, or a paper record links a GitHub URL | `MENTIONS_PAPER` / `REFERENCES_REPOSITORY`, backed by an `Evidence` node holding the excerpt |
| **Documented chain** | Every hop is a sourced fact (citations, explicit references, authorship), e.g. *paper → cites → paper ← README of repo* | Traversal result + `Discovery` |
| **Thematic overlap** | Paper and repository share normalized topics | `Discovery` with confidence < 1, never a factual edge |

A shared topic is never presented as proof that a repository implements a paper.

## Asking questions and history memory

- **Your own questions.** The question box starts empty. Any research question works, including
  ones that span disciplines, such as *Can AI data centers contribute to the decarbonization of urban
  heating?* Examples fill the box with one click.
- **Research directions.** A rule-based planner finds the question's topics in a curated vocabulary
  and keeps its key terms, acronyms included. When an LLM is configured, it also splits the question
  into research directions and writes the searches. Its output is cleaned and bounded, and it falls
  back to the rule-based plan if it fails. The plan used is shown with every answer.
- **History.** Next to the question box, every past question shows what it found, when, and what it
  built on. *Open* shows its stored answer, with connections recomputed against today's graph; *Ask
  again* runs it again, starting from memory.
- **Memory.** Before fetching anything, BridgeFinder asks the graph what it already knows about the
  question's topics. Each answer shows how many earlier questions it built on, which papers and
  repositories it reused, and which discoveries it re-confirmed.

## Quick start

Requirements: Python 3.11+. No API keys are required.

```powershell
python -m pip install -e ".[dev]"
```

For LLM synthesis, add the provider's extra: `".[dev,anthropic]"` or `".[dev,openai]"`.

Offline demo (replays recorded real API responses, no network):

```powershell
python scripts/seed_demo.py --offline --db data/demo.rl
```

```powershell
$env:BRIDGEFINDER_OFFLINE = "1"; $env:BRIDGEFINDER_DB_PATH = "data/demo.rl"; streamlit run app.py
```

Live mode (queries OpenAlex and GitHub; responses are cached in `data/cache`):

```powershell
streamlit run app.py
```

Command line:

```powershell
python -m bridgefinder "How are temporal knowledge graphs used for long-term memory in LLM agents?"
```

Relate stores have exactly one owning process. Run one app (or script) per store at a time;
`scripts/verify_graph.py` and `scripts/seed_demo.py` tell you if the store is locked.

## Configuration

Copy `.env.example` to `.env`. Everything is optional:

| Variable | Effect |
|---|---|
| `ANTHROPIC_API_KEY` | Enables LLM synthesis with Claude (`BRIDGEFINDER_ANTHROPIC_MODEL`, default `claude-opus-5-5`; needs the `anthropic` extra) |
| `OPENAI_API_KEY` + `BRIDGEFINDER_OPENAI_MODEL` | Enables LLM synthesis with OpenAI (needs the `openai` extra) |
| `BRIDGEFINDER_LLM_PROVIDER` | `auto` (default), `anthropic`, `openai`, `none` |
| `BRIDGEFINDER_LLM_PLANNING` | `1` (default): in live mode the LLM also proposes research directions and searches. `0` keeps planning rule-based |
| `GITHUB_TOKEN` | Raises GitHub limits from 10 searches/min and 60 requests/hour |
| `OPENALEX_API_KEY` / `OPENALEX_EMAIL` | Your own OpenAlex budget instead of the shared per-IP one. Neither is ever written to the cache or to recorded snapshots |
| `BRIDGEFINDER_DB_PATH` | Graph store (default `data/bridgefinder.rl`) |
| `BRIDGEFINDER_OFFLINE` | `1` replays `demo_snapshot/` (only the recorded questions; planning stays rule-based) |
| `BRIDGEFINDER_MAX_PAPERS` / `_MAX_REPOS` / `_MAX_READMES` / `_MAX_REFERENCE_LOOKUPS` | Retrieval bounds (12 / 12 / 10 / 10) |

Without an LLM key, answers are assembled deterministically from graph evidence, and the UI
labels them that way. With a key, the model writes findings from the same evidence pack, and the
output is validated: unknown citations are removed, uncited findings are dropped, and a finding
is downgraded to *graph inference* unless it cites direct evidence. If the model fails, the
deterministic answer is used and labelled as a fallback. The sidebar shows which synthesis is active and, when a
configured provider cannot be used (missing model or package), why.

## Measured results

From `scripts/benchmark.py`, an offline replay of the two demo questions with identical source data for both arms. All numbers are measured; see [docs/EVALUATION.md](docs/EVALUATION.md) for the method and per-question tables.

| Totals over 2 questions | Baseline (direct retrieval, 1-hop) | BridgeFinder |
|---|---:|---:|
| Explicit research-code links | 0 | 18 |
| Citation-lineage chains | 0 | 21 |
| Entities reused from memory | 0 | 7 |
| Source requests | 28 | 52 |
| Wall time, offline replay (s) | 0.95 | 2.39 |

BridgeFinder costs more requests and time per question. In return it surfaces documented
connections that direct retrieval misses, and it reuses what earlier investigations found.

## Tests

```powershell
python -m pytest
```

132 tests (unit + integration) run offline against real recorded API responses
(`tests/fixtures/snapshot`) and temporary Relate stores, without reading credentials from `.env`. They cover parsing, normalization,
reference extraction, planning, HTTP retry/caching, LLM output validation, idempotent
ingestion, explicit-link integrity, traversal, close/reopen persistence, an end-to-end
pair of investigations with memory reuse, and the Streamlit UI driven headlessly (a typed question,
the history across sessions, *Open* and *Ask again*). Opt-in checks against the real APIs:

```powershell
python -m pytest -m live
```

## Scripts

| Script | Purpose |
|---|---|
| `scripts/seed_demo.py` | Run the two demo investigations into a store (`--offline` to replay) |
| `scripts/verify_graph.py` | 19 integrity checks + sample multi-hop paths (read-only) |
| `scripts/benchmark.py` | Baseline vs BridgeFinder, writes `docs/EVALUATION.md` |
| `scripts/record_snapshot.py` | Record real responses for offline replay and verify the replay in a fresh process |

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): pipeline, components, Relate connection management
- [docs/GRAPH_SCHEMA.md](docs/GRAPH_SCHEMA.md): nodes, relationships, provenance, integrity rules, example Cypher
- [docs/DEMO.md](docs/DEMO.md): demo script and fallback plan
- [docs/EVALUATION.md](docs/EVALUATION.md): benchmark method and results
- [docs/BRIDGEFINDER_CONCEPT.md](docs/BRIDGEFINDER_CONCEPT.md): the original concept note

## Project layout

```
app.py                      Streamlit entry point
src/bridgefinder/
  config.py                 settings from environment (.env)
  orchestrator.py           plan -> memory -> discover -> ingest -> analyze -> synthesize
  connectors/               OpenAlex, GitHub, cached/retrying HTTP
  extraction/               entity models, topic normalization, explicit references
  graph/                    Relate connection owner, schema, ingestion, queries, traversal, integrity
  reasoning/                bridge scoring, path explanation, evidence pack, discoveries
  agents/                   investigator, analyst, synthesizer
  llm/                      Anthropic / OpenAI providers, prompts, output schema
  ui/                       dashboard, components, graph view
  snapshot.py               recorded-response snapshots for offline replay
scripts/                    seed, verify, benchmark, record
tests/                      unit, integration, live (opt-in), fixtures
demo_snapshot/              recorded responses for the demo questions
```

## Limitations

- Retrieval is a bounded sample: at most 12 works per OpenAlex query and 12 repositories per GitHub query.
- Topics come from source labels plus literal matches against a curated vocabulary of about 50 topics, so synonyms outside the alias map are missed.
- Explicit links exist only where an identifier is literally written; many real implementations never cite their paper.
- With an LLM configured, live questions make two model calls (planning and synthesis), which adds several seconds.
- Unauthenticated GitHub and OpenAlex budgets are small. Set `GITHUB_TOKEN` / `OPENALEX_API_KEY` for heavier use.
