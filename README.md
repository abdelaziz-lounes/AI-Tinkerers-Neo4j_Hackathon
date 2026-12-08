# AgoraGraph — AI Tinkerers × Neo4j (équipe GenIA)
Observatoire multi-agents des controverses (Neo4j + LLM + Streamlit). Scope : Google Doc "Hackathon Project Scope - GenIA".

## Démarrage
    python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
    cp .env.example .env   # remplir Neo4j + clé LLM
    docker compose up -d   # optionnel : Neo4j local (mdp changeme123)
    python -m src.ingest data/corpus

## Répartition
- Anass : `src/` ingestion + Cypher (fait : squelette)
- Abdelaziz : agent GraphRAG + Streamlit (`app.py`)
- Lorenzo : corpus réel dans `data/corpus/` (format : titre / url / date / type, puis texte) + 3 scénarios de démo
Le fichier `exemple_synthetique_01.txt` est FICTIF, juste pour tester.

Le scope complet du projet (vision, schéma, plan) est dans [SCOPE.md](SCOPE.md). Alignement avec le jury : [CRITERES.md](CRITERES.md).
