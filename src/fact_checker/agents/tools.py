"""Reusable, optional intermediate-note tool for LangChain agents.

This records only the text explicitly supplied by the model. It is not
persistent memory, reasoning visibility, or a request to reveal hidden thought.
"""

from langchain.tools import tool


@tool
def think(note: str) -> str:
    """Record a brief intermediate working note before continuing the task."""
    return note
