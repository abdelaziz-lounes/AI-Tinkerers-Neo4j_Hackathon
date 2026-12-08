"""BridgeFinder Streamlit dashboard."""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import datetime

import streamlit as st
import streamlit.components.v1 as components

from ..agents.analyst import AnalysisResult
from ..agents.synthesizer import InvestigationAnswer
from ..config import describe_environment, load_settings
from ..connectors.http import ConnectorError
from ..graph import queries as Q
from ..graph.connection import GraphStore, get_store, relate_version
from ..graph.schema import ensure_schema
from ..graph.traversal import investigation_subgraph, neighborhood, overview
from ..orchestrator import InvestigationResult, Orchestrator, list_investigations, load_investigation
from ..reasoning.evidence import EvidencePack
from . import components as ui
from .graph_view import highlight_sets, legend_html, render_html

EXAMPLES = {
    "Agent memory": "Investigate how knowledge graphs can improve persistent memory in AI agents. Find relevant academic "
                    "research and open-source implementations, then explain the connections.",
    "Temporal KGs": "How are temporal knowledge graphs used for long-term memory in LLM agents?",
    "GraphRAG": "Which open-source implementations relate to GraphRAG research, and what evidence supports the connection?",
    "Text-to-Cypher": "Find research and open-source tools for text-to-Cypher question answering over graph databases.",
    "Data centres → urban heating": "Can AI data centers contribute to the decarbonization of urban heating?",
}


@dataclass
class View:
    id: str
    question: str
    answer: InvestigationAnswer | None
    pack: EvidencePack
    analysis: AnalysisResult
    stats: dict
    plan: dict
    fresh: bool
    log: list = field(default_factory=list)
    recall_entities: list = field(default_factory=list)
    recall_investigations: list = field(default_factory=list)


# ---------------------------------------------------------------- cached resources
@st.cache_resource(show_spinner=False)
def _store(path: str) -> GraphStore:
    store = get_store(path)  # one owning connection per process, reused across reruns
    ensure_schema(store)
    return store


@st.cache_resource(show_spinner=False)
def _orchestrator(_settings, _store_obj: GraphStore, cache_key: tuple) -> Orchestrator:
    return Orchestrator.from_settings(_settings, _store_obj)


def _view_from_result(r: InvestigationResult) -> View:
    return View(id=r.id, question=r.question, answer=r.answer, pack=r.pack, analysis=r.analysis, stats=r.stats(),
                plan=r.plan.model_dump(), fresh=True, log=[(e.elapsed, e.stage, e.message) for e in r.log],
                recall_entities=r.recall.entities, recall_investigations=r.recall.investigations)


def _view_from_graph(store: GraphStore, inv_id: str) -> View | None:
    data = load_investigation(store, inv_id)
    if not data:
        return None
    return View(id=data["id"], question=data["question"], answer=data["answer"], pack=data["pack"],
                analysis=data["analysis"], stats=data["stats"], plan=data["plan"], fresh=False)


# --------------------------------------------------------------------------- sidebar
def _sidebar(store: GraphStore, settings, orch: Orchestrator) -> None:
    with st.sidebar:
        st.markdown("### Graph memory")
        counts = store.counts()
        n, r = counts["nodes"], counts["relationships"]
        c1, c2 = st.columns(2)
        c1.metric("Questions", n.get("Investigation", 0))
        c2.metric("Discoveries", n.get("Discovery", 0))
        c1.metric("Papers", n.get("Paper", 0))
        c2.metric("Repositories", n.get("Repository", 0))
        c1.metric("Nodes", f"{sum(n.values()):,}")
        c2.metric("Relationships", f"{sum(r.values()):,}")
        with st.expander("All labels & relationship types"):
            st.json(counts, expanded=False)

        st.markdown("### System")
        env = describe_environment()
        st.caption(f"Neo4j Relate (relate-db {relate_version()}) · store `{settings.db_path.name}`")
        st.caption(f"Synthesis: **{orch.provider_status.label}**", help=orch.provider_status.detail)
        if orch.provider_status.provider is None and orch.settings.llm_provider != "none":
            st.caption(orch.provider_status.detail)  # e.g. a key without its model or package
        st.caption(f"Data: **{'offline replay of recorded snapshot' if settings.offline else 'live OpenAlex + GitHub APIs'}**")
        st.caption("GitHub token: " + ("configured" if env["GITHUB_TOKEN"] or env["GH_TOKEN"] else "not set (60 req/h)")
                   + " · OpenAlex key: " + ("configured" if env["OPENALEX_API_KEY"] else "not set (shared budget)"))


# ---------------------------------------------------------------------- tabs
def _answer_tab(v: View) -> None:
    if v.answer is None:
        st.info("This investigation has no stored answer (it may have failed).")
        return
    left, right = st.columns([3, 2], gap="large")
    with left:
        ui.answer_block(v.answer, v.pack)
        st.markdown("#### Limitations & uncertainty")
        for lim in v.answer.limitations:
            st.markdown(f"- {lim}")
        with st.expander("Validation of the answer against the evidence pack"):
            st.json(v.answer.validation)
    with right:
        st.markdown("#### Evidence")
        st.caption("Green = source record or literal reference. Amber = inferred by graph traversal.")
        ui.evidence_list(v.pack)


def _graph_tab(store: GraphStore, v: View) -> None:
    c1, c2, c3 = st.columns([1, 1, 2])
    show_prev = c1.toggle("Show earlier investigations", value=True)
    topic_limit = c2.slider("Max topics", 10, 80, 25, step=5)
    sub = investigation_subgraph(store, v.id, include_previous=show_prev, topic_limit=topic_limit)
    hn, he = highlight_sets(v.analysis.paths, v.analysis.citation_lineage, sub)
    c3.markdown(legend_html(), unsafe_allow_html=True)
    if not sub.nodes:
        st.info("Nothing to draw for this investigation.")
        return
    components.html(render_html(sub, height=660, highlight_nodes=hn, highlight_edges=he), height=680, scrolling=False)
    st.caption(f"{len(sub.nodes)} nodes · {len(sub.edges)} relationships shown (bounded view: retrieved entities, shared "
               "topics, citations, explicit references, recurring authors). Hover for details, drag to explore.")

    st.markdown("#### Explore one entity's neighbourhood")
    options = {f"{n['label']}: {n['name'][:90]}": n["id"] for n in sorted(sub.nodes.values(), key=lambda n: (n["label"], n["name"]))
               if n["label"] in {"Paper", "Repository", "Topic", "Author"}}
    choice = st.selectbox("Entity", list(options), index=None, placeholder="Pick a paper, repository, topic or author…")
    if choice:
        nb = neighborhood(store, options[choice], limit=40)
        components.html(render_html(nb, height=460, hide_labels_for={"Institution"}), height=480)


def _connections_tab(v: View) -> None:
    a = v.analysis
    st.markdown("#### Research-to-Reality bridge")
    st.caption("Explicit references are literal identifiers in a source. Topic bridges are thematic overlaps in the graph "
               "and never imply that a repository implements a paper.")
    st.markdown("##### Explicit research ↔ code references")
    if a.explicit_links:
        st.dataframe([{
            "Repository": l["repo_name"], "Paper": l["paper_title"], "Direction": "README → paper" if l["rel"] == "MENTIONS_PAPER" else "paper → repo",
            "Identifier": f"{l.get('reference_kind') or 'url'}:{l.get('reference_value') or ''}", "Excerpt": (l.get("excerpt") or "")[:160],
            "Repo URL": l.get("repo_url"), "Paper URL": l.get("paper_url"),
        } for l in a.explicit_links], use_container_width=True, hide_index=True,
            column_config={"Repo URL": st.column_config.LinkColumn(), "Paper URL": st.column_config.LinkColumn()})
    else:
        st.caption("No explicit cross-references in the retrieved sources.")

    st.markdown("##### Topic bridges (Paper → HAS_TOPIC → Topic ← HAS_TOPIC ← Repository)")
    if a.bridges:
        st.dataframe([{
            "Strength": b.strength, "Score": b.score, "Paper": b.paper_title, "Repository": b.repo_name,
            "Shared specific topics": ", ".join(b.specific_topics), "Generic topics": ", ".join(b.generic_topics),
            "Repo URL": b.repo_url,
        } for b in a.bridges], use_container_width=True, hide_index=True,
            column_config={"Repo URL": st.column_config.LinkColumn(), "Score": st.column_config.NumberColumn(format="%.2f")})
    else:
        st.caption("No topic bridges.")

    st.markdown("##### Multi-hop paths")
    if a.citation_lineage:
        st.caption("Citation lineage (3 hops): paper → CITES → paper ← MENTIONS_PAPER ← repository")
        for c in a.citation_lineage[:6]:
            ui.path_block(f"Paper: {c['paper_title'][:70]} -[CITES]-> Paper: {c['via_title'][:70]} <-[MENTIONS_PAPER]- Repository: {c['repo_name']}",
                          f"'{c['paper_title']}' builds on '{c['via_title']}', which the README of {c['repo_name']} explicitly references.",
                          "documented", 0.7)
    for p in a.paths:
        ui.path_block(p["rendered"], p["explanation"], p["kind"], p.get("confidence"))
    if not a.citation_lineage and not a.paths:
        st.caption("No multi-hop paths within the hop limit.")

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("##### Foundational papers (cited by ≥2 retrieved papers)")
        if a.foundational:
            st.dataframe([{"Paper": f["title"], "Year": f.get("year"), "Cited by (in scope)": f["cited_by_in_scope"], "URL": f.get("url")}
                          for f in a.foundational], hide_index=True, use_container_width=True,
                         column_config={"URL": st.column_config.LinkColumn()})
        else:
            st.caption("None found.")
    with c2:
        st.markdown("##### Researchers linking several papers")
        if a.researchers:
            st.dataframe([{"Author": r["name"], "Institutions": ", ".join(r.get("institutions") or []),
                           "Papers here": len(r["papers_in_scope"]), "Papers elsewhere in graph": len(r["papers_elsewhere"])}
                          for r in a.researchers], hide_index=True, use_container_width=True)
        else:
            st.caption("No recurring authors.")


def _sources_tab(store: GraphStore, v: View) -> None:
    papers = Q.run(store, Q.SCOPE_PAPERS, id=v.id)
    repos = Q.run(store, Q.SCOPE_REPOS, id=v.id)
    st.markdown(f"#### Papers ({len(papers)}) — OpenAlex")
    st.dataframe([{
        "Title": p["title"], "Year": p.get("year"), "Cited by": p.get("cited_by"), "Role": (p.get("role") or "").replace("_", " "),
        "Authors": ", ".join(p.get("authors") or []), "Topics": ", ".join(p.get("topics") or []),
        "Memory": "new" if p.get("first_investigation") == v.id else "known earlier", "URL": p.get("url"),
    } for p in papers], hide_index=True, use_container_width=True, column_config={"URL": st.column_config.LinkColumn()})
    st.markdown(f"#### Repositories ({len(repos)}) — GitHub")
    st.dataframe([{
        "Repository": r["name"], "Stars": r.get("stars"), "Language": r.get("language"), "Last push": (r.get("pushed_at") or "")[:10],
        "Role": (r.get("role") or "").replace("_", " "), "Topics": ", ".join(r.get("topics") or []),
        "Memory": "new" if r.get("first_investigation") == v.id else "known earlier",
        "Excerpt": (r.get("readme_excerpt") or r.get("description") or "")[:200], "URL": r.get("url"),
    } for r in repos], hide_index=True, use_container_width=True, column_config={"URL": st.column_config.LinkColumn()})


def _memory_tab(v: View) -> None:
    mem = v.stats.get("memory", {})
    ing = v.stats.get("ingestion", {})
    c = st.columns(5)
    c[0].metric("Known before run", mem.get("known_entities_before", "—"))
    c[1].metric("Papers reused", mem.get("papers_reused", "—"))
    c[2].metric("Repos reused", mem.get("repos_reused", "—"))
    c[3].metric("Discoveries re-confirmed", v.analysis.discovery_stats.get("reconfirmed", v.stats.get("analysis", {}).get("discoveries_reconfirmed", 0)))
    c[4].metric("Write verified", "yes" if ing.get("verified") else "—")

    st.markdown("#### Related earlier investigations")
    if v.analysis.related_investigations:
        for inv in v.analysis.related_investigations:
            st.markdown(f"- **{html.escape(inv['query'] or '')}** — {inv['shared_entities']} shared entities"
                        + (f"; shared focus topics: {', '.join(inv['shared_topics'])}" if inv.get("shared_topics") else "")
                        + f"<br><span class='bf-muted'>e.g. {html.escape('; '.join(str(x)[:60] for x in inv['examples']))}</span>",
                        unsafe_allow_html=True)
    else:
        st.caption("No earlier investigation shares entities with this one yet. Run a related question to see memory reuse.")

    if v.recall_entities:
        st.markdown("#### What the graph already knew before fetching anything")
        st.dataframe([{"Kind": e["kind"], "Name": e["name"], "Matched focus topics": ", ".join(e["topics"])}
                      for e in v.recall_entities[:15]], hide_index=True, use_container_width=True)

    if v.analysis.discoveries:
        st.markdown("#### Discoveries stored in this investigation")
        st.dataframe([{"Kind": d.kind, "Discovery": d.title, "Confidence": d.confidence, "Method": d.method,
                       "Previously found in": "; ".join((x.get("query") or "")[:50] for x in d.previously_found_in)}
                      for d in v.analysis.discoveries], hide_index=True, use_container_width=True)

    with st.expander("Run log, timings and plan"):
        for elapsed, stage, msg in v.log:
            st.markdown(f"`{elapsed:6.2f}s` **{stage}** — {html.escape(msg)}", unsafe_allow_html=True)
        st.json({"plan": v.plan, "timings": v.stats.get("timings"), "discovery": v.stats.get("discovery"),
                 "warnings": v.stats.get("warnings"), "ingestion": ing})


# ------------------------------------------------------------------------ main
def _welcome(store: GraphStore) -> None:
    st.markdown("#### How BridgeFinder works")
    cols = st.columns(4)
    steps = [("1 · Plan", "Your question becomes research directions and searches: topics from a curated vocabulary, "
                          "refined by the LLM when one is configured."),
             ("2 · Discover", "OpenAlex papers and GitHub repositories, plus README and citation cross-references."),
             ("3 · Remember", "Everything is merged into a persistent Neo4j Relate graph with provenance. Every question "
                              "is kept in your history, and the next one starts from what earlier ones found."),
             ("4 · Explain", "Cypher traversal finds explicit links, citation chains and multi-hop paths; the answer "
                             "cites its evidence and separates it from graph inference.")]
    for col, (title, body) in zip(cols, steps):
        col.markdown(f'<div class="bf-card"><h4>{title}</h4><p class="bf-muted">{body}</p></div>', unsafe_allow_html=True)
    counts = store.counts()["nodes"]
    if counts.get("Paper", 0) + counts.get("Repository", 0) > 0:
        st.markdown("#### Current knowledge graph")
        sub = overview(store, limit=130)
        st.markdown(legend_html(), unsafe_allow_html=True)
        components.html(render_html(sub, height=560), height=580)


def main() -> None:
    st.set_page_config(page_title="BridgeFinder", page_icon="🌉", layout="wide")
    ui.inject_css()
    settings = load_settings()
    store = _store(str(settings.db_path))
    orch = _orchestrator(settings, store, (str(settings.db_path), settings.offline, settings.llm_provider,
                                           settings.llm_planning))
    try:
        _body(store, settings, orch)
    finally:
        _sidebar(store, settings, orch)  # rendered last so counts include the run that just finished


# ------------------------------------------------------------------ ask + history
def _examples(settings) -> dict[str, str]:
    """Offline replay can only answer the recorded questions, so only those are offered there."""
    if not settings.offline:
        return EXAMPLES
    try:
        recorded = set(json.loads((settings.snapshot_dir / "MANIFEST.json").read_text(encoding="utf-8"))["questions"])
    except (OSError, ValueError, KeyError):
        recorded = set()
    return {label: q for label, q in EXAMPLES.items() if q in recorded}


def _use_example(examples: dict[str, str]) -> None:
    picked = st.session_state.get("example_pick") or []
    if picked:
        st.session_state["question"] = examples[picked[-1]]
    # Behave like buttons: fill the box and keep nothing selected. (Multi mode keeps the empty state a
    # list, which is also what Streamlit's AppTest expects.)
    st.session_state["example_pick"] = []


def _open_investigation(inv_id: str) -> None:
    st.session_state["view_id"] = inv_id
    st.session_state.pop("fresh_view", None)


def _ask_again(question: str) -> None:
    st.session_state["question"] = question
    st.session_state["run_question"] = question


def _ask_panel(settings) -> bool:
    st.markdown("##### Ask your own question")
    with st.form("ask", border=False):
        st.text_area("Your research question", key="question", height=104, label_visibility="collapsed",
                     placeholder="Type any research question, e.g. “Which open-source projects build on graph-based "
                                 "memory for AI agents, and how are they connected to the research?”")
        submitted = st.form_submit_button("Investigate", type="primary", key="ask_submit")
        st.caption("Ctrl+Enter also submits. The question, its sources and its answer are saved to your history.")
    examples = _examples(settings)
    if examples:
        st.caption("Or start from an example:")
        st.pills("Examples", list(examples), key="example_pick", selection_mode="multi", label_visibility="collapsed",
                 on_change=_use_example, args=(examples,))
    return submitted


def _when(created_at: str | None) -> str:
    try:
        return datetime.fromisoformat(created_at or "").strftime("%d %b %Y, %H:%M UTC")
    except ValueError:
        return (created_at or "")[:16]


def _history_panel(store: GraphStore, current_id: str | None) -> None:
    history = list_investigations(store, limit=100)
    st.markdown(f"##### Your question history · {len(history)}")
    if not history:
        st.caption("Nothing yet. Every question you ask is saved here with its sources and answer, and each new "
                   "question starts from what the earlier ones found.")
        return
    term = st.text_input("Search your history", key="history_filter", placeholder="Search past questions…",
                         label_visibility="collapsed")
    rows = [h for h in history if term.strip().lower() in (h["query"] or "").lower()]
    with st.container(height=360, border=False):
        if not rows:
            st.caption("No past question matches.")
        for h in rows:
            _history_row(h, current_id)


def _history_row(h: dict, current_id: str | None) -> None:
    q = h["query"] or ""
    mem = h["memory"]
    prior, reused = mem["prior_investigations"], mem["papers_reused"] + mem["repos_reused"]
    notes = [_when(h["created_at"]), f"{h['papers']} papers", f"{h['repos']} repositories", f"{h['discoveries']} discoveries"]
    if prior:
        notes.append(f"built on {prior} earlier question{'s' if prior != 1 else ''}" + (f", reused {reused} sources" if reused else ""))
    if h["status"] == "running":
        notes.append("unfinished")
    elif h["status"] == "failed":
        notes.append("failed")
    current = h["id"] == current_id
    with st.container(border=True):
        st.markdown(f'<div class="bf-hq" title="{html.escape(q)}">{html.escape(q[:110])}{"…" if len(q) > 110 else ""}'
                    + (" " + ui.chip("open below", "mode") if current else "") + "</div>"
                    + f'<div class="bf-muted">{html.escape(" · ".join(notes))}</div>', unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        c1.button("Open", key=f"open_{h['id']}", on_click=_open_investigation, args=(h["id"],),
                  use_container_width=True, disabled=current)
        c2.button("Ask again", key=f"again_{h['id']}", on_click=_ask_again, args=(q,), use_container_width=True,
                  help="Run this question again. It starts from what the graph already remembers.")


def _run(orch: Orchestrator, question: str) -> InvestigationResult | None:
    with st.status("Investigating…", expanded=True) as status:
        def on_progress(ev) -> None:
            status.write(f"`{ev.elapsed:5.1f}s` **{ev.stage}** — {ev.message}")
        try:
            result = orch.run(question, progress=on_progress)
        except ConnectorError as exc:
            status.update(label="A data source failed", state="error")
            st.error(f"{exc}")
            return None
        except Exception as exc:  # surface, don't hide
            status.update(label="Investigation failed", state="error")
            st.exception(exc)
            return None
        status.update(label=f"Done in {result.timings['total']}s — {len(result.answer.findings)} findings, "
                            f"{result.analysis.summary()['discoveries']} discoveries stored", state="complete", expanded=False)
    return result


def _memory_chips(view: View) -> list[str]:
    mem = view.stats.get("memory", {})
    prior = mem.get("prior_investigations", 0)
    papers, repos = mem.get("papers_reused", 0), mem.get("repos_reused", 0)
    reconfirmed = view.stats.get("analysis", {}).get("discoveries_reconfirmed", 0)
    chips = []
    if prior:
        chips.append(ui.chip(f"built on {prior} earlier question{'s' if prior != 1 else ''}", "known"))
    if papers or repos:
        chips.append(ui.chip(f"{papers} papers · {repos} repositories reused from memory", "known"))
    if reconfirmed:
        chips.append(ui.chip(f"{reconfirmed} discoveries re-confirmed", "known"))
    if not (prior or papers or repos):
        chips.append(ui.chip("first question on these topics", "new"))
    return chips


def _body(store: GraphStore, settings, orch: Orchestrator) -> None:
    st.markdown('<h1 class="bf-title">Bridge<span>Finder</span></h1>'
                '<div class="bf-tagline">Discover the connections others miss — between research papers and the '
                'open-source code built on them, in a knowledge graph that remembers every question.</div>',
                unsafe_allow_html=True)
    if settings.offline:
        st.warning("Offline replay mode: answers use a recorded snapshot of real OpenAlex/GitHub responses, not live data. "
                   "Only the recorded example questions can be answered.")

    left, right = st.columns([3, 2], gap="large")
    with left:
        submitted = _ask_panel(settings)
        to_run = st.session_state.pop("run_question", None)
        if submitted:
            typed = (st.session_state.get("question") or "").strip()
            if typed:
                to_run = typed
            else:
                st.warning("Type a question first.")
        if to_run:
            result = _run(orch, to_run)
            if result is not None:
                st.session_state["view_id"] = result.id
                st.session_state["fresh_view"] = _view_from_result(result)
    with right:
        _history_panel(store, st.session_state.get("view_id"))

    view: View | None = None
    vid = st.session_state.get("view_id")
    if vid:
        fresh = st.session_state.get("fresh_view")
        view = fresh if fresh is not None and fresh.id == vid else _view_from_graph(store, vid)
    if view is None:
        _welcome(store)
        return

    st.divider()
    st.markdown(f"### {html.escape(view.question)}")
    meta = [ui.chip("fresh run" if view.fresh else "reopened from your history", "mode"),
            ui.chip(view.stats.get("mode", "live"), "medium")]
    if not view.fresh:
        meta.append(ui.chip("connections recomputed against today's graph", "medium"))
    st.markdown("".join(meta + _memory_chips(view)), unsafe_allow_html=True)
    directions = view.plan.get("research_directions") or []
    if directions:
        st.markdown("Research directions: " + "".join(ui.chip(d, "medium") for d in directions), unsafe_allow_html=True)
    if view.plan.get("method"):
        st.caption(f"Plan: {view.plan['method']}")
    tabs = st.tabs(["Answer", "Knowledge graph", "Connections & paths", "Sources", "Memory & history"])
    with tabs[0]:
        _answer_tab(view)
    with tabs[1]:
        _graph_tab(store, view)
    with tabs[2]:
        _connections_tab(view)
    with tabs[3]:
        _sources_tab(store, view)
    with tabs[4]:
        _memory_tab(view)
