from __future__ import annotations

import html
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests
import yaml

from .models import Job

LOG = logging.getLogger(__name__)
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "PersonalJobSearchAgent/1.0 (polite public-feed client)"})
TIMEOUT = 25


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<style\b[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def canonical_url(url: str) -> str:
    if not url:
        return ""
    parts = urlsplit(url.strip())
    # Remove tracking query strings and fragments; preserve path for distinct job IDs.
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def _get_json(url: str, params: dict[str, Any] | None = None) -> Any:
    response = SESSION.get(url, params=params, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def _iso_date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            # Handle Unix seconds and milliseconds.
            stamp = float(value)
            if stamp > 10_000_000_000:
                stamp /= 1000
            return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()
        raw = str(value).strip()
        if raw.isdigit():
            return _iso_date(int(raw))
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def fetch_arbeitnow(max_pages: int = 3) -> list[Job]:
    jobs: list[Job] = []
    for page in range(1, max_pages + 1):
        payload = _get_json("https://www.arbeitnow.com/api/job-board-api", {"page": page})
        for item in payload.get("data", []) if isinstance(payload, dict) else []:
            jobs.append(Job(
                source="Arbeitnow",
                source_id=str(item.get("slug") or item.get("url") or item.get("id") or ""),
                company=str(item.get("company_name") or "Unknown company"),
                title=str(item.get("title") or "Untitled role"),
                location=str(item.get("location") or "Not specified"),
                description=clean_text(item.get("description")),
                url=str(item.get("url") or ""),
                posted_at=_iso_date(item.get("created_at") or item.get("createdAt")),
                remote=bool(item.get("remote")) if item.get("remote") is not None else None,
                tags=[str(x) for x in (item.get("tags") or [])],
                employment_type=", ".join(str(x) for x in (item.get("job_types") or [])) or None,
            ))
        time.sleep(0.15)
    return jobs


def fetch_remoteok() -> list[Job]:
    payload = _get_json("https://remoteok.com/api")
    jobs: list[Job] = []
    if not isinstance(payload, list):
        return jobs
    for item in payload:
        if not isinstance(item, dict) or not item.get("position"):
            continue  # First array entry is API metadata, not a job.
        jobs.append(Job(
            source="Remote OK",
            source_id=str(item.get("id") or item.get("slug") or item.get("url") or ""),
            company=str(item.get("company") or "Unknown company"),
            title=str(item.get("position") or "Untitled role"),
            location=str(item.get("location") or "Remote (eligibility to verify)"),
            description=clean_text(item.get("description")),
            url=str(item.get("apply_url") or item.get("url") or ""),
            posted_at=_iso_date(item.get("date") or item.get("epoch")),
            remote=True,
            tags=[str(x) for x in (item.get("tags") or [])],
        ))
    return jobs


def fetch_adzuna(search_terms: list[str]) -> list[Job]:
    app_id, app_key = os.getenv("ADZUNA_APP_ID"), os.getenv("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        LOG.info("Adzuna skipped: ADZUNA_APP_ID/ADZUNA_APP_KEY not configured.")
        return []
    jobs: list[Job] = []
    for term in search_terms[:12]:
        try:
            payload = _get_json(
                "https://api.adzuna.com/v1/api/jobs/es/search/1",
                {
                    "app_id": app_id,
                    "app_key": app_key,
                    "what": term,
                    "where": "Spain",
                    "results_per_page": 50,
                    "max_days_old": 14,
                    "sort_by": "date",
                    "content-type": "application/json",
                },
            )
            for item in payload.get("results", []):
                loc = item.get("location") or {}
                company = item.get("company") or {}
                jobs.append(Job(
                    source="Adzuna",
                    source_id=str(item.get("id") or item.get("redirect_url") or ""),
                    company=str(company.get("display_name") or "Unknown company"),
                    title=str(item.get("title") or "Untitled role"),
                    location=str(loc.get("display_name") or "Spain"),
                    description=clean_text(item.get("description")),
                    url=str(item.get("redirect_url") or ""),
                    posted_at=_iso_date(item.get("created")),
                    salary_min=_number(item.get("salary_min")),
                    salary_max=_number(item.get("salary_max")),
                    salary_currency="EUR" if item.get("salary_min") or item.get("salary_max") else None,
                    remote=None,
                    tags=[str((item.get("category") or {}).get("label") or "")],
                    employment_type=str(item.get("contract_type") or "") or None,
                ))
            time.sleep(0.2)
        except requests.RequestException as exc:
            LOG.warning("Adzuna query failed for %r: %s", term, exc)
    return jobs


def _number(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (ValueError, TypeError):
        return None


def fetch_company_boards(config_path: str = "config/company_boards.yaml") -> list[Job]:
    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            config = yaml.safe_load(handle) or {}
    except FileNotFoundError:
        LOG.info("No company board config found; skipping direct career feeds.")
        return []

    jobs: list[Job] = []
    for company in config.get("companies", []) or []:
        name = str(company.get("name") or company.get("board") or "Unknown company")
        ats = str(company.get("ats") or "").lower()
        board = str(company.get("board") or "")
        region = str(company.get("region") or "global").lower()
        if not board or ats not in {"greenhouse", "lever", "ashby"}:
            LOG.warning("Skipping invalid company board config: %s", company)
            continue
        try:
            if ats == "greenhouse":
                payload = _get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", {"content": "true"})
                items = payload.get("jobs", [])
                for item in items:
                    offices = item.get("offices") or []
                    depts = item.get("departments") or []
                    loc = (item.get("location") or {}).get("name") or ", ".join(x.get("name", "") for x in offices)
                    jobs.append(Job(
                        source=f"Greenhouse:{name}", source_id=str(item.get("id") or ""),
                        company=name, title=str(item.get("title") or "Untitled role"),
                        location=loc or "Not specified", description=clean_text(item.get("content")),
                        url=str(item.get("absolute_url") or ""),
                        posted_at=_iso_date(item.get("updated_at")),
                        tags=[str(x.get("name", "")) for x in depts],
                    ))
            elif ats == "lever":
                host = "api.eu.lever.co" if region == "eu" else "api.lever.co"
                payload = _get_json(f"https://{host}/v0/postings/{board}", {"mode": "json"})
                for item in payload if isinstance(payload, list) else []:
                    categories = item.get("categories") or {}
                    loc = categories.get("location") or categories.get("allLocations") or "Not specified"
                    tags = [str(categories.get(k)) for k in ("team", "department", "commitment") if categories.get(k)]
                    jobs.append(Job(
                        source=f"Lever:{name}", source_id=str(item.get("id") or ""),
                        company=name, title=str(item.get("text") or "Untitled role"),
                        location=str(loc), description=clean_text(item.get("descriptionPlain") or item.get("description") or item.get("additionalPlain")),
                        url=str(item.get("hostedUrl") or item.get("applyUrl") or ""),
                        posted_at=_iso_date(item.get("createdAt")), tags=tags,
                    ))
            elif ats == "ashby":
                payload = _get_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}", {"includeCompensation": "true"})
                for item in payload.get("jobs", []) if isinstance(payload, dict) else []:
                    compensation = item.get("compensation") or {}
                    salary_min, salary_max = _ashby_salary(compensation)
                    loc = item.get("location") or item.get("locationName") or "Not specified"
                    jobs.append(Job(
                        source=f"Ashby:{name}", source_id=str(item.get("id") or item.get("jobUrl") or ""),
                        company=name, title=str(item.get("title") or "Untitled role"),
                        location=str(loc), description=clean_text(item.get("descriptionHtml") or item.get("descriptionPlain") or ""),
                        url=str(item.get("jobUrl") or item.get("applyUrl") or ""),
                        posted_at=_iso_date(item.get("publishedAt") or item.get("updatedAt")),
                        salary_min=salary_min, salary_max=salary_max,
                        salary_currency=str(compensation.get("currency") or "EUR") if compensation else None,
                        remote=bool(item.get("isRemote")) if item.get("isRemote") is not None else None,
                        tags=[str(item.get("team") or "")],
                    ))
            time.sleep(0.2)
        except (requests.RequestException, ValueError, TypeError) as exc:
            LOG.warning("Could not read %s board for %s: %s", ats, name, exc)
    return jobs


def _ashby_salary(compensation: dict[str, Any]) -> tuple[float | None, float | None]:
    # Ashby compensation field shapes vary across boards; only accept numeric values we can parse.
    for key in ("scrapeableCompensation", "compensationTierSummary", "compensation"):
        value = compensation.get(key)
        if isinstance(value, dict):
            low = _number(value.get("min") or value.get("minimum"))
            high = _number(value.get("max") or value.get("maximum"))
            if low is not None or high is not None:
                return low, high
    return _number(compensation.get("min")), _number(compensation.get("max"))


def fetch_all(profile: dict[str, Any]) -> list[Job]:
    results: list[Job] = []
    sources = [
        ("Arbeitnow", fetch_arbeitnow),
        ("Remote OK", fetch_remoteok),
        ("company boards", fetch_company_boards),
    ]
    for label, fn in sources:
        try:
            if label == "company boards":
                batch = fn()
            else:
                batch = fn()
            LOG.info("%s returned %d jobs", label, len(batch))
            results.extend(batch)
        except Exception as exc:  # Keep other sources running if one fails.
            LOG.exception("Source %s failed: %s", label, exc)
    try:
        adzuna = fetch_adzuna(profile.get("search_terms", []))
        LOG.info("Adzuna returned %d jobs", len(adzuna))
        results.extend(adzuna)
    except Exception as exc:
        LOG.exception("Source Adzuna failed: %s", exc)
    return results
