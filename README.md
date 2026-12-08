# AgoraGraph — AI Tinkerers × Neo4j (équipe GenIA)
Observatoire multi-agents des controverses et des réseaux d'influence, construit sur **Relate by Neo4j** (graphe embarqué, un simple fichier, aucun serveur).
Scope complet : [SCOPE.md](SCOPE.md) · Alignement jury : [CRITERES.md](CRITERES.md)

## Démarrage
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # remplir la clé du fournisseur LLM choisi
python tests_smoke.py       # vérifie le graphe sans LLM
python -m src.ingest data/corpus   # extraction LLM -> graphe (data/agoragraph.relate)
```
Le graphe est un fichier local (`RELATE_DB_PATH`, `:memory:` pour un test jetable).

## LLM
Fournisseur choisi par `LLM_PROVIDER` (`anthropic` par défaut, modèle `claude-sonnet-5-5`, ou `openai`). Chaque juge met sa propre clé dans `.env` ; ne jamais commiter de clé.

## Structure
- `src/schema.py` : modèle Pydantic de l'extraction (4 labels, 5 relations)
- `src/extract.py` / `src/ingest.py` : texte -> extraction structurée -> `MERGE` idempotent
- `src/queries.py` : conflits d'intérêts, clash de points de vue, chemin multi-hop
- `src/memory.py` : mémoire des agents dans le graphe (enquêtes, conclusions, tâches)
- `data/corpus/` : corpus (l'exemple fourni est **fictif**)

## État
Fait : graphe Relate, ingestion, requêtes, mémoire (testé sans LLM). À faire : agent d'enquête + interface Streamlit, corpus réel, démo.
