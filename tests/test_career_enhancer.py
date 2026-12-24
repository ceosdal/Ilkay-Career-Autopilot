from career_enhancer import build_ats_bundle, build_common_answers, build_cover_letter, build_humanized_templates

PROFILE = {
    "candidate_name": "İlkay Yıldız",
    "remote_only": True,
    "notice_period": "immediate",
    "availability": "open to full-time remote roles",
    "language": "English improving; Turkish native",
    "preferred_currencies": ["USD", "EUR"],
    "salary_preferences": {
        "USD": {"floor": 2500, "target": 3500, "ceiling": 5000},
        "EUR": {"floor": 2200, "target": 3200, "ceiling": 4600},
    },
    "portfolio_url": "https://example.com/portfolio",
    "github_url": "https://github.com/example",
    "skills": ["React", "TypeScript", "automation", "Git"],
    "strengths": ["ships quickly", "product thinking", "automation mindset"],
}

JOB = {
    "job_id": "abc123",
    "title": "Frontend Engineer",
    "company": "Acme",
    "location": "Remote",
    "remote": True,
    "currency": "USD",
    "salary_expectation": "3500 USD",
    "description": "React TypeScript remote role",
    "snippet": "Remote first",
}


def test_common_answers_are_human_and_complete():
    answers = build_common_answers(JOB, PROFILE)
    assert "tell_me_about_yourself" in answers
    assert "salary_expectation" in answers
    assert "remote" in answers["why_remote"].lower()
    assert "3500 USD" in answers["salary_expectation"]


def test_ats_bundle_extracts_fit_signals():
    bundle = build_ats_bundle(JOB, PROFILE)
    assert bundle["role"] == "Frontend Engineer"
    assert "React" in bundle["matched_skills"]
    assert "fit" in bundle["fit_summary"].lower()


def test_cover_letter_has_role_and_company():
    letters = build_cover_letter(JOB, PROFILE)
    assert "Acme" in letters["short"]
    assert "Frontend Engineer" in letters["medium"]
    assert "3500 USD" in letters["medium"]


def test_humanized_templates_exist():
    qna = build_humanized_templates(PROFILE)
    assert "introduce_yourself" in qna
    weakness = qna["weakness_answer"].lower()
    assert "focused" in weakness or "scope" in weakness or "progress" in weakness
