"""Ilkay Career Autopilot.

A conservative but practical career automation engine that:
- loads a candidate profile and query bank
- discovers remote-friendly roles from a curated feed or public web search
- scores jobs against ATS-like fit signals
- drafts salary replies, cover letters, resume variants, and follow-up queues
- tracks inbox replies and writes durable outputs into product_outputs/

The engine stays truthful: it tailors materials, but never invents experience.
"""

from __future__ import annotations

import csv
import hashlib
import imaplib
import json
import os
import re
import smtplib
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from email.header import decode_header
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

PROFILE_PATH = ROOT / "career_profile.json"
QUERIES_PATH = ROOT / "career_queries.json"
BLACKLIST_PATH = ROOT / "career_blacklist.txt"
FEED_PATH = OUT / "career_job_feed.json"
APPLIED_PATH = OUT / "career_applied.json"
MEMORY_PATH = OUT / "career_memory.json"
QUEUE_CSV = OUT / "career_job_queue.csv"
PACKETS_PATH = OUT / "career_application_packets.json"
APPLICATION_LOG = OUT / "career_application_log.csv"
REPLY_LOG = OUT / "career_reply_log.csv"
FOLLOWUP_CSV = OUT / "career_followups.csv"
BRIEF_MD = OUT / "career_brief.md"
BRIEF_JSON = OUT / "career_brief.json"
RESUME_MD = OUT / "career_resume_variants.md"
METRICS_JSON = OUT / "career_metrics.json"

DEFAULT_PROFILE: dict[str, Any] = {
    "candidate_name": "İlkay Yıldız",
    "location": "Türkiye / Europe-Istanbul",
    "timezone_offset_hours": 3,
    "remote_only": True,
    "availability": "open to full-time remote roles",
    "notice_period": "immediate",
    "language": "English improving; Turkish native",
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
        "HTML", "CSS", "JavaScript", "TypeScript", "React", "Git", "GitHub", "Figma",
        "AI tools", "PLC", "TwinCAT", "Arduino", "CAD", "automation", "workflow design",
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
}

DEFAULT_QUERIES: dict[str, Any] = {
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
        {"label": "Remote solutions engineer roles", "query": "remote solutions engineer saas"},
        {"label": "Remote implementation roles", "query": "remote implementation engineer saas"},
        {"label": "Remote technical operations roles", "query": "remote technical operations engineer"},
        {"label": "Remote product operations roles", "query": "remote product operations engineer"},
        {"label": "Remote qa automation roles", "query": "remote qa automation engineer"},
        {"label": "Remote data analyst roles", "query": "remote data analyst python sql"},
        {"label": "Remote customer success engineering roles", "query": "remote customer success engineer saas"},
        {"label": "Remote agency engineer roles", "query": "remote software engineer agency"},
    ],
    "rules": {
        "require_remote": True,
        "min_score": 72,
        "max_apply_per_run": 8,
        "query_limit": 16,
        "max_results_per_query": 8,
        "prefer_benefits": True,
        "prefer_currency": ["USD", "EUR"],
        "followup_days": 5,
    },
    "blacklist_hints": [
        "unpaid", "volunteer", "internship", "commission only", "on-site only",
        "hybrid only", "data entry", "crypto arbitrage", "get rich quick",
    ],
}

REMOTE_HINTS = ("remote", "anywhere", "work from home", "distributed", "home-based", "fully remote")
ONSITE_HINTS = ("onsite", "on-site", "hybrid", "office", "relocation required")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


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
    description: str = ""
    snippet: str = ""
    apply_url: str | None = None

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


# ---------- IO helpers ----------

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
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def token_set(text: Any) -> set[str]:
    return {t for t in re.split(r"[^a-zA-Z0-9çğıöşüÇĞİÖŞÜ]+", clean(text).lower()) if len(t) >= 3}


def similarity(a: str, b: str) -> float:
    A, B = token_set(a), token_set(b)
    return len(A & B) / max(1, len(A | B)) if A and B else 0.0


def hash_id(*parts: str) -> str:
    raw = " | ".join(clean(p).lower() for p in parts if clean(p))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def normalize_entry(entry: Any) -> str:
    if isinstance(entry, str):
        return clean(entry)
    if isinstance(entry, dict):
        pieces: list[str] = []
        for key in ("query", "label"):
            val = clean(entry.get(key))
            if val:
                pieces.append(val)
        for key in ("tags", "keywords", "regions", "countries"):
            value = entry.get(key)
            if isinstance(value, list):
                pieces.extend(clean(item) for item in value if clean(item))
        if not pieces:
            pieces.extend(clean(v) for v in entry.values() if clean(v))
        return clean(" ".join(pieces))
    return clean(entry)


# ---------- profile / settings ----------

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
    blacklist_hints = payload.get("blacklist_hints") if isinstance(payload.get("blacklist_hints"), list) else []
    jobs = payload.get("job_queries") or payload.get("jobs") or DEFAULT_QUERIES["job_queries"]
    jobs = [normalize_entry(j) if not isinstance(j, str) else clean(j) for j in jobs]
    jobs = [j for j in jobs if j]
    if not jobs:
        jobs = [normalize_entry(j) for j in DEFAULT_QUERIES["job_queries"]]

    return {
        "job_queries": jobs,
        "rules": {**DEFAULT_QUERIES["rules"], **rules},
        "blacklist_hints": [clean(x) for x in (blacklist_hints or DEFAULT_QUERIES["blacklist_hints"]) if clean(x)],
    }


def load_blacklist(queries: dict[str, Any]) -> set[str]:
    items = set(queries.get("blacklist_hints", []))
    if BLACKLIST_PATH.exists():
        for line in BLACKLIST_PATH.read_text(encoding="utf-8").splitlines():
            item = clean(line).lower()
            if item:
                items.add(item)
    return items


def load_applied() -> set[str]:
    payload = read_json(APPLIED_PATH, {})
    applied: set[str] = set()
    if isinstance(payload, dict):
        for item in payload.get("applied_ids", []):
            applied.add(clean(item))
    return applied


def save_applied(applied: set[str]) -> None:
    write_json(APPLIED_PATH, {"generated_at": iso(), "applied_ids": sorted(applied)})


def load_memory() -> dict[str, Any]:
    payload = read_json(MEMORY_PATH, {})
    if not isinstance(payload, dict):
        payload = {}
    payload.setdefault("recent_jobs", [])
    payload.setdefault("recent_ids", [])
    payload.setdefault("successful_keywords", [])
    payload.setdefault("reply_stats", {})
    return payload


def save_memory(memory: dict[str, Any]) -> None:
    write_json(MEMORY_PATH, memory)


# ---------- web discovery ----------

def _extract_result_url(href: str) -> str:
    if not href:
        return ""
    parsed = urlparse(href)
    if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        q = parse_qs(parsed.query).get("uddg", [""])[0]
        if q:
            return unquote(q)
    return href


def _site_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def search_duckduckgo(session: requests.Session, query: str, limit: int = 8) -> list[dict[str, str]]:
    search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    try:
        resp = session.get(search_url, timeout=20, allow_redirects=True)
        if resp.status_code >= 400 or not resp.text.strip():
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return []

    out: list[dict[str, str]] = []
    for item in soup.select("div.result"):
        a = item.select_one("a.result__a")
        if not a:
            continue
        href = _extract_result_url(a.get("href", ""))
        title = clean(a.get_text(" ", strip=True))
        snippet_el = item.select_one("a.result__snippet, div.result__snippet")
        snippet = clean(snippet_el.get_text(" ", strip=True)) if snippet_el else ""
        if href:
            out.append({"title": title, "url": href, "snippet": snippet, "query": query, "search_url": search_url})
        if len(out) >= limit:
            break
    return out


def guess_remote(text: str) -> str:
    blob = text.lower()
    if any(h in blob for h in REMOTE_HINTS):
        return "remote"
    if any(h in blob for h in ONSITE_HINTS):
        return "onsite_or_hybrid"
    return "unknown"


def guess_currency(text: str, profile: dict[str, Any]) -> str:
    blob = text.lower()
    if "€" in blob or "eur" in blob or "euro" in blob:
        return "EUR"
    if "$" in blob or "usd" in blob or "dollar" in blob:
        return "USD"
    prefs = profile.get("preferred_currencies") or ["USD", "EUR"]
    return prefs[0] if prefs else "USD"


def guess_company(title: str, url: str) -> str:
    if title:
        parts = re.split(r"\s+[|\-–—]\s+", title)
        if parts:
            return clean(parts[0])[:120]
    domain = _site_domain(url)
    if domain:
        return domain.split(".")[0].replace("-", " ").title()
    return "Unknown Company"


def guess_location(text: str) -> str:
    blob = text.lower()
    hints = ["remote", "turkey", "istanbul", "europe", "uk", "germany", "netherlands", "spain", "france", "poland"]
    for hint in hints:
        if hint in blob:
            return hint.title()
    return ""


def extract_emails(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in EMAIL_RE.finditer(text or "")})


def extract_apply_links(base_url: str, html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    base_domain = _site_domain(base_url)
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a.get("href", "")
        text = clean(a.get_text(" ", strip=True)).lower()
        if not href:
            continue
        if not any(k in href.lower() or k in text for k in ("apply", "careers", "jobs", "submit", "hire", "join")):
            continue
        abs_url = urljoin(base_url, href)
        if _site_domain(abs_url) != base_domain:
            continue
        links.append(abs_url)
    deduped: list[str] = []
    seen: set[str] = set()
    for link in links:
        if link in seen:
            continue
        seen.add(link)
        deduped.append(link)
    return deduped[:3]


def discover_jobs(profile: dict[str, Any], queries: dict[str, Any]) -> list[Job]:
    session = requests.Session()
    discovered: list[Job] = []
    query_bank = queries.get("job_queries", [])[: int(queries.get("rules", {}).get("query_limit", 16))]
    per_query = int(queries.get("rules", {}).get("max_results_per_query", 8))

    for q in query_bank:
        if not q:
            continue
        try:
            results = search_duckduckgo(session, q, per_query)
        except Exception:
            results = []
        for result in results:
            title = result.get("title", "")
            url = result.get("url", "")
            snippet = result.get("snippet", "")
            text = f"{title} {snippet}"
            discovered.append(
                Job(
                    job_id=hash_id(title, url, q),
                    title=title or "Untitled role",
                    company=guess_company(title, url),
                    location=guess_location(text),
                    remote=guess_remote(text) == "remote",
                    currency=guess_currency(text, profile),
                    source=result.get("search_url", "duckduckgo"),
                    url=url,
                    description=snippet,
                    snippet=snippet,
                    apply_url=url,
                    contact_email=next(iter(extract_emails(text)), None),
                )
            )
    return discovered


def jobs_from_feed() -> list[Job]:
    if not FEED_PATH.exists():
        return []
    raw = read_json(FEED_PATH, [])
    jobs: list[Job] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                jobs.append(Job(**item))
            except TypeError:
                jobs.append(
                    Job(
                        job_id=clean(item.get("job_id") or hash_id(str(item))),
                        title=clean(item.get("title") or item.get("role") or "Untitled role"),
                        company=clean(item.get("company") or item.get("org") or "Unknown Company"),
                        location=clean(item.get("location") or ""),
                        remote=bool(item.get("remote", True)),
                        currency=item.get("currency"),
                        salary_min=item.get("salary_min"),
                        salary_max=item.get("salary_max"),
                        contact_email=item.get("contact_email"),
                        source=clean(item.get("source") or "feed"),
                        url=item.get("url"),
                        description=clean(item.get("description") or ""),
                        snippet=clean(item.get("snippet") or item.get("description") or ""),
                        apply_url=item.get("apply_url"),
                    )
                )
    return jobs


# ---------- scoring / text generation ----------

def score_job(
    job: Job,
    profile: dict[str, Any],
    blacklist: set[str] | None = None,
    queries: dict[str, Any] | None = None,
) -> int:
    blacklist = blacklist or set()
    queries = queries or {"rules": {}}
    text = f"{job.title} {job.company} {job.location} {job.description} {job.snippet}".lower()
    if any(word in text for word in blacklist):
        return 0

    rules = queries.get("rules", {}) if isinstance(queries, dict) else {}
    require_remote = bool(profile.get("remote_only")) or bool(rules.get("require_remote", False))

    if require_remote and not job.remote and not any(h in text for h in REMOTE_HINTS):
        return 0

    score = 0
    if job.remote or any(h in text for h in REMOTE_HINTS):
        score += 30

    if any(role.lower() in job.title.lower() for role in profile.get("target_roles", [])):
        score += 20
    else:
        for role in profile.get("target_roles", []):
            score += int(similarity(job.title, role) * 10)

    for skill in profile.get("skills", []):
        if skill and skill.lower() in text:
            score += 4

    if job.contact_email:
        score += 10
    if job.currency in profile.get("preferred_currencies", []):
        score += 8
    if job.salary_max:
        prefs = profile.get("salary_preferences", {}).get(job.currency or "", {})
        target = prefs.get("target")
        if target and job.salary_max >= target:
            score += 10
    if rules.get("prefer_benefits") and any(token in text for token in ("benefit", "equity", "equipment", "laptop", "learning budget", "pto", "vacation")):
        score += 6

    return min(score, 100)


def build_salary_expectation(job: Job, profile: dict[str, Any]) -> str:
    currency = job.currency or (profile.get("preferred_currencies") or ["USD"])[0]
    prefs = profile.get("salary_preferences", {}).get(currency, {})
    target = prefs.get("target") or prefs.get("floor") or 3000
    return f"{target} {currency}"


def classify_reply(subject: str, body: str) -> str:
    blob = f"{subject} {body}".lower()
    if any(k in blob for k in ("interview", "schedule", "call", "screen", "meet")):
        return "interview"
    if any(k in blob for k in ("offer", "compensation", "contract sent", "welcome aboard")):
        return "offer"
    if any(k in blob for k in ("reject", "rejected", "not selected", "unfortunately", "sorry")):
        return "rejection"
    return "received"


def build_resume_variants(profile: dict[str, Any]) -> str:
    name = profile.get("candidate_name", "Candidate")
    skills = ", ".join(profile.get("skills", [])[:8])
    portfolio = profile.get("portfolio_url", "")
    github = profile.get("github_url", "")
    sections = [
        f"# Resume Variants for {name}",
        "",
        "## Product engineer",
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
        f"Best,\n{profile.get('candidate_name', 'İlkay Yıldız')}"
    )


def build_salary_reply(job: Job, profile: dict[str, Any]) -> str:
    expectation = build_salary_expectation(job, profile)
    return (
        f"Merhaba, bu rol için maaş beklentim yaklaşık {expectation}. "
        f"Toplam paket, sorumluluk seviyesi ve ekip yapısına göre esnek değerlendirebilirim."
    )


# ---------- mail / follow-up ----------

def send_email(to_email: str, subject: str, body: str) -> bool:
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

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
            server.starttls()
            server.login(email_user, email_pass)
            server.send_message(msg)
        return True
    except Exception:
        return False


def decode_mime(value: str) -> str:
    parts = decode_header(value)
    out: list[str] = []
    for part, encoding in parts:
        if isinstance(part, bytes):
            out.append(part.decode(encoding or "utf-8", errors="ignore"))
        else:
            out.append(part)
    return clean("".join(out))


def extract_email_body(msg: EmailMessage) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition", "")).lower()
            if ctype == "text/plain" and "attachment" not in disp:
                payload = part.get_payload(decode=True)
                if payload:
                    try:
                        return payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
                    except Exception:
                        return payload.decode("utf-8", errors="ignore")
    payload = msg.get_payload(decode=True)
    if payload:
        try:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="ignore")
        except Exception:
            return payload.decode("utf-8", errors="ignore")
    return clean(msg.get_payload())


def scan_inbox() -> list[dict[str, Any]]:
    imap_host = os.getenv("IMAP_HOST", "")
    imap_port = int(os.getenv("IMAP_PORT", "993"))
    imap_user = os.getenv("IMAP_USER", os.getenv("EMAIL_USER", ""))
    imap_pass = os.getenv("IMAP_PASS", os.getenv("EMAIL_PASS", ""))
    if not (imap_host and imap_user and imap_pass):
        return []

    results: list[dict[str, Any]] = []
    try:
        with imaplib.IMAP4_SSL(imap_host, imap_port) as mail:
            mail.login(imap_user, imap_pass)
            mail.select("INBOX")
            status, data = mail.search(None, "UNSEEN")
            if status != "OK":
                return []
            for raw_id in data[0].split()[:50]:
                status, msg_data = mail.fetch(raw_id, "(RFC822)")
                if status != "OK" or not msg_data:
                    continue
                raw_msg = msg_data[0][1]
                msg = message_from_bytes(raw_msg)
                subject = decode_mime(msg.get("Subject", ""))
                sender = decode_mime(msg.get("From", ""))
                body = extract_email_body(msg)
                results.append({
                    "subject": subject,
                    "sender": sender,
                    "body": body,
                    "classification": classify_reply(subject, body),
                })
    except Exception:
        return []
    return results


def build_followup_queue(applications: list[dict[str, Any]], days: int) -> list[dict[str, Any]]:
    cutoff = now() - timedelta(days=days)
    queue: list[dict[str, Any]] = []
    for row in applications:
        applied_at = row.get("applied_at")
        if not applied_at:
            continue
        try:
            dt = datetime.fromisoformat(applied_at)
        except Exception:
            continue
        if dt <= cutoff and row.get("status") != "sent":
            queue.append({
                "job_id": row.get("job_id"),
                "company": row.get("company"),
                "title": row.get("title"),
                "followup_reason": "no reply after wait period",
                "followup_subject": f"Follow-up: {row.get('title', '')} at {row.get('company', '')}",
            })
    return queue


# ---------- orchestration ----------

def build_application_packet(job: Job, profile: dict[str, Any], score: int) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        "company": job.company,
        "title": job.title,
        "location": job.location,
        "remote": job.remote,
        "currency": job.currency,
        "score": score,
        "contact_email": job.contact_email,
        "url": job.url,
        "apply_url": job.apply_url,
        "salary_expectation": build_salary_expectation(job, profile),
        "cover_letter": build_cover_letter(job, profile),
        "salary_reply": build_salary_reply(job, profile),
        "status": "queued_for_email_send" if job.contact_email else "queued_for_review",
        "generated_at": iso(),
    }


def main() -> None:
    profile = load_profile()
    queries = load_queries()
    blacklist = load_blacklist(queries)
    applied_ids = load_applied()
    memory = load_memory()

    jobs = jobs_from_feed()
    if not jobs:
        jobs = discover_jobs(profile, queries)

    write_json(FEED_PATH, [job.to_row() for job in jobs])

    scored_jobs: list[tuple[int, Job]] = []
    for job in jobs:
        score = score_job(job, profile, blacklist=blacklist, queries=queries)
        if score <= 0:
            continue
        if job.job_id in applied_ids:
            continue
        scored_jobs.append((score, job))

    scored_jobs.sort(key=lambda x: x[0], reverse=True)

    min_score = int(os.getenv("CAREER_MIN_SCORE", queries.get("rules", {}).get("min_score", 72)))
    max_apply = int(os.getenv("CAREER_MAX_APPS_PER_RUN", queries.get("rules", {}).get("max_apply_per_run", 8)))
    followup_days = int(os.getenv("CAREER_FOLLOWUP_DAYS", queries.get("rules", {}).get("followup_days", 5)))
    auto_apply = os.getenv("CAREER_AUTO_APPLY", "1") == "1"
    dry_run = os.getenv("CAREER_DRY_RUN", "0") == "1"

    queue_rows: list[dict[str, Any]] = []
    applications: list[dict[str, Any]] = []
    reply_rows: list[dict[str, Any]] = []
    applied_this_run: set[str] = set()

    for score, job in scored_jobs:
        queue_rows.append({**job.to_row(), "score": score})
        packet = build_application_packet(job, profile, score)

        if auto_apply and not dry_run and score >= min_score and job.contact_email and len(applications) < max_apply:
            sent = send_email(job.contact_email, f"Application: {job.title}", f"{packet['cover_letter']}\n\nSalary expectation: {packet['salary_expectation']}")
            packet["email_sent"] = sent
            packet["status"] = "sent" if sent else "queued_for_email_send"
            packet["applied_at"] = iso()
            applications.append(packet)
            applied_this_run.add(job.job_id)
            if sent:
                reply_rows.append({
                    "job_id": job.job_id,
                    "company": job.company,
                    "title": job.title,
                    "reply_kind": "salary",
                    "reply_text": packet["salary_reply"],
                })
        else:
            packet["status"] = "queued_for_review"
            applications.append(packet)

    inbox_events = scan_inbox()
    reply_rows.extend(
        {
            "subject": item.get("subject", ""),
            "sender": item.get("sender", ""),
            "classification": item.get("classification", "received"),
            "body": item.get("body", ""),
        }
        for item in inbox_events
    )

    followups = build_followup_queue(applications, followup_days)
    brief = {
        "generated_at": iso(),
        "jobs_seen": len(jobs),
        "jobs_scored": len(scored_jobs),
        "queue_size": len(queue_rows),
        "applications_ready": len(applications),
        "applications_sent": sum(1 for a in applications if a.get("status") == "sent"),
        "followups_ready": len(followups),
        "inbox_events": len(inbox_events),
        "auto_apply": auto_apply,
        "dry_run": dry_run,
    }
    metrics = {
        "generated_at": iso(),
        "applied_ids": sorted(applied_this_run),
        "reply_counts": {
            "interview": sum(1 for r in inbox_events if r.get("classification") == "interview"),
            "offer": sum(1 for r in inbox_events if r.get("classification") == "offer"),
            "rejection": sum(1 for r in inbox_events if r.get("classification") == "rejection"),
            "received": sum(1 for r in inbox_events if r.get("classification") == "received"),
        },
    }

    write_json(PACKETS_PATH, applications)
    write_json(BRIEF_JSON, brief)
    write_json(METRICS_JSON, metrics)
    write_json(APPLIED_PATH, {"generated_at": iso(), "applied_ids": sorted(set(applied_ids) | applied_this_run)})
    write_json(MEMORY_PATH, {**memory, "last_run": iso(), "recent_jobs": queue_rows[:20], "recent_ids": [row.get("job_id") for row in queue_rows[:20]]})
    write_text(BRIEF_MD, "# Career Brief\n\n" + "\n".join(f"- {k}: {v}" for k, v in brief.items()))
    write_text(RESUME_MD, build_resume_variants(profile))
    write_csv(QUEUE_CSV, queue_rows)
    write_csv(APPLICATION_LOG, [{"job_id": a.get("job_id"), "company": a.get("company"), "title": a.get("title"), "score": a.get("score"), "status": a.get("status"), "applied_at": a.get("applied_at", "")} for a in applications])
    write_csv(REPLY_LOG, [{"job_id": r.get("job_id", ""), "company": r.get("company", ""), "title": r.get("title", ""), "reply_kind": r.get("reply_kind", r.get("classification", "")), "reply_text": r.get("reply_text", r.get("body", ""))} for r in reply_rows])
    write_csv(FOLLOWUP_CSV, followups)

    save_applied(set(applied_ids) | applied_this_run)
    save_memory({**memory, "last_run": iso(), "recent_jobs": queue_rows[:20], "recent_ids": [row.get("job_id") for row in queue_rows[:20]]})


if __name__ == "__main__":
    main()
