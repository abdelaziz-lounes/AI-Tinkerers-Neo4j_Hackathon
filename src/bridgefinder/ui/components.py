"""Reusable Streamlit rendering helpers."""

from __future__ import annotations

import html
import re

import streamlit as st

from ..agents.synthesizer import Finding, InvestigationAnswer
from ..reasoning.evidence import EvidencePack

CSS = """
<style>
.block-container {padding-top: 1.6rem; max-width: 1400px;}
h1.bf-title {font-size: 2.3rem; font-weight: 800; letter-spacing: -0.02em; margin: 0;}
.bf-title span {color: #F97316;}
.bf-tagline {color: #475569; font-size: 1.05rem; margin-top: -2px;}
.bf-chip {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
          margin: 2px 6px 2px 0; border: 1px solid transparent;}
.chip-direct {background:#DCFCE7; color:#166534; border-color:#BBF7D0;}
.chip-infer {background:#FEF3C7; color:#92400E; border-color:#FDE68A;}
.chip-high {background:#E0F2FE; color:#075985;}
.chip-medium {background:#F1F5F9; color:#334155;}
.chip-low {background:#FEE2E2; color:#991B1B;}
.chip-mode {background:#EEF2FF; color:#3730A3; border-color:#C7D2FE;}
.chip-warn {background:#FFF7ED; color:#9A3412; border-color:#FED7AA;}
.chip-new {background:#ECFEFF; color:#155E75;}
.chip-known {background:#FDF2F8; color:#9D174D;}
.bf-card {border: 1px solid #E2E8F0; border-radius: 12px; padding: 14px 16px; margin-bottom: 10px; background: #FFFFFF;}
.bf-card h4 {margin: 0 0 6px 0; font-size: 1.02rem;}
.bf-card p {margin: 4px 0; color: #1E293B; line-height: 1.55;}
.bf-summary {background: linear-gradient(135deg,#FFF7ED 0%,#EFF6FF 100%); border:1px solid #E2E8F0; border-radius: 14px;
             padding: 16px 18px; font-size: 1.02rem; line-height: 1.6; margin-bottom: 14px;}
a.cite {display:inline-block; font-size: 11px; font-weight:700; padding: 0 6px; margin: 0 1px; border-radius: 6px;
        background:#E2E8F0; color:#0F172A !important; text-decoration:none; vertical-align: 1px;}
a.cite.direct {background:#DCFCE7;}
a.cite.infer {background:#FEF3C7;}
.bf-ev {font-size: 13px; color:#334155; border-bottom: 1px dashed #E2E8F0; padding: 6px 0;}
.bf-ev b {color:#0F172A;}
.bf-path {font-family: ui-monospace, Consolas, monospace; font-size: 12.5px; background:#F8FAFC; border:1px solid #E2E8F0;
          border-radius: 8px; padding: 8px 10px; margin: 6px 0; white-space: normal; word-break: break-word;}
.bf-muted {color:#64748B; font-size: 13px;}
.bf-hq {font-weight: 600; color:#0F172A; line-height: 1.35; margin-bottom: 2px;}
div[data-testid="stMetricValue"] {font-size: 1.5rem;}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def chip(text: str, kind: str) -> str:
    return f'<span class="bf-chip chip-{kind}">{html.escape(text)}</span>'


def linkify_citations(text: str, pack: EvidencePack) -> str:
    """Escape text and turn [P1]-style references into small links to their sources."""
    out = html.escape(text)

    def repl(m: re.Match) -> str:
        ref = m.group(1)
        item = pack.get(ref)
        if not item:
            return ""
        cls = "direct" if item.direct else "infer"
        href = html.escape(item.url or "#ev-" + ref)
        title = html.escape(item.title[:140])
        return f'<a class="cite {cls}" href="{href}" target="_blank" title="{title}">{ref}</a>'

    return re.sub(r"\[([A-Z]\d{1,3})\]", repl, out)


def finding_card(f: Finding, pack: EvidencePack) -> None:
    basis = chip("Direct evidence", "direct") if f.basis == "direct_evidence" else chip("Graph inference", "infer")
    conf = chip(f"{f.confidence} confidence", f.confidence)
    statement = linkify_citations(f.statement, pack)
    missing = [c for c in f.citations if f"[{c}]" not in f.statement]
    extra = " ".join(linkify_citations(f"[{c}]", pack) for c in missing)
    st.markdown(f'<div class="bf-card"><h4>{html.escape(f.title)}</h4>{basis}{conf}<p>{statement} {extra}</p></div>',
                unsafe_allow_html=True)


def answer_block(answer: InvestigationAnswer, pack: EvidencePack) -> None:
    mode_kind = "mode" if answer.method.startswith("llm") else "warn"
    label = ("LLM synthesis · " + answer.method.split(":", 1)[1]) if answer.method.startswith("llm") else (
        "Deterministic synthesis (no LLM)" if answer.method == "deterministic" else "Deterministic synthesis (LLM fallback)")
    st.markdown(chip(label, mode_kind) + chip(f"{len(pack.items)} evidence items", "medium")
                + chip(f"{answer.validation.get('findings_kept', len(answer.findings))} validated findings", "direct"),
                unsafe_allow_html=True)
    st.markdown(f'<div class="bf-summary">{linkify_citations(answer.summary, pack)}</div>', unsafe_allow_html=True)
    for f in answer.findings:
        finding_card(f, pack)


def evidence_list(pack: EvidencePack, kinds: tuple[str, ...] | None = None) -> None:
    rows = []
    for item in pack.items:
        if kinds and item.kind not in kinds:
            continue
        flag = chip("direct", "direct") if item.direct else chip("inferred", "infer")
        title = html.escape(item.title)
        if item.url:
            title = f'<a href="{html.escape(item.url)}" target="_blank">{title}</a>'
        rows.append(f'<div class="bf-ev" id="ev-{item.ref}"><b>[{item.ref}]</b> {flag} {title}'
                    f'<br><span class="bf-muted">{html.escape(item.excerpt[:300])}</span></div>')
    st.markdown("".join(rows) or '<span class="bf-muted">No evidence items.</span>', unsafe_allow_html=True)


def path_block(rendered: str, explanation: str, kind: str, confidence: float | None = None) -> None:
    badge = chip("documented chain", "direct") if kind == "documented" else chip("thematic", "infer")
    conf = chip(f"confidence {confidence:.2f}", "medium") if confidence is not None else ""
    st.markdown(f'{badge}{conf}<div class="bf-path">{html.escape(rendered)}</div>'
                f'<div class="bf-muted">{html.escape(explanation)}</div>', unsafe_allow_html=True)
