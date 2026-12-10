from pydantic import BaseModel, Field
from typing import Literal

class FactDraft(BaseModel):
    quote: str
    experience: str  # the entry's heading line as written (role, organization, dates)
    skills: list[str] = Field(default_factory=list)
    section: Literal['Experience','Projects','Education','Skills','Publications','Other'] = 'Experience'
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
    change: str = ''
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
