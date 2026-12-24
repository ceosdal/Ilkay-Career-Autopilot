from career_autopilot_engine import Job, build_resume_variants, build_salary_expectation, classify_reply, score_job

PROFILE = {
    "candidate_name": "İlkay Yıldız",
    "remote_only": True,
    "preferred_currencies": ["USD", "EUR"],
    "salary_preferences": {
        "USD": {"floor": 2500, "target": 3500, "ceiling": 5000},
        "EUR": {"floor": 2200, "target": 3200, "ceiling": 4600},
    },
    "target_roles": ["Frontend Engineer", "Full Stack Engineer"],
    "skills": ["React", "TypeScript", "Git", "automation"],
    "portfolio_url": "https://example.com/portfolio",
    "github_url": "https://github.com/example",
}


def test_classify_reply():
    assert classify_reply("Interview", "Let's schedule a call") == "interview"
    assert classify_reply("Offer", "Congratulations, here is the offer") == "offer"
    assert classify_reply("Rejected", "Unfortunately, not selected") == "rejection"


def test_salary_expectation_uses_currency_target():
    job = Job(job_id="1", title="Frontend Engineer", company="Acme", location="Remote", remote=True, currency="USD")
    assert build_salary_expectation(job, PROFILE) == "3500 USD"


def test_score_job_rewards_remote_and_fit():
    job = Job(
        job_id="1",
        title="Senior Frontend Engineer",
        company="Acme",
        location="Remote",
        remote=True,
        currency="USD",
        contact_email="jobs@acme.com",
        description="React TypeScript automation product role",
        snippet="Remote first",
    )
    score = score_job(job, PROFILE, blacklist=set(), queries={"rules": {"prefer_benefits": True}})
    assert score > 0
    assert score <= 100


def test_score_job_blocks_blacklist():
    job = Job(job_id="2", title="Volunteer Developer", company="BadCo", location="Remote", remote=True)
    score = score_job(job, PROFILE, blacklist={"volunteer"}, queries={"rules": {}})
    assert score == 0


def test_resume_variants_contains_role_sections():
    text = build_resume_variants(PROFILE)
    assert "Product engineer" in text
    assert "Automation engineer" in text
    assert "AI automation engineer" in text
