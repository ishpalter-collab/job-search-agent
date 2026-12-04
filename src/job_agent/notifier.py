from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any

import requests

LOG = logging.getLogger(__name__)
API_ROOT = "https://api.github.com"
ISSUE_TITLE = "Daily Job Search Digest"


def _salary(job: dict[str, Any]) -> str:
    low, high = job.get("salary_min"), job.get("salary_max")
    currency = job.get("salary_currency") or "EUR"
    if low is None and high is None:
        return "Not disclosed"
    if low is not None and high is not None:
        return f"{currency} {low:,.0f}–{high:,.0f}"
    value = low if low is not None else high
    return f"{currency} {value:,.0f}+" if low is not None else f"Up to {currency} {value:,.0f}"


def _posted(job: dict[str, Any]) -> str:
    raw = job.get("posted_at")
    if not raw:
        return "Date not provided by source"
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).strftime("%d %b %Y")
    except ValueError:
        return str(raw)


def _json_list(raw: Any) -> list[str]:
    import json
    if isinstance(raw, list):
        return [str(x) for x in raw]
    try:
        parsed = json.loads(raw or "[]")
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _requirement_rows(raw: Any) -> list[dict[str, str]]:
    import json
    if isinstance(raw, list):
        parsed = raw
    else:
        try:
            parsed = json.loads(raw or "[]")
        except (ValueError, TypeError):
            parsed = []
    if not isinstance(parsed, list):
        return []
    rows = []
    for item in parsed[:8]:
        if not isinstance(item, dict):
            continue
        rows.append({
            "requirement": str(item.get("requirement") or "")[:250].replace("|", "\\|"),
            "category": str(item.get("category") or "").replace("|", "\\|"),
            "status": str(item.get("status") or "UNCLEAR"),
            "evidence": str(item.get("profile_evidence") or "")[:300].replace("|", "\\|"),
            "assessment": str(item.get("assessment") or "")[:300].replace("|", "\\|"),
        })
    return rows


def _render_job_card(job: dict[str, Any], item_number: int, lines: list[str]) -> None:
    score = int(job.get("score") or 0)
    title_text = str(job.get("title") or "Untitled role")
    company = str(job.get("company") or "Unknown company")
    url = str(job.get("url") or "")
    location = str(job.get("location") or "Not specified")
    track = str(job.get("track") or "Relevant role")
    summary = str(job.get("summary") or "")
    location_note = str(job.get("location_note") or "")
    cv = str(job.get("recommended_cv") or "General Operations")
    recommendation = str(job.get("recommendation") or "Consider")
    method = str(job.get("match_method") or "Gemini requirement assessment")
    strengths = _json_list(job.get("strengths_json"))
    gaps = _json_list(job.get("gaps_json"))
    analysis = _requirement_rows(job.get("requirement_analysis_json"))
    salary_observation = str(job.get("salary_observation") or "")
    try:
        raw_sub = job.get("sub_scores_json") or "{}"
        sub_scores = raw_sub if isinstance(raw_sub, dict) else json.loads(raw_sub)
    except (ValueError, TypeError):
        sub_scores = {}

    lines.extend([
        f"#### {item_number}. [{title_text}]({url}) — {company}",
        f"**Fit:** {score}/100 · **Recommendation:** {recommendation} · **Track:** {track}",
        f"**Location:** {location} · **Salary:** {_salary(job)} · **Posted:** {_posted(job)}",
        f"**Why it may fit:** {summary}",
        f"**Spain work-location check:** {location_note}",
        f"**Suggested CV:** {cv}",
        f"**Assessment method:** {method}",
    ])
    if sub_scores:
        pretty = [
            ("Experience evidence", "experience_evidence", 25),
            ("Responsibilities", "responsibilities_fit", 25),
            ("Mandatory requirements", "mandatory_requirements", 20),
            ("Preferred requirements", "preferred_requirements", 10),
            ("Seniority / years", "seniority_fit", 10),
            ("Location", "location_fit", 5),
            ("Languages", "language_fit", 5),
        ]
        parts = []
        for label, key, maximum in pretty:
            if key not in sub_scores:
                continue
            try:
                value = float(sub_scores[key])
            except (TypeError, ValueError):
                continue
            # Older tracker rows may contain percentage-style sub-scores. Render them on
            # the current weighted-point scale for a consistent, readable report.
            if value > maximum:
                value = round(value * maximum / 100)
            value = max(0, min(maximum, int(round(value))))
            parts.append(f"{label}: {value}/{maximum}")
        if parts:
            lines.append("**Assessment breakdown:** " + " · ".join(parts))
    if strengths:
        lines.append("**Strongest evidence:** " + "; ".join(strengths))
    if gaps:
        lines.append("**Gaps / checks:** " + "; ".join(gaps))
    if salary_observation:
        lines.append("**Compensation note:** " + salary_observation)
    if analysis:
        lines.extend([
            "",
            "**Requirement-by-requirement comparison**",
            "| Job requirement | Type | Assessment | Evidence from your background |",
            "|---|---|---|---|",
        ])
        for row in analysis:
            requirement = row["requirement"] or "Not specified"
            category = row["category"] or "Requirement"
            status = row["status"]
            evidence = row["evidence"] or "No evidence provided"
            detail = row["assessment"]
            evidence_text = evidence + (f" — {detail}" if detail else "")
            lines.append(f"| {requirement} | {category} | {status} | {evidence_text} |")
    lines.extend([f"[Open original job posting]({url})", "", "---", ""])


def _append_location_sections(title: str, jobs: list[dict[str, Any]], lines: list[str], start_number: int) -> int:
    confirmed_spain = [job for job in jobs if not str(job.get("location_note") or "").startswith("NEEDS_EMPLOYER_CONFIRMATION:")]
    needs_location_check = [job for job in jobs if str(job.get("location_note") or "").startswith("NEEDS_EMPLOYER_CONFIRMATION:")]
    for section_title, section_jobs in (
        (f"Spain work eligibility confirmed — {title}", confirmed_spain),
        (f"Remote roles — Spain eligibility must be confirmed with the employer — {title}", needs_location_check),
    ):
        if not section_jobs:
            continue
        lines.extend([f"### {section_title}", ""])
        for job in section_jobs:
            start_number += 1
            _render_job_card(job, start_number, lines)
    return start_number


def render_digest(
    jobs: list[dict[str, Any]],
    run_summary: dict[str, Any] | None = None,
    rejected_jobs: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Render a shortlist plus a transparent audit summary for the assessments in this run."""
    today = datetime.now().astimezone().strftime("%A, %d %B %Y")
    summary = run_summary or {}
    rejected_jobs = rejected_jobs or []
    title = f"Daily shortlist — {today} — {len(jobs)} recommendation(s)"

    if not run_summary and not jobs:
        return title, (
            f"## Daily job search — {today}\n\n"
            "No new roles met your configured match threshold today.\n\n"
            "The agent will continue checking the configured public feeds and company career boards. "
            "Review `data/tracker.csv` in this private repository for previously discovered roles."
        )

    strong_threshold = int(summary.get("strong_threshold", 70))
    review_threshold = int(summary.get("review_threshold", 55))
    strong_jobs = [job for job in jobs if int(job.get("score") or 0) >= strong_threshold]
    potential_jobs = [job for job in jobs if review_threshold <= int(job.get("score") or 0) < strong_threshold]

    if run_summary:
        lines = [
            f"## Daily job-search assessment — {today}",
            f"**Gemini assessed:** {int(summary.get('assessed', 0))} job descriptions · **Passed initial role/location screening:** {int(summary.get('pre_screened', 0))}",
            f"**Strong matches ({strong_threshold}+):** {int(summary.get('strong_matches', 0))} · **Potential matches ({review_threshold}–{strong_threshold - 1}):** {int(summary.get('potential_matches', 0))} · **Not recommended:** {int(summary.get('not_recommended', 0))}",
            f"**New roles shown below:** {len(jobs)} · **Previously reported or already reviewed jobs are not repeated.**",
            "",
            "> Strong matches meet the configured fit threshold. Potential matches may be worth a closer look but have meaningful gaps or uncertainties. A location-uncertain role is not confirmed as eligible for work from Spain; obtain written employer confirmation before applying.",
            "",
            "**Search priorities:** Operations first. Sales is limited to entry-to-mid-level Hebrew-relevant roles serving Israeli customers, with work location in Spain.",
            "",
        ]
    else:
        lines = [
            f"## Your daily job shortlist — {today}",
            f"**{len(jobs)} new role(s)** met your configured match threshold.",
            f"**Spain eligibility:** {sum(not str(job.get('location_note') or '').startswith('NEEDS_EMPLOYER_CONFIRMATION:') for job in jobs)} confirmed · {sum(str(job.get('location_note') or '').startswith('NEEDS_EMPLOYER_CONFIRMATION:') for job in jobs)} need employer confirmation.",
            "",
            "> Each role was assessed against the anonymised professional evidence profile and the actual job description. The assessment separates mandatory requirements, preferred qualifications and responsibilities.",
            "",
        ]

    item_number = 0
    if strong_jobs:
        item_number = _append_location_sections(f"Strong matches ({strong_threshold}–100)", strong_jobs, lines, item_number)
    if potential_jobs:
        item_number = _append_location_sections(f"Potential matches ({review_threshold}–{strong_threshold - 1})", potential_jobs, lines, item_number)

    if not jobs and run_summary:
        lines.extend([
            "### No strong or potential matches to recommend today",
            "No newly reviewed vacancy reached the potential-match threshold without a critical mandatory gap. The report below shows examples of why the closest-scoring roles were not recommended.",
            "",
        ])

    if rejected_jobs:
        lines.extend(["### Reviewed but not recommended", "These are examples from this run, not application recommendations. The full assessment remains in the private tracker.", ""])
        for job in rejected_jobs[:5]:
            gaps = _json_list(job.get("gaps_json"))
            reason = gaps[0] if gaps else str(job.get("summary") or "The evidence did not meet the match threshold.")
            url = str(job.get("url") or "")
            lines.append(
                f"- [{job.get('title') or 'Untitled role'}]({url}) — {job.get('company') or 'Unknown company'}: "
                f"**{int(job.get('score') or 0)}/100, {job.get('recommendation') or 'Skip'}.** {reason}"
            )
        lines.append("")

    if not jobs and not rejected_jobs and run_summary:
        lines.extend(["No new unreported assessments were available for the digest. Previously reported roles were not repeated.", ""])

    lines.extend([
        "The assessment is a decision-support aid, not a hiring prediction. It only uses the professional evidence supplied in the private profile; unclear requirements are marked as such. The agent does not submit applications or contact recruiters.",
        "Update `data/tracker.csv` to track your decisions.",
    ])
    return title, "\n".join(lines)

def _github_request(method: str, url: str, token: str, **kwargs: Any) -> requests.Response:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    response = requests.request(method, url, headers=headers, timeout=30, **kwargs)
    if response.status_code >= 400:
        detail = response.text[:1000]
        raise RuntimeError(f"GitHub API {method} failed ({response.status_code}): {detail}")
    return response


def publish_digest(
    jobs: list[dict[str, Any]],
    dry_run: bool = False,
    run_summary: dict[str, Any] | None = None,
    rejected_jobs: list[dict[str, Any]] | None = None,
) -> str | None:
    """Publish each daily digest as a comment on one private-repository issue.

    GitHub Actions supplies a short-lived GITHUB_TOKEN. No Gmail password,
    personal access token, or external email provider is required.
    """
    title, body = render_digest(jobs, run_summary=run_summary, rejected_jobs=rejected_jobs)
    if dry_run:
        print(title)
        print(body)
        return None

    token = os.getenv("GITHUB_TOKEN", "").strip()
    repository = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not repository or "/" not in repository:
        raise RuntimeError(
            "Missing GitHub Actions context. Set GITHUB_TOKEN and GITHUB_REPOSITORY; "
            "the workflow normally supplies both automatically."
        )

    base = f"{API_ROOT}/repos/{repository}"
    # Job-search digests can contain personal application data. Refuse to publish them
    # to a public repository, where GitHub Issues and comments may be visible to everyone.
    metadata = _github_request("GET", base, token).json()
    if metadata.get("private") is not True:
        raise RuntimeError(
            "Refusing to publish a personal job-search digest to a public GitHub repository. "
            "Use a private repository for notifications, or keep the run in --dry-run mode."
        )

    # Reuse one permanent thread so the repository does not accumulate a new issue every day.
    response = _github_request(
        "GET", f"{base}/issues?state=open&per_page=100&sort=created&direction=asc", token
    )
    digest_issue = next(
        (
            item for item in response.json()
            if "pull_request" not in item and item.get("title") == ISSUE_TITLE
        ),
        None,
    )

    if digest_issue:
        issue_number = digest_issue["number"]
        comment = _github_request(
            "POST", f"{base}/issues/{issue_number}/comments", token,
            json={"body": body},
        ).json()
        url = comment.get("html_url") or digest_issue.get("html_url")
        LOG.info("Published daily digest as a comment on issue #%s", issue_number)
    else:
        issue = _github_request(
            "POST", f"{base}/issues", token,
            json={"title": ISSUE_TITLE, "body": body},
        ).json()
        url = issue.get("html_url")
        LOG.info("Created daily digest issue #%s", issue.get("number"))

    if url:
        print(f"Daily digest: {url}")
    return url
