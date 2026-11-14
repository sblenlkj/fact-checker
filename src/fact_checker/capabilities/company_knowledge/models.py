"""Typed results for the synthetic company knowledge service."""

from typing import Literal

from pydantic import BaseModel

CompanyTopic = Literal["overview", "leadership", "products"]


class CompanyInfo(BaseModel):
    topic: CompanyTopic
    content: str
