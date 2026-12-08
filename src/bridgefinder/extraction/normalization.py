"""Deterministic topic normalization with a controlled, documented alias map.

Two ways a topic attaches to an entity, always with provenance:

* ``source_label`` / ``alias_map`` / ``normalized_label`` - the source itself labelled the
  entity (OpenAlex topic or keyword, GitHub repository topic). The label is normalized
  (case, separators, plurals) and mapped through the curated alias table below.
* ``vocabulary_match`` - a controlled-vocabulary term literally appears in the title,
  abstract, description or README. The matching excerpt is kept as evidence.

No semantic guessing happens here. LLM-proposed matches (if any) are stored separately as
Discovery records with their confidence and method.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .entities import TopicMention, TopicSource


@dataclass(frozen=True)
class ControlledTopic:
    id: str
    name: str
    aliases: tuple[str, ...] = ()
    acronyms: tuple[str, ...] = ()  # matched case-sensitively in text, case-insensitively as labels
    label_only: tuple[str, ...] = ()  # too ambiguous for free text, fine as an explicit label
    generic: bool = False


T = ControlledTopic
CONTROLLED_TOPICS: tuple[ControlledTopic, ...] = (
    # --- knowledge graphs & graph technology
    T("knowledge-graph", "Knowledge Graphs", ("knowledge graph", "knowledge base graph", "knowledge graphs"), ("KG", "KGs")),
    T("temporal-knowledge-graph", "Temporal Knowledge Graphs", ("temporal knowledge graph", "temporal kg", "bitemporal graph", "temporal graph")),
    T("knowledge-graph-embedding", "Knowledge Graph Embedding", ("knowledge graph embedding", "kg embedding"), ("KGE",)),
    T("graph-rag", "GraphRAG", ("graphrag", "graph rag", "graph based rag", "knowledge graph rag", "kg rag",
                                "graph retrieval augmented generation", "graph based retrieval augmented generation")),
    T("graph-database", "Graph Databases", ("graph database", "graph db", "graphdb", "property graph", "neo4j", "graph store")),
    T("cypher", "Cypher Query Language", ("cypher query", "opencypher", "cypher query language"), (), ("cypher",)),
    T("graph-neural-network", "Graph Neural Networks", ("graph neural network", "graph convolutional network",
                                                         "graph attention network", "advanced graph neural networks"), ("GNN", "GNNs", "GCN")),
    T("graph-learning", "Graph Machine Learning", ("graph machine learning", "graph representation learning", "graph learning",
                                                   "network embedding", "node embedding")),
    T("graph-reasoning", "Multi-hop Graph Reasoning", ("multi hop reasoning", "graph reasoning", "multihop reasoning", "path reasoning")),
    T("link-prediction", "Link Prediction & KG Completion", ("link prediction", "knowledge graph completion", "kg completion")),
    T("graph-analytics", "Graph Analytics", ("graph analytics", "graph algorithms", "community detection", "pagerank",
                                             "graph theory and algorithms", "complex network analysis techniques")),
    T("ontology", "Ontologies", ("ontology", "ontologies", "ontology engineering")),
    T("semantic-web", "Semantic Web & Linked Data", ("semantic web", "linked data", "semantic web and ontologies"), ("RDF", "SPARQL", "OWL"), ("rdf", "sparql")),
    T("knowledge-representation", "Knowledge Representation", ("knowledge representation", "knowledge representation and reasoning")),
    # --- agents & memory
    T("agent-memory", "Agent Memory", ("agent memory", "agentic memory", "llm memory", "memory for agents", "memory for llm agents",
                                       "long term memory", "persistent memory", "memory layer", "conversational memory",
                                       "memory augmented agent", "memory augmented llm", "ai memory", "memory management for agents",
                                       "agent memories", "memory system for agents", "ai agent memory", "llm agent memory",
                                       "memory for ai agents", "agent memory architecture")),
    T("episodic-memory", "Episodic Memory", ("episodic memory",)),
    T("ai-agent", "AI Agents", ("ai agent", "llm agent", "llm based agent", "autonomous agent", "agentic ai", "language agent",
                                "ai agents", "agentic system", "agentic workflow"), (), ("agent", "agents", "agentic", "ai agents framework")),
    T("multi-agent-system", "Multi-Agent Systems", ("multi agent system", "multi agent", "multiagent", "multi agent systems and negotiation"), (), ("mas",)),
    T("tool-use", "Tool Use & Function Calling", ("tool use", "tool calling", "function calling", "tool learning", "tool augmented")),
    T("mcp", "Model Context Protocol", ("model context protocol", "mcp server"), ("MCP",)),
    T("cognitive-architecture", "Cognitive Architectures", ("cognitive architecture",)),
    T("chatbot", "Conversational AI", ("chatbot", "conversational ai", "conversational agent", "dialogue system", "dialog system",
                                         "speech and dialogue systems")),
    T("continual-learning", "Continual Learning", ("continual learning", "lifelong learning", "incremental learning")),
    T("personal-knowledge-management", "Personal Knowledge Management", ("personal knowledge management", "second brain", "zettelkasten", "note taking"), ("PKM",)),
    # --- LLM / retrieval
    T("llm", "Large Language Models", ("large language model", "foundation model", "large language models"), ("LLM", "LLMs"), generic=True),
    T("rag", "Retrieval-Augmented Generation", ("retrieval augmented generation", "retrieval augmented"), ("RAG",)),
    T("embeddings", "Embeddings", ("text embedding", "sentence embedding", "vector embedding", "embedding model"), (), ("embedding", "embeddings")),
    T("vector-database", "Vector Databases", ("vector database", "vector store", "vector db", "vectordb")),
    T("semantic-search", "Semantic Search", ("semantic search", "vector search", "similarity search", "dense retrieval", "hybrid search")),
    T("information-retrieval", "Information Retrieval", ("information retrieval", "information retrieval and search behavior"), (), ("retrieval",)),
    T("question-answering", "Question Answering", ("question answering", "knowledge base question answering", "expert finding and q&a systems"), ("KBQA", "KGQA")),
    T("information-extraction", "Information Extraction", ("information extraction", "entity extraction", "relation extraction",
                                                           "named entity recognition", "entity linking", "triple extraction", "knowledge extraction"), ("NER",)),
    T("text-to-cypher", "Text-to-Cypher", ("text to cypher", "text2cypher", "nl2cypher", "natural language to cypher",
                                            "natural language questions to cypher", "natural language queries to cypher",
                                            "cypher generation", "cypher query generation")),
    T("text-to-sql", "Text-to-SQL", ("text to sql", "text2sql", "nl2sql", "natural language to sql",
                                     "natural language interface to database")),
    T("prompt-engineering", "Prompt Engineering", ("prompt engineering", "chain of thought", "in context learning")),
    T("hallucination", "Hallucination & Grounding", ("hallucination", "factuality", "fact checking", "grounding")),
    T("summarization", "Summarization", ("text summarization", "summarization")),
    T("transformer", "Transformers", ("transformer architecture", "self attention", "attention mechanism"), (), ("transformer", "transformers")),
    # --- broader ML / science
    T("reinforcement-learning", "Reinforcement Learning", ("reinforcement learning",), ("RLHF",)),
    T("recommender-system", "Recommender Systems", ("recommender system", "recommendation system", "recommender systems and techniques"), (), ("recommender", "recsys")),
    T("explainability", "Explainable AI", ("explainable ai", "explainable artificial intelligence", "interpretability", "explainability"), ("XAI",)),
    T("provenance", "Provenance & Traceability", ("data provenance", "provenance", "data lineage", "traceability")),
    T("scientometrics", "Scientometrics & Scholarly Graphs", ("scientometrics", "bibliometrics", "citation analysis", "citation network",
                                                               "scholarly knowledge graph", "science of science")),
    T("code-generation", "Code Generation", ("code generation", "program synthesis", "code llm")),
    T("robotics", "Robotics & Embodied AI", ("robotics", "embodied ai", "embodied agent", "embodied question answering")),
    T("drug-discovery", "Drug Discovery", ("drug discovery", "drug repurposing")),
    T("bioinformatics", "Bioinformatics", ("bioinformatics", "computational biology")),
    T("federated-learning", "Federated Learning", ("federated learning",)),
    T("nlp", "Natural Language Processing", ("natural language processing", "natural language processing techniques"), ("NLP",), generic=True),
    T("machine-learning", "Machine Learning", ("machine learning",), (), ("ml",), generic=True),
    T("deep-learning", "Deep Learning", ("deep learning", "neural network", "neural networks"), (), (), generic=True),
    T("artificial-intelligence", "Artificial Intelligence", ("artificial intelligence",), (), ("ai",), generic=True),
)

# Labels that carry no investigative signal: never become Topic nodes.
STOP_LABELS = {
    "computer science", "engineering", "mathematics", "philosophy", "business", "physics", "biology",
    "programming language", "world wide web", "python", "python3", "javascript", "typescript", "java", "rust",
    "go", "golang", "c++", "cpp", "hacktoberfest", "awesome", "awesome list", "list", "library", "framework",
    "tool", "tools", "api", "sdk", "cli", "docker", "pypi", "npm", "open source", "opensource", "github",
    "tutorial", "tutorials", "example", "examples", "demo", "template", "data science", "artificial", "software",
    "computation", "process", "set", "task", "field", "domain", "context", "information", "knowledge", "memory",
    "graph", "data", "model", "system", "systems", "agent memory system", "management", "openai", "gpt",
    "chatgpt", "claude", "anthropic", "langchain", "llamaindex", "ollama", "gemini",
}

_BY_ID: dict[str, ControlledTopic] = {t.id: t for t in CONTROLLED_TOPICS}


def normalize_label(raw: str) -> str:
    s = raw.lower().strip()
    s = re.sub(r"\(.*?\)", " ", s)  # drop parentheticals such as "(XAI)"
    s = re.sub(r"[\-_/]+", " ", s)
    s = re.sub(r"[^\w\s&+#.]", " ", s)
    s = s.replace(".", " ") if not re.search(r"\d\.\d", s) else s
    return " ".join(s.split())


_SINGULAR_EXCEPTIONS = {"analysis", "access", "class", "process", "bus", "corpus", "gis", "rdf", "nlp", "kgs", "llms", "gnns"}


def singularize(phrase: str) -> str:
    words = phrase.split()
    if not words:
        return phrase
    last = words[-1]
    if last in _SINGULAR_EXCEPTIONS or len(last) <= 3:
        return phrase
    if last.endswith("ies") and len(last) > 4:
        last = last[:-3] + "y"
    elif last.endswith("sses") or last.endswith("ches") or last.endswith("shes") or last.endswith("xes"):
        last = last[:-2]
    elif last.endswith("s") and not last.endswith(("ss", "us", "is")):
        last = last[:-1]
    return " ".join(words[:-1] + [last])


def slugify(phrase: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", phrase.lower()).strip("-")


def _build_alias_index() -> dict[str, ControlledTopic]:
    index: dict[str, ControlledTopic] = {}
    for topic in CONTROLLED_TOPICS:
        labels = [topic.name, topic.id.replace("-", " "), *topic.aliases, *topic.acronyms, *topic.label_only]
        for label in labels:
            norm = normalize_label(label)
            for cand in {norm, singularize(norm)}:
                if cand in index and index[cand].id != topic.id:
                    raise ValueError(f"alias collision: {cand!r} -> {index[cand].id} and {topic.id}")
                index[cand] = topic
    return index


ALIAS_INDEX: dict[str, ControlledTopic] = _build_alias_index()


def get_controlled_topic(topic_id: str) -> ControlledTopic | None:
    return _BY_ID.get(topic_id)


def topic_aliases(topic_id: str) -> list[str]:
    t = _BY_ID.get(topic_id)
    if not t:
        return []
    return sorted({*t.aliases, *(a.lower() for a in t.acronyms), *t.label_only})


def normalize_topic_label(raw: str, source: TopicSource, score: float | None = None) -> TopicMention | None:
    """Map a source-provided label to a canonical topic (or a normalized free topic)."""
    norm = normalize_label(raw)
    if len(norm) < 2 or norm in STOP_LABELS or singularize(norm) in STOP_LABELS:
        return None
    default_conf = {"github_topic": 0.9, "openalex_topic": 0.6, "openalex_keyword": 0.6, "text_vocabulary": 0.6}[source]
    confidence = round(min(max(score if score is not None else default_conf, 0.05), 1.0), 3)
    for cand in (norm, singularize(norm)):
        topic = ALIAS_INDEX.get(cand)
        if topic:
            exact = cand in {normalize_label(topic.name), singularize(normalize_label(topic.name)), topic.id.replace("-", " ")}
            return TopicMention(
                canonical_id=topic.id, name=topic.name, raw_label=raw, source=source,
                method="source_label" if exact else "alias_map", confidence=confidence, generic=topic.generic,
            )
    base = singularize(norm)
    if len(base) > 60 or len(base.split()) > 6:
        return None
    return TopicMention(
        canonical_id=slugify(base), name=base.title() if base.islower() else base, raw_label=raw,
        source=source, method="normalized_label", confidence=confidence, generic=False,
    )


def _alias_regex(alias: str) -> re.Pattern:
    words = normalize_label(alias).split()
    body = r"\s+".join(re.escape(w) for w in words)
    return re.compile(rf"(?<![\w]){body}(?:s|es)?(?![\w])")


_TEXT_PATTERNS: list[tuple[ControlledTopic, re.Pattern, bool]] = []
for _topic in CONTROLLED_TOPICS:
    for _alias in sorted(set(_topic.aliases) | {_topic.name}, key=len, reverse=True):
        _TEXT_PATTERNS.append((_topic, _alias_regex(_alias), False))
    for _acr in _topic.acronyms:
        _TEXT_PATTERNS.append((_topic, re.compile(rf"(?<![\w-]){re.escape(_acr)}(?![\w-])"), True))


def _text_for_matching(text: str) -> str:
    """Lower-case and turn separators into spaces *without changing string length*."""
    return re.sub(r"[\-_/]", " ", text.lower())


def detect_topics_in_text(
    text: str | None,
    *,
    title: str | None = None,
    max_topics: int = 10,
) -> list[TopicMention]:
    """Controlled-vocabulary terms literally present in ``title``/``text`` (with excerpts)."""
    mentions: dict[str, TopicMention] = {}
    for segment, in_title in ((title or "", True), (text or "", False)):
        if not segment:
            continue
        lowered = _text_for_matching(segment)
        for topic, pattern, case_sensitive in _TEXT_PATTERNS:
            if topic.id in mentions and (not in_title or mentions[topic.id].confidence >= 0.8):
                continue
            m = pattern.search(segment if case_sensitive else lowered)
            if not m:
                continue
            start, end = m.span()
            left, right = max(0, start - 80), min(len(segment), end + 80)
            excerpt = ("…" if left else "") + " ".join(segment[left:right].split()) + ("…" if right < len(segment) else "")
            conf = 0.8 if in_title else 0.65
            if topic.generic:
                conf -= 0.15
            mentions[topic.id] = TopicMention(
                canonical_id=topic.id, name=topic.name, raw_label=segment[start:end], source="text_vocabulary",
                method="vocabulary_match", confidence=round(conf, 2), generic=topic.generic, evidence_excerpt=excerpt,
            )
    ordered = sorted(mentions.values(), key=lambda t: (t.generic, -t.confidence))
    return ordered[:max_topics]


def merge_topics(*groups: list[TopicMention]) -> list[TopicMention]:
    """Keep the highest-confidence mention per canonical topic (labels beat text matches on ties)."""
    best: dict[str, TopicMention] = {}
    rank = {"source_label": 3, "alias_map": 2, "normalized_label": 1, "vocabulary_match": 0}
    for group in groups:
        for t in group:
            cur = best.get(t.canonical_id)
            if cur is None or (t.confidence, rank[t.method]) > (cur.confidence, rank[cur.method]):
                if cur is not None and cur.evidence_excerpt and not t.evidence_excerpt:
                    t = t.model_copy(update={"evidence_excerpt": cur.evidence_excerpt})
                best[t.canonical_id] = t
    return list(best.values())


@dataclass
class QueryAnalysis:
    topics: list[TopicMention] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)


_INSTRUCTION_PHRASES = [
    r"investigate( how| whether| the| what)?", r"find( relevant| related| the)?", r"explain( the)? connections?",
    r"then explain", r"academic research", r"research papers?",
    r"open[\s-]source( implementations?| projects?| tools?| software| code| libraries| frameworks?)?", r"and their connections", r"what (is|are)", r"how (do|does|can|could)",
    r"which", r"show me", r"tell me", r"relevant", r"implementations?", r"papers?", r"repositories",
    r"\bcan\b", r"\bcould\b", r"\bimprove\b", r"\bthe\b", r"\band\b", r"\bin\b", r"\bof\b", r"\bfor\b", r"\bto\b",
    r"\bwith\b", r"\ba\b", r"\ban\b", r"\bon\b", r"\bis\b", r"\bare\b", r"\bit\b", r"\bthis\b", r"\bthat\b",
    r"\bthey\b", r"\bdo\b", r"\bdoes\b", r"\bhow\b", r"\bwhat\b", r"\bwhy\b", r"\bfrom\b", r"\bby\b", r"\bbetween\b",
    r"\babout\b", r"\bany\b", r"\bsupport(s)?\b", r"\bevidence\b", r"\bdirection\b", r"\brelate(d)?\b", r"\bto\b",
]


_STOPWORDS = {
    "then", "explain", "explains", "connections", "connection", "find", "investigate", "show", "list", "give",
    "using", "used", "use", "help", "helps", "across", "into", "their", "there", "these", "those", "some", "most",
    "more", "less", "also", "please", "results", "result", "approach", "approaches", "work", "works", "new", "recent",
    "latest", "best", "academic", "research", "open", "source", "implementation", "projects", "project", "code",
    "github", "repository", "repo", "repos", "paper", "study", "studies", "literature", "should", "would", "will",
    "tool", "tools", "convert", "converts", "converting", "over", "under", "via", "within", "without", "based",
    # question filler: says what is asked, not what to search for
    "has", "have", "had", "been", "was", "were", "being", "where", "when", "who", "whether", "much", "many",
    "contribute", "contributes", "contributing", "exist", "exists", "opportunity", "opportunities",
    "intersection", "influence", "influenced", "influences", "influencing", "impact", "impacts", "affect",
    "affects", "role", "ways", "possible", "benefit", "benefits",
}


def extract_keywords(question: str, max_terms: int = 8, keep_short: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """Salient lower-case words in order of appearance. Words of 2 letters are dropped unless listed in
    ``keep_short`` (acronyms such as AI or RL that no detected topic covers)."""
    text = question.lower()
    text = re.sub(r"[^\w\s-]", " ", text)
    for phrase in _INSTRUCTION_PHRASES:
        text = re.sub(phrase, " ", text)
    # phrase removal can split hyphenated compounds ("text-to-cypher" -> "text-", "-cypher")
    tokens = [w.strip("-") for w in text.split()]
    words = [w for w in tokens if (len(w) > 2 or w in keep_short) and w not in _STOPWORDS]
    seen: list[str] = []
    for w in words:
        if w not in seen:
            seen.append(w)
    return seen[:max_terms]
