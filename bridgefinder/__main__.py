"""python -m bridgefinder "domaine A" "domaine B" [--n 25] [--refresh]"""
import argparse
from . import openalex
from .db import Graph
from .load import load
from .bridges import find_bridges, describe
from .synthesis import synthesize


def main():
    p = argparse.ArgumentParser(description="Trouve des ponts entre deux domaines (OpenAlex + Relate)")
    p.add_argument("domain_a"); p.add_argument("domain_b")
    p.add_argument("--n", type=int, default=25); p.add_argument("--refresh", action="store_true")
    p.add_argument("--db", default=":memory:", help="fichier Relate (défaut : mémoire)")
    a = p.parse_args()
    wa = openalex.fetch(a.domain_a, a.n, refresh=a.refresh)
    wb = openalex.fetch(a.domain_b, a.n, refresh=a.refresh)
    print(f"{len(wa)} articles pour A, {len(wb)} pour B")
    g = Graph(a.db); load(g, wa, wb)
    for k, label in [("Work", "articles+références"), ("Author", "auteurs"), ("Institution", "institutions"), ("Topic", "thèmes")]:
        print(f"  {label}: {g.run(f'MATCH (n:{k}) RETURN count(n) AS n')[0]['n']}")
    bridges = find_bridges(g, resolve_titles=openalex.fetch_titles)
    print(f"\n{len(bridges)} pont(s) trouvé(s)\n")
    syn = synthesize(a.domain_a, a.domain_b, bridges)
    print(f"--- Synthèse ({syn['mode']}) ---\n{syn['text']}\n{syn.get('note', '')}\n--- Ponts ---\n")
    g.close()
    for b in bridges:
        print(("OK " if b["verified"] else "?? "), f"{b['hops']} sauts :", describe(b), "\n")


if __name__ == "__main__":
    main()
