# BridgeFinder graph schema

Neo4j Relate (embedded openCypher). Labels, keys and indexes are created idempotently by
`graph/schema.py` (`CREATE CONSTRAINT / INDEX ... IF NOT EXISTS`); nothing is ever dropped.

## Nodes

| Label | Key (unique) | Main properties |
|---|---|---|
| `Investigation` | `id` | `query`, `status` (running/completed/failed), `main_topic`, `plan_json`, `answer_json`, `stats_json`, `created_at`, `completed_at` |
| `Paper` | `openalex_id` | `title`, `doi`, `arxiv_id`, `abstract`, `publication_year`, `venue`, `cited_by_count`, `url`, `referenced_works` (OpenAlex ids), `source`, `retrieved_at`, `first_seen_at`, `first_investigation`, `last_seen_at` |
| `Author` | `openalex_id` | `name`, `orcid` |
| `Institution` | `openalex_id` | `name`, `country` |
| `Repository` | `github_id` | `full_name`, `full_name_lc`, `description`, `readme_excerpt`, `url`, `homepage`, `language`, `stars`, `github_topics`, `updated_at`, `pushed_at`, `source`, `retrieved_at`, `first_seen_at`, `first_investigation` |
| `Account` | `github_id` | `login`, `account_type`, `url` (the GitHub owner) |
| `Topic` | `canonical_id` | `name`, `aliases`, `controlled` (from the curated vocabulary), `generic` |
| `Evidence` | `id` (content hash) | `evidence_type` (paper_abstract, repository_description, repository_readme, explicit_reference), `excerpt`, `source_url`, `retrieved_at`, `ref_kind` / `ref_value` for explicit references |
| `Discovery` | `id` (content hash) | `kind` (explicit_reference, topic_bridge, citation_lineage, multi_hop_path, researcher_bridge), `title`, `explanation`, `confidence`, `method`, `times_confirmed`, `created_at`, `last_confirmed_at` |

Secondary indexes: `Repository.full_name_lc`, `Paper.doi`, `Paper.arxiv_id`, `Investigation.created_at`.

## Relationships

| Type | Pattern | Provenance properties | Meaning |
|---|---|---|---|
| `DISCOVERED` | `(Investigation)->(Paper\|Repository)` | `rank`, `role`, `relevance`, `source` | retrieved during the investigation (role: search_result, cited_reference, readme_reference, paper_reference) |
| `AUTHORED_BY` | `(Paper)->(Author)` | `position`, `source = openalex.authorships` | authorship |
| `AFFILIATED_WITH` | `(Author)->(Institution)` | `source`, `via_paper` | affiliation stated on a paper |
| `HAS_TOPIC` | `(Paper\|Repository)->(Topic)` | `source`, `method`, `confidence`, `raw_label`, `evidence` | source label or literal vocabulary match |
| `CITES` | `(Paper)->(Paper)` | `source = openalex.referenced_works`, `created_at` | citation in OpenAlex reference list |
| `OWNED_BY` | `(Repository)->(Account)` | `source = github.owner` | repository owner |
| `REFERENCES_REPOSITORY` | `(Paper)->(Repository)` | `method = explicit_url_match`, `confidence = 1.0`, `excerpt`, `evidence_id`, `source` | the paper record literally contains the repository URL |
| `SUPPORTED_BY` | `(Discovery)->(Evidence)` | | evidence an inference rests on |
| `FOUND_DURING` | `(Discovery)->(Investigation)` | `at` | when an inference was (re)found |

### Extensions

| Type | Pattern | Why it exists |
|---|---|---|
| `MENTIONS_PAPER` | `(Repository)->(Paper)` | the README literally contains the paper's arXiv id or DOI (`method = explicit_identifier_match`, `reference_kind`, `reference_value`, `excerpt`, `evidence_id`). It is the reverse direction of `REFERENCES_REPOSITORY` and the most common explicit link in practice. |
| `FOCUSED_ON` | `(Investigation)->(Topic)` | the topics a question is about; drives memory recall across investigations |
| `ABOUT` | `(Evidence)->(Paper\|Repository)` | which entity an excerpt describes |
| `CONNECTS` | `(Discovery)->(Paper\|Repository\|Author)` | endpoints of an inferred connection |
| `VIA` | `(Discovery)->(Topic\|Paper)` | intermediate nodes the inference rests on (shared topics, cited papers) |

Knowledge traversal uses `HAS_TOPIC|CITES|AUTHORED_BY|AFFILIATED_WITH|REFERENCES_REPOSITORY|MENTIONS_PAPER|OWNED_BY`.
Bookkeeping edges (`DISCOVERED`, `FOUND_DURING`, `SUPPORTED_BY`, `ABOUT`, `CONNECTS`, `VIA`) are
excluded, so paths explain the world, not the agent's logs. Documented paths use the same set
without `HAS_TOPIC`, and generic topics can never be a path node.

## Integrity rules

These are enforced in code and checked by `scripts/verify_graph.py` (19 checks):

1. Every node has its key, and keys are unique.
2. `REFERENCES_REPOSITORY` and `MENTIONS_PAPER` are created **only** from an `explicit_reference`
   `Evidence` node whose `ref_value` equals the target's `arxiv_id`, `doi` or `full_name_lc`.
   Linking runs over the whole graph, so a README stored in one investigation links to a paper
   retrieved in a later one.
3. A shared topic never creates a factual edge. Thematic overlap is stored as a `Discovery`
   (`kind = topic_bridge`, `method = shared_normalized_topics`, confidence < 1) that names its
   topics via `VIA`.
4. Every `CITES` edge appears in the citing paper's `referenced_works`.
5. Every `HAS_TOPIC` edge has `source`, `method` and `confidence`.
6. Every `Discovery` is tied to the investigation(s) that found it; every `Evidence` to its entity.
7. Every `Paper` and `Repository` records `source`, `url` and `retrieved_at`.

## Example queries

Explicit research-to-code references for a paper:

```cypher
MATCH (r:Repository)-[m:MENTIONS_PAPER]->(p:Paper {arxiv_id: $arxiv})
RETURN r.full_name, m.reference_value, m.excerpt
```

Citation lineage, meaning repositories connected to what a paper builds on:

```cypher
MATCH (a:Paper {openalex_id: $paper})-[:CITES]->(c:Paper)<-[:MENTIONS_PAPER]-(r:Repository)
RETURN c.title AS builds_on, r.full_name AS repository LIMIT 20
```

Shortest documented chain between a paper and a repository (sourced facts only):

```cypher
MATCH (a:Paper {openalex_id: $paper}), (b:Repository {github_id: $repo})
MATCH p = shortestPath((a)-[:CITES|AUTHORED_BY|AFFILIATED_WITH|REFERENCES_REPOSITORY|MENTIONS_PAPER|OWNED_BY*..5]-(b))
RETURN [n IN nodes(p) | coalesce(n.title, n.full_name, n.name)] AS chain, [r IN relationships(p) | type(r)] AS hops
```

What earlier investigations already know about a topic:

```cypher
MATCH (i:Investigation {status: 'completed'})-[:FOCUSED_ON]->(:Topic {canonical_id: $topic})
MATCH (i)-[:DISCOVERED]->(x)
RETURN i.query, count(x) AS entities ORDER BY entities DESC
```

Inferences confirmed by more than one investigation:

```cypher
MATCH (d:Discovery)-[:FOUND_DURING]->(i:Investigation)
WITH d, collect(i.query) AS investigations WHERE size(investigations) > 1
RETURN d.kind, d.title, d.confidence, investigations
```

From the command line, with the app stopped:

```powershell
relate query "MATCH (r:Repository)-[:MENTIONS_PAPER]->(p:Paper) RETURN r.full_name, p.title LIMIT 10" --database data/bridgefinder.rl
```

The CLI must be at least as new as the `relate-db` package that wrote the store: a 1.5.0 CLI
reports `unsupported snapshot version 9` on stores written by relate-db 1.6.0. Check with
`relate upgrade --check`; on Windows, upgrade by re-running the official installer.
