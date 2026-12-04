import json

import pytest

from job_agent.gemini_matcher import (
    GeminiAPIError,
    GeminiServiceUnavailableError,
    _convert_assessment,
    anonymised_profile_for_model,
    assess_batch,
)
from job_agent.models import Job

PROFILE = {
    "headline": "Technology Operations and Program Delivery",
    "summary": "Operations professional at a large global technology company.",
    "experience_evidence": [
        {"area": "Automation", "evidence": "Saved 500+ operational hours per week."},
    ],
    "strengths": ["Workflow redesign", "Program management"],
    "achievements": ["500+ hours saved per week"],
    "languages": ["Hebrew (native)", "English (C2)"],
    "role_tracks": [],
}


def assessment_payload(job_id="job_0001", mandatory_status="STRONG MATCH"):
    return {
        "assessments": [{
            "job_id": job_id,
            "score": 91,
            "recommendation": "Apply",
            "summary": "Strong evidence of process transformation and cross-functional delivery.",
            "strengths": ["Workflow redesign and automation"],
            "gaps": ["Formal financial forecasting is not evidenced"],
            "requirement_analysis": [
                {
                    "requirement": "Experience improving operational processes",
                    "category": "responsibility",
                    "status": "STRONG MATCH",
                    "profile_evidence": "Mapped and redesigned operational workflows.",
                    "assessment": "Directly relevant experience.",
                },
                {
                    "requirement": "Financial forecasting experience",
                    "category": "mandatory",
                    "status": mandatory_status,
                    "profile_evidence": "No evidence in supplied profile",
                    "assessment": "The profile does not evidence this requirement.",
                },
            ],
            "sub_scores": {
                "experience_evidence": 95,
                "responsibilities_fit": 92,
                "mandatory_requirements": 85,
                "preferred_requirements": 80,
                "seniority_fit": 90,
                "location_fit": 100,
                "language_fit": 100,
            },
            "salary_observation": "Salary not disclosed.",
        }]
    }


class FakeResponse:
    status_code = 200
    headers = {}

    def __init__(self, payload):
        self.payload = payload
        self.text = ""

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(self.payload)}]}}]}


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload)


def sample_job():
    return Job(
        source="Test", source_id="1", company="Public Employer", title="Business Operations Manager",
        location="Barcelona, Spain", description="Improve processes. Experience in stakeholder management.",
        url="https://example.com/role/1",
    )


def test_anonymised_profile_contains_professional_evidence_only():
    profile = dict(PROFILE)
    profile["name"] = "Private Person"
    profile["email"] = "private@example.com"
    safe = anonymised_profile_for_model(profile)
    flattened = json.dumps(safe)
    assert "Private Person" not in flattened
    assert "private@example.com" not in flattened
    assert "500+ operational hours" in flattened


def test_batch_call_returns_job_specific_requirement_analysis():
    job = sample_job()
    fake = FakeSession(assessment_payload(mandatory_status="STRONG MATCH"))
    result = assess_batch([("job_0001", job, "Business Operations", "Spain based")], PROFILE, api_key="test-key", session=fake)
    assert result["job_0001"].score == 91
    assert result["job_0001"].track == "Business Operations"
    assert len(result["job_0001"].requirement_analysis) == 2
    assert fake.calls[0][1]["headers"]["x-goog-api-key"] == "test-key"


def test_mandatory_gap_caps_score_and_recommends_skip():
    raw = assessment_payload(mandatory_status="GAP")["assessments"][0]
    result = _convert_assessment(raw, "Business Operations", "Spain role")
    assert result.score == 54
    assert result.recommendation == "Skip"
    assert any("Mandatory requirement" in gap for gap in result.gaps)


def test_gemini_response_missing_requirement_analysis_is_rejected():
    raw = assessment_payload()["assessments"][0]
    raw["requirement_analysis"] = []
    with pytest.raises(GeminiAPIError):
        _convert_assessment(raw, "Business Operations", "Spain role")


def test_batch_requires_api_key():
    with pytest.raises(GeminiAPIError, match="GEMINI_API_KEY"):
        assess_batch([("job_0001", sample_job(), "Business Operations", "Spain")], PROFILE, api_key="")


def test_digest_shows_requirement_table_and_evidence():
    from job_agent.notifier import render_digest

    jobs = [{
        "title": "Business Operations Manager",
        "company": "Example Tech",
        "url": "https://example.com/jobs/123",
        "location": "Barcelona, Spain",
        "track": "Business Operations",
        "score": 88,
        "summary": "Strong process transformation fit.",
        "location_note": "Barcelona-based role.",
        "recommended_cv": "Business Operations",
        "strengths_json": '["Workflow redesign"]',
        "gaps_json": '["Financial forecasting not evidenced"]',
        "requirement_analysis_json": json.dumps([{
            "requirement": "Three years of process improvement",
            "category": "mandatory",
            "status": "STRONG MATCH",
            "profile_evidence": "Mapped and redesigned 50+ operational job types.",
            "assessment": "Directly relevant operations transformation experience.",
        }]),
        "sub_scores_json": json.dumps({"experience_evidence": 90, "mandatory_requirements": 80}),
        "recommendation": "Apply",
        "match_method": "Gemini free-tier requirement-by-requirement assessment",
        "salary_observation": "Salary not disclosed.",
        "salary_min": None,
        "salary_max": None,
        "salary_currency": "EUR",
        "posted_at": "2026-11-04T08:00:00Z",
    }]
    _, body = render_digest(jobs)
    assert "Requirement-by-requirement comparison" in body
    assert "Three years of process improvement" in body
    assert "Mapped and redesigned 50+ operational job types" in body
    assert "Gemini free-tier" in body


class StatusResponse:
    def __init__(self, status_code, payload=None, text="temporary overload"):
        self.status_code = status_code
        self.payload = payload or {}
        self.text = text
        self.headers = {}

    def json(self):
        if self.status_code == 200:
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(self.payload)}]}}]}
        return {"error": {"code": self.status_code, "message": self.text}}


class FallbackSession:
    def __init__(self):
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(url)
        if "/gemini-3.5-flash-lite:" in url:
            return StatusResponse(503)
        return StatusResponse(200, assessment_payload(mandatory_status="STRONG MATCH"))


def test_primary_503_falls_back_to_second_free_tier_model(monkeypatch):
    from job_agent.gemini_matcher import time as gemini_time

    monkeypatch.setattr(gemini_time, "sleep", lambda _seconds: None)
    session = FallbackSession()
    result = assess_batch(
        [("job_0001", sample_job(), "Business Operations", "Spain role")],
        PROFILE,
        api_key="test-key",
        session=session,
    )
    assert result["job_0001"].score == 91
    assert len([url for url in session.calls if "gemini-3.5-flash-lite" in url]) == 4
    assert any("gemini-3.8-flash" in url for url in session.calls)


def test_location_uncertain_assessment_is_capped_and_not_apply():
    raw = assessment_payload(mandatory_status="STRONG MATCH")["assessments"][0]
    result = _convert_assessment(
        raw,
        "Business Operations",
        "NEEDS_EMPLOYER_CONFIRMATION: Remote role; confirm Spain eligibility.",
    )
    assert result.sub_scores["location_fit"] <= 2
    assert result.score <= 84
    assert result.recommendation == "Consider"
    assert any("Spain employment eligibility is unconfirmed" in gap for gap in result.gaps)


def test_digest_separates_confirmed_and_unconfirmed_spain_roles():
    from job_agent.notifier import render_digest

    base = {
        "company": "Example Tech", "url": "https://example.com/job", "score": 80,
        "track": "Business Operations", "summary": "Strong operational match.",
        "recommendation": "Consider", "requirement_analysis_json": "[]",
        "strengths_json": "[]", "gaps_json": "[]", "sub_scores_json": "{}",
        "salary_min": None, "salary_max": None, "salary_currency": "EUR",
    }
    confirmed = {**base, "title": "Operations Specialist", "location": "Barcelona, Spain", "location_note": "Barcelona-based role."}
    unclear = {**base, "title": "Program Manager", "location": "Remote - Europe", "location_note": "NEEDS_EMPLOYER_CONFIRMATION: Remote posting; Spain eligibility unclear."}
    _, body = render_digest([confirmed, unclear])
    assert "Spain work eligibility confirmed" in body
    assert "Remote roles — Spain eligibility must be confirmed with the employer" in body



def test_weighted_point_scores_are_added_once_like_real_tracker_rows():
    raw = assessment_payload(mandatory_status="STRONG MATCH")["assessments"][0]
    raw["recommendation"] = "Consider"
    raw["sub_scores"] = {
        "experience_evidence": 20,
        "responsibilities_fit": 21,
        "mandatory_requirements": 18,
        "preferred_requirements": 8,
        "seniority_fit": 8,
        "location_fit": 5,
        "language_fit": 2,
    }
    result = _convert_assessment(raw, "Business Operations", "Barcelona-based role.")
    assert result.score == 82
    assert result.recommendation == "Consider"
    assert result.sub_scores == raw["sub_scores"]


def test_low_score_cannot_keep_consider_recommendation():
    raw = assessment_payload(mandatory_status="STRONG MATCH")["assessments"][0]
    raw["recommendation"] = "Consider"
    raw["sub_scores"] = {
        "experience_evidence": 4,
        "responsibilities_fit": 4,
        "mandatory_requirements": 3,
        "preferred_requirements": 2,
        "seniority_fit": 2,
        "location_fit": 1,
        "language_fit": 1,
    }
    result = _convert_assessment(raw, "Business Operations", "Barcelona-based role.")
    assert result.score == 17
    assert result.recommendation == "Skip"


def test_score_under_85_cannot_be_labelled_apply():
    raw = assessment_payload(mandatory_status="STRONG MATCH")["assessments"][0]
    raw["recommendation"] = "Apply"
    raw["sub_scores"] = {
        "experience_evidence": 20,
        "responsibilities_fit": 21,
        "mandatory_requirements": 18,
        "preferred_requirements": 8,
        "seniority_fit": 8,
        "location_fit": 5,
        "language_fit": 2,
    }
    result = _convert_assessment(raw, "Business Operations", "Barcelona-based role.")
    assert result.score == 82
    assert result.recommendation == "Consider"
