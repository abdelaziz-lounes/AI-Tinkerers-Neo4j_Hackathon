"""Interface Streamlit de BridgeFinder : streamlit run app.py"""
import streamlit as st

from bridgefinder import openalex
from bridgefinder.bridges import KIND_LABEL, find_bridges
from bridgefinder.db import Graph
from bridgefinder.load import load
from bridgefinder.synthesis import synthesize

st.set_page_config(page_title="BridgeFinder", page_icon="🌉", layout="wide")
st.title("🌉 BridgeFinder")
st.caption("Trouve des liens indirects entre deux domaines scientifiques. "
           "Données OpenAlex, graphe Relate by Neo4j, chaque pont est un chemin vérifiable.")

EXAMPLES = {
    "Chaleur des data centers ↔ réseaux de chaleur": ("data center waste heat recovery", "district heating networks"),
}

with st.sidebar:
    st.header("Question")
    ex = st.selectbox("Exemple", list(EXAMPLES) + ["(personnalisé)"])
    da, db_ = EXAMPLES.get(ex, ("", ""))
    domain_a = st.text_input("Domaine A", da)
    domain_b = st.text_input("Domaine B", db_)
    n = st.slider("Articles par domaine", 10, 50, 25, 5)
    refresh = st.checkbox("Ignorer le cache OpenAlex", value=False)
    st.subheader("Synthèse (optionnel)")
    provider = st.selectbox("Fournisseur LLM", ["anthropic", "openai"])
    api_key = st.text_input("Clé API", type="password", help="Optionnelle. Gardée uniquement le temps de la session, jamais enregistrée. "
                            "Sans clé, une synthèse automatique est générée à partir des chemins du graphe.")
    go = st.button("Chercher des ponts", type="primary", disabled=not (domain_a and domain_b))
    st.caption("Sans clé API. Le premier appel interroge OpenAlex (budget gratuit partagé), "
               "puis les réponses sont mises en cache.")


def node_url(n: dict) -> str | None:
    return f"https://openalex.org/{n['id']}" if n["kind"] == "Work" else None


def chain_dot(chain: list[dict]) -> str:
    colors = {"Work": "#dbeafe", "Author": "#dcfce7", "Institution": "#fef3c7"}
    lines = ["digraph { rankdir=LR; node [shape=box, style=\"rounded,filled\", fontsize=11];"]
    for i, n in enumerate(chain):
        label = n["name"].replace('"', "'")
        label = label if len(label) < 60 else label[:57] + "..."
        lines.append(f'n{i} [label="{KIND_LABEL.get(n["kind"], n["kind"])}\\n{label}", fillcolor="{colors.get(n["kind"], "#eee")}"];')
        if i:
            lines.append(f"n{i-1} -> n{i} [dir=none];")
    return "\n".join(lines) + "}"


if go:
    try:
        with st.status("Récupération et construction du graphe...", expanded=False) as status:
            wa = openalex.fetch(domain_a, n, refresh=refresh)
            wb = openalex.fetch(domain_b, n, refresh=refresh)
            g = Graph(":memory:")
            try:
                load(g, wa, wb)
                bridges = find_bridges(g, resolve_titles=openalex.fetch_titles)
                counts = {k: g.run(f"MATCH (x:{k}) RETURN count(x) AS c")[0]["c"] for k in ("Author", "Institution", "Topic")}
            finally:
                g.close()
            status.update(label="Graphe prêt", state="complete")
    except Exception as e:  # réseau / quota OpenAlex
        st.error(f"Impossible de récupérer les données OpenAlex ({type(e).__name__}). "
                 "Réessaie, ou utilise l'exemple déjà en cache.")
        st.stop()

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Articles A", len(wa)); c2.metric("Articles B", len(wb))
    c3.metric("Auteurs", counts["Author"]); c4.metric("Institutions", counts["Institution"]); c5.metric("Ponts", len(bridges))

    if bridges:
        syn = synthesize(domain_a, domain_b, bridges, provider=provider, api_key=api_key or None)
        st.subheader("Synthèse")
        st.markdown(syn["text"])
        st.caption("Rédigée par un LLM à partir des seuls ponts ci-dessous (titres uniquement)." if syn["mode"].startswith("llm")
                   else "Synthèse automatique à partir des chemins du graphe (aucune clé utilisée).")
        if syn.get("note"):
            st.warning(syn["note"])
    if not bridges:
        st.info("Aucun pont indirect trouvé entre ces deux domaines avec ces articles. "
                "Essaie plus d'articles ou des domaines moins éloignés.")
    for i, b in enumerate(bridges, 1):
        first, last = b["chain"][0], b["chain"][-1]
        badge = "✅ vérifié" if b["verified"] else "⚠️ non vérifié"
        with st.expander(f"Pont {i} · {b['hops']} sauts · {badge} — {first['name'][:70]} ↔ {last['name'][:70]}", expanded=i <= 2):
            st.graphviz_chart(chain_dot(b["chain"]), width="stretch")
            for n in b["chain"]:
                u = node_url(n)
                st.markdown(f"- *{KIND_LABEL.get(n['kind'], n['kind'])}* : " + (f"[{n['name']}]({u})" if u else n["name"]))
    st.caption("Un « pont » relie un article du domaine A à un article du domaine B qui ne se citent pas directement, "
               "via une référence partagée, un co-auteur ou une institution commune. "
               "« Vérifié » = chemin complet dont chaque maillon est nommé dans le graphe ; ce n'est pas une validation scientifique.")
else:
    st.info("Choisis l'exemple ou saisis deux domaines à gauche, puis clique sur « Chercher des ponts ».")
