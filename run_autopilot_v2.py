"""Ilkay Career Autopilot v2 runner.

This runner discovers jobs, deduplicates by canonical URL and job fingerprint,
creates tailored PDFs, and submits via email or ATS Playwright.
"""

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

import requests

from auto_apply_worker import (
    apply_via_playwright,
    canonicalize_url,
    fetch_public_remote_jobs,
    generate_tailored_pdf,
    resolve_apply_target,
    tailor_summary_with_llm,
)
from career_autopilot_engine import load_blacklist, load_profile, load_queries

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

APPLIED_PATH = OUT / "applied_urls.json"
LOG_PATH = OUT / "v2_application_log.csv"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

TARGET_PATTERNS = (
    # AI & Data
    r"\bai\b", r"artificial intelligence", r"\bml\b", r"machine learning", r"\bllm\b",
    r"genai", r"generative ai", r"prompt engineer", r"data", r"analytics", r"analyst",
    r"\bbi\b", r"business intelligence", r"research", r"annotation", r"evaluator", r"rater",
    # Automation / Workflow / No-Code
    r"automation", r"automate", r"workflow", r"\brpa\b", r"n8n", r"zapier", r"make\.com",
    r"no-code", r"nocode", r"low-code", r"lowcode", r"process", r"integration", r"api",
    # Software & Technical
    r"python", r"software", r"developer", r"engineer", r"engineering", r"backend",
    r"frontend", r"full[ -]?stack", r"devops", r"cloud", r"\bqa\b", r"quality assurance",
    r"test", r"technical", r"web", r"app", r"mobile", r"bot",
    # Product / Ops / Solutions / Growth
    r"product", r"operations", r"\bops\b", r"revops", r"solutions", r"implementation",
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

GREENHOUSE_BOARDS = (
    "anthropic", "openai", "scaleai", "vercel", "supabase", "zapier", "n8n",
    "retellai", "replit", "figma", "notion", "stripe", "datadog", "cloudflare",
    "gitlab", "airtable", "linear", "posthog", "raycast", "cohere",
)
LEVER_BOARDS = (
    "palantir", "mistral", "netlify", "plaid", "benchling",
    "webflow", "postman", "retool", "scale", "shieldai",
)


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


def make_job_id(title: str, company: str, url: str) -> str:
    raw = f"{title.strip().lower()}|{company.strip().lower()}|{canonicalize_url(url).lower()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def load_applied_state() -> dict[str, Any]:
    data = read_json(APPLIED_PATH, {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("updated_at", iso())
    data.setdefault("submitted_urls", [])
    data.setdefault("submitted_job_ids", [])
    data.setdefault("submitted_emails", [])
    data.setdefault("manual_review_urls", [])
    return data


def save_applied_state(data: dict[str, Any]) -> None:
    data["updated_at"] = iso()
    write_json(APPLIED_PATH, data)


def mark_submitted(applied: dict[str, Any], url: str, job_id: str, email: str | None = None) -> None:
    canonical = canonicalize_url(url)
    for candidate in {url, canonical}:
        if candidate and candidate not in applied["submitted_urls"]:
            applied["submitted_urls"].append(candidate)
    if job_id and job_id not in applied["submitted_job_ids"]:
        applied["submitted_job_ids"].append(job_id)
    if email and email not in applied["submitted_emails"]:
        applied["submitted_emails"].append(email)


def is_applied(applied: dict[str, Any], url: str, job_id: str, email: str | None = None) -> bool:
    canon = canonicalize_url(url)
    submitted_urls = set(applied.get("submitted_urls", []))
    submitted_jobs = set(applied.get("submitted_job_ids", []))
    submitted_emails = set(applied.get("submitted_emails", []))
    if canon and canon in submitted_urls:
        return True
    if url and url in submitted_urls:
        return True
    if job_id and job_id in submitted_jobs:
        return True
    if email and email in submitted_emails:
        return True
    return False


def send_email_with_pdf(to_email: str, subject: str, body: str, pdf_path: Path) -> bool:
    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    email_user = os.getenv("EMAIL_USER", "")
    email_pass = os.getenv("EMAIL_PASS", "")
    if not (smtp_host and email_user and email_pass and to_email):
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
    file_exists = LOG_PATH.exists()
    fieldnames = [
        "timestamp",
        "job_id",
        "company",
        "title",
        "source",
        "channel",
        "status",
        "apply_url",
        "canonical_apply_url",
        "contact_email",
        "pdf_path",
    ]
    with LOG_PATH.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerows(rows)


def is_blacklisted(text: str, blacklist: set[str]) -> bool:
    low = text.lower()
    return any(term in low for term in blacklist if term)


def is_target_role(title: str) -> bool:
    low = clean(title).lower()
    if not low:
        return False
    # Senior / Defense / Yonetici rollerini kesin ele
    exclude_terms = (
        "senior", "sr.", "sr ", "staff", "principal", "lead ", "tech lead",
        "director", "head of", "vp ", "vice president", "architect",
        "defense", "manager", "befristet", "phd", "10+ years", "8+ years"
    )
    if any(bad in low for bad in exclude_terms):
        return False
    include_terms = (
        "junior", "jr", "associate", "entry", "trainee", "intern",
        "automation", "workflow", "ai ", "n8n", "make", "zapier",
        "growth", "revops", "operations", "support", "solutions",
        "implementation", "onboarding", "qa", "test", "data", "sql",
        "python", "frontend", "front-end", "full stack", "fullstack",
        "web developer", "software engineer", "it ", "systems"
    )
    return any(good in low for good in include_terms)

def fetch_trulyremotework_jobs(limit: int = 30) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get("https://trulyremotework.com/", headers=headers, timeout=20)
        if resp.status_code != 200:
            return results
        html = resp.text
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
                    "apply_url": url,
                    "description": "Remote role surfaced from TrulyRemoteWork",
                    "source": "trulyremotework",
                    "location": "Remote",
                })
            if len(results) >= limit:
                break
    except Exception:
        pass
    return results


def fetch_direct_ats_jobs(limit_per_board: int = 15) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; IlkayCareerAutopilot/3.0)"}

    for board in GREENHOUSE_BOARDS:
        try:
            r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", headers=headers, timeout=12)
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
                    "location": loc or "Remote",
                })
        except Exception:
            continue

    for board in LEVER_BOARDS:
        try:
            r = requests.get(f"https://api.lever.co/v0/postings/{board}?mode=json", headers=headers, timeout=12)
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
                    "location": loc or "Remote",
                })
        except Exception:
            continue

    return results


def fetch_ashby_jobs(limit_per_board: int = 15) -> list[dict[str, Any]]:
    return []


def _select_remote_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for job in jobs:
        key = canonicalize_url(job.get("apply_url") or job.get("url") or "") or f"{clean(job.get('title'))}|{clean(job.get('company'))}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(job)
    return deduped



def load_seen_from_log() -> tuple[set[str], set[str]]:
    """v2_application_log.csv icindeki tum gorulmus URL ve job_id'leri yukler."""
    seen_urls: set[str] = set()
    seen_ids: set[str] = set()
    log_file = OUT / "v2_application_log.csv"
    if log_file.exists():
        try:
            with log_file.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    jid = clean(row.get("job_id"))
                    if jid:
                        seen_ids.add(jid)
                    for k in ("url", "resolved_url"):
                        u = clean(row.get(k))
                        if u:
                            seen_urls.add(u)
        except Exception:
            pass
    return seen_urls, seen_ids


def fetch_extra_remote_sources(limit_per_source: int = 40) -> list[dict[str, Any]]:
    """Jobicy, Himalayas ve RemoteOK gibi farkli sirketlerin dustugu acik API kaynaklarini tarar."""
    out: list[dict[str, Any]] = []
    headers = {"User-Agent": "IlkayCareerAutopilot/2.0 (+remote-job-discovery)"}

    # 1) Jobicy API (global remote)
    try:
        r = requests.get(f"https://jobicy.com/api/v2/remote-jobs?count={min(limit_per_source, 50)}", headers=headers, timeout=15)
        if r.ok:
            for j in r.json().get("jobs", []):
                url = clean(j.get("url"))
                title = clean(j.get("jobTitle"))
                company = clean(j.get("companyName")) or "Unknown"
                if url and title:
                    out.append({
                        "title": title,
                        "company": company,
                        "url": url,
                        "description": clean(j.get("jobExcerpt") or j.get("jobDescription"))[:1200],
                        "source": "jobicy_api",
                        "location": clean(j.get("jobGeo")) or "Remote Worldwide",
                    })
    except Exception:
        pass

    # 2) Himalayas API (startup & tech remote)
    try:
        r = requests.get(f"https://himalayas.app/jobs/api?limit={min(limit_per_source, 50)}", headers=headers, timeout=15)
        if r.ok:
            for j in r.json().get("jobs", []):
                url = clean(j.get("applicationLink") or j.get("guid"))
                title = clean(j.get("title"))
                company = clean(j.get("companyName")) or "Unknown"
                locs = j.get("locationRestrictions") or []
                loc_str = ", ".join(locs) if isinstance(locs, list) and locs else "Remote Worldwide"
                if url and title:
                    out.append({
                        "title": title,
                        "company": company,
                        "url": url,
                        "description": clean(j.get("excerpt") or j.get("description"))[:1200],
                        "source": "himalayas_api",
                        "location": loc_str,
                    })
    except Exception:
        pass

    # 0) WeWorkRemotely RSS (global remote programming/devops)
    try:
        import xml.etree.ElementTree as ET
        r = requests.get("https://weworkremotely.com/categories/remote-programming-jobs.rss", headers=headers, timeout=15)
        if r.ok and r.text:
            root = ET.fromstring(r.text)
            for item in root.findall(".//item")[:limit_per_source]:
                raw_title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if ":" in raw_title:
                    comp, role = [x.strip() for x in raw_title.split(":", 1)]
                else:
                    comp, role = "WeWorkRemotely", raw_title
                if comp and role and link:
                    out.append({
                        "company": comp,
                        "title": role,
                        "source": "weworkremotely_rss",
                        "location": "Remote Worldwide",
                        "url": link,
                    })
    except Exception:
        pass

    # 3) RemoteOK API
    try:
        r = requests.get("https://remoteok.com/api", headers=headers, timeout=15)
        if r.ok:
            items = r.json()
            if isinstance(items, list):
                for j in items[1 : limit_per_source + 1]:
                    if not isinstance(j, dict):
                        continue
                    url = clean(j.get("apply_url") or j.get("url"))
                    title = clean(j.get("position"))
                    company = clean(j.get("company")) or "Unknown"
                    if url and title:
                        out.append({
                            "title": title,
                            "company": company,
                            "url": url,
                            "description": clean(j.get("description"))[:1200],
                            "source": "remoteok_api",
                            "location": clean(j.get("location")) or "Remote Worldwide",
                        })
    except Exception:
        pass

    return out




def is_truly_global_remote(title: str, location: str = "", description: str = "") -> bool:
    """Ilani sadece basliktan degil lokasyon ve aciklama metninden de kontrol ederek US-only / tek ulke kisitlarini eler."""
    loc = (location or "").lower()
    desc = (description or "").lower()
    blob = f"{title} {loc} {desc}".lower()

    strict_region_bans = (
        "us only", "usa only", "u.s. only", "u.s.a. only", "united states only",
        "must reside in the us", "must live in the us", "based in the us",
        "authorized to work in the us", "work authorization in the united states",
        "must be located in the united states", "us citizens only", "us citizen only",
        "us persons only", "remote - us", "remote (us)", "us remote", "usa remote",
        "canada only", "must reside in canada", "uk only", "must reside in the uk",
        "united kingdom only", "eu only", "eea only", "must be in the eu",
        "germany only", "german based", "france only", "spain only", "australia only",
        "brazil only", "latam only", "apac only", "americas only", "north america only",
        "singapore only", "japan only", "south korea only", "india only",
    )
    if any(b in blob for b in strict_region_bans):
        return False

    # Acikca tek ulke yazan lokasyon alanlarini ele (worldwide/anywhere yoksa)
    positive_global = ("worldwide", "anywhere", "global", "remote - global", "all countries", "work from anywhere", "distributed", "emea", "turkey", "t?rkiye")
    if loc and not any(g in loc for g in positive_global):
        single_country_locs = ("united states", "usa", "us,", ", us", "canada", "united kingdom", "uk,", ", uk", "germany", "france", "spain", "berlin", "london", "munich", "new york", "san francisco", "california", "texas")
        if any(sc in loc for sc in single_country_locs):
            return False

    return True


def sync_onay_listesi_md() -> None:
    """Sadece junior / yeni mezun / apprentice / fellowship / automation / AI / ops seviyesindeki worldwide ilanlari listeler."""
    from datetime import datetime
    from urllib.parse import quote_plus

    log_file = OUT / "v2_application_log.csv"
    md_file = OUT / "ilkay_onay_listesi.md"
    if not log_file.exists():
        return

    with log_file.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        sample = list(csv.reader(f))
    if not sample:
        return

    header = [c.strip().lower() for c in sample[0]]
    has_header = any(k in header for k in ("company", "title", "url", "job_id", "timestamp"))

    raw_rows: list[dict[str, str]] = []
    if has_header:
        for raw in sample[1:]:
            if not raw:
                continue
            d = {header[i]: raw[i].strip() for i in range(min(len(header), len(raw)))}
            comp = d.get("company") or ""
            title = d.get("title") or d.get("role") or ""
            url = d.get("resolved_url") or d.get("url") or d.get("apply_url") or ""
            ts = d.get("timestamp") or d.get("ts") or ""
            src = d.get("source") or ""
            if comp and title and url:
                raw_rows.append({"ts": ts, "company": comp, "title": title, "source": src, "url": url})
    else:
        for raw in sample:
            if len(raw) >= 8 and raw[2].strip() and raw[3].strip():
                url = (raw[8].strip() if len(raw) > 8 and raw[8].strip().startswith("http") else raw[7].strip())
                if url.startswith("http"):
                    raw_rows.append({
                        "ts": raw[0].strip(),
                        "company": raw[2].strip(),
                        "title": raw[3].strip(),
                        "source": raw[4].strip() if len(raw) > 4 else "",
                        "url": url,
                    })

    # KESIN ELEME: Kidemli / yonetici / tek ulke kisitli roller
    hard_ban = (
        "senior", "sr.", "sr ", "lead", "tech lead", "principal", "staff",
        "architect", "director", "head of", "vp ", "vice president", "chief",
        "manager", "5+ year", "5+ yr", "7+ year", "10+ year",
        "defense", "clearance", "us only", "usa only", "united states only",
        "us remote", "usa remote", "us based", "us-based", "usa based",
        "canada only", "canada based", "uk only", "uk based", "uk-based",
        "germany only", "german based", "germany based", "france only",
        "spain only", "brazil only", "netherlands", "singapore", "south korea",
        "japan", "eu only", "eu-only", "eea only", "apac only", "latam only",
        "americas only", "north america", "australia only", "europe", "emea", "berlin",
        "munich", "london", "counsel", "legal", "attorney", "casino", "gambling",
    )

    # SADECE BU SEVIYELERE UYANLAR (Junior, Yeni Mezun, Egitim+Maas programlari, Entry/Associate)
    level_keywords = (
        "junior", "jr.", "jr ", "associate", "entry", "entry-level", "new grad",
        "graduate", "grad program", "university grad", "early career",
        "intern", "internship", "paid intern", "trainee", "apprentice",
        "apprenticeship", "fellow", "fellowship", "residency", "resident",
        "rotational", "academy", "bootcamp", "launchpad", "accelerator",
        "assistant", "coordinator", "specialist", "analyst", "support",
        "operations", "ops",
    )

    # Ilkay'in teknik gucu (Mekatronik + Yazilim + Otomasyon + AI)
    skill_boost = (
        "ai", "automation", "workflow", "python", "sql", "data", "no-code",
        "low-code", "api", "developer", "engineer", "technical", "software",
        "backend", "qa", "testing", "robot", "embedded", "mechatronic",
        "solutions", "implementation", "integration",
    )

    raw_rows.reverse()
    seen_companies: set[str] = set()
    filtered_rows: list[dict[str, str]] = []

    for r in raw_rows:
        comp_key = r["company"].strip().lower()
        if not comp_key or comp_key in seen_companies:
            continue
        t_low = r["title"].lower()
        blob = (t_low + " " + r["company"].lower())

        # 1) Kidemli / tek ulke / manager kesin eleme
        if any(b in blob for b in hard_ban):
            continue

        # 2) Junior / yeni mezun / apprentice / associate / specialist / ops seviyesi sarti
        if not any(k in t_low for k in level_keywords):
            continue

        seen_companies.add(comp_key)

        score = 0
        if not is_truly_global_remote(r["title"], r.get("location", ""), ""):
            continue
        for w in ("fellow", "fellowship", "apprentice", "apprenticeship", "residency", "trainee", "graduate", "new grad", "early career", "intern", "academy", "bootcamp", "launchpad", "accelerator", "rotational"):
            if w in t_low:
                score += 10
        for w in ("junior", "associate", "entry"):
            if w in t_low:
                score += 6
        for w in skill_boost:
            if w in t_low:
                score += 3
        if r["source"] in ("jobicy_api", "himalayas_api", "remoteok_api", "remotive_api", "arbeitnow_api"):
            score += 4

        r["score"] = str(score)
        filtered_rows.append(r)

    filtered_rows.sort(key=lambda x: (int(x["score"]), x["ts"]), reverse=True)

    now_str = datetime.now().strftime("%d.%m.%Y %H:%M")
    baslik = "\u0130lkay Y\u0131ld\u0131z \u2014 Junior / Yeni Mezun / Global Remote Liste"
    lines = [
        f"# {baslik} ({now_str})",
        "",
        f"Sadece **Junior / Yeni Mezun / Associate / Fellowship / Apprentice / Trainee** seviyesindeki worldwide ilanlar \u00b7 \u015eirket ba\u015f\u0131na **1 ilan** \u00b7 Toplam farkl\u0131 \u015firket: **{len(filtered_rows)}**",
        "",
        "| Puan | Tarih | \u015eirket | Pozisyon | Kaynak | Ba\u015fvuru | Recruiter |",
        "| :---: | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for r in filtered_rows[:50]:
        ts = r["ts"][:16].replace("T", " ")
        comp = r["company"].replace("|", " ")
        title = r["title"].replace("|", " ")
        src = r["source"].replace("|", " ")
        url = r["url"]
        li_q = quote_plus(f"{comp} recruiter OR talent acquisition")
        li_url = f"https://www.linkedin.com/search/results/people/?keywords={li_q}"
        lines.append(f"| **{r['score']}** | {ts} | **{comp}** | {title} | `{src}` | [Ba\u015fvur]({url}) | [LinkedIn Ara]({li_url}) |")

    md_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    profile = load_profile()
    queries = load_queries()
    blacklist = load_blacklist(queries)
    applied = load_applied_state()
    seen_log_urls, seen_log_ids = load_seen_from_log()
    company_counts: dict[str, int] = {}

    max_apps = int(os.getenv("CAREER_MAX_APPS_PER_RUN", str(queries.get("rules", {}).get("max_apply_per_run", 8))))
    dry_run = os.getenv("CAREER_DRY_RUN", "0") == "1"

    jobs = (
        fetch_direct_ats_jobs(limit_per_board=25)
        + fetch_public_remote_jobs(limit_per_source=60)
        + fetch_trulyremotework_jobs(limit=30)
        + fetch_ashby_jobs(limit_per_board=15)
        + fetch_extra_remote_sources(limit_per_source=40)
    )
    jobs = [j for j in jobs if str(j.get("source", "")).lower() != "remoteok_api"]
    jobs = _select_remote_jobs(jobs)
    print(f"[v2] API'lerden çekilen toplam ilan: {len(jobs)}")

    logs: list[dict[str, Any]] = []
    processed = 0
    skipped_role = 0
    success_count = 0

    ats_domains = (
        "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "breezy.hr", "recruitee.com",
        "smartrecruiters.com", "personio.de", "personio.com", "teamtailor.com", "bamboohr.com",
        "pinpointhq.com", "applytojob.com", "jazzhr.com", "jobvite.com", "myworkdayjobs.com",
        "icims.com", "rippling.com", "dover.com", "gem.com",
    )

    for job in jobs:
        if processed >= max_apps:
            break

        title = clean(job.get("title") or "")
        company = clean(job.get("company") or "")
        raw_url = clean(job.get("apply_url") or job.get("url") or "")
        desc = clean(job.get("description") or "")
        source = clean(job.get("source") or "api")

        if not title or not raw_url:
            continue

        job_id = make_job_id(title, company, raw_url)
        if is_applied(applied, raw_url, job_id) or raw_url in seen_log_urls or job_id in seen_log_ids:
            continue
        comp_key = clean(company).lower()
        if comp_key and company_counts.get(comp_key, 0) >= 1:
            continue
        company_counts[comp_key] = company_counts.get(comp_key, 0) + 1
        if False:
            continue

        if not is_target_role(title):
            skipped_role += 1
            continue

        if is_blacklisted(f"{title} {company} {desc}", blacklist):
            continue

        resolved_url, mailto_email = resolve_apply_target(raw_url)
        emails = EMAIL_RE.findall(desc)
        contact_email = mailto_email or (emails[0].lower() if emails else "")

        summary, cover_letter = tailor_summary_with_llm(title, company, desc, profile)
        pdf_path = generate_tailored_pdf(job_id, title, company, summary, profile)

        channel = "none"
        status = "skipped"
        canonical_url = canonicalize_url(resolved_url or raw_url)

        if dry_run:
            channel = "dry_run"
            status = "simulated"
        elif any(d in (resolved_url or raw_url).lower() for d in ats_domains):
            channel = "ats_playwright"
            status = apply_via_playwright(resolved_url or raw_url, pdf_path, cover_letter, profile)
        elif contact_email:
            channel = "email_smtp_pdf"
            ok = send_email_with_pdf(
                contact_email,
                f"Application: {title} - {profile.get('candidate_name_ascii', profile.get('candidate_name', 'Ilkay Yildiz'))}",
                cover_letter,
                pdf_path,
            )
            status = "submitted_email" if ok else "error_smtp_send"
        else:
            channel = "manual_review"
            status = "queued_manual_portal"

        if status in ("submitted_email", "submitted_ats", "simulated"):
            mark_submitted(applied, resolved_url or raw_url, job_id, contact_email if status == "submitted_email" else None)
            save_applied_state(applied)
            success_count += 1
        elif status in ("manual_review_needed", "manual_review_needed_email_code"):
            manual_urls = set(applied.get("manual_review_urls", []))
            manual_key = canonicalize_url(resolved_url or raw_url) or raw_url
            if manual_key and manual_key not in manual_urls:
                applied["manual_review_urls"].append(manual_key)
                save_applied_state(applied)

        logs.append({
            "timestamp": now().isoformat(),
            "job_id": job_id,
            "company": company,
            "title": title,
            "source": source,
            "channel": channel,
            "status": status,
            "apply_url": resolved_url or raw_url,
            "canonical_apply_url": canonical_url,
            "contact_email": contact_email,
            "pdf_path": str(pdf_path.relative_to(ROOT)),
        })
        processed += 1

    append_log_rows(logs)
    save_applied_state(applied)
    print(
        f"[v2] Rol filtresiyle elenen: {skipped_role} | İşlenen: {processed} | "
        f"Başarılı: {success_count} | Kayıtlı başvuru URL: {len(applied['submitted_urls'])}"
    )


    try:
        sync_onay_listesi_md()
    except Exception as _e:
        print(f'[v2] onay listesi sync hata: {_e}')

if __name__ == "__main__":
    main()
