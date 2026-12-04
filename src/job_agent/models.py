from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Job:
    source: str
    source_id: str
    company: str
    title: str
    location: str
    description: str
    url: str
    posted_at: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    remote: bool | None = None
    tags: list[str] = field(default_factory=list)
    employment_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Assessment:
    score: int
    track: str
    summary: str
    strengths: list[str]
    gaps: list[str]
    recommended_cv: str
    location_note: str
    sub_scores: dict[str, int]
    requirement_analysis: list[dict[str, str]] = field(default_factory=list)
    recommendation: str = "Consider"
    match_method: str = "Gemini free-tier requirement-by-requirement assessment"
    salary_observation: str = ""
    work_location_eligible: bool = False
    work_location_evidence: str = ""
    work_location_status: str = "UNCLEAR"  # CONFIRMED, UNCLEAR, or INELIGIBLE

    def __post_init__(self) -> None:
        # Preserve compatibility with older call sites that set the boolean only.
        if self.work_location_eligible and self.work_location_status == "UNCLEAR":
            self.work_location_status = "CONFIRMED"
        if self.work_location_status not in {"CONFIRMED", "UNCLEAR", "INELIGIBLE"}:
            self.work_location_status = "UNCLEAR"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
