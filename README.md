# AI-Tinkerers-Neo4j_Hackathon

Project: AgoraGraph — Multi-Agent Observatory of Controversies & Influence Networks
Team: GenIA (Anass, Abdelaziz Lounes, Lorenzo Gismondi)
Event: AI Tinkerers × Neo4j — Context, Connected (Paris)
Tech Stack: Neo4j (AuraDB / Relate), Python, LangChain / LangGraph, LLM (OpenAI / Anthropic / Mistral), Streamlit
1. Vision & Problem Statement
The Limitation of Standard RAG Systems
Current AI assistants built on vector search (standard RAG) split documents into isolated chunks. When dealing with complex topics (economics, regulation, public policy, scientific controversies), they struggle to:
Connect scattered facts across multiple distinct sources (multi-hop reasoning).
Detect conflicts of interest (e.g., an expert quoted in one article is funded by an organization mentioned in another report).
Map oppositions and consensus across different actors.
Our Solution
AgoraGraph is a multi-agent AI system powered by Neo4j that ingests heterogeneous document corpora (news articles, economic reports, official statements), automatically extracts entities and semantic relationships into a knowledge graph, and deploys investigative agents capable of auditing chains of influence, biases, and contradictions.
2. Neo4j Graph Architecture (MVP Schema)
To ensure fast delivery within a 4-hour sprint, the data model is intentionally streamlined around 4 node labels and 5 relationship types:
Nodes (Labels)
Actor: Public figure, researcher, policymaker (name, role)
Organization: Company, institution, think tank, media outlet (name, sector, type)
Claim: Core thesis, argument, or stance (statement, topic, sentiment)
Source: Origin document (title, url, date, reliability_type)
Relationships
(:Actor)-[:AFFILIATED_WITH]->(:Organization)
(:Organization)-[:FUNDS]->(:Organization)
(:Actor)-[:SUPPORTS]->(:Claim)
(:Claim)-[:CONTRADICTS]->(:Claim)
(:Claim)-[:EXTRACTED_FROM]->(:Source)
3. Core Features (MVP)
F1. Ingestion & Structured Extraction Pipeline (Text-to-Graph)
Smart chunking of source documents.
LLM with Structured Outputs (Pydantic) to extract entities and relationships matching the graph schema.
Deduplication and idempotent insertion (MERGE) into Neo4j.
F2. Multi-Hop Investigative Agent (GraphRAG Agent)
Intent Translation: The agent analyzes the user's question and generates targeted Cypher queries (or invokes custom graph traversal tools).
Hidden Path Discovery: Searches indirect links up to 3–4 hops (e.g., Actor -> Claim -> Contradicts -> Claim <- Supports <- Actor -> Funds -> Organization).
Grounded Synthesis: Generates a nuanced answer systematically citing graph paths and original source documents.
F3. Controversy Audit & RAG vs. GraphRAG Comparison
"Point of View Clash" Mode: Displays arguments for and against a thesis alongside the network of actors backing each side.
"Graph Proof" Mode: Side-by-side display of the agent's textual response and the underlying Cypher paths / subgraphs used as evidence.
4. Technical Architecture & Data Flow
[Text Corpus (News, Reports)]
               │
               ▼
   [Extractor Agent (Python + LLM)]   ──► JSON Extraction (Entities + Relations)
               │
               ▼
       [Neo4j AuraDB Database]        ◄── Graph Storage + Vector Index
               │
               ▼
  [Investigator Agent (LangChain)]    ──► Multi-Hop Traversal + Reasoning
               │
               ▼
     [Streamlit Demo Interface]       ──► Grounded Answer + Path Visualization
5. Execution Plan (4-Hour Build Sprint)
Phase 1: Scoping & Setup (2:00 PM – 2:30 PM)
All: Choose the corpus topic (e.g., AI Regulation in Europe or Energy Transition) and lock the Neo4j schema.
Anass: Spin up the Neo4j AuraDB Free instance and configure environment variables (NEO4J_URI, OPENAI_API_KEY).
Lorenzo: Collect 15 to 20 rich text excerpts featuring actors, funding links, and opposing viewpoints.
Abdelaziz: Initialize the Git repository and Python environment (neo4j, langchain, streamlit, pydantic).
Phase 2: Parallel Development (2:30 PM – 4:30 PM)
Anass (Backend & Graph):
Build the LLM-to-Cypher (MERGE) ingestion pipeline.
Load Lorenzo's curated corpus and visually inspect the graph in Neo4j Browser.
Write Cypher traversal queries (conflict-of-interest and contradiction detection).
Abdelaziz (Agents & UI):
Implement the querying agent (GraphCypherQAChain or custom Cypher-tool agent).
Build the Streamlit UI (query input, answer panel, extracted Neo4j paths panel).
Lorenzo (Domain, Testing & Storytelling):
Validate the semantic accuracy of extracted relationships in the graph.
Design 3 demo scenarios (complex multi-hop questions where a standard chatbot fails).
Draft the 3-minute pitch narrative.
Phase 3: Integration & Polish (4:30 PM – 5:30 PM)
Connect the Streamlit interface to the populated Neo4j instance.
Run end-to-end tests on the 3 demo scenarios.
Record a short backup video / screenshots to safeguard the live jury demo.
Phase 4: Pitch Prep & Submission (5:30 PM – 8:30 PM)
Rehearse the pitch (3 min max: Problem -> Standard RAG Limit -> Live Neo4j Demo -> Impact).
Submit the project on the AI Tinkerers portal before 8:30 PM.
6. Demo Script (3-Minute Pitch)
The Hook (30s — Lorenzo): Show how a complex question on a current controversy yields a generic, surface-level answer on a standard LLM.
The Graph Shift (45s — Anass): Switch to Neo4j Browser to show how raw documents were transformed into a connected network of actors, claims, and funding links.
The Live Demo (1m15 — Abdelaziz): Ask the complex question in the AgoraGraph UI. Watch the agent traverse 3 hops across the graph to uncover a hidden influence link or contradiction, backed by verifiable graph paths.
Conclusion & Impact (30s): Highlight immediate real-world applications in strategic intelligence, investigative journalism, and compliance auditing.
