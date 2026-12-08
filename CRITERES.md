# Alignement hackathon (thème, jury, handbook)
Thème : **Graph-Powered AI Agents** (mémoire persistante, GraphRAG, coordination multi-agents, raisonnement contextuel). Outil sponsor : Neo4j + Relate.
Soumission : mardi 8 déc. 20h30 CET (deadline « souple », mais les juges notent ce qui est dispo). Global : Devpost relate.devpost.com, 11 déc.
Team formation : fermeture 16h30 CET aujourd'hui (portail AI Tinkerers).

| Critère jury (1-5) | Ce qu'il faut montrer | Où dans AgoraGraph |
|---|---|---|
| Functionality & Prototype | Démo qui tourne de bout en bout, 3 scénarios testés | ingest -> agent -> Streamlit, vidéo de secours |
| Innovation & Graph Integration | Graphe CENTRAL, pas décoratif : mémoire + coordination, pas seulement RAG | `src/memory.py` (mémoire d'enquête) + graphe de tâches des agents |
| Theme Alignment | Agents dont le contexte/mémoire/raisonnement vit dans le graphe | 3 agents (Extracteur, Enquêteur, Auditeur) coordonnés via le graphe |
| Real-World Impact | Journalisme d'investigation, compliance, intelligence stratégique | pitch conclusion |

## Écart vs plan initial
Le doc de scope = surtout GraphRAG (1 agent). Pour viser 4-5 en Innovation/Thème, on ajoute au graphe :
- `(:Investigation)-[:HAS_FINDING]->(:Finding)-[:BASED_ON]->(:Claim|:Actor|:Organization)` : mémoire persistante, une nouvelle question réutilise les conclusions précédentes.
- `(:AgentTask)-[:DEPENDS_ON]->(:AgentTask)`, `(:Agent)-[:PERFORMED]->(:AgentTask)` : coordination multi-agents visible dans le graphe.
Utiliser Relate si possible (sinon AuraDB/Docker, à dire explicitement au pitch).
