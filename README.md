# 🌉 BridgeFinder

**Pose une question de recherche : des agents explorent la littérature scientifique, bâtissent un graphe [Relate](https://relatedb.ai) et font apparaître les chemins cachés vers d'autres domaines.** Chaque pont est un chemin vérifiable dans le graphe, avec ses sources.

Projet de l'équipe GenIA pour *AI Tinkerers × Neo4j — Context, Connected* (thème : Graph-Powered AI Agents). Concept d'origine : [CONCEPT.md](CONCEPT.md). Explication détaillée : [docs/EXPLICATION.md](docs/EXPLICATION.md).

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
| Réponse | Répond à la question à partir des résumés des articles des ponts : extraits sans clé, ou rédaction par un LLM (Claude/OpenAI) avec une clé | LLM optionnel |

## Relate au cœur du projet
- **Graphe de connaissances** : `Work`, `Author`, `Institution`, `Topic`, `Domain` ; relations `AUTHORED`, `AFFILIATED_WITH`, `CITES`, `HAS_TOPIC`, `IN_DOMAIN`.
- **Mémoire des agents dans le même graphe** : `Investigation`, `AgentTask` (`DEPENDS_ON` = coordination), `Insight` (`SUPPORTED_BY`, `CONNECTS`). La réponse est un nœud `Answer` relié aux ponts qu'elle cite : le panneau « Mémoire » rouvre une enquête complète depuis le graphe, sans rien relancer. (Les nouvelles enquêtes ne réutilisent pas encore automatiquement les anciennes.)
- **Mode Relate : Directory** (stockage persistant sur disque, `data/bridgefinder.relate/`). Pourquoi : la mémoire des agents doit survivre aux redémarrages, pour qu'une enquête passée se rouvre depuis le graphe sans rien relancer. Le dossier est créé au premier lancement ; il n'est pas versionné (`*.relate` est dans `.gitignore`) et se reconstruit à partir des réponses OpenAlex committées dans `data/cache/`.
- Relate est **embarqué** (`relate-db`, un dossier `data/bridgefinder.relate`), le même Cypher que Neo4j. Les connexions étant liées à leur thread, `bridgefinder/db.py` confie la connexion à un thread dédié ; les écritures sont groupées en une transaction.

## Interface
Graphe interactif (glisser, zoomer), agents en direct, vue d'ensemble ou pont par pont, inspecteur de nœud, dossier de sources, et une gamification légère (XP, niveaux, succès, quêtes — stockés dans le navigateur uniquement).

## Clé LLM (optionnelle, pour les juges)
Sans clé : extraits des articles des ponts. Avec clé : icône ⚙ de l'interface (Anthropic `claude-sonnet-5-5` ou OpenAI `gpt-4o-mini`) ; la clé reste en mémoire du navigateur, n'est ni stockée ni journalisée. Le LLM reçoit la question, les ponts et les résumés de leurs articles, avec une consigne stricte (aucun terme absent des sources, température 0) ; il doit citer `[pont n]` (sinon retour aux extraits) et les articles des ponts cités sont affichés sous la réponse. Testé avec appels simulés et avec une vraie clé OpenAI. Le contrôle automatique ne vérifie que les numéros de pont : un détail absent des sources reste possible, d'où l'affichage des sources.

## Tests (sans réseau ni clé)
```bash
python tests/test_pipeline.py && python tests/test_synthesis.py
```

## Limites connues
- Le planificateur sans LLM choisit les domaines par les références citées : il peut proposer des domaines proches ; les ponts sont des **hypothèses de lecture**, pas des conclusions.
- Données = métadonnées OpenAlex (titres, auteurs, citations) et résumés des articles des ponts ; les articles complets ne sont pas lus.
- Les agents sont un enchaînement simple (pas LangGraph) ; pas de recherche vectorielle.
- Interface testée dans Chrome (fenêtre ~1440 px) ; mise en page mobile non vérifiée.

## IA utilisée
Développé avec l'aide de Claude Code (Anthropic). Données : OpenAlex (CC0). Base de graphe : Relate by Neo4j (Apache 2.0).
