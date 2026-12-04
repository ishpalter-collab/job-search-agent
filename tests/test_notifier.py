from __future__ import annotations

import json

from job_agent.notifier import render_digest


def _job(title: str, score: int, location_note: str = "Barcelona-based role.", recommendation: str = "Consider") -> dict:
    return {
        "title": title,
        "company": "Example Tech",
        "url": f"https://example.com/{title.lower().replace(' ', '-')}",
        "location": "Barcelona, Spain" if not location_note.startswith("NEEDS_") else "Remote - Europe",
        "track": "Business Operations",
        "score": score,
        "summary": "The role aligns with workflow redesign and cross-functional operational delivery.",
        "location_note": location_note,
        "recommended_cv": "Business Operations",
        "strengths_json": json.dumps(["Workflow redesign", "Cross-functional project delivery"]),
        "gaps_json": json.dumps(["Direct financial forecasting is not evidenced"]),
        "requirement_analysis_json": json.dumps([{
            "requirement": "Experience improving operational processes",
            "category": "responsibility",
            "status": "STRONG MATCH",
            "profile_evidence": "Mapped and redesigned 50+ operational job types.",
            "assessment": "Directly relevant workflow redesign evidence.",
        }]),
        "sub_scores_json": json.dumps({"experience_evidence": 85, "responsibilities_fit": 90, "mandatory_requirements": 80}),
        "recommendation": recommendation,
        "match_method": "Gemini free-tier requirement-by-requirement assessment",
        "salary_observation": "Salary not disclosed.",
        "salary_min": None,
        "salary_max": None,
        "salary_currency": "EUR",
        "posted_at": "2026-11-06T08:00:00Z",
    }


def test_review_digest_separates_strong_potential_and_rejected():
    jobs = [_job("Operations Program Manager", 82), _job("Process Improvement Specialist", 61)]
    rejected = [_job("Backend Engineer", 18, recommendation="Skip")]
    summary = {
        "assessed": 50,
        "pre_screened": 110,
        "strong_matches": 1,
        "potential_matches": 1,
        "not_recommended": 48,
        "strong_threshold": 70,
        "review_threshold": 55,
        "new_unreported_assessments": 3,
        "published_roles": 2,
    }
    _, body = render_digest(jobs, run_summary=summary, rejected_jobs=rejected)
    assert "Gemini assessed:** 50" in body
    assert "Strong matches (70–100)" in body
    assert "Potential matches (55–69)" in body
    assert "Reviewed but not recommended" in body
    assert "Backend Engineer" in body
    assert "Requirement-by-requirement comparison" in body


def test_review_digest_shows_no_match_summary_instead_of_empty_silence():
    summary = {
        "assessed": 50,
        "pre_screened": 110,
        "strong_matches": 0,
        "potential_matches": 0,
        "not_recommended": 50,
        "strong_threshold": 70,
        "review_threshold": 55,
        "new_unreported_assessments": 5,
        "published_roles": 0,
    }
    rejected = [_job("Fullstack Engineer", 8, recommendation="Skip")]
    _, body = render_digest([], run_summary=summary, rejected_jobs=rejected)
    assert "No strong or potential matches to recommend today" in body
    assert "Gemini assessed:** 50" in body
    assert "Fullstack Engineer" in body


def test_review_digest_keeps_remote_location_uncertain_separate():
    uncertain = _job(
        "Customer Operations Manager", 66,
        location_note="NEEDS_EMPLOYER_CONFIRMATION: Remote role; Spain eligibility not stated.",
    )
    summary = {
        "assessed": 1,
        "pre_screened": 1,
        "strong_matches": 0,
        "potential_matches": 1,
        "not_recommended": 0,
        "strong_threshold": 70,
        "review_threshold": 55,
        "new_unreported_assessments": 1,
        "published_roles": 1,
    }
    _, body = render_digest([uncertain], run_summary=summary)
    assert "Remote roles — Spain eligibility must be confirmed with the employer" in body
    assert "obtain written employer confirmation before applying" in body



def test_digest_shows_weighted_subscores_with_their_true_maxima():
    job = _job("Partner Operations Manager", 82)
    job["sub_scores_json"] = json.dumps({
        "experience_evidence": 20,
        "responsibilities_fit": 21,
        "mandatory_requirements": 18,
        "preferred_requirements": 8,
        "seniority_fit": 8,
        "location_fit": 5,
        "language_fit": 2,
    })
    _, body = render_digest([job])
    assert "Experience evidence: 20/25" in body
    assert "Responsibilities: 21/25" in body
    assert "Mandatory requirements: 18/20" in body
    assert "Preferred requirements: 8/10" in body
    assert "Location: 5/5" in body
    assert "Languages: 2/5" in body
