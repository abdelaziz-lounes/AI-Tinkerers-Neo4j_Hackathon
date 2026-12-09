# BridgeFinder : comment ça marche

Document d'explication pour l'équipe GenIA et pour les juges. Il décrit ce que fait l'application, comment elle le fait, et ce qu'elle ne fait pas.

## 1. En une phrase

On pose **une question de recherche**. Cinq étapes (« agents ») récupèrent de vrais articles scientifiques, les rangent dans un **graphe Relate**, cherchent des **chemins cachés** entre le sujet et d'autres domaines, puis **répondent à la question** en citant ces chemins et leurs sources.

## 2. Le problème et l'idée

Une recherche classique renvoie les articles dont le vocabulaire ressemble à la question. Les idées utiles d'un domaine voisin restent invisibles, parce qu'aucun article ne relie explicitement les deux domaines.

BridgeFinder cherche autre chose : un **pont**, c'est-à-dire un chemin dans le graphe entre un article du sujet et un article d'un autre domaine, **sans citation directe** entre les deux.

Exemple réel, trouvé par l'application pour « How can waste heat from data centers be reused? » :

```
Utilizing data center waste heat in district heating          (le sujet)
  ── lien ──  Carbon Handprint: … Liquid-Cooled Base Station with Waste Heat Reuse
  ── lien ──  International Reference Life Cycle Data System (ILCD) Handbook
  ── lien ──  Power generation from slaughterhouse waste materials   (domaine voisin : Environmental Engineering)
```

Trois sauts, aucune citation directe entre les deux extrémités. C'est une **piste de lecture à vérifier**, pas une conclusion scientifique.

## 3. Parcours d'un utilisateur

1. Il ouvre http://localhost:8000 et écrit une question (ou clique sur un exemple).
2. Il voit les cinq agents passer au vert en direct.
3. Il explore le graphe (glisser, zoomer, vue d'ensemble ou pont par pont) et clique sur un nœud pour l'inspecter.
4. Il lit la **réponse** dans l'onglet « Réponse », avec les sources de chaque pont cité.
5. Il peut rouvrir plus tard l'enquête depuis l'onglet « Mémoire », sans rien relancer.

## 4. Architecture

```
Navigateur (web/app.js)             Serveur Python (server.py)              Données
───────────────────────             ──────────────────────────              ───────
question + clé LLM (optionnelle) ─► POST /api/investigate
                                    investigate() : 5 étapes ─────────────► OpenAlex (articles, citations)
   ◄── événements en direct         chaque étape écrit dans le graphe ────► Relate (Cypher), dossier data/*.relate
       (Server-Sent Events)
GET /api/history, /api/investigation/<id>  ◄── relit l'enquête depuis le graphe
```

- **Serveur** : bibliothèque standard Python (`ThreadingHTTPServer`), aucune dépendance autre que `relate-db`. Une seule enquête à la fois.
- **Interface** : JavaScript sans framework, graphe dessiné sur un `canvas`, événements reçus en Server-Sent Events.
- **Base** : Relate by Neo4j, embarquée (un dossier), même langage Cypher que Neo4j. La connexion appartient à un thread dédié, car elle est liée à son thread. Les écritures d'une enquête sont groupées en une transaction.

## 5. Les cinq étapes

Ce sont cinq étapes d'une même fonction, `investigate()` dans `bridgefinder/investigate.py`. Ce ne sont pas des LLM qui discutent entre eux. Chaque étape a une entrée, une sortie, et laisse une trace dans le graphe.

| Étape | Entrée → sortie | Technique |
|---|---|---|
| **Planificateur** | question → domaine du sujet + 3 domaines voisins | Recherche OpenAlex (20 articles). Le domaine du sujet est le sous-champ le plus fréquent. Les voisins sont les sous-champs les plus cités parmi les références (au moins 2 références), en préférant des champs différents. **Aucun LLM**, c'est du comptage. |
| **Chercheur** | domaines → articles dans le graphe | Même recherche, filtrée sur chaque domaine voisin (12 articles). Écriture des articles, auteurs, institutions, topics et citations dans Relate. |
| **Analyste du graphe** | graphe → ponts | Requête Cypher `shortestPath` (ci-dessous). Limites de diversité : pas dix ponts par le même intermédiaire. |
| **Critique** | pont → vérifié ou non | Règles dans `verify` : chemin d'au moins 3 nœuds, tous nommés, commençant et finissant par un article. Sert au calcul des XP. |
| **Réponse** | ponts + résumés → texte | Extraits des résumés sans clé, ou réponse rédigée par un LLM avec une clé (section 7). |

La requête au cœur de l'analyste :

```cypher
MATCH (i:Investigation {id:$id})-[:SEED]->(w1:Work), (i)-[e:EXPLORED]->(w2:Work)
WHERE w1.id <> w2.id AND NOT (w1)-[:CITES]-(w2)
MATCH p = shortestPath((w1)-[:CITES|AUTHORED|AFFILIATED_WITH*..4]-(w2))
RETURN e.domain AS domain, length(p) AS hops, nodes(p), relationships(p)
ORDER BY hops
```

Elle prend un article du sujet (`SEED`), un article d'un domaine voisin (`EXPLORED`), exclut les paires qui se citent directement, et cherche le plus court chemin (4 sauts maximum) passant par des citations, des auteurs ou des institutions.

## 6. Comment les sources sont utilisées

Toutes les sources sont de **vrais articles** issus d'OpenAlex (base ouverte, sans clé nécessaire). Pour chaque article, on récupère :

- titre, année, lien DOI ;
- auteurs et institutions ;
- liste des références (les articles qu'il cite) ;
- domaine scientifique.

Ces données deviennent des nœuds et des relations du graphe. Un pont est donc un chemin de ces données, jamais un texte inventé.

Pour la réponse, on récupère en plus les **résumés** des articles des meilleurs ponts. Ils servent de matière au LLM, et de texte à citer sans LLM. Les réponses d'OpenAlex sont mises en cache dans `data/cache/` : les exemples fonctionnent hors ligne.

## 7. Le LLM et les clés des juges

Le LLM n'intervient **qu'à la dernière étape**. Il ne choisit ni les domaines ni les ponts.

- Il reçoit : la question, les ponts trouvés, et les résumés des articles de ces ponts.
- Consigne stricte : n'employer que les termes présents dans ces textes, ne rien ajouter, mettre entre guillemets les expressions reprises, citer `[pont n]`, dire ce qui ne peut pas être répondu. Température 0.
- Contrôle automatique : une citation `[pont n]` invalide fait **rejeter** la réponse, qui retombe sur les extraits.
- Les articles de chaque pont cité sont affichés sous la réponse, avec leur lien.

**Comment un juge utilise sa propre clé**

| Chemin | Comment |
|---|---|
| Interface | Icône ⚙, choix Anthropic (`claude-sonnet-5-5`) ou OpenAI (`gpt-4o-mini`), collage de la clé. Elle part dans la requête, reste dans le navigateur, n'est ni stockée ni journalisée. |
| Variables d'environnement | `ANTHROPIC_API_KEY` ou `OPENAI_API_KEY`, avec `LLM_PROVIDER`. |
| Sans clé | Tout fonctionne ; la réponse est faite d'extraits des articles. |

**Point d'honnêteté.** Lors d'un test avec une vraie clé, le LLM a ajouté deux détails absents des sources (« plaques froides », « cycles de charge »). Le contrôle automatique ne vérifie que la validité des numéros de pont, pas le contenu. La consigne a depuis été durcie et les sources sont affichées pour que le lecteur vérifie. Il faut présenter la réponse comme une **synthèse ancrée sur les sources, à vérifier**.

## 8. Le graphe : connaissance et mémoire

Un seul graphe porte deux choses.

**Connaissance** : `Work`, `Author`, `Institution`, `Topic`, `Domain`, reliés par `CITES`, `AUTHORED`, `AFFILIATED_WITH`, `HAS_TOPIC`, `IN_DOMAIN`.

**Mémoire des agents** : `Investigation`, `AgentTask` (liées par `DEPENDS_ON`), `Insight` (un pont, avec son chemin), `Answer` (la réponse), `Agent`. Relations : `HAS_TASK`, `HAS_INSIGHT`, `HAS_ANSWER`, `SUPPORTED_BY`, `CONNECTS`, `CITES`.

```
(Investigation)-[:HAS_ANSWER]->(Answer)-[:CITES]->(Insight)-[:SUPPORTED_BY]->(Work)
```

Conséquences :

- L'onglet « Mémoire » relit une enquête complète depuis Relate : agents, domaines, ponts, graphe et réponse, **sans rien relancer** (route `/api/investigation/<id>`).
- Relancer la même question est idempotent (contraintes d'unicité sur les identifiants).
- La clé API n'est jamais écrite dans le graphe.

**Ce que la mémoire ne fait pas encore** : les nouvelles enquêtes ne s'appuient pas automatiquement sur les résultats des anciennes.

## 9. Tests et vérifications

Sans réseau ni clé : `python tests/test_pipeline.py && python tests/test_synthesis.py`.

- Pipeline avec un faux OpenAlex : domaines, ponts vérifiés, tâches des agents et dépendances, insights, relecture depuis le graphe, réponse reliée aux ponts, idempotence, erreur si la recherche est vide.
- Réponse : extraits sans clé, chemin LLM simulé, prompt qui contient la question et les résumés, température 0, rejet d'une citation inventée, absence de fuite de la clé dans les messages d'erreur.

Vérifié en réel : enquête complète sur les exemples en cache, avec les vrais résumés OpenAlex ; réouverture depuis la mémoire dans le navigateur ; test du LLM avec une vraie clé (OpenAI).

## 10. Limites connues

- Le planificateur sans LLM choisit les domaines par statistiques de citations : ils peuvent être assez proches de la question.
- Les ponts sont des **hypothèses de lecture**. Les données sont des métadonnées OpenAlex, plus les résumés des articles des ponts ; les articles complets ne sont pas lus.
- Le LLM peut ajouter un détail absent des sources (voir section 7).
- Pas de recherche vectorielle ; les agents sont un enchaînement simple, pas LangGraph.
- Interface testée dans Chrome à environ 1440 px ; mise en page mobile non vérifiée.

## 11. Questions probables du jury

**Où est l'IA ?** Le raisonnement est dans la structure du graphe et les requêtes Cypher. Le LLM (optionnel, clé du juge) rédige la réponse à partir des sources. L'application fonctionne sans clé.

**Pourquoi un graphe plutôt qu'une recherche vectorielle ?** Un pont est un chemin entre deux domaines : c'est une structure, que la similarité de texte ne représente pas.

**Comment évitez-vous les inventions du LLM ?** Matière limitée aux résumés des ponts, consigne stricte, température 0, citations validées, sources affichées. Cela réduit le risque sans le supprimer, et nous le disons.

**Qu'apporte Relate ?** Le graphe de connaissance et la mémoire des agents vivent dans la même base embarquée, interrogée en Cypher, sans serveur à installer.

**Et la mémoire ?** Chaque enquête, ses étapes, ses ponts et sa réponse sont des nœuds du graphe, rouvrables sans relancer.

## 12. Lancer le projet

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python server.py        # http://localhost:8000
```

Trois questions d'exemple sont en cache et marchent hors ligne. Pour une réponse rédigée par un LLM, saisir une clé dans l'icône ⚙ de l'interface.

## 13. IA utilisée

Projet développé avec l'aide de Claude Code (Anthropic). Données : OpenAlex (CC0). Base de graphe : Relate by Neo4j.
