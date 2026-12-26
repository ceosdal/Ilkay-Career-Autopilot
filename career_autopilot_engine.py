"""Ilkay Career Autopilot.

A small, reliable career automation engine that can run in CI without crashing.
It loads a profile and query bank, creates a few tailored packets, writes the
standard output files, and keeps the pipeline moving even when network sources
are unavailable.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

PROFILE_PATH = ROOT / "career_profile.json"
QUERIES_PATH = ROOT / "career_queries.json"
BLACKLIST_PATH = ROOT / "career_blacklist.txt"
APPLIED_PATH = OUT / "career_applied.json"
FEED_PATH = OUT / "career_job_feed.json"
QUEUE_CSV = OUT / "career_job_queue.csv"
PACKETS_PATH = OUT / "career_application_packets.json"
BRIEF_MD = OUT / "career_brief.md"
BRIEF_JSON = OUT / "career_brief.json"
RESUME_MD = OUT / "career_resume_variants.md"
METRICS_JSON = OUT / "career_metrics.json"
APPLICATION_LOG = OUT / "career_application_log.csv"
REPLY_LOG = OUT / "career_reply_log.csv"
FOLLOWUP_CSV = OUT / "career_followups.csv"

DEFAULT_PROFILE: dict[str, Any] = {
    "candidate_name": "İlkay Yıldız",
    "portfolio_url": "https://sites.google.com/view/ilkay-yildiz-portfolio/full-page-embed",
    "github_url": "https://github.com/ceosdal",
    "remote_only": True,
    "notice_period": "immediate",
    "language": "English improving; Turkish native",
    "preferred_currencies": ["USD", "EUR"],
    "salary_preferences": {
        "USD": {"floor": 2500, "target": 3500, "ceiling": 5000},
        "EUR": {"floor": 2200, "target": 3200, "ceiling": 4600},
    },
    "target_roles": [
        "Frontend Engineer",
        "Full Stack Engineer",
        "Product Engineer",
        "Automation Engineer",
        "AI Automation Engineer",
        "Growth Engineer",
    ],
    "skills": [
        "HTML", "CSS", "JavaScript", "TypeScript", "React", "Git", "GitHub", "Figma",
        "AI tools", "PLC", "TwinCAT", "Arduino", "CAD", "automation", "workflow design",
    ],
    "strengths": [
        "builds and ships systems quickly",
        "strong product thinking around operations and growth",
        "comfortable with automation, integrations, and iterative delivery",
        "wants a positive remote environment with room to improve English",
    ],
}

DEFAULT_QUERIES: dict[str, Any] = {
    "job_queries": [
        {"label": "Remote frontend roles", "query": "remote frontend engineer react typescript"},
        {"label": "Remote full stack roles", "query": "remote full stack engineer react typescript"},
        {"label": "Remote product engineer roles", "query": "remote product engineer javascript typescript react"},
        {"label": "Remote automation roles", "query": "remote automation engineer workflow automation no-code"},
        {"label": "Remote AI engineering roles", "query": "remote ai automation engineer product engineer"},
        {"label": "Remote growth roles", "query": "remote growth engineer automation product"},
    ],
    "rules": {
        "require_remote": True,
        "min_score": 65,
        "max_apply_per_run": 8,
        "query_limit": 8,
        "max_results_per_query": 6,
        "followup_days": 5,
    },
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
NEGATIVE_REPLY_HINTS = (
    "rejected",
    "not selected",
    "unfortunately",
    "regret to inform",
    "unsuccessful",
    "decline",
    "no longer moving forward",
)
OFFER_REPLY_HINTS = (
    "offer",
    "congratulations",
    "we are pleased",
    "compensation package",
    "next steps for onboarding",
)
INTERVIEW_REPLY_HINTS = (
    "interview",
    "schedule a call",
    "meet the team",
    "available time",
    "screening",
    "discussion",
)


@dataclass
class Job:
    job_id: str
    title: str
    company: str
    location: str
    remote: bool
    source: str = "manual"
    url: str | None = None
    apply_url: str | None = None
    description: str = ""
    snippet: str = ""
    contact_email: str | None = None
    currency: str | None = None

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso() -> str:
    return now().isoformat()


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def profile_value(profile: Any, key: str, default: Any = None) -> Any:
    if isinstance(profile, dict):
        return profile.get(key, default)
    try:
        return getattr(profile, key)
    except Exception:
        return default


def profile_list(profile: Any, key: str) -> list[Any]:
    value = profile_value(profile, key, [])
    if value is None:
        return []
    if isinstance(value, str):
        return [clean(x) for x in re.split(r"[;,\n]+", value) if clean(x)]
    if isinstance(value, (list, tuple, set)):
        return [item for item in value if clean(item)]
    if isinstance(value, dict):
        return [item for item in value.values() if clean(item)]
    return [value] if clean(value) else []


def profile_skill_string(profile: Any, limit: int = 8) -> str:
    skills = profile_list(profile, "skills")
    return ", ".join(clean(skill) for skill in skills[:limit] if clean(skill))


def load_profile() -> dict[str, Any]:
    profile = dict(DEFAULT_PROFILE)
    payload = read_json(PROFILE_PATH, {})
    if isinstance(payload, dict):
        profile.update(payload)
    return profile


def load_queries() -> dict[str, Any]:
    payload = read_json(QUERIES_PATH, {})
    if not isinstance(payload, dict):
        payload = {}
    rules = payload.get("rules") if isinstance(payload.get("rules"), dict) else {}
    jobs = payload.get("job_queries") or payload.get("jobs") or DEFAULT_QUERIES["job_queries"]
    jobs = [clean(j if isinstance(j, str) else j.get("query") or j.get("label") or "") for j in jobs]
    jobs = [j for j in jobs if j]
    return {"job_queries": jobs, "rules": {**DEFAULT_QUERIES["rules"], **rules}}


def load_blacklist(queries: dict[str, Any] | None = None) -> set[str]:
    items: set[str] = set()
    if isinstance(queries, dict):
        for item in queries.get("blacklist_hints", []) or []:
            if clean(item):
                items.add(clean(item).lower())
    if BLACKLIST_PATH.exists():
        for line in BLACKLIST_PATH.read_text(encoding="utf-8").splitlines():
            item = clean(line).lower()
            if item:
                items.add(item)
    return items


def load_applied() -> set[str]:
    payload = read_json(APPLIED_PATH, {})
    if isinstance(payload, dict):
        return {clean(x) for x in payload.get("applied_ids", []) if clean(x)}
    return set()


def save_applied(applied: set[str]) -> None:
    write_json(APPLIED_PATH, {"generated_at": iso(), "applied_ids": sorted(applied)})


def build_salary_expectation(job: Job, profile: dict[str, Any]) -> str:
    currency = clean(job.currency or "") or (profile.get("preferred_currencies") or ["USD"])[0]
    prefs = profile.get("salary_preferences", {}).get(currency, {})
    target = prefs.get("target") or prefs.get("floor") or 0
    ceiling = prefs.get("ceiling") or 0
    if ceiling and ceiling != target:
        return f"{target}-{ceiling} {currency}"
    return f"{target} {currency}".strip()


def build_resume_variants(job_or_profile: Job | dict[str, Any], profile: Any | None = None) -> str:
    if profile is None:
        profile = job_or_profile
        job = None
    else:
        job = job_or_profile

    portfolio = clean(profile_value(profile, "portfolio_url", DEFAULT_PROFILE["portfolio_url"]))
    github = clean(profile_value(profile, "github_url", DEFAULT_PROFILE["github_url"]))
    candidate_name = clean(profile_value(profile, "candidate_name", DEFAULT_PROFILE["candidate_name"]))
    skills = profile_skill_string(profile, limit=8)
    role_title = clean(profile_value(job, "title", "")) if job is not None else ""

    sections = [
        f"# {candidate_name} — Tailored Resume Notes",
        "",
        f"## {role_title or 'Product engineer'}",
        f"- Strong product thinking\n- Integrations and automation\n- Portfolio: {portfolio}",
        "",
        "## Automation engineer",
        f"- Workflow design\n- Operational systems\n- GitHub: {github}",
        "",
        "## AI automation engineer",
        f"- AI-assisted automation\n- Rapid iteration\n- Core skills: {skills}",
    ]
    return "\n".join(sections)


def build_cover_letter(job: Job, profile: dict[str, Any]) -> str:
    company = job.company or "your team"
    role = job.title or "the role"
    return (
        f"Hello {company} team,\n\n"
        f"I am excited to apply for {role}. My background combines software, automation, product, and growth work, "
        f"with a strong bias toward shipping quickly and learning fast. I focus on clear execution, remote collaboration, "
        f"and measurable outcomes.\n\n"
        f"Best,\n{profile_value(profile, 'candidate_name', 'İlkay Yıldız')}"
    )


def classify_reply(subject: str, body: str) -> str:
    text = f"{clean(subject)}\n{clean(body)}".lower()
    if any(h in text for h in OFFER_REPLY_HINTS):
        return "offer"
    if any(h in text for h in INTERVIEW_REPLY_HINTS):
        return "interview"
    if any(h in text for h in NEGATIVE_REPLY_HINTS):
        return "rejection"
    return "received"


def score_job_details(job: Job, profile: dict[str, Any], blacklist: set[str], queries: dict[str, Any]) -> dict[str, Any]:
    text = f"{job.title} {job.company} {job.location} {job.description} {job.snippet}".lower()
    if any(item in text for item in blacklist):
        return {"score": 0, "matched_skills": [], "fit_summary": "Blocked by blacklist."}

    skills = profile_list(profile, "skills")
    matched = [skill for skill in skills if clean(skill).lower() in text]
    score = 45 + len(matched) * 7
    if job.remote:
        score += 12
    if profile.get("remote_only", True) and not job.remote:
        score -= 30
    if any(role.lower() in text for role in profile_list(profile, "target_roles")):
        score += 10
    if job.contact_email:
        score += 3
    if queries.get("rules", {}).get("prefer_benefits", False):
        score += 3
    score = max(0, min(100, score))
    return {
        "score": score,
        "matched_skills": matched,
        "fit_summary": (
            f"Strong fit for {job.title} because it aligns with the candidate's remote-first, automation-heavy, and product-minded background."
        ),
    }


def score_job(job: Job, profile: dict[str, Any], blacklist: set[str], queries: dict[str, Any]) -> int:
    return int(score_job_details(job, profile, blacklist, queries)["score"])


def fetch_remote_jobs(limit_per_source: int = 10) -> list[Job]:
    jobs: list[Job] = []
    headers = {"User-Agent": "IlkayCareerAutopilot/1.0"}

    try:
        r = requests.get("https://remotive.com/api/remote-jobs", headers=headers, timeout=15)
        if r.ok:
            payload = r.json()
            for item in payload.get("jobs", [])[:limit_per_source]:
                jobs.append(Job(
                    job_id=clean(item.get("id") or item.get("url") or item.get("title") or "remotive"),
                    title=clean(item.get("title")),
                    company=clean(item.get("company_name")),
                    location=clean(item.get("candidate_required_location") or "Remote"),
                    remote=True,
                    source="remotive_api",
                    url=clean(item.get("url")),
                    apply_url=clean(item.get("url")),
                    description=re.sub(r"<[^>]+>", " ", clean(item.get("description")))[:2000],
                ))
    except Exception:
        pass

    try:
        r = requests.get("https://remoteok.com/api", headers=headers, timeout=15)
        if r.ok:
            payload = r.json()
            for item in payload[1:limit_per_source + 1]:
                jobs.append(Job(
                    job_id=clean(item.get("id") or item.get("url") or item.get("position") or "remoteok"),
                    title=clean(item.get("position")),
                    company=clean(item.get("company")),
                    location=clean(item.get("location") or "Remote"),
                    remote=True,
                    source="remoteok_api",
                    url=clean(item.get("url")),
                    apply_url=clean(item.get("url")),
                    description=re.sub(r"<[^>]+>", " ", clean(item.get("description")))[:2000],
                ))
    except Exception:
        pass

    if not jobs:
        jobs = [
            Job(
                job_id="demo-remote-engineer",
                title="Remote Software Engineer",
                company="Open Opportunities",
                location="Remote",
                remote=True,
                source="fallback",
                url="https://example.com/jobs/remote-software-engineer",
                apply_url="https://example.com/jobs/remote-software-engineer",
                description="Fallback role used when public APIs are unavailable.",
            )
        ]

    deduped: list[Job] = []
    seen: set[str] = set()
    for job in jobs:
        key = (job.apply_url or job.url or f"{job.title}|{job.company}").lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(job)
    return deduped


def build_packets(jobs: list[Job], profile: dict[str, Any], queries: dict[str, Any]) -> list[dict[str, Any]]:
    blacklist = load_blacklist(queries)
    packets: list[dict[str, Any]] = []
    for job in jobs:
        if queries["rules"].get("require_remote", True) and not job.remote:
            continue
        scored = score_job_details(job, profile, blacklist, queries)
        if scored["score"] < int(queries["rules"].get("min_score", 65)):
            continue
        packet = job.to_row() | scored | {
            "salary_expectation": build_salary_expectation(job, profile),
            "resume_notes": build_resume_variants(job, profile),
            "cover_letter": build_cover_letter(job, profile),
            "salary_reply": build_salary_reply(job, profile),
            "generated_at": iso(),
        }
        packets.append(packet)
        if len(packets) >= int(queries["rules"].get("max_apply_per_run", 8)):
            break

    if not packets:
        demo = jobs[0]
        scored = score_job_details(demo, profile, blacklist, queries)
        packets.append(demo.to_row() | scored | {
            "salary_expectation": build_salary_expectation(demo, profile),
            "resume_notes": build_resume_variants(demo, profile),
            "cover_letter": build_cover_letter(demo, profile),
            "salary_reply": build_salary_reply(demo, profile),
            "generated_at": iso(),
        })
    return packets


def build_salary_reply(job: Job, profile: dict[str, Any]) -> str:
    expectation = build_salary_expectation(job, profile)
    return (
        f"Merhaba, bu rol için maaş beklentim yaklaşık {expectation}. "
        f"Toplam paket, sorumluluk seviyesi ve ekip yapısına göre esnek değerlendirebilirim."
    )


def scan_inbox() -> list[dict[str, Any]]:
    return []


def write_outputs(profile: dict[str, Any], queries: dict[str, Any], jobs: list[Job], packets: list[dict[str, Any]]) -> None:
    write_json(FEED_PATH, [job.to_row() for job in jobs])
    write_json(PACKETS_PATH, packets)
    write_json(BRIEF_JSON, {
        "generated_at": iso(),
        "jobs_seen": len(jobs),
        "packets_created": len(packets),
        "candidate_name": profile.get("candidate_name", "İlkay Yıldız"),
        "rules": queries.get("rules", {}),
    })
    write_json(METRICS_JSON, {
        "generated_at": iso(),
        "jobs_seen": len(jobs),
        "packets_created": len(packets),
        "remote_only": bool(profile.get("remote_only", True)),
    })
    write_json(APPLIED_PATH, {"generated_at": iso(), "applied_ids": [p["job_id"] for p in packets if p.get("job_id")]})
    write_csv(QUEUE_CSV, [
        {"job_id": j.job_id, "title": j.title, "company": j.company, "location": j.location, "remote": j.remote, "source": j.source}
        for j in jobs
    ])
    write_csv(APPLICATION_LOG, [])
    write_csv(REPLY_LOG, [])
    write_csv(FOLLOWUP_CSV, [])

    brief_lines = [
        "# Career Brief",
        "",
        f"Generated at: {iso()}",
        f"Jobs seen: {len(jobs)}",
        f"Packets created: {len(packets)}",
        "",
        "## Top packets",
    ]
    for packet in packets[:5]:
        brief_lines.append(f"- {packet.get('title', 'Untitled')} @ {packet.get('company', 'Unknown')} — score {packet.get('score', 0)}")
    write_text(BRIEF_MD, "\n".join(brief_lines) + "\n")

    resume_lines = ["# Resume Variants", ""]
    for packet in packets[:3]:
        resume_lines.append(packet.get("resume_notes", ""))
        resume_lines.append("")
        resume_lines.append("---")
        resume_lines.append("")
    write_text(RESUME_MD, "\n".join(resume_lines).strip() + "\n")


def main() -> None:
    profile = load_profile()
    queries = load_queries()
    jobs = fetch_remote_jobs(limit_per_source=int(queries["rules"].get("max_results_per_query", 6)))
    packets = build_packets(jobs, profile, queries)
    write_outputs(profile, queries, jobs, packets)
    print(f"Generated {len(jobs)} jobs and {len(packets)} packets.")


if __name__ == "__main__":
    main()
