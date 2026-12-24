from __future__ import annotations

import csv
import hashlib
import imaplib
import json
import os
import re
import smtplib
import ssl
from collections import Counter
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

PROFILE_PATH = ROOT / "career_profile.json"
QUERIES_PATH = ROOT / "career_queries.json"
BLACKLIST_PATH = ROOT / "career_blacklist.txt"
APPLIED_PATH = OUT / "career_applied.json"
MEMORY_PATH = OUT / "career_memory.json"
FEED_PATH = OUT / "career_job_feed.json"
QUEUE_PATH = OUT / "career_job_queue.csv"
PACKETS_PATH = OUT / "career_application_packets.json"
APPLICATION_LOG_PATH = OUT / "career_application_log.csv"
REPLY_LOG_PATH = OUT / "career_reply_log.csv"
FOLLOWUP_PATH = OUT / "career_followups.csv"
BRIEF_PATH = OUT / "career_brief.md"
RESUME_VARIANTS_PATH = OUT / "career_resume_variants.md"
METRICS_PATH = OUT / "career_metrics.json"

DEFAULT_PROFILE = {
    "candidate_name": "İlkay Yıldız",
    "location": "Türkiye / Europe-Istanbul",
    "timezone_offset_hours": 3,
    "remote_only": True,
    "preferred_currencies": ["USD", "EUR"],
    "salary_preferences": {
        "USD": {"floor": 2500, "target": 3500, "ceiling": 5000},
        "EUR": {"floor": 2200, "target": 3200, "ceiling": 4600},
    },
    "portfolio_url": "https://sites.google.com/view/ilkay-yildiz-portfolio/full-page-embed",
    "github_url": "https://github.com/ceosdal",
    "linkedin_url": "",
    "target_roles": [
        "Frontend Engineer",
        "Full Stack Engineer",
        "Product Engineer",
        "Automation Engineer",
        "AI Automation Engineer",
        "Growth Engineer",
    ],
    "skills": [
        "HTML",
        "CSS",
        "JavaScript",
        "TypeScript",
        "React",
        "Git",
        "GitHub",
        "Figma",
        "AI tools",
        "PLC",
        "TwinCAT",
        "Arduino",
        "CAD",
        "automation",
        "workflow design",
    ],
    "strengths": [
        "builds and ships systems quickly",
        "strong product thinking around operations and growth",
        "comfortable with automation, integrations, and iterative delivery",
        "wants a positive remote environment with room to improve English",
    ],
    "bio": (
        "Founder of Velrix AI and Velrix Media. Mechatronics background with software, "
        "automation, product, and growth experience. Strong remote contributor for "
        "engineering and automation-heavy roles."
    ),
    "availability": "open to full-time remote roles",
    "notice_period": "immediate",
}

DEFAULT_QUERIES = {
    "job_queries": [
        {"label": "Remote frontend roles", "query": "remote frontend engineer react typescript"},
        {"label": "Remote full stack roles", "query": "remote full stack engineer react typescript"},
        {"label": "Remote product engineer roles", "query": "remote product engineer javascript typescript react"},
        {"label": "Remote automation roles", "query": "remote automation engineer workflow automation no-code"},
        {"label": "Remote AI engineering roles", "query": "remote ai automation engineer product engineer"},
        {"label": "Remote growth roles", "query": "remote growth engineer automation product"},
        {"label": "Remote web developer roles", "query": "remote web developer react javascript"},
        {"label": "Remote platform roles", "query": "remote platform engineer react typescript"},
        {"label": "Remote startup roles", "query": "remote startup software engineer react typescript"},
        {"label": "Remote english-friendly roles", "query": "remote english speaking software engineer"},
    ],
    "rules": {
        "require_remote": True,
        "min_score": 72,
        "max_apply_per_run": 8,
        "query_limit": 10,
        "max_results_per_query": 8,
        "prefer_benefits": True,
        "prefer_currency": ["USD", "EUR"],
        "followup_days": 5,
    },
    "blacklist_hints": [
        "unpaid",
        "volunteer",
        "internship",
        "commission only",
        "on-site only",
        "hybrid only",
        "data entry",
        "crypto arbitrage",
        "get rich quick",
    ],
}

REMOTE_HINTS = ("remote", "anywhere", "work from home", "distributed", "home-based", "fully remote")
ONSITE_HINTS = ("onsite", "on-site", "hybrid", "office", "relocation required")
SALARY_HINTS = ("salary", "compensation", "pay", "usd", "eur", "$", "€", "range")
BENEFIT_HINTS = (
    "laptop",
    "equipment",
    "gear",
    "learning budget",
    "education budget",
    "health",
    "equity",
    "pto",
    "vacation",
    "remote first",
    "distributed team",
    "positive culture",
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s-]?)?(?:\(?\d{2,4}\)?[\s-]?)?\d{3,4}[\s-]?\d{3,4}")
DATE_RE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b")

SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": "Mozilla/5.0 (compatible; IlkayCareerAutopilot/1.0; +https://github.com/ceosdal/Ilkay-Career-Autopilot)",
        "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
    }
)


@dataclass
class Job:
    job_id: str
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
    apply_url: str | None = None
    description: str = ""
    snippet: str = ""
    matched_skills: str = ""
    score: int = 0
    salary_expectation: str = ""
    cv_summary: str = ""
    cover_letter: str = ""
    followup_text: str = ""
    status: str = "queued"
    notes: str = ""

    def row(self) -> dict[str, Any]:
        return asdict(self)


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso() -> str:
    return now().isoformat()


def clean(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def slug(text: str) -> str:
    raw = clean(text).lower()
    raw = re.sub(r"[^a-z0-9çğıöşü]+", "-", raw, flags=re.IGNORECASE)
    return re.sub(r"-+", "-", raw).strip("-")


def tokset(text: Any) -> set[str]:
    return {t for t in re.split(r"[^a-zA-Z0-9çğıöşüÇĞİÖŞÜ]+", clean(text).lower()) if len(t) >= 3}


def similarity(a: str, b: str) -> float:
    A, B = tokset(a), tokset(b)
    return len(A & B) / max(1, len(A | B)) if A and B else 0.0


def hash_id(*parts: str) -> str:
    payload = " | ".join(clean(p).lower() for p in parts if clean(p))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    for enc in ("utf-8", "utf-8-sig"):
        try:
            return json.loads(path.read_text(encoding=enc))
        except Exception:
            continue
    return default


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        rows = [{"empty": "true"}]
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def load_profile() -> dict[str, Any]:
    profile = dict(DEFAULT_PROFILE)
    payload = read_json(PROFILE_PATH, {})
    if isinstance(payload, dict):
        profile.update(payload)
    return profile


def normalize_query(entry: Any) -> str:
    if isinstance(entry, str):
        return clean(entry)
    if isinstance(entry, dict):
        pieces: list[str] = []
        for key in ("query", "label"):
            val = clean(entry.get(key))
            if val:
                pieces.append(val)
        for key in ("keywords", "tags", "regions", "countries"):
            value = entry.get(key)
            if isinstance(value, list):
                pieces.extend(clean(item) for item in value if clean(item))
        if not pieces:
            pieces.extend(clean(v) for v in entry.values() if clean(v))
        return clean(" ".join(pieces))
    return clean(entry)


def load_queries() -> dict[str, Any]:
    payload = read_json(QUERIES_PATH, {})
    if not isinstance(payload, dict):
        payload = {}
    jobs = payload.get("job_queries") or DEFAULT_QUERIES["job_queries"]
    rules = payload.get("rules") if isinstance(payload.get("rules"), dict) else {}
    blacklist = payload.get("blacklist_hints") if isinstance(payload.get("blacklist_hints"), list) else []
    return {
        "job_queries": [normalize_query(q) for q in jobs if normalize_query(q)],
        "rules": {**DEFAULT_QUERIES["rules"], **rules},
        "blacklist_hints": [clean(x).lower() for x in (blacklist or DEFAULT_QUERIES["blacklist_hints"]) if clean(x)],
    }


def load_blacklist(queries: dict[str, Any]) -> set[str]:
    items = set(queries.get("blacklist_hints", []))
    if BLACKLIST_PATH.exists():
        for line in BLACKLIST_PATH.read_text(encoding="utf-8").splitlines():
            item = clean(line).lower()
            if item:
                items.add(item)
    return items


def load_applied() -> dict[str, Any]:
    payload = read_json(APPLIED_PATH, {})
    if not isinstance(payload, dict):
        payload = {}
    payload.setdefault("seen_job_ids", [])
    payload.setdefault("seen_signature_ids", [])
    payload.setdefault("applied_records", [])
    return payload


def save_applied(payload: dict[str, Any]) -> None:
    write_json(APPLIED_PATH, payload)


def load_memory() -> dict[str, Any]:
    payload = read_json(MEMORY_PATH, {})
    if not isinstance(payload, dict):
        payload = {}
    payload.setdefault("runs", [])
    payload.setdefault("recent_jobs", [])
    payload.setdefault("successful_keywords", [])
    payload.setdefault("reply_stats", {})
    payload.setdefault("company_stats", {})
    payload.setdefault("last_mail_check", None)
    payload.setdefault("last_run", None)
    return payload


def save_memory(memory: dict[str, Any]) -> None:
    write_json(MEMORY_PATH, memory)


def _site_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def _extract_duckduckgo_url(href: str) -> str:
    if not href:
        return ""
    parsed = urlparse(href)
    if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        q = parse_qs(parsed.query).get("uddg", [""])[0]
        if q:
            return q
    return href


def duckduckgo_search(query: str, limit: int = 8) -> list[dict[str, str]]:
    search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    try:
        resp = SESSION.get(search_url, timeout=25)
        if resp.status_code >= 400 or not resp.text.strip():
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return []

    results: list[dict[str, str]] = []
    for item in soup.select("div.result"):
        a = item.select_one("a.result__a")
        if not a:
            continue
        href = _extract_duckduckgo_url(a.get("href", ""))
        title = clean(a.get_text(" ", strip=True))
        snippet_el = item.select_one("a.result__snippet, div.result__snippet")
        snippet = clean(snippet_el.get_text(" ", strip=True)) if snippet_el else ""
        if href:
            results.append({"title": title, "url": href, "snippet": snippet, "query": query})
        if len(results) >= limit:
            break
    return results


def fetch_page(url: str) -> tuple[str, str]:
    try:
        resp = SESSION.get(url, timeout=25)
        if resp.status_code >= 400:
            return "", ""
        html = resp.text or ""
        soup = BeautifulSoup(html, "html.parser")
        text = clean(" ".join(soup.get_text(" ", strip=True).split()))
        return html, text
    except Exception:
        return "", ""


def extract_emails(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in EMAIL_RE.finditer(text or "")})


def extract_contact_emails_from_url(url: str) -> list[str]:
    html, text = fetch_page(url)
    if not html and not text:
        return []
    emails = extract_emails(html + " " + text)
    if emails:
        return emails
    for href in re.findall(r'href=["\']([^"\']+)["\']', html, flags=re.IGNORECASE):
        if "mailto:" in href.lower():
            _, addr = href.split(":", 1)
            addr = addr.split("?")[0]
            if EMAIL_RE.fullmatch(addr):
                return [addr.lower()]
    return []


def extract_apply_links(base_url: str, html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    base_domain = _site_domain(base_url)
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a.get("href", "")
        text = clean(a.get_text(" ", strip=True)).lower()
        if not href:
            continue
        if not any(k in href.lower() or k in text for k in ("apply", "career", "careers", "jobs", "submit", "join", "hire")):
            continue
        abs_url = urljoin(base_url, href)
        if base_domain and _site_domain(abs_url) and _site_domain(abs_url) != base_domain:
            continue
        links.append(abs_url)
    deduped: list[str] = []
    seen: set[str] = set()
    for link in links:
        if link not in seen:
            seen.add(link)
            deduped.append(link)
    return deduped[:3]


def remote_mode_from_text(text: str) -> str:
    blob = text.lower()
    if any(h in blob for h in REMOTE_HINTS):
        return "remote"
    if any(h in blob for h in ONSITE_HINTS):
        return "onsite_or_hybrid"
    return "unknown"


def currency_from_text(text: str, profile: dict[str, Any]) -> str:
    blob = text.lower()
    if "€" in blob or "eur" in blob or "euro" in blob:
        return "EUR"
    if "$" in blob or "usd" in blob or "dollar" in blob:
        return "USD"
    prefs = profile.get("preferred_currencies") or ["USD", "EUR"]
    return prefs[0] if prefs else "USD"


def salary_range_from_text(text: str) -> tuple[int | None, int | None, str]:
    clean_text = clean(text)
    numbers = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]{2,}", clean_text)]
    if len(numbers) >= 2:
        lo, hi = min(numbers[0], numbers[1]), max(numbers[0], numbers[1])
        currency = "EUR" if "€" in clean_text or "eur" in clean_text.lower() else "USD" if "$" in clean_text or "usd" in clean_text.lower() else ""
        return lo, hi, currency
    if len(numbers) == 1:
        curr = "EUR" if "€" in clean_text or "eur" in clean_text.lower() else "USD" if "$" in clean_text or "usd" in clean_text.lower() else ""
        return None, numbers[0], curr
    return None, None, ""


def guess_company(title: str, url: str) -> str:
    pieces = re.split(r"\s+[|\-–—]\s+", clean(title))
    if pieces and pieces[0]:
        return pieces[0][:120]
    domain = _site_domain(url)
    if domain:
        return domain.split(".")[0].replace("-", " ").title()
    return "Unknown Company"


def guess_location(text: str) -> str:
    blob = text.lower()
    hints = [
        "remote",
        "turkey",
        "istanbul",
        "europe",
        "european union",
        "uk",
        "germany",
        "netherlands",
        "spain",
        "france",
        "poland",
        "usa",
        "united states",
    ]
    for hint in hints:
        if hint in blob:
            return hint.title()
    return ""


def title_role_hint(title: str) -> str:
    blob = title.lower()
    if "frontend" in blob:
        return "frontend engineer"
    if "full stack" in blob or "fullstack" in blob:
        return "full stack engineer"
    if "product" in blob:
        return "product engineer"
    if "automation" in blob:
        return "automation engineer"
    if "ai" in blob:
        return "ai automation engineer"
    if "growth" in blob:
        return "growth engineer"
    if "platform" in blob:
        return "platform engineer"
    if "web" in blob:
        return "web developer"
    return "software engineer"


def score_job(job: Job, profile: dict[str, Any], blacklist: set[str], queries: dict[str, Any]) -> int:
    text = f"{job.title} {job.company} {job.location} {job.description} {job.snippet}".lower()
    if any(word in text for word in blacklist):
        return 0

    score = 0
    if profile.get("remote_only") and job.remote:
        score += 30
    if any(role.lower() in job.title.lower() for role in profile.get("target_roles", [])):
        score += 18
    role_hint = title_role_hint(job.title)
    if role_hint in text:
        score += 8
    for skill in profile.get("skills", []):
        if skill.lower() in text:
            score += 4
    if job.currency and job.currency in profile.get("preferred_currencies", []):
        score += 8
    if job.contact_email:
        score += 10
    if job.apply_url:
        score += 5
    if job.salary_max:
        prefs = profile.get("salary_preferences", {}).get(job.currency or "", {})
        target = prefs.get("target")
        floor = prefs.get("floor")
        if target and job.salary_max >= target:
            score += 10
        elif floor and job.salary_max >= floor:
            score += 6
    if any(h in text for h in BENEFIT_HINTS) and queries.get("rules", {}).get("prefer_benefits", True):
        score += 5
    if any(h in text for h in SALARY_HINTS):
        score += 4
    return min(score, 100)


def build_salary_expectation(job: Job, profile: dict[str, Any]) -> str:
    currency = job.currency or (profile.get("preferred_currencies") or ["USD"])[0]
    prefs = profile.get("salary_preferences", {}).get(currency, {})
    target = prefs.get("target") or prefs.get("floor") or 3000
    return f"{target} {currency}"


def build_cv_summary(job: Job, profile: dict[str, Any]) -> str:
    role = title_role_hint(job.title)
    return (
        f"{profile['candidate_name']} is a remote-ready {role} with strong automation, "
        f"product thinking, and iterative shipping experience. Best fit for {job.company} because "
        f"the role aligns with {', '.join(profile.get('skills', [])[:6])}."
    )


def build_cover_letter(job: Job, profile: dict[str, Any]) -> str:
    role = title_role_hint(job.title)
    return (
        f"Hello {job.company} team,\n\n"
        f"I am excited to apply for the {job.title} role. I am a {role} who builds quickly, "
        f"works well in remote environments, and brings automation/product thinking to execution. "
        f"My background in software, mechatronics, and growth gives me a strong base for shipping "
        f"reliable work and improving systems over time.\n\n"
        f"I would love to contribute to your team with hands-on delivery, clear communication, and "
        f"a strong remote work ethic.\n\n"
        f"Best regards,\n{profile['candidate_name']}\n{profile.get('github_url', '')}\n{profile.get('portfolio_url', '')}"
    )


def build_followup_text(job: Job, profile: dict[str, Any]) -> str:
    return (
        f"Hi {job.company} team, just following up on my application for {job.title}. "
        f"I remain very interested and would be glad to share anything helpful."
    )


def build_resume_variants(profile: dict[str, Any]) -> str:
    roles = [
        ("Product engineer", "focus on product thinking, shipping, and cross-functional delivery"),
        ("Automation engineer", "focus on workflows, systems, and operational automation"),
        ("AI automation engineer", "focus on AI tools, integration work, and iterative delivery"),
    ]
    blocks = []
    for role, angle in roles:
        blocks.append(
            f"## {role}\n\n"
            f"- {profile['candidate_name']}\n"
            f"- {angle}\n"
            f"- Core skills: {', '.join(profile.get('skills', [])[:10])}\n"
            f"- Portfolio: {profile.get('portfolio_url', '')}\n"
            f"- GitHub: {profile.get('github_url', '')}\n"
        )
    return "\n".join(blocks)


def load_feed() -> list[dict[str, Any]]:
    if FEED_PATH.exists():
        try:
            payload = json.loads(FEED_PATH.read_text(encoding="utf-8"))
            if isinstance(payload, list):
                return payload
        except Exception:
            pass
    return []


def discover_jobs(profile: dict[str, Any], queries: dict[str, Any], blacklist: set[str]) -> list[Job]:
    rules = queries.get("rules", {})
    job_queries = queries.get("job_queries", [])
    limit = int(rules.get("query_limit", 10))
    max_results = int(rules.get("max_results_per_query", 8))
    feed = load_feed()

    jobs_by_signature: dict[str, Job] = {}

    for item in feed:
        if not isinstance(item, dict):
            continue
        title = clean(item.get("title") or item.get("job_title"))
        company = clean(item.get("company") or guess_company(title, clean(item.get("url") or "")))
        location = clean(item.get("location") or "")
        url = clean(item.get("url") or item.get("apply_url") or "")
        description = clean(item.get("description") or item.get("snippet") or "")
        contact_email = clean(item.get("contact_email") or "")
        remote = bool(item.get("remote")) if item.get("remote") is not None else remote_mode_from_text(f"{title} {location} {description}") == "remote"
        currency = clean(item.get("currency") or currency_from_text(f"{title} {description}", profile))
        salary_min = item.get("salary_min")
        salary_max = item.get("salary_max")
        apply_url = clean(item.get("apply_url") or url)
        source = clean(item.get("source") or "feed")
        snippet = clean(item.get("snippet") or "")
        if not title or not company:
            continue
        signature = hash_id(title, company, location, url, description)
        job = Job(
            job_id=signature,
            title=title,
            company=company,
            location=location or guess_location(f"{title} {description}"),
            remote=remote,
            currency=currency or "",
            salary_min=int(salary_min) if isinstance(salary_min, int) or str(salary_min).isdigit() else None,
            salary_max=int(salary_max) if isinstance(salary_max, int) or str(salary_max).isdigit() else None,
            contact_email=contact_email or None,
            source=source,
            url=url or None,
            apply_url=apply_url or None,
            description=description,
            snippet=snippet,
        )
        jobs_by_signature[signature] = job

    for query in job_queries[:limit]:
        raw_results = duckduckgo_search(query, limit=max_results)
        for result in raw_results:
            title = clean(result.get("title"))
            url = clean(result.get("url"))
            snippet = clean(result.get("snippet"))
            if not title or not url:
                continue
            html, text = fetch_page(url)
            page_blob = f"{title} {snippet} {text}"
            remote = remote_mode_from_text(page_blob) == "remote"
            if rules.get("require_remote", True) and not remote:
                if "remote" not in page_blob.lower():
                    continue
            company = guess_company(title, url)
            location = guess_location(page_blob)
            currency = currency_from_text(page_blob, profile)
            salary_min, salary_max, salary_currency = salary_range_from_text(page_blob)
            if salary_currency:
                currency = salary_currency
            contact_emails = extract_contact_emails_from_url(url)
            apply_links = extract_apply_links(url, html) if html else []
            contact_email = contact_emails[0] if contact_emails else ""
            signature = hash_id(title, company, location, url, snippet)
            job = Job(
                job_id=signature,
                title=title,
                company=company,
                location=location or "Remote",
                remote=remote,
                currency=currency or "",
                salary_min=salary_min,
                salary_max=salary_max,
                contact_email=contact_email or None,
                source="search",
                url=url,
                apply_url=apply_links[0] if apply_links else url,
                description=text[:2500],
                snippet=snippet,
            )
            jobs_by_signature[signature] = job

    jobs = list(jobs_by_signature.values())
    jobs.sort(key=lambda job: (job.remote, bool(job.contact_email), bool(job.apply_url)), reverse=True)
    return jobs


def classify_reply(subject: str, body: str) -> str:
    blob = f"{subject} {body}".lower()
    if any(k in blob for k in ("interview", "schedule a call", "meet", "availability", "calendar")):
        return "interview"
    if any(k in blob for k in ("offer", "congratulations", "next steps", "welcome")):
        return "offer"
    if any(k in blob for k in ("reject", "not selected", "unfortunately", "thank you for applying")):
        return "rejection"
    if any(k in blob for k in ("salary", "compensation", "pay expectation", "expectation")):
        return "salary"
    return "received"


def _decode_mime(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        parts = decode_header(value.decode(errors="ignore"))
    else:
        parts = decode_header(value)
    out = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(enc or "utf-8", errors="ignore"))
        else:
            out.append(chunk)
    return clean("".join(out))


def fetch_inbox_replies(limit: int = 25) -> list[dict[str, Any]]:
    host = os.getenv("IMAP_HOST", "").strip()
    port = int(os.getenv("IMAP_PORT", "993") or 993)
    user = os.getenv("IMAP_USER", "").strip()
    password = os.getenv("IMAP_PASS", "").strip()
    if not (host and user and password):
        return []

    rows: list[dict[str, Any]] = []
    try:
        with imaplib.IMAP4_SSL(host, port) as imap:
            imap.login(user, password)
            imap.select("INBOX")
            status, data = imap.search(None, '(UNSEEN)')
            if status != "OK":
                return []
            ids = data[0].split()[-limit:]
            for msg_id in ids:
                status, raw = imap.fetch(msg_id, "(RFC822)")
                if status != "OK" or not raw:
                    continue
                payload = raw[0][1]
                from email import message_from_bytes
                msg = message_from_bytes(payload)
                subject = _decode_mime(msg.get("Subject", ""))
                sender_name, sender_email = parseaddr(msg.get("From", ""))
                text_parts: list[str] = []
                if msg.is_multipart():
                    for part in msg.walk():
                        ctype = part.get_content_type()
                        disp = str(part.get("Content-Disposition", ""))
                        if ctype == "text/plain" and "attachment" not in disp.lower():
                            try:
                                text_parts.append(part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore"))
                            except Exception:
                                pass
                else:
                    try:
                        text_parts.append(msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", errors="ignore"))
                    except Exception:
                        pass
                body = clean("\n".join(text_parts))
                rows.append(
                    {
                        "message_id": clean(msg.get("Message-ID", "")),
                        "subject": subject,
                        "from_name": clean(sender_name),
                        "from_email": clean(sender_email).lower(),
                        "class": classify_reply(subject, body),
                        "received_at": clean(msg.get("Date", "")),
                        "excerpt": body[:500],
                    }
                )
                try:
                    imap.store(msg_id, "+FLAGS", "\\Seen")
                except Exception:
                    pass
            try:
                imap.logout()
            except Exception:
                pass
    except Exception:
        return []
    return rows


def smtp_send(to_email: str, subject: str, body: str) -> bool:
    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "587") or 587)
    user = os.getenv("EMAIL_USER", "").strip()
    password = os.getenv("EMAIL_PASS", "").strip()
    if not (host and user and password and to_email):
        return False

    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)
    context = ssl.create_default_context()
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        smtp.ehlo()
        if port == 587:
            smtp.starttls(context=context)
            smtp.ehlo()
        smtp.login(user, password)
        smtp.send_message(msg)
    return True


def build_job_packet(job: Job, profile: dict[str, Any]) -> dict[str, Any]:
    return {
        **job.row(),
        "salary_expectation": build_salary_expectation(job, profile),
        "cv_summary": build_cv_summary(job, profile),
        "cover_letter": build_cover_letter(job, profile),
        "followup_text": build_followup_text(job, profile),
    }


def run() -> dict[str, Any]:
    started = now()
    profile = load_profile()
    queries = load_queries()
    blacklist = load_blacklist(queries)
    memory = load_memory()
    applied = load_applied()

    jobs = discover_jobs(profile, queries, blacklist)

    seen_ids = set(applied.get("seen_job_ids", []))
    seen_signatures = set(applied.get("seen_signature_ids", []))

    scored_rows: list[Job] = []
    for job in jobs:
        if job.job_id in seen_ids or job.job_id in seen_signatures:
            continue
        text = f"{job.title} {job.company} {job.location} {job.description} {job.snippet}".lower()
        if any(item in text for item in blacklist):
            continue
        job.score = score_job(job, profile, blacklist, queries)
        job.matched_skills = ", ".join([skill for skill in profile.get("skills", []) if skill.lower() in text][:10])
        job.salary_expectation = build_salary_expectation(job, profile)
        job.cv_summary = build_cv_summary(job, profile)
        job.cover_letter = build_cover_letter(job, profile)
        job.followup_text = build_followup_text(job, profile)
        if job.remote or not profile.get("remote_only"):
            scored_rows.append(job)

    scored_rows.sort(key=lambda j: (j.score, bool(j.contact_email), bool(j.apply_url)), reverse=True)
    min_score = int(os.getenv("CAREER_MIN_SCORE", queries.get("rules", {}).get("min_score", 72)))
    max_apply = int(os.getenv("CAREER_MAX_APPS_PER_RUN", queries.get("rules", {}).get("max_apply_per_run", 8)))
    auto_apply = os.getenv("CAREER_AUTO_APPLY", "1") == "1"
    dry_run = os.getenv("CAREER_DRY_RUN", "0") == "1"
    followup_days = int(os.getenv("CAREER_FOLLOWUP_DAYS", queries.get("rules", {}).get("followup_days", 5)))

    queue_rows: list[dict[str, Any]] = []
    packets: list[dict[str, Any]] = []
    application_log: list[dict[str, Any]] = []
    followup_rows: list[dict[str, Any]] = []

    sent_count = 0
    for job in scored_rows:
        queue_rows.append(job.row())
        packet = build_job_packet(job, profile)
        packet["status"] = "queued"
        packets.append(packet)

        should_apply = (
            auto_apply
            and not dry_run
            and job.score >= min_score
            and bool(job.contact_email)
            and sent_count < max_apply
        )
        if should_apply:
            subject = f"Application for {job.title} — {profile['candidate_name']}"
            email_body = (
                f"{job.cover_letter}\n\n"
                f"Salary expectation: {job.salary_expectation}\n"
                f"Portfolio: {profile.get('portfolio_url', '')}\n"
                f"GitHub: {profile.get('github_url', '')}\n"
                f"Availability: {profile.get('availability', 'open')}\n"
            )
            sent_ok = False
            error = ""
            try:
                sent_ok = smtp_send(job.contact_email or "", subject, email_body)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"

            status = "sent" if sent_ok else "send_failed"
            job.status = status
            application_log.append(
                {
                    "timestamp": iso(),
                    "job_id": job.job_id,
                    "company": job.company,
                    "title": job.title,
                    "contact_email": job.contact_email or "",
                    "score": job.score,
                    "status": status,
                    "error": error,
                    "subject": subject,
                }
            )
            if sent_ok:
                sent_count += 1
                applied["seen_job_ids"].append(job.job_id)
                applied["seen_signature_ids"].append(hash_id(job.company, job.title, job.url or "", job.apply_url or ""))
                applied["applied_records"].append(
                    {
                        "job_id": job.job_id,
                        "company": job.company,
                        "title": job.title,
                        "contact_email": job.contact_email or "",
                        "score": job.score,
                        "applied_at": iso(),
                        "status": "sent",
                    }
                )
            else:
                followup_rows.append(
                    {
                        "company": job.company,
                        "title": job.title,
                        "due_after_days": followup_days,
                        "followup_text": job.followup_text,
                        "contact_email": job.contact_email or "",
                        "status": "retry_pending",
                    }
                )
        else:
            if job.contact_email:
                followup_rows.append(
                    {
                        "company": job.company,
                        "title": job.title,
                        "due_after_days": followup_days,
                        "followup_text": job.followup_text,
                        "contact_email": job.contact_email or "",
                        "status": "queued_for_manual_or_later",
                    }
                )

    replies = fetch_inbox_replies(limit=25)
    reply_log_rows: list[dict[str, Any]] = []
    reply_counter = Counter()
    for reply in replies:
        reply_log_rows.append(reply)
        reply_counter[reply["class"]] += 1

    memory["last_run"] = iso()
    memory["runs"].append(
        {
            "timestamp": iso(),
            "job_count": len(scored_rows),
            "queue_count": len(queue_rows),
            "sent_count": sent_count,
            "reply_count": len(replies),
        }
    )
    memory["recent_jobs"] = [
        {
            "job_id": job.job_id,
            "company": job.company,
            "title": job.title,
            "score": job.score,
            "status": job.status,
            "contact_email": job.contact_email or "",
        }
        for job in scored_rows[:25]
    ]
    memory["reply_stats"] = {
        **memory.get("reply_stats", {}),
        **{k: memory.get("reply_stats", {}).get(k, 0) + v for k, v in reply_counter.items()},
    }
    memory["company_stats"] = {
        **memory.get("company_stats", {}),
        **{job.company: memory.get("company_stats", {}).get(job.company, 0) + 1 for job in scored_rows[:25]},
    }
    if replies:
        memory["last_mail_check"] = iso()

    save_memory(memory)
    save_applied(applied)

    write_json(FEED_PATH, [job.row() for job in scored_rows])
    write_csv(QUEUE_PATH, queue_rows)
    write_json(PACKETS_PATH, packets)
    write_csv(APPLICATION_LOG_PATH, application_log or [{"timestamp": iso(), "job_id": "", "company": "", "title": "", "contact_email": "", "score": 0, "status": "none", "error": "", "subject": ""}])
    write_csv(REPLY_LOG_PATH, reply_log_rows or [{"message_id": "", "subject": "", "from_name": "", "from_email": "", "class": "none", "received_at": "", "excerpt": ""}])
    write_csv(FOLLOWUP_PATH, followup_rows or [{"company": "", "title": "", "due_after_days": followup_days, "followup_text": "", "contact_email": "", "status": "none"}])
    write_text(
        BRIEF_PATH,
        (
            "# Career Brief\n\n"
            f"- Started: {started.isoformat()}\n"
            f"- Jobs discovered: {len(scored_rows)}\n"
            f"- Auto-sent: {sent_count}\n"
            f"- Replies seen: {len(replies)}\n"
            f"- Reply breakdown: {dict(reply_counter)}\n"
            f"- Remote-only: {profile.get('remote_only', True)}\n"
            f"- Min score: {min_score}\n"
        ),
    )
    write_text(
        BRIEF_PATH.with_name("career_brief.json"),
        json.dumps(
            {
                "started": started.isoformat(),
                "jobs_discovered": len(scored_rows),
                "auto_sent": sent_count,
                "replies_seen": len(replies),
                "reply_breakdown": dict(reply_counter),
                "remote_only": profile.get("remote_only", True),
                "min_score": min_score,
            },
            ensure_ascii=False,
            indent=2,
        ),
    )
    write_text(RESUME_VARIANTS_PATH, build_resume_variants(profile))
    write_json(
        METRICS_PATH,
        {
            "started": started.isoformat(),
            "finished": iso(),
            "job_count": len(scored_rows),
            "queue_count": len(queue_rows),
            "sent_count": sent_count,
            "reply_count": len(replies),
            "replies_by_class": dict(reply_counter),
            "min_score": min_score,
            "max_apply_per_run": max_apply,
            "auto_apply": auto_apply,
            "dry_run": dry_run,
        },
    )

    return {
        "job_count": len(scored_rows),
        "queue_count": len(queue_rows),
        "sent_count": sent_count,
        "reply_count": len(replies),
        "replies_by_class": dict(reply_counter),
    }


def main() -> None:
    summary = run()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
