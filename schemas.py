from pydantic import BaseModel, Field
from typing import Literal

class FactDraft(BaseModel):
    quote: str
    experience: str
    skills: list[str] = Field(default_factory=list)
class Extraction(BaseModel):
    facts: list[FactDraft]
class Fact(FactDraft):
    id: str
    origin: Literal['resume','supplement','user']
class Requirement(BaseModel):
    id: str
    text: str
    priority: Literal['required','preferred']
    status: Literal['supported','partial','missing']
    sources: list[str] = Field(default_factory=list)
    question: str = ''
class Match(BaseModel):
    requirements: list[Requirement]
class Bullet(BaseModel):
    original_id: str
    text: str
    sources: list[str]
    reason: str = ''  # one line: which job requirement the rewrite targets (shown to the user, not audited as a claim)
class Draft(BaseModel):
    bullets: list[Bullet]
class Verdict(BaseModel):
    supported: bool
    issues: list[str] = Field(default_factory=list)
class Audit(BaseModel):
    verdicts: list[Verdict]
class Clarification(BaseModel):
    experience: str
    fact: str
