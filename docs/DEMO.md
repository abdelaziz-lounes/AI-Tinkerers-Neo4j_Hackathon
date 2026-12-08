# BridgeFinder demo script

About 4 minutes. Two investigations: the second one visibly reuses what the first one learned.

## Before you go on stage

1. Pick the mode.
   - **Live**: run `streamlit run app.py`. The two demo questions are cached in `data/cache` after
     one run, so they answer in seconds. Set `GITHUB_TOKEN` if you plan to ask new questions
     (unauthenticated GitHub search allows 10 requests per minute).
   - **Offline fallback** (no network needed; only the two demo questions):

     ```powershell
     python scripts/seed_demo.py --offline --db data/demo.rl
     ```

     ```powershell
     $env:BRIDGEFINDER_OFFLINE = "1"; $env:BRIDGEFINDER_DB_PATH = "data/demo.rl"; streamlit run app.py
     ```

     The UI shows an "Offline replay mode" banner: the data is real, recorded API responses,
     not live.
2. Decide whether to start empty (shows the graph growing) or from a seeded store (shows
   history). For the narrative below, start with a fresh store, e.g.
   `$env:BRIDGEFINDER_DB_PATH = "data/stage.rl"`.
3. Sanity check, with the app stopped: `python scripts/verify_graph.py --db <store>` should say 19/19.
4. Check the sidebar's *Synthesis* line: it names the LLM in use, or says why none is used.
5. Browser zoom ~90%, window ≥ 1400 px wide.

## Script

**0:00 Problem (20 s).** "Research and code live in different worlds. When a paper says
*temporal knowledge graphs for agent memory*, which repositories actually build on it, and how
would you know?"

**0:20 Investigation 1 (60 s).** The question box is empty: anyone can type a question. Click the
*Agent memory* example (it fills the box) → **Investigate**.
Narrate the live stages:

1. Topics are detected from the question.
2. The graph's memory is checked; it is empty the first time.
3. OpenAlex and GitHub are searched, and READMEs are read.
4. References are followed: repositories whose README cites a retrieved paper.
5. Everything is written to Neo4j Relate with provenance, and the write is verified.
6. Traversal and synthesis run.

**1:20 Answer tab (40 s).** Point at the chips:

- Every finding is cited. Green citations are direct evidence; amber ones are graph inferences.
- The answer is labelled deterministic, or as the LLM answer when a key is configured.

Open one citation to show it is a real source.

**2:00 Connections & paths (50 s).** This is the Research-to-Reality bridge:

- **Explicit references:** e.g. the README of `daniel-ospina/tortoise` literally cites the Zep
  paper (arXiv 2501.13956). Show the excerpt.
- **Citation lineage:** e.g. *MAGMA* cites *Zep*, and a README cites Zep. That is a documented
  chain, but an indirect connection.
- **Multi-hop paths:** chains of 3–5 hops where every hop is a sourced fact (citations,
  explicit references).
- **Topic bridges:** shared topics, with the sentence "does not show that the repository
  implements the paper". BridgeFinder never upgrades overlap to proof.

**2:50 Knowledge graph tab (20 s).** Discovered paths are highlighted in orange; explicit links
are thick red edges. Click a node and explore its neighbourhood.

**3:10 Investigation 2 (40 s).** Click *Temporal KGs* → **Investigate**. While it runs, the memory
stage reports *N papers and M repositories already known; 1 earlier related investigation*. When it
finishes:

- the answer header says *built on 1 earlier question* and how many papers and repositories were
  reused (not re-created);
- the history on the right now lists both questions; *Open* brings back the first answer instantly;
- **Memory & history** shows the related earlier investigation and the discoveries re-confirmed
  rather than duplicated.

Live only (needs network): type a question of your own from another field, for example *Can AI data
centers contribute to the decarbonization of urban heating?* With an LLM configured, the header shows
the research directions it planned (waste-heat recovery, heat pumps and district heating, …).

"The second question started from what the first one learned."

**3:50 Close (10 s).** "Persistent, verifiable, explainable. And every number in our
evaluation is measured: see `docs/EVALUATION.md`."

## Likely questions

- *Is it just keyword overlap?* No. Explicit links require a literal arXiv id, DOI or repository
  URL in the source, backed by a stored evidence excerpt. Topic overlap is shown separately,
  labelled as overlap, and stored as an inference with confidence below 1.
- *What does the graph add over search?* Measured on the demo questions: direct retrieval with
  one-hop comparison found 0 explicit research-code links and 0 citation chains; BridgeFinder found
  18 and 21, and reused 7 entities from memory. It costs about twice the source requests.
- *Why Relate?* An embedded graph database: one file, no server, real Cypher (shortest paths,
  `COUNT {}` / `EXISTS {}` subqueries). The app owns a single connection on a dedicated thread.
- *What if the LLM invents a citation?* Validation removes unknown citation ids, drops uncited
  findings, and downgrades unsupported "direct evidence" claims. If the model fails, the labelled
  deterministic answer is shown instead.

## If something goes wrong

| Symptom | Fix |
|---|---|
| `storage locked` | Another process owns the store: close the other app or script. |
| GitHub rate limit warning | Set `GITHUB_TOKEN`, or switch to the offline fallback. |
| Offline: "this question was not recorded" | Offline mode only answers the two demo questions. |
| Empty graph tab | Run an investigation first, or use a seeded store. |
