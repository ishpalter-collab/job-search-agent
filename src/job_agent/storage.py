from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import Assessment, Job
from .sources import canonical_url

LOG = logging.getLogger(__name__)
DB_PATH = os.getenv("DATABASE_PATH", "data/job_history.sqlite3")
TRACKER_PATH = Path("data/tracker.csv")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _key(job: Job) -> str:
    canonical = canonical_url(job.url)
    raw = canonical or f"{job.source}|{job.source_id}|{job.company}|{job.title}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def connect() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            job_key TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            source_id TEXT,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            location TEXT,
            description TEXT,
            url TEXT NOT NULL,
            posted_at TEXT,
            salary_min REAL,
            salary_max REAL,
            salary_currency TEXT,
            remote INTEGER,
            tags_json TEXT,
            employment_type TEXT,
            score INTEGER,
            track TEXT,
            summary TEXT,
            strengths_json TEXT,
            gaps_json TEXT,
            recommended_cv TEXT,
            location_note TEXT,
            sub_scores_json TEXT,
            requirement_analysis_json TEXT NOT NULL DEFAULT '[]',
            recommendation TEXT NOT NULL DEFAULT 'Consider',
            match_method TEXT NOT NULL DEFAULT 'unknown',
            salary_observation TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'New',
            notes TEXT DEFAULT '',
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            emailed_at TEXT,
            notified_at TEXT
        )
    """)

    # Add fields to databases created by previous versions. This migration is safe to re-run.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    migrations = {
        "notified_at": "TEXT",
        "requirement_analysis_json": "TEXT NOT NULL DEFAULT '[]'",
        "recommendation": "TEXT NOT NULL DEFAULT 'Consider'",
        "match_method": "TEXT NOT NULL DEFAULT 'unknown'",
        "salary_observation": "TEXT DEFAULT ''",
    }
    for name, sql_type in migrations.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")
    conn.commit()
    return conn


def import_tracker_statuses(conn: sqlite3.Connection) -> None:
    if not TRACKER_PATH.exists():
        return
    try:
        with TRACKER_PATH.open("r", newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                key = row.get("job_key")
                status = (row.get("status") or "New").strip()
                notes = (row.get("notes") or "").strip()
                if key and status in {"New", "Shortlisted", "Applied", "Interview", "Rejected", "Not interested"}:
                    conn.execute("UPDATE jobs SET status=?, notes=? WHERE job_key=?", (status, notes, key))
        conn.commit()
    except (OSError, csv.Error) as exc:
        LOG.warning("Could not import tracker.csv status changes: %s", exc)


def upsert_job(conn: sqlite3.Connection, job: Job, assessment: Assessment) -> tuple[str, bool]:
    key = _key(job)
    now = _now()
    exists = conn.execute("SELECT 1 FROM jobs WHERE job_key=?", (key,)).fetchone() is not None
    data = (
        key, job.source, job.source_id, job.company, job.title, job.location,
        job.description[:15000], canonical_url(job.url) or job.url, job.posted_at,
        job.salary_min, job.salary_max, job.salary_currency,
        None if job.remote is None else int(job.remote), json.dumps(job.tags), job.employment_type,
        assessment.score, assessment.track, assessment.summary,
        json.dumps(assessment.strengths), json.dumps(assessment.gaps), assessment.recommended_cv,
        assessment.location_note, json.dumps(assessment.sub_scores),
        json.dumps(assessment.requirement_analysis, ensure_ascii=False), assessment.recommendation,
        assessment.match_method, assessment.salary_observation, now, now,
    )
    if exists:
        conn.execute("""UPDATE jobs SET source=?, source_id=?, company=?, title=?, location=?, description=?, url=?,
            posted_at=?, salary_min=?, salary_max=?, salary_currency=?, remote=?, tags_json=?, employment_type=?,
            score=?, track=?, summary=?, strengths_json=?, gaps_json=?, recommended_cv=?, location_note=?,
            sub_scores_json=?, requirement_analysis_json=?, recommendation=?, match_method=?, salary_observation=?,
            last_seen=? WHERE job_key=?""", data[1:27] + (now, key))
    else:
        conn.execute("""INSERT INTO jobs (
            job_key, source, source_id, company, title, location, description, url, posted_at,
            salary_min, salary_max, salary_currency, remote, tags_json, employment_type,
            score, track, summary, strengths_json, gaps_json, recommended_cv, location_note,
            sub_scores_json, requirement_analysis_json, recommendation, match_method, salary_observation,
            first_seen, last_seen
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", data)
    conn.commit()
    return key, not exists


def get_jobs_by_keys(
    conn: sqlite3.Connection,
    job_keys: list[str],
    min_score: int,
    limit: int,
    recent_hours: int = 48,
) -> list[dict[str, Any]]:
    """Return only jobs assessed in the current run and not previously notified."""
    unique_keys = list(dict.fromkeys(key for key in job_keys if key))
    if not unique_keys:
        return []
    placeholders = ",".join("?" for _ in unique_keys)
    params: list[Any] = [*unique_keys, int(min_score), f"-{int(recent_hours)} hours", int(limit)]
    rows = conn.execute(
        f"""SELECT * FROM jobs
        WHERE job_key IN ({placeholders})
          AND notified_at IS NULL
          AND score >= ?
          AND status NOT IN ('Rejected','Not interested')
        ORDER BY CASE WHEN posted_at IS NOT NULL AND datetime(posted_at) >= datetime('now', ?) THEN 0 ELSE 1 END,
                 score DESC, COALESCE(posted_at, first_seen) DESC
        LIMIT ?""",
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def get_unnotified(conn: sqlite3.Connection, min_score: int, limit: int, recent_hours: int = 48) -> list[dict[str, Any]]:
    rows = conn.execute("""SELECT * FROM jobs
        WHERE notified_at IS NULL AND score >= ? AND status NOT IN ('Rejected','Not interested')
        ORDER BY CASE WHEN posted_at IS NOT NULL AND datetime(posted_at) >= datetime('now', ?) THEN 0 ELSE 1 END,
                 score DESC, COALESCE(posted_at, first_seen) DESC LIMIT ?""",
        (min_score, f"-{int(recent_hours)} hours", limit)).fetchall()
    return [dict(r) for r in rows]


def mark_notified(conn: sqlite3.Connection, job_keys: list[str]) -> None:
    if not job_keys:
        return
    now = _now()
    conn.executemany("UPDATE jobs SET notified_at=? WHERE job_key=?", [(now, key) for key in job_keys])
    conn.commit()


def export_tracker(conn: sqlite3.Connection) -> None:
    TRACKER_PATH.parent.mkdir(parents=True, exist_ok=True)
    rows = conn.execute("""SELECT job_key, first_seen, posted_at, score, track, company, title, location,
        salary_min, salary_max, salary_currency, recommended_cv, status, notes, url, source, recommendation,
        match_method FROM jobs ORDER BY score DESC, first_seen DESC""").fetchall()
    with TRACKER_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "job_key", "first_seen", "posted_at", "score", "track", "company", "title", "location",
            "salary_min", "salary_max", "salary_currency", "recommended_cv", "status", "notes", "url", "source",
            "recommendation", "match_method",
        ])
        for row in rows:
            writer.writerow(list(row))
