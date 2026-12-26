from career_autopilot_engine import Job, build_packets, build_resume_variants, load_profile, load_queries, profile_skill_string


def test_profile_skill_string_handles_list_profiles():
    profile = {"skills": ["Python", "SQL", "React", "Git"]}
    assert profile_skill_string(profile, limit=2) == "Python, SQL"


def test_build_packets_creates_a_packet():
    profile = load_profile()
    queries = load_queries()
    job = Job(
        job_id="demo",
        title="Remote Software Engineer",
        company="Open Opportunities",
        location="Remote",
        remote=True,
        description="Build useful systems.",
    )
    packets = build_packets([job], profile, queries)
    assert packets, "expected at least one packet"
    assert packets[0]["title"] == "Remote Software Engineer"
    assert "resume_notes" in packets[0]


def test_build_resume_variants_contains_candidate_name():
    profile = load_profile()
    job = Job(
        job_id="demo",
        title="Remote Software Engineer",
        company="Open Opportunities",
        location="Remote",
        remote=True,
    )
    text = build_resume_variants(job, profile)
    assert profile["candidate_name"] in text
