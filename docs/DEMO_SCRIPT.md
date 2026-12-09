# BridgeFinder: demo script (2 minutes, English)

Speak at a calm pace: about 270 words in 2 minutes. Text in **bold** is what you do on screen. Text in quotes is what you say.

## Before you start (not part of the 2 minutes)

- Server running: `python server.py`, open http://localhost:8000 in a clean window, full screen.
- Run the data-center example once beforehand so the cache is warm.
- Paste the LLM key in the ⚙ icon **before** recording, then close the popup. Never show the key on screen.
- Backup plan: if the LLM fails, the app falls back to extracts from the abstracts. Say "without a key, it shows extracts of the sources" and keep going.
- Open the Memory tab once, so the past investigation is already there.

## Script

**0:00 – 0:15 · The problem** (landing page visible)

"Researchers mostly read inside their own field. Search engines return what looks like your question, so useful ideas from a neighbouring field stay invisible. BridgeFinder looks for the hidden paths between fields, and answers your question with sources."

**0:15 – 0:30 · One question** (click the example *How can waste heat from data centers be reused?*)

"I ask one question. Five agents start working, and they coordinate through a Relate graph, not through chat messages."

**0:30 – 1:00 · The agents and the graph** (agents turn green one by one, bridges appear, graph builds)

"The planner finds the field of the question and three neighbouring fields. The researcher loads real articles from OpenAlex into Relate. The graph analyst runs a Cypher shortest-path query to find bridges: chains of citations, authors and institutions that link our topic to other fields, with no direct citation between the two ends. The critic checks that every chain is complete."

**1:00 – 1:25 · One bridge** (click a bridge, then focus view)

"Here is one bridge. It starts from a paper on data-center waste heat in district heating. Through two intermediate papers it reaches a paper on power generation from slaughterhouse waste, in environmental engineering. No paper cites the other directly. It is a lead to investigate, not a conclusion."

**1:25 – 1:50 · The answer** (open the *Réponse* tab, scroll to the sources)

"Then the answer. The agent reads the abstracts of the articles in the best bridges, and a language model writes a short answer using only that material. Every idea cites a bridge, an invalid citation is rejected, and the articles behind each cited bridge are listed with links, so you can verify each claim. Judges can paste their own Anthropic or OpenAI key here. Without a key, the app shows extracts of the sources."

**1:50 – 2:00 · Memory and close** (open the Memory tab, click the investigation)

"Everything is stored in the graph: the bridges, the agents' tasks and the answer. I can reopen this investigation without rerunning anything. That is BridgeFinder: graph-powered agents that find the connections, and show their evidence."

## If you are asked

- **Where is the AI?** The reasoning is in the graph and the Cypher queries. The LLM, optional and with the judge's own key, only writes the final answer from the sources.
- **Can the LLM make things up?** The prompt limits it to the bridges and abstracts, at temperature 0, with validated citations and visible sources. In one test it added two details that were not in the sources. That is why the sources are shown: this reduces the risk, it does not remove it.
- **Why a graph and not vector search?** A bridge is a path between two fields. That is a structure, which text similarity does not represent.
- **What is not done yet?** The planner is statistics-based, not LLM-driven, so neighbouring fields can be fairly close. New investigations do not yet reuse old ones automatically. The mobile layout is not verified.

## Timing tips

- If you run long, cut the second half of the 0:30 – 1:00 paragraph after "Cypher shortest-path query".
- Do not wait for the agents in silence: talk while they turn green.
- Keep the video under 2 minutes; the portal warns that longer videos may lose points.
