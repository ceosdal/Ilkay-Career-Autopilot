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


def profile_value(profile: Any, key: str, default: Any = None) -> Any:
    if profile is None:
        return default
    if isinstance(profile, dict):
        return profile.get(key, default)
    if hasattr(profile, "keys"):
        try:
            return profile[key]
        except Exception:
            try:
                return profile.get(key, default)
            except Exception:
                return default
    try:
        return getattr(profile, key)
    except Exception:
        return default


def profile_list(profile: Any, key: str) -> list[Any]:
    value = profile_value(profile, key, [])
    if value is None:
        return []
    if isinstance(value, str):
        parts = [clean(part) for part in re.split(r"[;,\n]+", value) if clean(part)]
        return parts or ([clean(value)] if clean(value) else [])
    if isinstance(value, (list, tuple, set)):
        return [item for item in value if clean(item)]
    if hasattr(value, "keys"):
        try:
            return [value[k] for k in value.keys() if clean(value[k])]
        except Exception:
            return [clean(value)] if clean(value) else []
    return [value] if clean(value) else []


def profile_skill_string(profile: Any, limit: int = 8) -> str:
    skills = profile_list(profile, "skills")
    if not skills:
        return ""
    return ", ".join(clean(skill) for skill in skills[:limit] if clean(skill))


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
    if "€" in text or "eur" in blob:
        return "EUR"
    if "$" in text or "usd" in blob or "us$" in blob:
        return "USD"
    if "₺" in text or "try" in blob or "tl" in blob:
        return "TRY"
    currencies = profile.get("preferred_currencies", [])
    return currencies[0] if currencies else "USD"


def extract_salary_numbers(text: str) -> tuple[int | None, int | None]:
    nums = [int(x.replace(",", "").replace(".", "")) for x in re.findall(r"(?:\$|€|£|₺)?\s?(\d{2,6}(?:[.,]\d{3})?)", text)]
    if not nums:
        return None, None
    if len(nums) == 1:
        return nums[0], nums[0]
    return min(nums), max(nums)


def parse_contact_email(text: str) -> str | None:
    m = EMAIL_RE.search(text or "")
    return m.group(0) if m else None


# ---------- scoring / tailoring ----------

def profile_to_text(profile: Any) -> str:
    if isinstance(profile, dict):
        chunks: list[str] = []
        for k, v in profile.items():
            if isinstance(v, (str, int, float, bool)):
                chunks.append(f"{k}: {v}")
            elif isinstance(v, (list, tuple, set)):
                chunks.append(f"{k}: {', '.join(clean(x) for x in v if clean(x))}")
        return "\n".join(chunks)
    return clean(profile)


def skills_preview(profile: Any, limit: int = 8) -> str:
    return profile_skill_string(profile, limit=limit)


def build_resume_variants(job: Job, profile: Any) -> str:
    portfolio = clean(profile_value(profile, "portfolio_url", DEFAULT_PROFILE["portfolio_url"]))
    github = clean(profile_value(profile, "github_url", DEFAULT_PROFILE["github_url"]))
    candidate_name = clean(profile_value(profile, "candidate_name", DEFAULT_PROFILE["candidate_name"]))
    skills = skills_preview(profile, limit=8)

    sections = [
        f"# {candidate_name} — Tailored Resume Notes",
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
        f"Best,\n{profile_value(profile, 'candidate_name', 'İlkay Yıldız')}"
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
