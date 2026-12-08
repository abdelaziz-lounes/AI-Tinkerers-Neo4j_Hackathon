"""Texte -> Extraction (Pydantic) via LLM en sortie structurée."""
import os
from .schema import Extraction

PROMPT = """Tu extrais un graphe de connaissances d'un texte.
Règles : n'extrais que ce qui est explicitement affirmé dans le texte, n'invente rien.
Normalise les noms (forme complète, sans titre). Chaque claim a un id court (c1, c2...).
Une CONTRADICTION relie deux claims qui s'opposent. Un FUNDING = financement explicite.

TEXTE :
{text}"""

def _llm():
    if os.getenv("LLM_PROVIDER", "anthropic") == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model="gpt-4o-mini", temperature=0)
    from langchain_anthropic import ChatAnthropic
    return ChatAnthropic(model="claude-sonnet-5-5", temperature=0)

def chunk(text: str, size: int = 2500, overlap: int = 200):
    i = 0
    while i < len(text):
        yield text[i : i + size]
        i += size - overlap

def extract(text: str) -> Extraction:
    structured = _llm().with_structured_output(Extraction)
    return structured.invoke(PROMPT.format(text=text))
