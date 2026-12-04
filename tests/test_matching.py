from job_agent.matching import (
    candidate_sort_key,
    diversify_candidates,
    is_candidate,
    is_sales_role,
    location_fit,
    prioritize_digest_jobs,
)
from job_agent.models import Job

PROFILE = {
    "target_salary_eur": 50000,
    "sales_preferences": {
        "enabled": True,
        "market_terms": ["Israel", "Israeli", "Israeli customers", "Israeli market"],
        "required_language": "Hebrew",
        "max_sales_roles_in_daily_digest": 2,
        "allowed_title_terms": [
            "sales development representative", "business development representative",
            "sales associate", "sales representative", "inside sales representative",
            "account executive", "account manager", "sales consultant", "sales executive",
        ],
        "excluded_title_terms": ["senior", "lead", "sales manager", "business development manager", "head", "director", "vp", "enterprise", "strategic"],
        "max_required_sales_experience_years": 3,
    },
    "role_tracks": [
        {"name": "Business Operations", "group": "Operations", "priority": 100, "keywords": ["business operations", "operations specialist", "operations analyst", "process improvement", "vendor operations", "product operations"]},
        {"name": "Program & Project Management", "group": "Operations", "priority": 98, "keywords": ["program manager", "project manager", "project coordinator"]},
        {"name": "AI, Automation & Trust Operations", "group": "Operations", "priority": 96, "keywords": ["ai operations", "trust and safety", "automation program manager"]},
        {"name": "Technical Account & Customer Operations", "group": "Operations", "priority": 88, "keywords": ["technical account manager", "customer success manager", "customer operations"]},
        {"name": "Sales — Israel / Hebrew / Entry-Mid", "group": "Sales", "priority": 55, "keywords": ["sales development representative", "business development representative", "sales associate", "account executive"]},
    ],
}


def test_spain_role_is_eligible():
    job = Job("test", "1", "Acme", "Business Operations Specialist", "Barcelona, Spain", "Improve global workflows and operational processes.", "https://example.com/jobs/1")
    score, allowed, note = location_fit(job)
    assert allowed is True
    assert score == 100
    assert "Barcelona" in note


def test_remote_europe_without_spain_eligibility_is_sent_for_employer_verification():
    job = Job("test", "2", "Acme", "Program Manager", "Remote - Europe", "Lead cross-functional projects.", "https://example.com/jobs/2", remote=True)
    score, allowed, note = location_fit(job)
    assert allowed is True
    assert score == 50
    assert note.startswith("NEEDS_EMPLOYER_CONFIRMATION:")


def test_remote_europe_with_explicit_spain_eligibility_is_allowed():
    job = Job("test", "3", "Acme", "Program Manager", "Remote - Europe", "Lead projects. Employees may work remotely from Spain.", "https://example.com/jobs/3", remote=True)
    score, allowed, note = location_fit(job)
    assert allowed is True
    assert score == 100
    assert "Spain" in note


def test_remote_us_only_is_excluded_even_when_remote_flag_is_true():
    job = Job("test", "us", "Acme", "Operations Program Manager", "Remote, United States", "Lead programs and improve operations.", "https://example.com/jobs/us", remote=True)
    score, allowed, note = location_fit(job)
    assert allowed is False
    assert score == 0
    assert "United States" in note


def test_remote_canada_and_uk_is_excluded():
    job = Job("test", "ca-uk", "Acme", "Operations Manager", "Remote, Canada; Remote, United Kingdom", "Run global operations.", "https://example.com/jobs/ca-uk", remote=True)
    _, allowed, note = location_fit(job)
    assert allowed is False
    assert "Canada" in note or "United Kingdom" in note


def test_israel_on_site_is_excluded():
    job = Job("test", "4", "Acme", "Business Operations Manager", "Tel Aviv, Israel", "Operations manager.", "https://example.com/jobs/4")
    _, allowed, _ = location_fit(job)
    assert allowed is False


def test_operations_specialist_is_primary_candidate():
    job = Job("test", "5", "Acme", "Operations Specialist", "Barcelona, Spain", "Improve workflows, process quality and vendor operations.", "https://example.com/jobs/5")
    candidate, track, _, _ = is_candidate(job, PROFILE)
    assert candidate is True
    assert track == "Business Operations"


def test_ai_product_operations_lead_is_included_by_title():
    job = Job("test", "ops-title", "Typeform", "AI Product Operations Lead", "Remote - Spain", "Own AI product operations, workflow improvement, stakeholder alignment and launch readiness.", "https://example.com/jobs/ops-title", remote=True)
    candidate, track, _, _ = is_candidate(job, PROFILE)
    assert candidate is True
    assert track == "Business Operations"


def test_strategy_and_operations_title_is_included():
    job = Job("test", "strategy-ops", "Acme", "Strategy & Operations Manager", "Barcelona, Spain", "Improve operating model and cross-functional delivery.", "https://example.com/jobs/strategy-ops")
    candidate, track, _, _ = is_candidate(job, PROFILE)
    assert candidate is True
    assert track == "Business Operations"


def test_body_only_keyword_does_not_make_software_engineer_an_operations_candidate():
    job = Job(
        "test", "engineer", "GitLab", "Intermediate Fullstack Engineer (Ruby/Vue.js), Growth",
        "Remote, United Kingdom",
        "Build software features. Work with stakeholders, improve operational processes, support business operations and collaborate cross-functionally.",
        "https://example.com/jobs/engineer", remote=True,
    )
    candidate, track, _, note = is_candidate(job, PROFILE)
    assert candidate is False
    assert track is None
    assert "non-target specialist" in note or "does not identify" in note


def test_body_only_operations_keywords_do_not_pass_title_gate():
    job = Job("test", "body-only", "Acme", "Finance Controller", "Barcelona, Spain", "Supports business operations, process improvement and program management.", "https://example.com/jobs/body-only")
    candidate, track, _, _ = is_candidate(job, PROFILE)
    assert candidate is False
    assert track is None


def test_program_manager_in_engineering_department_is_not_automatically_excluded():
    job = Job("test", "eng-pm", "Acme", "Technical Program Manager, Engineering Systems", "Remote - Europe", "Coordinate cross-functional technical programs and operational launches.", "https://example.com/jobs/eng-pm", remote=True)
    candidate, track, _, _ = is_candidate(job, PROFILE)
    assert candidate is True
    assert track == "Program & Project Management"


def test_hebrew_israel_market_sales_role_remote_from_spain_is_allowed():
    job = Job(
        "test", "6", "Acme", "Sales Development Representative", "Remote - Spain",
        "Own outbound for the Israeli market. Native Hebrew is required. 1-2 years of sales experience preferred.",
        "https://example.com/jobs/6", remote=True,
    )
    candidate, track, _, _ = is_candidate(job, PROFILE)
    assert candidate is True
    assert track == "Sales — Israel / Hebrew / Entry-Mid"


def test_sales_role_without_hebrew_relevance_is_excluded():
    job = Job("test", "7", "Acme", "Sales Associate", "Remote - Spain", "Manage the Israeli market and develop pipeline.", "https://example.com/jobs/7", remote=True)
    candidate, _, _, note = is_candidate(job, PROFILE)
    assert candidate is False
    assert "Hebrew" in note


def test_sales_for_non_israeli_market_is_excluded():
    job = Job("test", "8", "Acme", "Sales Development Representative", "Remote - Spain", "Native Hebrew required for the French market.", "https://example.com/jobs/8", remote=True)
    candidate, _, _, note = is_candidate(job, PROFILE)
    assert candidate is False
    assert "Israeli" in note or "Israel" in note


def test_sales_work_must_remain_in_spain():
    job = Job("test", "9", "Acme", "Sales Associate", "Tel Aviv, Israel", "Hebrew required to cover Israeli customers.", "https://example.com/jobs/9")
    candidate, _, _, note = is_candidate(job, PROFILE)
    assert candidate is False
    assert "Spain" in note


def test_sales_generic_remote_without_spain_eligibility_is_excluded():
    job = Job("test", "10", "Acme", "Sales Development Representative", "Remote", "Cover the Israeli market. Hebrew required. One year sales experience preferred.", "https://example.com/jobs/10", remote=True)
    candidate, _, _, note = is_candidate(job, PROFILE)
    assert candidate is False
    assert "Spain" in note


def test_senior_sales_roles_are_excluded():
    job = Job("test", "11", "Acme", "Senior Account Executive", "Remote - Spain", "Hebrew required for Israeli customers. 2 years sales experience.", "https://example.com/jobs/11", remote=True)
    candidate, _, _, note = is_candidate(job, PROFILE)
    assert candidate is False
    assert "entry-to-mid" in note


def test_sales_over_three_years_direct_sales_experience_is_excluded():
    job = Job("test", "12", "Acme", "Account Executive", "Remote - Spain", "Hebrew required for Israeli customers. 5 years of sales experience required.", "https://example.com/jobs/12", remote=True)
    candidate, _, _, note = is_candidate(job, PROFILE)
    assert candidate is False
    assert "more than 3 years" in note


def test_technical_account_manager_is_not_misclassified_as_sales():
    job = Job("test", "13", "Acme", "Technical Account Manager", "Barcelona, Spain", "Support enterprise customers with technical workflows.", "https://example.com/jobs/13")
    assert is_sales_role(job, PROFILE) is False


def test_candidate_diversification_caps_each_company():
    candidates = []
    for index in range(12):
        job = Job("test", str(index), "GitLab", "Operations Specialist", "Remote Europe", "Run operational processes.", f"https://example.com/gitlab/{index}", remote=True)
        candidates.append((job, "Business Operations", 30 - index, "Needs confirmation"))
    for index in range(3):
        job = Job("test", f"other-{index}", "Typeform", "Operations Analyst", "Remote Spain", "Improve business operations.", f"https://example.com/typeform/{index}", remote=True)
        candidates.append((job, "Business Operations", 20 - index, "Spain confirmed"))
    result = diversify_candidates(candidates, max_per_company=5)
    counts = {}
    for job, _track, _points, _note in result:
        counts[job.company] = counts.get(job.company, 0) + 1
    assert counts["GitLab"] == 5
    assert counts["Typeform"] == 3


def test_digest_reserves_maximum_two_sales_slots_and_prioritises_operations():
    rows = ([{"track": "Business Operations", "score": 80, "title": f"Ops {i}"} for i in range(10)]
            + [{"track": "Sales — Israel / Hebrew / Entry-Mid", "score": 99, "title": f"Sales {i}"} for i in range(5)])
    selected = prioritize_digest_jobs(rows, PROFILE, 10)
    sales = [x for x in selected if x["track"].startswith("Sales")]
    operations = [x for x in selected if not x["track"].startswith("Sales")]
    assert len(selected) == 10
    assert len(sales) == 2
    assert len(operations) == 8

def test_candidate_sort_prioritizes_barcelona_over_unconfirmed_remote():
    barcelona = Job(
        "company-board", "barcelona-1", "Seqera", "Business Operations Analyst",
        "Barcelona, Spain", "Business Operations team.", "https://example.com/barcelona",
    )
    remote = Job(
        "remote", "remote-1", "Mecka", "Partner Operations Manager",
        "Remote (eligibility to verify)", "Partner operations team.",
        "https://example.com/remote", remote=True,
    )
    candidates = [
        (remote, "Business Operations", 40, "Needs employer confirmation"),
        (barcelona, "Business Operations", 35, "Barcelona confirmed"),
    ]
    ordered = sorted(candidates, key=lambda item: candidate_sort_key(item, PROFILE))
    assert ordered[0][0].company == "Seqera"


def test_candidate_sort_prioritizes_spain_based_roles_over_unconfirmed_remote():
    madrid = Job(
        "company-board", "madrid-1", "Cabify", "Operational Excellence Specialist",
        "Madrid, Spain", "Operational excellence team.", "https://example.com/madrid",
    )
    remote = Job(
        "remote", "remote-2", "Remote Co", "Operations Specialist",
        "Remote", "Operations team.", "https://example.com/remote-2", remote=True,
    )
    candidates = [
        (remote, "Business Operations", 45, "Needs employer confirmation"),
        (madrid, "Business Operations", 35, "Spain confirmed"),
    ]
    ordered = sorted(candidates, key=lambda item: candidate_sort_key(item, PROFILE))
    assert ordered[0][0].company == "Cabify"


def test_business_analyst_operations_title_is_recognized():
    job = Job(
        "company-board", "veepee-1", "Veepee", "Business Analyst Operations",
        "Barcelona, Spain", "Strategic partner to operations teams.",
        "https://example.com/veepee",
    )
    candidate, track, _points, _note = is_candidate(job, PROFILE)
    assert candidate is True
    assert track == "Business Operations"


def test_revenue_strategy_operations_title_is_recognized_as_operations_not_sales():
    job = Job(
        "company-board", "airwallex-1", "Airwallex", "Manager, Revenue Strategy & Operations",
        "Barcelona, Spain", "Revenue strategy and operations.", "https://example.com/airwallex",
    )
    assert is_sales_role(job, PROFILE) is False
    candidate, track, _points, _note = is_candidate(job, PROFILE)
    assert candidate is True
    assert track == "Business Operations"

