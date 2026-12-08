"""Schéma MVP AgoraGraph : 4 labels, 5 relations (cf. doc de scope)."""
from typing import Literal
from pydantic import BaseModel, Field


class Actor(BaseModel):
    name: str
    role: str = ""

class Organization(BaseModel):
    name: str
    sector: str = ""
    type: str = ""  # entreprise, think tank, média, institution...

class Claim(BaseModel):
    id: str = Field(description="identifiant court unique dans le document, ex: c1")
    statement: str
    topic: str = ""
    sentiment: Literal["pro", "contra", "neutral"] = "neutral"

class Affiliation(BaseModel):
    actor: str
    organization: str

class Funding(BaseModel):
    funder: str
    funded: str

class Support(BaseModel):
    actor: str
    claim_id: str

class Contradiction(BaseModel):
    claim_id_a: str
    claim_id_b: str

class Extraction(BaseModel):
    """Sortie structurée du LLM pour un chunk."""
    actors: list[Actor] = []
    organizations: list[Organization] = []
    claims: list[Claim] = []
    affiliations: list[Affiliation] = []
    funding: list[Funding] = []
    supports: list[Support] = []
    contradictions: list[Contradiction] = []
