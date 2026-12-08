"""python -m bridgefinder "ta question" — enquête en ligne de commande (mémoire dans data/bridgefinder.relate)."""
import argparse

from .bridges import describe
from .db import Graph
from .investigate import investigate


def main():
    p = argparse.ArgumentParser(description="Pose une question, BridgeFinder cherche des ponts vers d'autres domaines")
    p.add_argument("question")
    p.add_argument("--db", default=":memory:", help="fichier Relate (défaut : mémoire jetable)")
    a = p.parse_args()
    g = Graph(a.db)
    try:
        for ev in investigate(a.question, g):
            if ev["type"] == "step" and ev["status"] == "done":
                print(f"[{ev['agent']}] {ev['msg']}")
            elif ev["type"] == "bridge":
                print(f"\n  {'✓' if ev['verified'] else '?'} {ev['domain']} · {ev['hops']} sauts · +{ev['xp']} XP\n    {describe(ev)}")
            elif ev["type"] == "summary":
                print(f"\n--- Synthèse ({ev['mode']}) ---\n{ev['text']}\n")
            elif ev["type"] == "error":
                print("Erreur :", ev["msg"])
    finally:
        g.close()


if __name__ == "__main__":
    main()
