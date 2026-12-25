"""İlkay Kariyer Otopilotu v2 çalıştırıcısı."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from auto_apply_worker import (
    apply_via_playwright,
    fetch_public_remote_jobs,
    generate_tailored_pdf,
    resolve_apply_target,
    tailor_summary_with_llm,
)
from career_autopilot_engine import load_blacklist, load_profile, load_queries

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

APPLIED_V2_PATH = OUT / "v2_applied_ids.json"
LOG_V2_PATH = OUT / "v2_application_log.csv"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Sadece hedef rollerle eşleşen ilanlara başvur
TARGET_PATTERNS = (
    # AI & Data
    r"ai", r"artificial intelligence", r"ml", r"machine learning", r"llm",
    r"genai", r"generative ai", r"prompt engineer", r"data", r"analytics", r"analyst",
    r"bi", r"business intelligence", r"research", r"annotation", r"evaluator", r"rater",
    # Automation / Workflow / No-Code
    r"automation", r"automate", r"workflow", r"rpa", r"n8n", r"zapier", r"make\.com",
    r"no-code", r"nocode", r"low-code", r"lowcode", r"process", r"integration", r"api",
    # Software & Technical
    r"python", r"software", r"developer", r"engineer", r"engineering", r"backend",
    r"frontend", r"full[ -]?stack", r"devops", r"cloud", r"qa", r"quality assurance",
    r"test", r"technical", r"web", r"app", r"mobile", r"bot",
    # Product / Ops / Solutions / Growth
    r"product", r"operations", r"ops", r"revops", r"solutions", r"implementation",
    r"onboarding", r"support engineer", r"technical support", r"customer success",
    r"account manager", r"specialist", r"coordinator", r"consultant", r"growth",
    r"marketing automation", r"crm", r"digital transformation", r"it ", r"systems",
)

TARGET_RE = re.compile("|".join(TARGET_PATTERNS), re.IGNORECASE)

EXCLUDED_TITLE_PATTERNS = (
    "(h/f)", "h/f", "f/h", "(f/h)", "(m/w/d)", "m/w/d",
    "french", "italian", "german", "dutch", "spanish",
    "responsable", "commercial", "medical", "obstetrique", "obst?trique",
    "nurse", "doctor", "dentist", "driver", "warehouse", "cleaner", "cook", "chef",
)

def make_job_id(title: str, company: str, url: str) -> str:
    raw = f"{title.strip().lower()}|{company.strip().lower()}|{url.strip().lower()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def load_applied_v2() -> set[str]:
    if not APPLIED_V2_PATH.exists():
        return set()
    try:
        data = json.loads(APPLIED_V2_PATH.read_text(encoding="utf-8"))
        return set(data.get("applied_ids", []))
    except Exception:
        return set()


def save_applied_v2(applied: set[str]) -> None:
    APPLIED_V2_PATH.write_text(
        json.dumps(
            {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "total": len(applied),
                "applied_ids": sorted(applied),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def send_email_with_pdf(to_email: str, subject: str, body: str, pdf_path: Path) -> bool:
    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    email_user = os.getenv("EMAIL_USER", "")
    email_pass = os.getenv("EMAIL_PASS", "")
    if not (smtp_host and email_user and email_pass):
        return False

    msg = EmailMessage()
    msg["From"] = email_user
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    if pdf_path.exists():
        msg.add_attachment(
            pdf_path.read_bytes(),
            maintype="application",
            subtype="pdf",
            filename=pdf_path.name,
        )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
            server.starttls()
            server.login(email_user, email_pass)
            server.send_message(msg)
        return True
    except Exception:
        return False


def append_log_rows(rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    file_exists = LOG_V2_PATH.exists()
    fieldnames = [
        "timestamp",
        "job_id",
        "company",
        "title",
        "source",
        "channel",
        "status",
        "apply_url",
        "contact_email",
        "pdf_path",
    ]
    with LOG_V2_PATH.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerows(rows)


def is_blacklisted(text: str, blacklist: set[str]) -> bool:
    low = text.lower()
    return any(term in low for term in blacklist if term)


def is_target_role(title: str) -> bool:
    low = title.lower()
    if any(pat in low for pat in EXCLUDED_TITLE_PATTERNS):
        return False
    return bool(TARGET_RE.search(low))



# Dogrudan ATS panolari (0 yonlendirme, %100 direkt basvuru formu)
GREENHOUSE_BOARDS = (
    "anthropic", "openai", "scaleai", "vercel", "supabase", "zapier", "n8n",
    "retellai", "replit", "figma", "notion", "stripe", "datadog", "cloudflare",
    "gitlab", "airtable", "linear", "posthog", "raycast", "cohere",
)

LEVER_BOARDS = (
    "mistral", "huggingface", "langchain", "cursor", "perplexity", "runwayml",
    "midjourney", "elevenlabs", "sambanova", "modal", "anyscale",
)



def fetch_trulyremotework_jobs(limit: int = 30) -> list[dict[str, Any]]:
    import re
    import requests
    results: list[dict[str, Any]] = []
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get("https://trulyremotework.com/", headers=headers, timeout=20)
        if resp.status_code != 200:
            return results
        html = resp.text
        # Ilandaki dis basvuru veya detay linklerini yakala
        links = re.findall(r'href="(https?://[^"]+)"', html)
        seen = set()
        ats_keywords = ("breezy.hr", "lever.co", "workable.com", "ashbyhq.com", "greenhouse.io", "trulyremotework.com/jobs")
        for url in links:
            if url in seen:
                continue
            low = url.lower()
            if any(k in low for k in ats_keywords):
                seen.add(url)
                results.append({
                    "id": f"trw_{abs(hash(url))}",
                    "title": "Remote Role",
                    "company": "TrulyRemoteWork",
                    "url": url,
                    "source": "trulyremotework",
                    "location": "Remote",
                })
            if len(results) >= limit:
                break
    except Exception as exc:
        print(f"[v2] trulyremotework fetch error: {exc}")
    return results


LEVER_BOARDS = (
    "palantir", "mistral", "netlify", "plaid", "benchling",
    "webflow", "postman", "retool", "scale", "shieldai",
)

def fetch_lever_jobs(limit_per_board: int = 15) -> list[dict[str, Any]]:
    import requests
    results: list[dict[str, Any]] = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for board in LEVER_BOARDS:
        try:
            r = requests.get(
                f"https://api.lever.co/v0/postings/{board}?mode=json",
                headers=headers,
                timeout=10,
            )
            if r.status_code != 200:
                continue
            for j in r.json()[:limit_per_board]:
                apply_url = j.get("applyUrl") or j.get("hostedUrl") or ""
                if not apply_url:
                    continue
                cats = j.get("categories") or {}
                results.append({
                    "id": f"lever_{board}_{j.get('id', '')}",
                    "title": j.get("text", ""),
                    "company": board.capitalize(),
                    "url": apply_url,
                    "apply_url": apply_url,
                    "description": cats.get("location", ""),
                    "source": f"lever_{board}",
                })
        except Exception:
            continue
    return results

def fetch_direct_ats_jobs(limit_per_board: int = 15) -> list[dict[str, Any]]:
    import requests
    results: list[dict[str, Any]] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; IlkayCareerAutopilot/2.3)"}

    for board in GREENHOUSE_BOARDS:
        try:
            r = requests.get(
                f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
                headers=headers,
                timeout=10,
            )
            if r.status_code != 200:
                continue
            for j in (r.json().get("jobs") or [])[:limit_per_board]:
                loc = (j.get("location") or {}).get("name", "")
                if loc and "remote" not in loc.lower() and "anywhere" not in loc.lower() and "global" not in loc.lower():
                    continue
                results.append({
                    "title": j.get("title", ""),
                    "company": board.capitalize(),
                    "url": j.get("absolute_url", ""),
                    "apply_url": j.get("absolute_url", ""),
                    "description": loc,
                    "source": f"greenhouse_{board}",
                })
        except Exception:
            continue

    for board in LEVER_BOARDS:
        try:
            r = requests.get(
                f"https://api.lever.co/v0/postings/{board}?mode=json",
                headers=headers,
                timeout=10,
            )
            if r.status_code != 200:
                continue
            for j in (r.json() or [])[:limit_per_board]:
                loc = (j.get("categories") or {}).get("location", "")
                if loc and "remote" not in loc.lower() and "anywhere" not in loc.lower():
                    continue
                results.append({
                    "title": j.get("text", ""),
                    "company": board.capitalize(),
                    "url": j.get("hostedUrl", ""),
                    "apply_url": j.get("applyUrl") or j.get("hostedUrl", ""),
                    "description": j.get("descriptionPlain", "")[:1000],
                    "source": f"lever_{board}",
                })
        except Exception:
            continue

    return results


def main() -> None:
    profile = load_profile()
    queries = load_queries()
    blacklist = load_blacklist(queries)
    applied = load_applied_v2()

    max_apps = int(os.getenv("CAREER_MAX_APPS_PER_RUN", "100"))
    dry_run = os.getenv("CAREER_DRY_RUN", "0") == "1"

    jobs = (
        fetch_direct_ats_jobs(limit_per_board=25)
        + fetch_public_remote_jobs(limit_per_source=60)
        + fetch_trulyremotework_jobs(limit=30)
        + fetch_lever_jobs(limit_per_board=15)
    )
    jobs = [j for j in jobs if str(j.get('source', '')).lower() != 'remoteok_api']
    print(f"[v2] API'lerden cekilen toplam ilan: {len(jobs)}")

    logs: list[dict[str, Any]] = []
    processed = 0
    skipped_role = 0

    for job in jobs:
        if processed >= max_apps:
            break

        title = (job.get("title") or "").strip()
        company = (job.get("company") or "").strip()
        raw_url = (job.get("apply_url") or job.get("url") or "").strip()
        desc = (job.get("description") or "").strip()
        source = job.get("source", "api")

        if not title or not raw_url:
            continue

        job_id = make_job_id(title, company, raw_url)
        if job_id in applied:
            continue

        if not is_target_role(title):
            skipped_role += 1
            continue

        if is_blacklisted(f"{title} {company} {desc}", blacklist):
            continue

        # Gerçek ATS linkini veya mailto e-postasını çöz
        resolved_url, mailto_email = resolve_apply_target(raw_url)
        emails = EMAIL_RE.findall(desc)
        contact_email = mailto_email or (emails[0].lower() if emails else "")

        summary, cover_letter = tailor_summary_with_llm(title, company, desc, profile)
        pdf_path = generate_tailored_pdf(job_id, title, company, summary, profile)

        channel = "none"
        status = "skipped"

        if dry_run:
            channel = "dry_run"
            status = "simulated"
        elif contact_email:
            channel = "email_smtp_pdf"
            ok = send_email_with_pdf(
                contact_email,
                f"Application: {title} - {profile.get('candidate_name', 'Ilkay Yildiz')}",
                cover_letter,
                pdf_path,
            )
            status = "submitted_email" if ok else "error_smtp_send"
        else:
            channel = "ats_playwright"
            status = apply_via_playwright(resolved_url, pdf_path, cover_letter, profile)

        if status in ("submitted_email", "submitted_ats", "simulated"):
            applied.add(job_id)

        logs.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "job_id": job_id,
            "company": company,
            "title": title,
            "source": source,
            "channel": channel,
            "status": status,
            "apply_url": resolved_url or raw_url,
            "contact_email": contact_email,
            "pdf_path": str(pdf_path.relative_to(ROOT)),
        })
        processed += 1

    append_log_rows(logs)
    save_applied_v2(applied)
    print(f"[v2] Rol filtresiyle elenen: {skipped_role} | Islenen: {processed} | Toplam kayitli basvuru: {len(applied)}")


if __name__ == "__main__":
    main()
