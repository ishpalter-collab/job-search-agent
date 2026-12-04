from __future__ import annotations

import os
import re
from collections import OrderedDict, defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any

from .models import Job

# These are explicit work-location restrictions, not sales/customer territories.
COUNTRY_LOCATION_ALIASES = {
    "United States": ("united states", "usa", "remote us", "us only"),
    "Canada": ("canada",),
    "United Kingdom": ("united kingdom", "uk", "remote uk", "uk only"),
    "Germany": ("germany", "deutschland"),
    "France": ("france",),
    "Netherlands": ("netherlands", "the netherlands", "nederland"),
    "Poland": ("poland",),
    "India": ("india",),
    "Switzerland": ("switzerland",),
    "Australia": ("australia",),
    "Bulgaria": ("bulgaria",),
    "Singapore": ("singapore",),
    "Israel": ("israel",),
    "Portugal": ("portugal",),
    "Ireland": ("ireland",),
    "Italy": ("italy",),
    "Austria": ("austria",),
    "Belgium": ("belgium",),
    "Sweden": ("sweden",),
    "Denmark": ("denmark",),
    "Norway": ("norway",),
    "Finland": ("finland",),
    "Czechia": ("czechia", "czech republic"),
    "Romania": ("romania",),
    "Greece": ("greece",),
    "Turkey": ("turkey",),
    "Brazil": ("brazil",),
    "Mexico": ("mexico",),
}

SALES_OPERATIONS_TITLE_TERMS = [
    "sales operations", "revenue operations", "sales enablement", "sales strategy and operations",
    "technical account", "customer success", "client success", "partner success",
    "customer operations", "partner operations",
]
SALES_EXPERIENCE_PATTERNS = [
    re.compile(r"\b(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?(?:relevant\s+)?(?:sales|selling|business development|account executive|account management)\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})\s*\+?\s*years?\s+of\s+(?:relevant\s+)?experience\s+(?:in\s+)?(?:sales|selling|business development|account executive|account management)\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?(?:sales|selling|business development|account executive|account management)\s+experience\b", re.IGNORECASE),
]

# These are role families the candidate is not targeting. Requiring a title-level
# role-family match below also prevents incidental words in a description (e.g.
# "operational excellence") from turning an engineering vacancy into an Ops role.
NON_TARGET_TITLE_PATTERNS = [
    re.compile(r"\b(?:software|backend|back end|frontend|front end|full stack|fullstack|data|machine learning|ml|cloud|devops|site reliability|security|platform|network|qa|quality assurance|test|automation)\s+engineer\b", re.I),
    re.compile(r"\b(?:software|backend|back end|frontend|front end|full stack|fullstack)\s+developer\b", re.I),
    re.compile(r"\b(?:staff|principal|distinguished)\s+engineer\b", re.I),
    re.compile(r"\b(?:engineering manager|director of engineering|vp of engineering|head of engineering)\b", re.I),
    re.compile(r"\b(?:data scientist|research scientist|quantitative researcher)\b", re.I),
    re.compile(r"\b(?:product|ux|ui|visual|graphic|brand)\s+designer\b", re.I),
    re.compile(r"\b(?:recruiter|talent acquisition|hr business partner|people partner|payroll specialist)\b", re.I),
    re.compile(r"\b(?:accountant|controller|financial analyst|finance manager|tax manager)\b", re.I),
    re.compile(r"\b(?:lawyer|legal counsel|paralegal)\b", re.I),
    re.compile(r"\b(?:marketing manager|growth marketer|seo specialist|copywriter|content writer)\b", re.I),
]

# Additional title synonyms grounded in the candidate's real experience. These are
# title signals only; description-only matches never qualify a job for Gemini.
TITLE_ALIASES: dict[str, tuple[str, ...]] = {
    "Business Operations": (
        "strategy and operations", "strategy & operations", "operations strategy",
        "global operations", "operations planning", "operations enablement",
        "process excellence", "operational excellence", "operating model",
        "business transformation", "transformation operations", "vendor management",
        "vendor enablement", "workforce management", "service operations",
        "systems operations", "business systems operations", "operational readiness",
        "field operations partner", "business planning analyst", "ops excellence",
        "business analyst operations", "operations business analyst",
        "sales operations", "revenue operations", "revenue strategy and operations",
        "revenue strategy & operations", "gtm operations", "gtm ops",
        "commercial operations", "operations lead", "ops lead",
    ),
    "Program & Project Management": (
        "transformation program manager", "transformation programme manager",
        "business program manager", "business programme manager", "program delivery manager",
        "programme delivery manager", "implementation program manager",
        "implementation programme manager", "change program manager", "change programme manager",
        "project delivery manager", "portfolio operations manager", "launch program manager",
        "solution deployment manager", "deployment manager",
    ),
    "AI, Automation & Trust Operations": (
        "ai program manager", "ai programme manager", "ai operations manager",
        "automation program manager", "automation programme manager", "automation operations",
        "trust operations", "safety operations", "content integrity", "policy operations",
        "risk operations", "quality operations", "compliance operations", "ip operations",
        "rights operations", "brand protection operations",
    ),
    "Technical Account & Customer Operations": (
        "customer success operations", "customer operations manager", "customer enablement",
        "customer onboarding", "client operations", "partner enablement", "partner operations",
        "technical account management", "customer success program manager",
        "customer success programme manager", "implementation consultant", "solutions consultant",
    ),
}


def normalise(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _contains_hebrew_relevance(text: str) -> bool:
    norm = normalise(text)
    patterns = (
        "hebrew required", "hebrew is required", "fluent hebrew", "native hebrew",
        "hebrew speaker", "hebrew speaking", "hebrew language", "hebrew is a plus",
        "hebrew preferred", "hebrew proficiency", "hebrew fluency", "hebrew native",
        "fluent in hebrew", "native in hebrew", "professional hebrew", "business fluent hebrew",
    )
    return any(p in norm for p in patterns) or any("\u0590" <= c <= "\u05ff" for c in text)


def _is_explicitly_spain_eligible(job: Job) -> tuple[bool, str]:
    loc = normalise(job.location)
    desc = normalise(job.description[:14000])
    if "barcelona" in loc:
        return True, "Barcelona-based role."
    if "spain" in loc or "espana" in loc:
        return True, "Spain is explicitly listed as the work location."

    explicit_phrases = [
        "remote from spain", "remotely from spain", "work remotely from spain",
        "work from spain", "working from spain", "based in spain", "spain based",
        "located in spain", "hiring in spain", "hire in spain", "spain is an eligible location",
        "spain is eligible", "spain eligible", "open to candidates in spain",
        "candidates based in spain", "employees in spain", "spain is included",
        "spain among the eligible countries", "spain among eligible countries",
        "spain is one of our hiring countries", "we can hire in spain",
        "employing in spain", "employment in spain",
    ]
    if any(phrase in desc for phrase in explicit_phrases):
        return True, "The job description explicitly permits work from Spain."

    eligible_contexts = [
        r"(?:eligible countries|hiring countries|countries of employment|locations we hire|approved locations)[^.\n]{0,180}\bspain\b",
        r"\bspain\b[^.\n]{0,120}(?:eligible location|hiring location|employment location|remote location)",
        r"(?:remote|work|based|employ)[^.\n]{0,100}\bspain\b",
    ]
    if any(re.search(pattern, desc) for pattern in eligible_contexts):
        return True, "The job description references Spain in an employment/location context; verify the exact hiring arrangement."

    return False, "Spain work eligibility is not explicit. The role must be based in Spain or expressly allow working remotely from Spain."


def _explicit_remote_country_restriction(location: str, remote_flag: bool = False) -> str | None:
    """Return a non-Spain remote country restriction only when the posting names it."""
    loc = normalise(location)
    if not remote_flag and not any(token in loc for token in ("remote", "work from anywhere", "distributed")):
        return None
    if "spain" in loc or "espana" in loc or "barcelona" in loc:
        return None
    for country, aliases in COUNTRY_LOCATION_ALIASES.items():
        for alias in aliases:
            if re.search(rf"\b{re.escape(normalise(alias))}\b", loc):
                return country
    return None


def location_fit(job: Job) -> tuple[int, bool, str]:
    loc = normalise(job.location)
    eligible, note = _is_explicitly_spain_eligible(job)
    if eligible:
        return 100, True, note

    restricted_country = _explicit_remote_country_restriction(job.location, bool(job.remote))
    if restricted_country:
        return 0, False, f"Excluded: the remote vacancy is explicitly limited to {restricted_country}; Spain is not listed as an eligible work location."

    # Unspecified remote/Europe/global roles may be reviewed, but never presented as
    # eligible until the employer confirms Spanish employment eligibility.
    remote_signal = bool(job.remote) or "remote" in loc or "work from anywhere" in loc or "distributed" in loc
    if remote_signal:
        return (
            50,
            True,
            "NEEDS_EMPLOYER_CONFIRMATION: The posting describes remote work but does not state whether Spain is an eligible employment country. Employer confirmation is required before applying.",
        )
    return 0, False, note


def _non_target_title_reason(title: str) -> str | None:
    for pattern in NON_TARGET_TITLE_PATTERNS:
        match = pattern.search(title or "")
        if match:
            return f"The job title is a non-target specialist role ({match.group(0)}), not an Operations/Program role."
    return None


def is_sales_role(job: Job, profile: dict[str, Any]) -> bool:
    title = normalise(job.title)
    if any(normalise(term) in title for term in SALES_OPERATIONS_TITLE_TERMS):
        return False
    prefs = profile.get("sales_preferences", {}) or {}
    return any(normalise(term) in title for term in prefs.get("allowed_title_terms", []))


def sales_market_fit(job: Job, profile: dict[str, Any]) -> tuple[bool, str]:
    prefs = profile.get("sales_preferences", {}) or {}
    if not prefs.get("enabled", True):
        return False, "Sales track is disabled."

    title = normalise(job.title)
    text = " ".join([job.title, job.location, job.description[:14000], " ".join(job.tags)])
    text_norm = normalise(text)

    for term in prefs.get("excluded_title_terms", []):
        t = normalise(term)
        if t and re.search(rf"\b{re.escape(t)}\b", title):
            return False, f"Excluded: sales level/scope is outside entry-to-mid level ({term})."

    max_years = int(prefs.get("max_required_sales_experience_years", 3))
    for pattern in SALES_EXPERIENCE_PATTERNS:
        for match in pattern.finditer(text):
            if int(match.group(1)) > max_years:
                return False, f"Excluded: requires more than {max_years} years of direct sales experience."

    if not _contains_hebrew_relevance(text):
        return False, "Excluded: Hebrew must be required or clearly valued for the role."

    market_terms = [normalise(x) for x in prefs.get("market_terms", ["Israel", "Israeli"])]
    if not any(term and term in text_norm for term in market_terms):
        return False, "Excluded: sales role must serve Israeli customers, the Israeli market or Israeli territory."

    eligible, location_note = _is_explicitly_spain_eligible(job)
    if not eligible:
        return False, f"Excluded: Israeli market is acceptable, but work must be from Spain. {location_note}"

    return True, (
        "Entry-to-mid-level sales role; Hebrew is required/valued; Israeli customers or territory; "
        f"work location is Spain-compatible. {location_note}"
    )


def determine_track(job: Job, profile: dict[str, Any]) -> tuple[str | None, int]:
    if is_sales_role(job, profile):
        allowed, _ = sales_market_fit(job, profile)
        if not allowed:
            return "Sales — Israel / Hebrew / Entry-Mid", 0
        for track in profile.get("role_tracks", []):
            if track.get("group") == "Sales":
                return str(track.get("name")), 100

    title = normalise(job.title)
    body = normalise(" ".join([job.title, job.description[:14000], " ".join(job.tags)]))
    best_track: str | None = None
    best_score = 0
    best_priority = -1
    for track in profile.get("role_tracks", []):
        if track.get("group") == "Sales":
            continue
        name = str(track.get("name") or "")
        keywords = list(track.get("keywords", [])) + list(TITLE_ALIASES.get(name, ()))
        title_hits = []
        for keyword in keywords:
            key = normalise(str(keyword))
            if key and key in title:
                title_hits.append(key)
        # Crucial guard: a description-only keyword match is not sufficient. A title
        # must identify the vacancy as an Operations, Program/Project or Customer Ops role.
        if not title_hits:
            continue
        title_score = sum(10 + min(5, len(key.split())) for key in set(title_hits))
        body_hits = sum(1 for keyword in keywords if normalise(str(keyword)) and normalise(str(keyword)) in body)
        score = title_score + min(8, body_hits)
        priority = int(track.get("priority", 50))
        if score > best_score or (score == best_score and priority > best_priority):
            best_track, best_score, best_priority = name, score, priority
    return best_track, best_score


def track_priority(track: str | None, profile: dict[str, Any]) -> int:
    for item in profile.get("role_tracks", []):
        if item.get("name") == track:
            return int(item.get("priority", 50))
    return 0


def is_recent_enough(job: Job, lookback_days: int = 14) -> bool:
    if not job.posted_at:
        return True
    try:
        dt = datetime.fromisoformat(job.posted_at.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt >= datetime.now(timezone.utc) - timedelta(days=lookback_days)
    except ValueError:
        return True


def is_candidate(job: Job, profile: dict[str, Any]) -> tuple[bool, str | None, int, str]:
    if not job.url.strip():
        return False, None, 0, "No direct job/application URL supplied by source."

    if is_sales_role(job, profile):
        allowed, note = sales_market_fit(job, profile)
        if not allowed:
            return False, "Sales — Israel / Hebrew / Entry-Mid", 0, note
        track, points = determine_track(job, profile)
        if not track:
            return False, None, points, "Could not map sales role to configured sales track."
        if not is_recent_enough(job, int(os.getenv("LOOKBACK_DAYS", "14"))):
            return False, track, points, "Posting is older than the configured lookback window."
        return True, track, points, note

    non_target_reason = _non_target_title_reason(job.title)
    if non_target_reason:
        return False, None, 0, non_target_reason

    track, track_points = determine_track(job, profile)
    if not track:
        return False, None, 0, "Job title does not identify a target Operations, Program/Project or Customer Operations role."

    _, allowed, loc_note = location_fit(job)
    if not allowed:
        return False, track, track_points, loc_note
    if not is_recent_enough(job, int(os.getenv("LOOKBACK_DAYS", "14"))):
        return False, track, track_points, "Posting is older than the configured lookback window."
    return True, track, track_points, loc_note


def candidate_sort_key(item: tuple[Job, str, int, str], profile: dict[str, Any]) -> tuple[Any, ...]:
    job, track, points, _ = item
    group = next((x.get("group") for x in profile.get("role_tracks", []) if x.get("name") == track), "Operations")
    operations_first = 0 if group != "Sales" else 1

    # Prefer roles with a confirmed Spanish work location before generic remote jobs.
    # Barcelona is the most local preference; other Spain-based roles follow; remote
    # roles with unconfirmed country eligibility are assessed only after those.
    location_points, location_allowed, location_note = location_fit(job)
    location_text = normalise(job.location)
    if location_allowed and not location_note.startswith("NEEDS_EMPLOYER_CONFIRMATION:"):
        location_priority = 0 if "barcelona" in location_text else 1
    else:
        location_priority = 2

    priority = track_priority(track, profile)
    posted_sort = job.posted_at or "0000-00-00"
    # Within each location tier, prefer stronger title signals and higher-priority tracks.
    return (
        operations_first,
        location_priority,
        -location_points,
        -points,
        -priority,
        tuple(-ord(c) for c in posted_sort),
        -len(job.description),
    )


def diversify_candidates(
    candidates: list[tuple[Job, str, int, str]],
    max_per_company: int = 5,
) -> list[tuple[Job, str, int, str]]:
    """Round-robin by employer so a large ATS board cannot consume the AI quota."""
    if max_per_company <= 0:
        return list(candidates)
    grouped: OrderedDict[str, deque[tuple[Job, str, int, str]]] = OrderedDict()
    for item in candidates:
        company_key = normalise(item[0].company) or "unknown"
        grouped.setdefault(company_key, deque()).append(item)
    diversified: list[tuple[Job, str, int, str]] = []
    while grouped:
        exhausted = []
        for company_key, queue in grouped.items():
            if queue:
                diversified.append(queue.popleft())
            if not queue or sum(1 for row in diversified if normalise(row[0].company) == company_key) >= max_per_company:
                exhausted.append(company_key)
        for company_key in exhausted:
            grouped.pop(company_key, None)
    return diversified


def prioritize_digest_jobs(jobs: list[dict[str, Any]], profile: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    """Keep Operations first and cap Sales at the configured maximum."""
    sales_limit = int((profile.get("sales_preferences") or {}).get("max_sales_roles_in_daily_digest", 2))
    operations = [row for row in jobs if not str(row.get("track") or "").startswith("Sales")]
    sales = [row for row in jobs if str(row.get("track") or "").startswith("Sales")]
    operations.sort(key=lambda row: (int(row.get("score") or 0), str(row.get("posted_at") or "")), reverse=True)
    sales.sort(key=lambda row: (int(row.get("score") or 0), str(row.get("posted_at") or "")), reverse=True)
    desired_sales = min(sales_limit, limit)
    operations_target = max(0, limit - desired_sales)
    selected_operations = operations[:operations_target]
    selected_sales = sales[:desired_sales]
    selected = selected_operations + selected_sales
    if len(selected) < limit:
        remaining = limit - len(selected)
        selected.extend(operations[len(selected_operations):len(selected_operations) + remaining])
    return selected
