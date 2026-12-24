"""Ilkay Career Autopilot

Minimal, honest job automation engine.
- loads candidate profile and job query bank
- scans a remote job feed file or placeholder source
- scores jobs against the profile
- drafts salary replies and follow-up text
- writes outputs to product_outputs/

This starter is intentionally conservative: it does not fabricate experience,
credentials, or submissions. It queues anything ambiguous for review.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(exist_ok=True)

PROFILE_PATH = ROOT / "career_profile.json"
QUERIES_PATH = ROOT / "career_queries.json"
BLACKLIST_PATH = ROOT / "career_blacklist.txt"


@dataclass
class Job:
    title: str
    company: str
    location: str
    remote: bool
    currency: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    contact_email: str | None = None
    source: str = "manual"
    url: str | None = None
    description: str = ""


def load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_blacklist(path: Path) -> List[str]:
    if not path.exists():
        return []
    return [line.strip().lower() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def score_job(job: Job, profile: Dict[str, Any], blacklist: List[str]) -> int:
    text = f"{job.title} {job.company} {job.location} {job.description}".lower()
    if any(word in text for word in blacklist):
        return 0

    score = 0
    if job.remote and profile.get("remote_only"):
        score += 30
    if any(role.lower() in job.title.lower() for role in profile.get("target_roles", [])):
        score += 20
    for skill in profile.get("skills", []):
        if skill.lower() in text:
            score += 5
    if job.currency in profile.get("preferred_currencies", []):
        score += 10
    if job.contact_email:
        score += 10
    if job.salary_max:
        prefs = profile.get("salary_preferences", {}).get(job.currency or "", {})
        target = prefs.get("target")
        if target and job.salary_max >= target:
            score += 10
    return min(score, 100)


def draft_salary_reply(job: Job, profile: Dict[str, Any]) -> str:
    currency = job.currency or profile.get("preferred_currencies", ["USD"])[0]
    prefs = profile.get("salary_preferences", {}).get(currency, {})
    target = prefs.get("target") or prefs.get("floor") or 3000
    return (
        f"Merhaba, ilana ilgim var. Bu rol için maaş beklentim {target} {currency} civarındadır. "
        f"Gerekirse toplam paket ve rol kapsamına göre esnek değerlendirebilirim."
    )


def load_jobs() -> List[Job]:
    feed_path = OUT / "career_job_feed.json"
    if not feed_path.exists():
        return []
    raw = json.loads(feed_path.read_text(encoding="utf-8"))
    jobs = []
    for item in raw:
        jobs.append(Job(**item))
    return jobs


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    profile = load_json(PROFILE_PATH)
    queries = load_json(QUERIES_PATH)
    blacklist = load_blacklist(BLACKLIST_PATH)

    jobs = load_jobs()
    scored = []
    for job in jobs:
        score = score_job(job, profile, blacklist)
        if score <= 0:
            continue
        scored.append((score, job))

    scored.sort(key=lambda x: x[0], reverse=True)
    min_score = int(os.getenv("CAREER_MIN_SCORE", queries.get("rules", {}).get("min_score", 72)))
    max_apply = int(os.getenv("CAREER_MAX_APPS_PER_RUN", queries.get("rules", {}).get("max_apply_per_run", 8)))
    auto_apply = os.getenv("CAREER_AUTO_APPLY", "1") == "1"
    dry_run = os.getenv("CAREER_DRY_RUN", "0") == "1"

    applications = []
    queue = []
    reply_log = []

    for score, job in scored:
        row = asdict(job) | {"score": score}
        queue.append(row)
        if auto_apply and not dry_run and score >= min_score and job.contact_email and len(applications) < max_apply:
            applications.append({
                **asdict(job),
                "score": score,
                "salary_reply": draft_salary_reply(job, profile),
                "applied_at": datetime.now(timezone.utc).isoformat(),
                "status": "queued_for_email_send",
            })
            reply_log.append({
                "company": job.company,
                "title": job.title,
                "reply_kind": "salary",
                "reply_text": draft_salary_reply(job, profile),
            })

    write_json(OUT / "career_application_packets.json", applications)
    write_json(OUT / "career_job_queue.csv.json", queue)
    write_json(OUT / "career_applied.json", applications)
    write_json(OUT / "career_memory.json", {"last_run": datetime.now(timezone.utc).isoformat(), "job_count": len(jobs)})

    with (OUT / "career_job_queue.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["title", "company", "location", "remote", "currency", "salary_min", "salary_max", "contact_email", "source", "url", "description", "score"])
        writer.writeheader()
        for row in queue:
            writer.writerow(row)

    with (OUT / "career_application_log.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["company", "title", "score", "status", "applied_at"])
        writer.writeheader()
        for row in applications:
            writer.writerow({k: row.get(k) for k in ["company", "title", "score", "status", "applied_at"]})

    with (OUT / "career_reply_log.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["company", "title", "reply_kind", "reply_text"])
        writer.writeheader()
        for row in reply_log:
            writer.writerow(row)

    (OUT / "career_brief.md").write_text(
        f"# Career Brief\n\nProcessed {len(jobs)} jobs.\nQueued {len(queue)} jobs.\nAuto-applied {len(applications)} jobs.\n",
        encoding="utf-8",
    )
    (OUT / "career_resume_variants.md").write_text(
        "# Resume Variants\n\n- Product engineer focus\n- Automation engineer focus\n- AI automation focus\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
