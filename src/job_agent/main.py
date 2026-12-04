from __future__ import annotations

import argparse
import logging
import os
from itertools import islice

import yaml
from dotenv import load_dotenv

from .gemini_matcher import GeminiQuotaError, assess_batch
from .matching import candidate_sort_key, is_candidate, prioritize_digest_jobs
from .models import Job
from .notifier import publish_digest
from .sources import canonical_url, fetch_all
from .storage import connect, export_tracker, get_jobs_by_keys, import_tracker_statuses, mark_notified, upsert_job

LOG = logging.getLogger("job_agent")


def load_profile(path: str = "config/profile.yaml") -> dict:
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Missing {path}. Copy config/profile.example.yaml to config/profile.yaml "
            "and fill it with your own verified, non-sensitive professional evidence before running the agent."
        )
    with open(path, "r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    profile = raw.get("profile", {})
    for key in ("role_tracks", "search_terms", "sales_preferences"):
        profile[key] = raw.get(key, {}) if key == "sales_preferences" else raw.get(key, [])
    return profile


def _chunks(items: list, size: int):
    iterator = iter(items)
    while chunk := list(islice(iterator, size)):
        yield chunk


def _candidate_jobs(raw_jobs: list[Job], profile: dict) -> list[tuple[Job, str, int, str]]:
    unique: dict[str, Job] = {}
    for job in raw_jobs:
        key = canonical_url(job.url) or f"{job.company}|{job.title}|{job.location}"
        if key and key not in unique:
            unique[key] = job

    LOG.info("Collected %d raw jobs; %d unique after URL de-duplication", len(raw_jobs), len(unique))
    candidates: list[tuple[Job, str, int, str]] = []
    for job in unique.values():
        candidate, track, points, note = is_candidate(job, profile)
        if candidate and track:
            candidates.append((job, track, points, note))

    candidates.sort(key=lambda item: candidate_sort_key(item, profile))
    LOG.info("%d jobs passed role/recency screening and preliminary location screening (including remote roles requiring Spain verification)", len(candidates))
    return candidates


def run(dry_run: bool = False, force_resend: bool = False) -> int:
    load_dotenv()
    profile = load_profile()
    conn = connect()
    import_tracker_statuses(conn)

    raw_jobs = fetch_all(profile)
    candidates = _candidate_jobs(raw_jobs, profile)

    configured_limit = int(os.getenv("MAX_CANDIDATES_TO_SCORE", "50"))
    hard_cap = int(os.getenv("MAX_CANDIDATES_HARD_CAP", "50"))
    max_candidates = max(1, min(configured_limit, hard_cap))
    if len(candidates) > max_candidates:
        LOG.info("Free-tier safety cap: assessing %d of %d eligible candidates this run", max_candidates, len(candidates))
        candidates = candidates[:max_candidates]

    if candidates and not os.getenv("GEMINI_API_KEY", "").strip():
        conn.close()
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. Add a Gemini API key created on the Google AI Studio free tier "
            "as a GitHub Actions repository secret named GEMINI_API_KEY. Do not enable paid billing."
        )

    batch_size = max(1, min(8, int(os.getenv("GEMINI_BATCH_SIZE", "5"))))
    assessed_count = 0
    quota_exhausted = False
    assessed_job_keys: list[str] = []
    for batch_number, batch in enumerate(_chunks(candidates, batch_size), start=1):
        numbered = [
            (f"job_{(batch_number - 1) * batch_size + offset + 1:04d}", job, track, location_note)
            for offset, (job, track, _points, location_note) in enumerate(batch)
        ]
        try:
            assessments = assess_batch(numbered, profile)
        except GeminiQuotaError as exc:
            LOG.warning("Gemini free-tier quota reached after %d assessments. Remaining candidates will wait for the next daily run: %s", assessed_count, exc)
            quota_exhausted = True
            break

        for job_id, job, track, location_note in numbered:
            assessment = assessments[job_id]
            job_key, _is_new = upsert_job(conn, job, assessment)
            assessed_job_keys.append(job_key)
            assessed_count += 1

        LOG.info("Gemini assessed batch %d: %d job(s); %d total assessed", batch_number, len(batch), assessed_count)

    if candidates and assessed_count == 0:
        conn.close()
        raise RuntimeError("No job descriptions were assessed by Gemini. Check the API key and free-tier quota in Google AI Studio.")
    if quota_exhausted:
        LOG.warning("This report is based only on the jobs successfully assessed before the Gemini free-tier quota was reached.")

    min_score = int(os.getenv("MIN_MATCH_SCORE", "70"))
    max_digest_jobs = int(os.getenv("MAX_EMAIL_JOBS", "10"))
    recent_hours = int(os.getenv("RECENT_PRIORITY_HOURS", "48"))
    # Pull a wider pool, then reserve up to two slots for the secondary Sales track.
    pool_size = max(30, max_digest_jobs * 5)
    # Normal daily digests may include only roles assessed in this execution. This prevents
    # old keyword-only or stale database rows from resurfacing as fresh Gemini recommendations.
    digest_pool = get_jobs_by_keys(conn, assessed_job_keys, min_score, pool_size, recent_hours)
    if force_resend:
        rows = conn.execute("""SELECT * FROM jobs WHERE score >= ? AND status NOT IN ('Rejected','Not interested')
            ORDER BY score DESC, COALESCE(posted_at, first_seen) DESC LIMIT ?""", (min_score, pool_size)).fetchall()
        digest_pool = [dict(row) for row in rows]

    digest_jobs = prioritize_digest_jobs(digest_pool, profile, max_digest_jobs)
    export_tracker(conn)
    LOG.info("Gemini assessments completed: %d", assessed_count)
    LOG.info("Daily report contains %d role(s) above %d/100", len(digest_jobs), min_score)
    LOG.info("Daily report mix: %d Operations / %d Sales", sum(not str(x.get("track", "")).startswith("Sales") for x in digest_jobs), sum(str(x.get("track", "")).startswith("Sales") for x in digest_jobs))

    if dry_run:
        publish_digest(digest_jobs, dry_run=True)
    elif digest_jobs:
        # Mark jobs notified only after GitHub confirms the issue/comment was published.
        publish_digest(digest_jobs, dry_run=False)
        mark_notified(conn, [str(job["job_key"]) for job in digest_jobs])
        export_tracker(conn)
    else:
        LOG.info("No new matching roles; no GitHub notification was created.")

    conn.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily job search with Gemini requirement-by-requirement matching")
    parser.add_argument("--dry-run", action="store_true", help="Print digest instead of publishing a GitHub notification")
    parser.add_argument("--resend-latest", action="store_true", help="Republish current top matches even if previously notified")
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(run(dry_run=args.dry_run, force_resend=args.resend_latest))


if __name__ == "__main__":
    main()
