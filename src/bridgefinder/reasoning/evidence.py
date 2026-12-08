"""Evidence pack: the only material synthesis may cite.

Every item gets a short reference (P1, R3, L2, B4, H1, C1, M1). The synthesizer (LLM or
deterministic) may cite only these references; output citing anything else is rejected.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EvidenceKind = Literal["paper", "repository", "explicit_link", "topic_bridge", "path", "citation", "memory", "researcher"]
PREFIX = {"paper": "P", "repository": "R", "explicit_link": "L", "topic_bridge": "B", "path": "H",
          "citation": "C", "memory": "M", "researcher": "A"}


class EvidenceItem(BaseModel):
    ref: str
    kind: EvidenceKind
    title: str
    url: str | None = None
    excerpt: str = ""
    direct: bool = Field(description="True for source records and literal references; False for graph inferences")
    keys: list[str] = Field(default_factory=list, description="graph keys of the entities involved")


class EvidencePack(BaseModel):
    items: list[EvidenceItem] = Field(default_factory=list)

    def add(self, kind: EvidenceKind, title: str, *, url: str | None = None, excerpt: str = "",
            direct: bool, keys: list[str] | None = None) -> str:
        n = sum(1 for i in self.items if i.kind == kind) + 1
        ref = f"{PREFIX[kind]}{n}"
        self.items.append(EvidenceItem(ref=ref, kind=kind, title=title, url=url, excerpt=" ".join(excerpt.split())[:500],
                                       direct=direct, keys=keys or []))
        return ref

    def refs(self) -> set[str]:
        return {i.ref for i in self.items}

    def get(self, ref: str) -> EvidenceItem | None:
        return next((i for i in self.items if i.ref == ref), None)

    def ref_for_key(self, kind: EvidenceKind, key: str) -> str | None:
        return next((i.ref for i in self.items if i.kind == kind and key in i.keys), None)

    def for_prompt(self) -> list[dict]:
        return [i.model_dump(exclude={"keys"}) for i in self.items]
