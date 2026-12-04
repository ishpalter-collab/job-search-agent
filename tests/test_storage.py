import os

from job_agent.models import Assessment, Job
from job_agent.storage import connect, get_jobs_by_keys, upsert_job


def test_storage_persists_requirement_analysis_and_match_method(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "jobs.sqlite3"))
    # storage captures DATABASE_PATH on import; patch the module constant for this test.
    import job_agent.storage as storage
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "jobs.sqlite3"))
    monkeypatch.setattr(storage, "TRACKER_PATH", tmp_path / "tracker.csv")

    conn = connect()
    job = Job("Test", "1", "Example", "Business Operations Specialist", "Barcelona, Spain", "Improve processes", "https://example.com/1")
    assessment = Assessment(
        score=86,
        track="Business Operations",
        summary="Direct match to process redesign responsibilities.",
        strengths=["Workflow transformation"],
        gaps=["Forecasting not evidenced"],
        recommended_cv="Business Operations",
        location_note="Barcelona-based role.",
        sub_scores={"experience_evidence": 90},
        requirement_analysis=[{"requirement": "Process redesign", "category": "responsibility", "status": "STRONG MATCH", "profile_evidence": "Workflow redesign", "assessment": "Direct match"}],
        recommendation="Apply",
        match_method="Gemini free-tier requirement-by-requirement assessment",
        salary_observation="Not disclosed",
    )
    key, inserted = upsert_job(conn, job, assessment)
    row = conn.execute("SELECT * FROM jobs WHERE job_key=?", (key,)).fetchone()
    assert inserted is True
    assert row["recommendation"] == "Apply"
    assert "Process redesign" in row["requirement_analysis_json"]
    assert row["match_method"].startswith("Gemini")
    conn.close()


def test_daily_digest_query_only_returns_jobs_assessed_this_run(tmp_path, monkeypatch):
    import job_agent.storage as storage
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "jobs.sqlite3"))
    monkeypatch.setattr(storage, "TRACKER_PATH", tmp_path / "tracker.csv")
    conn = connect()

    assessment = Assessment(
        score=88, track="Business Operations", summary="Good match.",
        strengths=["Process improvement"], gaps=[], recommended_cv="Business Operations",
        location_note="Barcelona-based role.", sub_scores={"experience_evidence": 90},
        requirement_analysis=[{"requirement": "Process improvement", "category": "responsibility", "status": "STRONG MATCH", "profile_evidence": "Workflow redesign", "assessment": "Direct evidence"}],
    )
    old_job = Job("Test", "old", "Old Co", "Operations Specialist", "Barcelona, Spain", "Improve processes", "https://example.com/old")
    new_job = Job("Test", "new", "New Co", "Operations Specialist", "Barcelona, Spain", "Improve processes", "https://example.com/new")
    old_key, _ = upsert_job(conn, old_job, assessment)
    new_key, _ = upsert_job(conn, new_job, assessment)

    rows = get_jobs_by_keys(conn, [new_key], min_score=70, limit=10)
    assert [row["company"] for row in rows] == ["New Co"]
    assert old_key not in [row["job_key"] for row in rows]
    conn.close()
