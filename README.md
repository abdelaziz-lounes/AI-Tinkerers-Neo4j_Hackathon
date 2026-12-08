# 🌉 BridgeFinder

**Pose une question de recherche : des agents explorent la littérature scientifique, bâtissent un graphe [Relate](https://relatedb.ai) et font apparaître les chemins cachés vers d'autres domaines.** Chaque pont est un chemin vérifiable dans le graphe, avec ses sources.

Projet de l'équipe GenIA pour *AI Tinkerers × Neo4j — Context, Connected* (thème : Graph-Powered AI Agents). Concept d'origine : [CONCEPT.md](CONCEPT.md).

## Lancer (une commande, aucun serveur de base de données, aucune clé obligatoire)
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt        # une seule dépendance : relate-db
python server.py                       # http://localhost:8000
```
Clique sur une question d'exemple (déjà en cache : fonctionne hors ligne) ou pose la tienne (en anglais de préférence ; OpenAlex sans clé a un budget gratuit partagé, optionnel : `OPENALEX_API_KEY`).
Ligne de commande : `python -m bridgefinder "How can waste heat from data centers be reused?"`.

## Comment ça marche
Une seule question en entrée, cinq agents qui coopèrent **à travers le graphe** :

| Agent | Rôle | Sans clé ? |
|---|---|---|
| Planificateur | Trouve le domaine du sujet (OpenAlex) puis les domaines voisins les plus cités par ces articles, de champs différents | oui |
| Chercheur | Récupère des articles dans chaque domaine voisin et les charge dans Relate | oui |
| Analyste du graphe | Cypher `shortestPath` : liens indirects (référence partagée, co-auteur, institution commune), liens directs exclus | oui |
| Critique | Règles : chemin complet, tous les maillons nommés (≠ validation scientifique) | oui |
| Synthèse | Texte automatique, ou LLM (Claude/OpenAI) ancré sur les seuls ponts trouvés | LLM optionnel |

## Relate au cœur du projet
- **Graphe de connaissances** : `Work`, `Author`, `Institution`, `Topic`, `Domain` ; relations `AUTHORED`, `AFFILIATED_WITH`, `CITES`, `HAS_TOPIC`, `IN_DOMAIN`.
- **Mémoire des agents dans le même graphe** : `Investigation`, `AgentTask` (`DEPENDS_ON` = coordination), `Insight` (`SUPPORTED_BY`, `CONNECTS`). Le panneau « Mémoire » relit les enquêtes passées ; les nouvelles enquêtes s'appuient sur tout ce qui est déjà dans le graphe.
- Relate est **embarqué** (`relate-db`, un dossier `data/bridgefinder.relate`), le même Cypher que Neo4j. Les connexions étant liées à leur thread, `bridgefinder/db.py` confie la connexion à un thread dédié ; les écritures sont groupées en une transaction.

## Interface
Graphe interactif (glisser, zoomer), agents en direct, vue d'ensemble ou pont par pont, inspecteur de nœud, dossier de sources, et une gamification légère (XP, niveaux, succès, quêtes — stockés dans le navigateur uniquement).

## Clé LLM (optionnelle, pour les juges)
Sans clé : synthèse automatique. Avec clé : icône ⚙ de l'interface (Anthropic `claude-sonnet-5-5` ou OpenAI `gpt-4o-mini`) ; la clé reste en mémoire du navigateur, n'est ni stockée ni journalisée. Le LLM ne reçoit que les titres des ponts et doit citer `[pont n]` (sinon retour à la synthèse automatique). **Ce chemin LLM est testé avec des appels simulés, pas encore avec une vraie clé.**

## Tests (sans réseau ni clé)
```bash
python tests/test_pipeline.py && python tests/test_synthesis.py
```

## Limites connues
- Le planificateur sans LLM choisit les domaines par les références citées : il peut proposer des domaines proches ; les ponts sont des **hypothèses de lecture**, pas des conclusions.
- Données = métadonnées OpenAlex (titres, auteurs, citations) ; le contenu des articles n'est pas lu.
- Les agents sont un enchaînement simple (pas LangGraph) ; pas de recherche vectorielle.
- Interface testée dans Chrome (fenêtre ~1440 px) ; mise en page mobile non vérifiée.

## IA utilisée
Développé avec l'aide de Claude Code (Anthropic). Données : OpenAlex (CC0). Base de graphe : Relate by Neo4j (Apache 2.0).
