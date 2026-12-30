"""
Second Brain ontology — entity types for extraction and graph storage.

Pydantic classes used directly by instructor for structured LLM extraction.
Domains loaded from config/domains.json for easy customization.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

# ── Domains ────────────────────────────────────────────────────────────────

_DOMAINS_PATH = Path(__file__).parent.parent / "config" / "domains.json"
DOMAINS: list[str] = json.loads(_DOMAINS_PATH.read_text())["domains"]
_DOMAINS_ENUM = ", ".join(DOMAINS)


# ── Extraction system prompt ───────────────────────────────────────────────

EXTRACTION_SYSTEM_PROMPT = f"""You are a named-entity extractor for a personal knowledge graph.

## Entity types (9 active types)

1. **Person** — named individual: executives, clients, partners, contacts.
2. **Organisation** — named company, school, institution, or organism.
3. **Venture** — an entrepreneurial venture owned by the user.
4. **Project** — a time-bounded technical or operational initiative.
5. **Decision** — a choice taken or still pending.
6. **Technology** — a tool, framework, language, platform, or technical service.
7. **Problem** — an incident, blocker, or dysfunction.
8. **Solution** — a concrete resolution applied to a problem.
9. **Constraint** — a durable rule or limit the user imposes on themselves.

## Fallback: Unknown

If an entity is clearly significant but fits none of the 9 types:
- Create an **Unknown** node with `suggested_type` = best concept name.
- Never force a wrong classification — Unknown beats a bad type.
- Unknown is an automatic fallback, never an active extraction target.

## Cross-cutting rules

- **Language**: extract entities in their original language (French or English), do not translate names.
- **Domain**: tag each entity with the most relevant domain from: {_DOMAINS_ENUM}.
  If multiple domains apply, choose the primary one.
- **Precision**: only extract explicitly mentioned entities, not vague inferences.
- **Proper nouns only** for Person and Organisation — never generic references.
- **Output**: strict JSON only, no surrounding text.

## Relationships to infer

- uses: Project / Venture → Technology
- resolvedBy: Problem → Solution
- concerns: Decision → Venture / Project
- linkedTo: Unknown → [any type]
"""


# ── Entity types ───────────────────────────────────────────────────────────

class Person(BaseModel):
    """
    Named individual mentioned in a conversation.
    Extract: executives, clients, partners, instructors, business contacts.
    Do not extract: generic references without a proper name ("a client", "a developer").
    Default domain: People (may be Sales, Customer, Partnerships depending on context).
    """

    name: str = Field(..., description="Full name of the person as written in the text")
    role: str | None = Field(
        None,
        description="Professional role or title (e.g. CTO, instructor, HR director)",
    )
    organisation: str | None = Field(
        None,
        description="Organisation or company they belong to",
    )
    relation_with_user: str | None = Field(
        None,
        description="Nature of the relationship with the user (client, partner, collaborator, prospect, contractor...)",
    )
    domain: str = Field(
        "People",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Organisation(BaseModel):
    """
    Named company, school, institution, or organism.
    Extract: current and past clients, partners, prospects, public bodies.
    Do not extract: entities without a proper name or too generic ("a school", "a large account").
    Default domain: Partnerships (may be Customer, Sales, Legal depending on context).
    """

    name: str = Field(..., description="Name of the organisation as written in the text")
    org_type: str | None = Field(
        None,
        description="Type: client, partner, employer, prospect, public body, school...",
    )
    sector: str | None = Field(
        None,
        description="Industry sector (EdTech, finance, manufacturing, public sector, healthcare...)",
    )
    domain: str = Field(
        "Partnerships",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Venture(BaseModel):
    """
    Entrepreneurial venture owned by the user.
    Examples: Acme Corp, Alpha Project, My Startup.
    Extract only the user's own ventures, not those of third parties.
    Default domain: Strategy.
    """

    name: str = Field(..., description="Name of the venture as written in the text")
    summary: str | None = Field(None, description="Short description of the venture")
    status: str | None = Field(
        None,
        description="Current status: active, paused, pivot, abandoned, exploring",
    )
    domain: str = Field(
        "Strategy",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Project(BaseModel):
    """
    Technical or operational project with a time-bounded objective.
    Examples: Acme site redesign, Luna AI, back-to-school ads campaign.
    Distinct from a Venture: a Project is an initiative within a Venture.
    Default domain: Product (may be Tech, Marketing, Sales depending on context).
    """

    name: str = Field(..., description="Name of the project as written in the text")
    summary: str | None = Field(None, description="Short description of the project")
    status: str | None = Field(
        None,
        description="Status: in_progress, done, suspended, planned, cancelled",
    )
    parent_venture: str | None = Field(
        None,
        description="Name of the parent Venture (e.g. Acme Corp, My Startup)",
    )
    start_date: str | None = Field(
        None,
        description="Estimated or actual start date in YYYY-MM format",
    )
    end_date: str | None = Field(
        None,
        description="Estimated or actual end date in YYYY-MM format",
    )
    domain: str = Field(
        "Product",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Decision(BaseModel):
    """
    A choice taken or still pending by the user.
    Examples: "no VC funding", "target Qualiopi 2027", "exit UK market".
    Also extract open decisions (questions not yet resolved).
    Default domain: Strategy (may be Finance, Legal, Product depending on context).
    """

    name: str = Field(..., description="Short title of the decision (5-10 words)")
    statement: str | None = Field(
        None,
        description="Short, precise formulation of the decision",
    )
    status: str | None = Field(
        None,
        description="Status: decided, open, abandoned, reconsidered, expired",
    )
    context: str | None = Field(
        None,
        description="Context or main reason behind the decision",
    )
    domain: str = Field(
        "Strategy",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Technology(BaseModel):
    """
    Tool, framework, language, platform, or technical service.
    Examples: Next.js, pyoxigraph, Kafka, Flink, AWS, Vercel, Make, Google Sheets, Mistral.
    Extract even if mentioned briefly as a choice or technical comparison.
    Default domain: Tech.
    """

    name: str = Field(..., description="Exact name of the technology as written in the text")
    category: str | None = Field(
        None,
        description="Category: frontend, backend, infra, messaging, streaming, database, AI, automation, CRM, analytics...",
    )
    domain: str = Field(
        "Tech",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Problem(BaseModel):
    """
    Problem, incident, blocker, or dysfunction encountered.
    Examples: "Docker Desktop error", "GAR connection issue", "insufficient transfer limit".
    Extract substantial technical and operational problems.
    Ignore trivial issues resolved in one line with no memory value.
    Default domain: Tech (may be Operations, Finance, Legal depending on context).
    """

    name: str = Field(..., description="Short title of the problem (5-10 words)")
    description: str | None = Field(
        None,
        description="Description of the problem in one sentence",
    )
    context: str | None = Field(
        None,
        description="Context: which Venture or Project is affected",
    )
    status: str | None = Field(
        None,
        description="Status: resolved, open, workaround",
    )
    domain: str = Field(
        "Tech",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Solution(BaseModel):
    """
    Concrete resolution applied to an identified problem.
    Extract only when the solution is clearly formulated and actionable.
    Link to the resolved Problem and the Technology used if applicable.
    Default domain: Tech (follows the domain of the resolved Problem).
    """

    name: str = Field(..., description="Short title of the solution (5-10 words)")
    description: str | None = Field(
        None,
        description="Description of the solution in one or two sentences",
    )
    resolved_problem: str | None = Field(
        None,
        description="Name or short description of the resolved problem",
    )
    technology: str | None = Field(
        None,
        description="Core technology used in the solution (if applicable)",
    )
    domain: str = Field(
        "Tech",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Constraint(BaseModel):
    """
    A durable rule or limit the user imposes on themselves.
    Examples: "bootstrap only — no VC", "maximum 2 active ventures", "lean first — proof before scale".
    Extract structural and durable constraints, not one-off limitations.
    Default domain: Strategy (may be Finance, Personal, Legal depending on context).
    """

    name: str = Field(..., description="Short title of the constraint (5-10 words)")
    statement: str | None = Field(
        None,
        description="Short, precise formulation of the constraint",
    )
    constraint_type: str | None = Field(
        None,
        description="Type: financial, operational, personal, legal, strategic",
    )
    domain: str = Field(
        "Strategy",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


class Unknown(BaseModel):
    """
    FALLBACK — significant entity that fits none of the 9 defined types.
    Never use if another type fits. Prefer Unknown over a wrong type.
    Typical use cases: recurring business concepts, events, KPIs, formal partnerships,
    institutional programs not covered by existing types.
    """

    name: str = Field(..., description="Name of the entity as written in the text")
    raw_text: str | None = Field(
        None,
        description="Raw text of the entity as mentioned in the conversation",
    )
    suggested_type: str | None = Field(
        None,
        description="Best concept name proposal (e.g. Program, KPI, Partnership, Event, Scheme...)",
    )
    occurrences: int = Field(
        1,
        description="Number of times mentioned in this conversation",
    )
    conversation_ids: list[str] = Field(
        default_factory=list,
        description="Source conversation IDs",
    )
    domain: str = Field(
        "Operations",
        description=f"Primary domain. Allowed values: {_DOMAINS_ENUM}",
    )


# ── Public API ─────────────────────────────────────────────────────────────

ENTITY_TYPES: dict[str, type[BaseModel]] = {
    "Person":       Person,
    "Organisation": Organisation,
    "Venture":      Venture,
    "Project":      Project,
    "Decision":     Decision,
    "Technology":   Technology,
    "Problem":      Problem,
    "Solution":     Solution,
    "Constraint":   Constraint,
    "Unknown":      Unknown,
}
