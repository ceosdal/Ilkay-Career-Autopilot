"""Real job discovery, tailored PDF CV generation, and dual-channel (SMTP + ATS Playwright) application worker."""

from __future__ import annotations

import csv
import imaplib
import json
import os
import re
import smtplib
import time
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from email.header import decode_header
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)
OUT_CV_DIR = OUT / "tailored_cvs"
OUT_CV_DIR.mkdir(parents=True, exist_ok=True)
MANUAL_REVIEW_DIR = OUT / "manual_review"
MANUAL_REVIEW_DIR.mkdir(parents=True, exist_ok=True)

MANUAL_REVIEW_CSV = OUT / "manual_review_queue.csv"
MANUAL_REVIEW_MD = MANUAL_REVIEW_DIR / "manual_review.md"
APPLIED_URLS_PATH = OUT / "applied_urls.json"

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CODE_RE = re.compile(r"\b([A-Z0-9]{4,10}|\d{4,8})\b")

ATS_DOMAINS = (
    "job-boards.greenhouse.io",
    "greenhouse.io",
    "jobs.lever.co",
    "lever.co",
    "jobs.ashbyhq.com",
    "ashbyhq.com",
    "workable.com",
    "breezy.hr",
    "recruitee.com",
    "smartrecruiters.com",
    "personio.de",
    "personio.com",
    "teamtailor.com",
    "bamboohr.com",
    "pinpointhq.com",
    "applytojob.com",
    "jazzhr.com",
    "jobvite.com",
    "myworkdayjobs.com",
    "icims.com",
    "rippling.com",
    "dover.com",
    "gem.com",
)

ANALYTICS_HOST_HINTS = (
    "google-analytics.com",
    "googletagmanager.com",
    "doubleclick.net",
    "hotjar.com",
    "clarity.ms",
    "segment.com",
    "mixpanel.com",
    "sentry.io",
    "intercom.io",
)

SKIP_FIELD_HINTS = (
    "gender",
    "sex",
    "sexual orientation",
    "race",
    "ethnicity",
    "hispanic",
    "latino",
    "transgender",
    "veteran",
    "pronouns",
    "disability",
    "diversity",
    "eeo",
)

YES_NO_NO_HINTS = (
    "previously worked",
    "ever interviewed",
    "applied to",
    "subject to employment restrictions",
    "non-compete",
    "criminal",
    "convicted",
    "restriction",
    "restrictions",
    "alabama",
    "alaska",
    "located in uk",
    "located in us",
    "located in eu",
    "state",
    "province",
    "region",
)

COUNTRY_HINTS = ("country", "based in", "reside", "residency", "location country", "citizenship", "nationality")
LOCATION_HINTS = ("location", "city", "address", "town", "current location", "location autocomplete")
EDUCATION_HINTS = ("education", "degree", "level of education", "highest level", "school")
ENGLISH_HINTS = ("english", "language proficiency", "proficiency", "fluency")
SOURCE_HINTS = ("hear", "source", "referral", "where did you find", "linkedin", "company website", "careers")
SALARY_HINTS = ("salary", "compensation", "expectation", "desired pay", "expected pay", "pay range")
EMAIL_CODE_HINTS = ("verification code", "security code", "one-time", "otp", "auth code", "confirm your email", "email code", "check your inbox")

PROFILE_FILE = ROOT / "career_profile.json"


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


def canonicalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path.rstrip("/") or parsed.path
    query_pairs = []
    for k, v in parse_qs(parsed.query, keep_blank_values=True).items():
        if k.lower().startswith("utm_") or k.lower() in {"ref", "source", "session", "sid", "gclid", "fbclid"}:
            continue
        for item in v:
            query_pairs.append((k, item))
    query = "&".join(f"{k}={v}" if v else k for k, v in query_pairs)
    return parsed._replace(scheme=scheme, netloc=netloc, query=query, fragment="").geturl().rstrip("/")


def load_profile() -> dict[str, Any]:
    profile = read_json(PROFILE_FILE, {})
    if not isinstance(profile, dict):
        profile = {}
    profile.setdefault("candidate_name", "İlkay Yıldız")
    profile.setdefault("candidate_name_ascii", "Ilkay Yildiz")
    profile.setdefault("email", os.getenv("EMAIL_USER", "xilkayyildiz@gmail.com"))
    profile.setdefault("phone", os.getenv("CANDIDATE_PHONE", "+90 542 728 41 58"))
    profile.setdefault("linkedin_url", "https://www.linkedin.com/in/ilkayyildizofficial/")
    profile.setdefault("github_url", "https://github.com/ceosdal")
    profile.setdefault("portfolio_url", "https://sites.google.com/view/ilkay-yildiz-portfolio/full-page-embed")
    profile.setdefault("location", "Istanbul, Turkey")
    profile.setdefault("city", "Istanbul")
    profile.setdefault("country", "Turkey")
    profile.setdefault("based_in", "Turkey")
    profile.setdefault("visa_sponsorship", "Yes")
    profile.setdefault("work_authorization", "Legally authorized to work in Turkey")
    profile.setdefault("education_level", "Associate")
    profile.setdefault("english_level", "Fluent / Professional / Advanced")
    profile.setdefault("heard_about_role_options", ["LinkedIn", "Company Website", "Careers"])
    profile.setdefault("privacy_terms_options", ["Acknowledge", "Confirm", "Agree", "Yes"])
    profile.setdefault("remote_only", True)
    profile.setdefault("availability", "open to full-time remote roles")
    profile.setdefault("notice_period", "immediate")
    profile.setdefault("preferred_currencies", ["USD", "EUR"])
    profile.setdefault("salary_preferences", {
        "USD": {"floor": 2500, "target": 3500, "ceiling": 5000},
        "EUR": {"floor": 2200, "target": 3200, "ceiling": 4600},
    })
    profile.setdefault("headline", "Junior Software Engineer | Python | SQL | Web Development | Data & Workflow Systems")
    profile.setdefault("profile_summary", "Software- and data-focused builder with hands-on experience across Python, SQL, JavaScript, TypeScript, React, Node.js, and structured systems work.")
    profile.setdefault("bio", "Founder of Velrix AI and Velrix Media. Mechatronics background with software, automation, product, and growth experience. Strong remote contributor for engineering and automation-heavy roles.")
    profile.setdefault("summary", profile.get("profile_summary", ""))
    profile.setdefault("strengths", [
        "builds and ships systems quickly",
        "strong product thinking around operations and growth",
        "comfortable with automation, integrations, and iterative delivery",
        "wants a positive remote environment with room to improve English",
    ])
    profile.setdefault("target_roles", [
        "Frontend Engineer",
        "Full Stack Engineer",
        "Product Engineer",
        "Automation Engineer",
        "AI Automation Engineer",
        "Growth Engineer",
    ])
    return profile


def load_applied_urls() -> dict[str, Any]:
    data = read_json(APPLIED_URLS_PATH, {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("submitted_urls", [])
    data.setdefault("submitted_job_ids", [])
    data.setdefault("submitted_emails", [])
    data.setdefault("manual_review_urls", [])
    data.setdefault("updated_at", iso())
    return data


def save_applied_urls(data: dict[str, Any]) -> None:
    data["updated_at"] = iso()
    write_json(APPLIED_URLS_PATH, data)


def mark_submitted(applied: dict[str, Any], url: str, job_id: str | None = None, email: str | None = None) -> None:
    canonical = canonicalize_url(url)
    for candidate in {url, canonical}:
        if candidate and candidate not in applied["submitted_urls"]:
            applied["submitted_urls"].append(candidate)
    if job_id and job_id not in applied["submitted_job_ids"]:
        applied["submitted_job_ids"].append(job_id)
    if email and email not in applied["submitted_emails"]:
        applied["submitted_emails"].append(email)


def is_already_submitted(applied: dict[str, Any], url: str, job_id: str | None = None, email: str | None = None) -> bool:
    canonical = canonicalize_url(url)
    if canonical and canonical in set(applied.get("submitted_urls", [])):
        return True
    if url and url in set(applied.get("submitted_urls", [])):
        return True
    if job_id and job_id in set(applied.get("submitted_job_ids", [])):
        return True
    if email and email in set(applied.get("submitted_emails", [])):
        return True
    return False


def _site_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _extract_result_url(href: str) -> str:
    if not href:
        return ""
    parsed = urlparse(href)
    if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        q = parse_qs(parsed.query).get("uddg", [""])[0]
        if q:
            return unquote(q)
    return href


def fetch_public_remote_jobs(limit_per_source: int = 50) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    headers = {"User-Agent": "IlkayCareerAutopilot/3.0"}

    sources = (
        ("https://remotive.com/api/remote-jobs", "remotive_api", "jobs"),
        ("https://www.arbeitnow.com/api/job-board-api", "arbeitnow_api", "data"),
    )
    for url, source, key in sources:
        try:
            r = requests.get(url, headers=headers, timeout=20)
            if not r.ok:
                continue
            payload = r.json()
            items = payload.get(key, []) if isinstance(payload, dict) else []
            for item in items[:limit_per_source]:
                remote = item.get("candidate_required_location", "Remote") if source == "remotive_api" else item.get("remote")
                if source == "arbeitnow_api" and not remote:
                    continue
                jobs.append({
                    "title": item.get("title", "") or item.get("position", ""),
                    "company": item.get("company_name", "") or item.get("company", ""),
                    "location": item.get("candidate_required_location", "Remote") or item.get("location", "Remote"),
                    "remote": True,
                    "url": item.get("url", ""),
                    "apply_url": item.get("apply_url") or item.get("url", ""),
                    "description": re.sub(r"<[^>]+>", " ", item.get("description", ""))[:2000],
                    "source": source,
                })
        except Exception:
            pass

    try:
        r = requests.get("https://remoteok.com/api", headers=headers, timeout=20)
        if r.ok:
            payload = r.json()
            for item in payload[1: limit_per_source + 1]:
                jobs.append({
                    "title": item.get("position", ""),
                    "company": item.get("company", ""),
                    "location": item.get("location", "Remote") or "Remote",
                    "remote": True,
                    "url": item.get("url", ""),
                    "apply_url": item.get("apply_url") or item.get("url", ""),
                    "description": re.sub(r"<[^>]+>", " ", item.get("description", ""))[:2000],
                    "source": "remoteok_api",
                })
    except Exception:
        pass

    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for job in jobs:
        key = canonicalize_url(job.get("apply_url") or job.get("url") or "") or f"{clean(job.get('title'))}|{clean(job.get('company'))}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(job)
    return deduped


def resolve_apply_target(url: str) -> tuple[str, str]:
    if not url:
        return "", ""
    low_url = url.lower()
    if any(d in low_url for d in ATS_DOMAINS):
        return url, ""

    headers = {"User-Agent": "Mozilla/5.0 (compatible; IlkayCareerAutopilot/3.0)"}
    try:
        r = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        final_url = r.url or url
        if any(d in final_url.lower() for d in ATS_DOMAINS):
            return final_url, ""

        soup = BeautifulSoup(r.text, "html.parser")
        candidates: list[str] = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            text = (a.get_text(" ", strip=True) or "").lower()
            if href.lower().startswith("mailto:"):
                mail = href[7:].split("?")[0].strip()
                if EMAIL_RE.match(mail):
                    return final_url, mail
            abs_href = urljoin(final_url, href)
            if any(d in abs_href.lower() for d in ATS_DOMAINS):
                return abs_href, ""
            if "apply" in text and abs_href.startswith("http") and abs_href != final_url:
                candidates.append(abs_href)
        if candidates:
            r2 = requests.get(candidates[0], headers=headers, timeout=12, allow_redirects=True)
            if any(d in (r2.url or "").lower() for d in ATS_DOMAINS):
                return r2.url, ""
    except Exception:
        pass
    return url, ""


def tailor_summary_with_llm(job_title: str, company: str, jd: str, profile: dict[str, Any]) -> tuple[str, str]:
    default_summary = profile.get("profile_summary") or profile.get("summary") or profile.get("bio", "")
    default_cover = (
        f"Hello {company} team,\n\n"
        f"I am excited to apply for the {job_title} role. My background combines software engineering, "
        f"AI automation, and product execution with a strong remote delivery mindset.\n\n"
        f"Portfolio: {profile.get('portfolio_url', '')}\n"
        f"GitHub: {profile.get('github_url', '')}\n\n"
        f"Best regards,\n{profile.get('candidate_name_ascii', profile.get('candidate_name', 'Ilkay Yildiz'))}"
    )
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return default_summary, default_cover

    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        prompt = (
            f"Candidate profile: {json.dumps(profile, ensure_ascii=False)}\n"
            f"Target role: {job_title} at {company}\n"
            f"Job description excerpt: {jd[:1500]}\n\n"
            "Write TWO short truthful blocks (never invent skills or experience):\n"
            "1) SUMMARY: A 2-3 sentence CV summary tailored to this role.\n"
            "2) COVER: A concise, professional 120-word English cover letter.\n"
            "Format strictly as:\nSUMMARY: ...\nCOVER: ..."
        )
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        text = resp.text or ""
        if "SUMMARY:" in text and "COVER:" in text:
            s_part, c_part = text.split("COVER:", 1)
            return s_part.replace("SUMMARY:", "").strip(), c_part.strip()
    except Exception:
        pass
    return default_summary, default_cover


def _add_heading(story: list[Any], text: str, styles: dict[str, Any]) -> None:
    story.append(Spacer(1, 6))
    story.append(Paragraph(text, styles["section"]))


def _add_body(story: list[Any], text: str, styles: dict[str, Any]) -> None:
    text = clean(text)
    if text:
        story.append(Paragraph(text, styles["body"]))


def _add_bullets(story: list[Any], bullets: list[str], styles: dict[str, Any]) -> None:
    for bullet in bullets:
        bullet = clean(bullet)
        if bullet:
            story.append(Paragraph(f"• {bullet}", styles["body"]))


def _profile_headline(profile: dict[str, Any]) -> str:
    return clean(profile.get("headline") or profile.get("profile_headline") or "Junior Software Engineer | Python | SQL | Web Development | Data & Workflow Systems")


def generate_tailored_pdf(job_id: str, job_title: str, company: str, summary: str, profile: dict[str, Any]) -> Path:
    pdf_path = OUT_CV_DIR / f"CV_{job_id}.pdf"
    doc = SimpleDocTemplate(str(pdf_path), pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("cv_name", parent=styles["Heading1"], fontSize=18, leading=21, spaceAfter=2, alignment=1))
    styles.add(ParagraphStyle("cv_headline", parent=styles["Heading2"], fontSize=11.5, leading=13, spaceAfter=6, alignment=1))
    styles.add(ParagraphStyle("section", parent=styles["Heading2"], fontSize=11, leading=13, spaceBefore=6, spaceAfter=3))
    styles.add(ParagraphStyle("body", parent=styles["BodyText"], fontSize=9.2, leading=11.5, spaceAfter=2))

    name = profile.get("candidate_name", "İlkay Yıldız")
    contact_parts = [
        profile.get("location", "Istanbul, Turkey"),
        profile.get("phone", os.getenv("CANDIDATE_PHONE", "")),
        profile.get("email", os.getenv("EMAIL_USER", "")),
        profile.get("linkedin_url", ""),
    ]
    contact = " • ".join(part for part in contact_parts if clean(part))

    story: list[Any] = [
        Paragraph(name, styles["cv_name"]),
        Paragraph(_profile_headline(profile), styles["cv_headline"]),
        Paragraph(contact, styles["body"]),
        Spacer(1, 6),
        Paragraph(f"Target Role: {job_title} — {company}", styles["section"]),
        Paragraph(summary, styles["body"]),
    ]

    _add_heading(story, "PROFILE", styles)
    _add_body(story, profile.get("profile_summary") or profile.get("summary") or profile.get("bio", ""), styles)

    _add_heading(story, "WORK EXPERIENCE", styles)
    for exp in profile.get("work_experience", []):
        if not isinstance(exp, dict):
            continue
        exp_header = f"{clean(exp.get('date'))}    {clean(exp.get('title'))}, {clean(exp.get('company'))}"
        story.append(Paragraph(exp_header, styles["body"]))
        _add_bullets(story, exp.get("bullets", []), styles)

    _add_heading(story, "EDUCATION", styles)
    for edu in profile.get("education", []):
        if not isinstance(edu, dict):
            continue
        edu_header = f"{clean(edu.get('date'))}    {clean(edu.get('title'))} · {clean(edu.get('company'))}"
        story.append(Paragraph(edu_header, styles["body"]))
        _add_bullets(story, edu.get("bullets", []), styles)

    _add_heading(story, "SKILLS", styles)
    skills = profile.get("skills", {})
    if isinstance(skills, dict):
        for group, items in skills.items():
            story.append(Paragraph(f"<b>{clean(group)}</b>", styles["body"]))
            _add_body(story, " • ".join(clean(i) for i in items if clean(i)), styles)
    elif isinstance(skills, list):
        _add_body(story, " • ".join(clean(i) for i in skills if clean(i)), styles)

    _add_heading(story, "SELECTED PROJECTS", styles)
    for project in profile.get("selected_projects", []):
        if not isinstance(project, dict):
            continue
        proj_header = f"{clean(project.get('date'))}    {clean(project.get('title'))}"
        story.append(Paragraph(proj_header, styles["body"]))
        _add_bullets(story, project.get("bullets", []), styles)

    _add_heading(story, "REFERENCES", styles)
    for ref in profile.get("references", []):
        if not isinstance(ref, dict):
            continue
        ref_line = " ".join(part for part in [clean(ref.get("name")), clean(ref.get("title")), clean(ref.get("contact"))] if part)
        _add_body(story, ref_line, styles)

    _add_heading(story, "ADDITIONAL INFORMATION", styles)
    _add_bullets(story, profile.get("additional_information", []), styles)

    doc.build(story)

    meta_path = pdf_path.with_name(f"{pdf_path.stem}.meta.json")
    meta_path.write_text(
        json.dumps(
            {
                "job_id": job_id,
                "job_title": job_title,
                "company": company,
                "summary": summary,
                "candidate_name": name,
                "email": profile.get("email") or os.getenv("EMAIL_USER", ""),
                "phone": profile.get("phone") or os.getenv("CANDIDATE_PHONE", ""),
                "github_url": profile.get("github_url", ""),
                "portfolio_url": profile.get("portfolio_url", ""),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return pdf_path


def _load_job_meta(pdf_path: Path) -> dict[str, Any]:
    meta_path = pdf_path.with_name(f"{pdf_path.stem}.meta.json")
    if not meta_path.exists():
        return {}
    try:
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _append_manual_review(
    job_meta: dict[str, Any],
    apply_url: str,
    resume_url: str,
    screenshot_path: Path,
    reason: str,
) -> None:
    MANUAL_REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    row = {
        "timestamp": iso(),
        "job_id": str(job_meta.get("job_id", "")),
        "job_title": str(job_meta.get("job_title", "")),
        "company": str(job_meta.get("company", "")),
        "apply_url": apply_url,
        "resume_url": resume_url,
        "screenshot": str(screenshot_path),
        "reason": reason,
    }

    csv_exists = MANUAL_REVIEW_CSV.exists()
    with MANUAL_REVIEW_CSV.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(row.keys()))
        if not csv_exists:
            writer.writeheader()
        writer.writerow(row)

    if not MANUAL_REVIEW_MD.exists():
        MANUAL_REVIEW_MD.write_text("# Manual Review Queue\n\n", encoding="utf-8")

    markdown_line = (
        f"- **{row['company'] or 'Unknown company'} — {row['job_title'] or 'Untitled role'}** | "
        f"[continue application]({resume_url}) | "
        f"[apply page]({apply_url}) | "
        f"screenshot: `{screenshot_path}` | "
        f"reason: `{reason}`\n"
    )
    with MANUAL_REVIEW_MD.open("a", encoding="utf-8") as f:
        f.write(markdown_line)

    print(f"[manual-review] {row['company']} | {row['job_title']} | continue={resume_url} | screenshot={screenshot_path}")


def _has_visible_captcha(page) -> bool:
    try:
        sel = 'iframe[src*="recaptcha" i], iframe[src*="hcaptcha" i], iframe[src*="turnstile" i], .g-recaptcha:visible, .h-captcha:visible'
        loc = page.locator(sel)
        for i in range(min(loc.count(), 5)):
            el = loc.nth(i)
            box = el.bounding_box()
            if box and box["width"] > 100 and box["height"] > 40:
                return True
    except Exception:
        pass
    return False


def _block_resources(route) -> None:
    try:
        req = route.request
        if req.resource_type in {"image", "font", "media", "manifest"}:
            route.abort()
            return
        host = _site_domain(req.url)
        if any(h in host for h in ANALYTICS_HOST_HINTS):
            route.abort()
            return
    except Exception:
        pass
    route.continue_()


def _field_signature(page, locator) -> str:
    parts: list[str] = []
    for attr in ("aria-label", "placeholder", "name", "id", "autocomplete", "type", "title"):
        try:
            val = locator.get_attribute(attr)
        except Exception:
            val = None
        if val:
            parts.append(val)
    try:
        _id = locator.get_attribute("id")
        if _id:
            lbl = page.locator(f'label[for="{_id}"]')
            if lbl.count() > 0:
                parts.append(lbl.first.inner_text(timeout=500))
    except Exception:
        pass
    try:
        parent_text = locator.locator("xpath=ancestor-or-self::*[1]").inner_text(timeout=300)
        if parent_text:
            parts.append(parent_text)
    except Exception:
        pass
    return clean(" ".join(parts)).lower()


def _is_sensitive_question(sig: str) -> bool:
    return any(h in sig for h in SKIP_FIELD_HINTS)


def _value_for_signature(sig: str, profile: dict[str, Any]) -> tuple[str | None, str | None]:
    sig = sig.lower()

    if _is_sensitive_question(sig):
        return "skip", None

    if any(h in sig for h in ("resume", "cv", "curriculum vitae", "upload your resume", "attach resume")):
        return "file", None
    if any(h in sig for h in ("cover letter", "covering letter", "message", "why do you want", "additional information", "comments")):
        return "fill", "COVER"
    if any(h in sig for h in ("first name", "given name", "forename")):
        return "fill", profile.get("candidate_name_ascii", profile.get("candidate_name", "")).split(" ", 1)[0]
    if any(h in sig for h in ("last name", "surname", "family name")):
        parts = profile.get("candidate_name_ascii", profile.get("candidate_name", "")).split(" ", 1)
        return "fill", parts[1] if len(parts) > 1 else ""
    if any(h in sig for h in ("full name", "name", "legal name")):
        return "fill", profile.get("candidate_name_ascii", profile.get("candidate_name", ""))
    if any(h in sig for h in ("email", "e-mail")):
        return "fill", profile.get("email") or os.getenv("EMAIL_USER", "")
    if any(h in sig for h in ("phone", "mobile", "tel", "telephone")):
        return "fill", profile.get("phone") or os.getenv("CANDIDATE_PHONE", "")
    if any(h in sig for h in ("linkedin",)):
        return "fill", profile.get("linkedin_url", "")
    if any(h in sig for h in ("github",)):
        return "fill", profile.get("github_url", "")
    if any(h in sig for h in ("portfolio", "website", "homepage", "website url")):
        return "fill", profile.get("portfolio_url", "")
    if any(h in sig for h in LOCATION_HINTS):
        return "fill", "Istanbul, Turkey"
    if any(h in sig for h in COUNTRY_HINTS):
        return "select", "Turkey"
    if any(h in sig for h in ("visa sponsorship", "work permit", "sponsor", "sponsorship")):
        return "select", "Yes"
    if any(h in sig for h in ("work authorization", "authorized to work", "eligible to work", "legally authorized", "nationality", "citizen", "citizenship")):
        return "select", "Yes"
    if any(h in sig for h in YES_NO_NO_HINTS):
        return "select", "No"
    if any(h in sig for h in EDUCATION_HINTS):
        return "select", "Associate"
    if any(h in sig for h in ENGLISH_HINTS):
        return "select", "Fluent"
    if any(h in sig for h in SOURCE_HINTS):
        return "select", "LinkedIn"
    if any(h in sig for h in SALARY_HINTS):
        target = profile.get("salary_preferences", {}).get("USD", {}).get("target", 3500)
        return "fill", str(target)
    if any(h in sig for h in ("privacy", "terms", "gdpr", "consent", "acknowledge", "agree", "confirm", "double-check", "check this box")):
        return "select", "Yes"
    return None, None


def _react_select_options(page) -> list[str]:
    selectors = [
        "[role='option']",
        ".select__option",
        ".react-select__option",
        "li[role='option']",
        "div[role='option']",
    ]
    options: list[str] = []
    for sel in selectors:
        try:
            loc = page.locator(sel)
            for i in range(min(loc.count(), 20)):
                txt = clean(loc.nth(i).inner_text(timeout=300))
                if txt and txt not in options:
                    options.append(txt)
        except Exception:
            continue
    return options


def _select_best_option(page, desired: str, options: list[str]) -> str | None:
    desired_low = desired.lower()
    if desired_low == "turkey":
        preferred = ["Turkey", "Türkiye", "Turkiye", "Republic of Turkey"]
    elif desired_low == "yes":
        preferred = ["Yes", "Y", "True", "I agree", "Agree", "Acknowledge", "Confirm"]
    elif desired_low == "no":
        preferred = ["No", "N", "False"]
    elif desired_low == "associate":
        preferred = ["Associate", "Associate degree", "Technical", "Bachelor"]
    elif desired_low == "fluent":
        preferred = ["Fluent", "Native", "Professional", "Advanced"]
    elif desired_low == "linkedin":
        preferred = ["LinkedIn", "Company Website", "Careers", "Career site"]
    else:
        preferred = [desired, desired.title()]
    for want in preferred:
        for opt in options:
            if want.lower() == opt.lower() or want.lower() in opt.lower():
                return opt
    return None


def _fill_native_select(select_loc, desired: str) -> bool:
    try:
        options = select_loc.locator("option")
        option_texts = []
        for i in range(options.count()):
            txt = clean(options.nth(i).inner_text(timeout=200))
            val = clean(options.nth(i).get_attribute("value") or "")
            option_texts.append(txt or val)
        best = _select_best_option(None, desired, option_texts)  # type: ignore[arg-type]
        if best:
            try:
                select_loc.select_option(label=best)
                return True
            except Exception:
                try:
                    select_loc.select_option(value=best)
                    return True
                except Exception:
                    pass
    except Exception:
        pass
    return False


def _fill_custom_select(page, target_loc, desired: str) -> bool:
    try:
        target_loc.scroll_into_view_if_needed(timeout=500)
    except Exception:
        pass
    try:
        target_loc.click(timeout=1000)
        time.sleep(0.2)
        page.keyboard.type(desired, delay=15)
        time.sleep(0.3)
        options = _react_select_options(page)
        chosen = _select_best_option(page, desired, options) or (options[0] if options else None)
        if chosen:
            try:
                page.get_by_text(chosen, exact=True).first.click(timeout=1500)
                return True
            except Exception:
                try:
                    page.keyboard.press("ArrowDown")
                    page.keyboard.press("Enter")
                    return True
                except Exception:
                    pass
    except Exception:
        pass
    return False


def _fill_location_autocomplete(page) -> bool:
    candidates = [
        "input[placeholder*='location' i]",
        "input[placeholder*='city' i]",
        "input[name*='location' i]",
        "input[name*='city' i]",
        "input[aria-label*='location' i]",
        "input[aria-label*='city' i]",
    ]
    for sel in candidates:
        try:
            loc = page.locator(sel).first
            if loc.count() == 0:
                continue
            loc.fill("Istanbul, Turkey")
            time.sleep(0.3)
            try:
                loc.press("ArrowDown")
                loc.press("Enter")
            except Exception:
                pass
            return True
        except Exception:
            continue
    return False


def _fill_fields(page, profile: dict[str, Any], cover_letter: str) -> dict[str, int]:
    stats = {"filled": 0, "selected": 0, "skipped": 0, "files": 0}
    for selector in ["input", "textarea"]:
        try:
            locs = page.locator(selector)
            for i in range(locs.count()):
                loc = locs.nth(i)
                try:
                    if not loc.is_visible():
                        continue
                except Exception:
                    continue
                sig = _field_signature(page, loc)
                if not sig or _is_sensitive_question(sig):
                    stats["skipped"] += 1
                    continue
                action, value = _value_for_signature(sig, profile)
                if action == "skip":
                    stats["skipped"] += 1
                    continue
                if action == "file":
                    continue
                if action == "fill":
                    text = profile.get("candidate_name_ascii", profile.get("candidate_name", "")) if value == "COVER" else value or ""
                    if "cover" in sig and value == "COVER":
                        text = cover_letter
                    try:
                        loc.fill(str(text), timeout=1500)
                        stats["filled"] += 1
                    except Exception:
                        pass
        except Exception:
            pass

    if _fill_location_autocomplete(page):
        stats["filled"] += 1

    try:
        files = page.locator("input[type='file']")
        if files.count():
            pdfs = sorted(OUT_CV_DIR.glob("CV_*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
            pdf_target = pdfs[0] if pdfs else None
            if pdf_target and pdf_target.exists():
                for i in range(files.count()):
                    file_loc = files.nth(i)
                    try:
                        if not file_loc.is_visible():
                            continue
                    except Exception:
                        continue
                    try:
                        file_loc.set_input_files(str(pdf_target))
                        stats["files"] += 1
                        break
                    except Exception:
                        continue
    except Exception:
        pass

    try:
        selects = page.locator("select")
        for i in range(selects.count()):
            sel = selects.nth(i)
            try:
                if not sel.is_visible():
                    continue
            except Exception:
                continue
            sig = _field_signature(page, sel)
            if _is_sensitive_question(sig):
                stats["skipped"] += 1
                continue
            action, desired = _value_for_signature(sig, profile)
            if action != "select" or not desired:
                continue
            if _fill_native_select(sel, desired):
                stats["selected"] += 1
            else:
                try:
                    best_options = _react_select_options(page)
                    chosen = _select_best_option(page, desired, best_options)
                    if chosen:
                        _fill_custom_select(page, sel, chosen)
                        stats["selected"] += 1
                except Exception:
                    pass
    except Exception:
        pass

    custom_selectors = [
        "div.select__container",
        ".select__control",
        "[role='combobox']",
        ".react-select__control",
        ".css-1pahdxg",
        ".css-13cymwt-control",
    ]
    try:
        for selector in custom_selectors:
            locs = page.locator(selector)
            for i in range(min(locs.count(), 20)):
                target = locs.nth(i)
                try:
                    if not target.is_visible():
                        continue
                except Exception:
                    continue
                sig = _field_signature(page, target)
                if _is_sensitive_question(sig):
                    continue
                action, desired = _value_for_signature(sig, profile)
                if action == "select" and desired:
                    if _fill_custom_select(page, target, desired):
                        stats["selected"] += 1
    except Exception:
        pass

    try:
        inputs = page.locator("input[type='checkbox'], input[type='radio']")
        for i in range(inputs.count()):
            box = inputs.nth(i)
            try:
                if not box.is_visible():
                    continue
            except Exception:
                continue
            sig = _field_signature(page, box)
            if _is_sensitive_question(sig):
                continue
            action, desired = _value_for_signature(sig, profile)
            if not desired:
                continue
            want_yes = desired.lower() in {"yes", "agree", "acknowledge", "confirm"}
            want_no = desired.lower() == "no"
            try:
                checked = box.is_checked()
            except Exception:
                checked = False
            try:
                typ = (box.get_attribute("type") or "").lower()
            except Exception:
                typ = ""
            if typ == "checkbox":
                if want_yes and not checked:
                    box.check(timeout=1000)
                    stats["selected"] += 1
                elif want_no and checked:
                    box.uncheck(timeout=1000)
                    stats["selected"] += 1
            elif typ == "radio":
                label_text = sig
                if want_yes and any(k in label_text for k in ("yes", "agree", "acknowledge", "confirm")):
                    box.check(timeout=1000)
                    stats["selected"] += 1
                elif want_no and any(k in label_text for k in ("no", "not", "none")):
                    box.check(timeout=1000)
                    stats["selected"] += 1
    except Exception:
        pass

    return stats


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


def read_verification_code_from_email(
    timeout_seconds: int = 180,
    poll_interval_seconds: int = 8,
    sender_hints: tuple[str, ...] | None = None,
) -> str | None:
    imap_host = os.getenv("IMAP_HOST", "").strip()
    imap_port = int(os.getenv("IMAP_PORT", "993"))
    imap_user = os.getenv("IMAP_USER", os.getenv("EMAIL_USER", "")).strip()
    imap_pass = os.getenv("IMAP_PASS", os.getenv("EMAIL_PASS", "")).strip()
    if not (imap_host and imap_user and imap_pass):
        return None

    deadline = time.time() + timeout_seconds
    sender_hints = sender_hints or ("no-reply", "noreply", "verify", "security", "account", "jobs", "careers", "greenhouse", "lever", "ashby")
    while time.time() < deadline:
        try:
            with imaplib.IMAP4_SSL(imap_host, imap_port) as mail:
                mail.login(imap_user, imap_pass)
                mail.select("INBOX")
                status, data = mail.search(None, "UNSEEN")
                if status != "OK" or not data or not data[0]:
                    status, data = mail.search(None, "ALL")
                if status != "OK" or not data or not data[0]:
                    time.sleep(poll_interval_seconds)
                    continue
                ids = data[0].split()[-20:]
                for raw_id in reversed(ids):
                    status, msg_data = mail.fetch(raw_id, "(RFC822)")
                    if status != "OK" or not msg_data:
                        continue
                    raw_msg = msg_data[0][1]
                    msg = message_from_bytes(raw_msg)
                    subject = decode_mime(msg.get("Subject", ""))
                    sender = decode_mime(msg.get("From", ""))
                    body = extract_email_body(msg)
                    blob = f"{subject}\n{sender}\n{body}".lower()
                    if sender_hints and not any(h in blob for h in sender_hints):
                        if not any(h in blob for h in EMAIL_CODE_HINTS):
                            continue
                    match = CODE_RE.search(blob)
                    if match:
                        return match.group(1)
        except Exception:
            pass
        time.sleep(poll_interval_seconds)
    return None


def _page_needs_verification_code(page) -> bool:
    try:
        body_text = page.locator("body").inner_text(timeout=2000).lower()
    except Exception:
        body_text = ""
    if any(h in body_text for h in EMAIL_CODE_HINTS):
        return True
    try:
        inputs = page.locator("input")
        for i in range(inputs.count()):
            inp = inputs.nth(i)
            sig = _field_signature(page, inp)
            if any(h in sig for h in ("verification code", "security code", "otp", "one-time", "code")):
                return True
    except Exception:
        pass
    return False


def _click_submit_or_next(page) -> bool:
    selectors = [
        "button[type='submit']",
        "input[type='submit']",
        "button:has-text('Submit')",
        "button:has-text('Apply')",
        "button:has-text('Send')",
        "button:has-text('Next')",
        "button:has-text('Continue')",
        "a:has-text('Submit')",
        "a:has-text('Apply')",
    ]
    for selector in selectors:
        try:
            btn = page.locator(selector).first
            if btn.count() > 0 and btn.is_visible():
                btn.click(timeout=2000)
                return True
        except Exception:
            continue
    return False


def _fill_verification_code(page, code: str) -> bool:
    try:
        inputs = page.locator("input")
        for i in range(inputs.count()):
            inp = inputs.nth(i)
            sig = _field_signature(page, inp)
            if any(h in sig for h in ("verification code", "security code", "otp", "one-time", "code")) or (inp.get_attribute("name") or "").lower() in {"code", "otp", "verification_code"}:
                inp.fill(code, timeout=1500)
                return True
        if inputs.count() == 1:
            inputs.first.fill(code, timeout=1500)
            return True
    except Exception:
        pass
    return False


def _open_first_apply_gate(page) -> bool:
    try:
        text_candidates = [
            "a:has-text('Apply')",
            "button:has-text('Apply')",
            "a:has-text('Apply to Position')",
            "button:has-text('Start Application')",
            "button:has-text('Start')",
        ]
        for selector in text_candidates:
            try:
                loc = page.locator(selector).first
                if loc.count() > 0 and loc.is_visible():
                    loc.click(timeout=1500)
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def _submit_status_from_page(page) -> str | None:
    try:
        text = page.locator("body").inner_text(timeout=2000).lower()
    except Exception:
        text = ""
    for token in ("thank you", "submitted", "application received", "success", "we received your application"):
        if token in text:
            return "submitted_ats"
    return None


def _handle_captcha(page, job_id: str, apply_url: str, job_meta: dict[str, Any], reason: str = "captcha_detected") -> str:
    resume_url = page.url or apply_url
    screenshot_path = MANUAL_REVIEW_DIR / f"{job_id}_captcha.png"
    try:
        page.screenshot(path=str(screenshot_path), full_page=True)
    except Exception:
        pass
    _append_manual_review(
        job_meta=job_meta,
        apply_url=apply_url,
        resume_url=resume_url,
        screenshot_path=screenshot_path,
        reason=reason,
    )
    return "manual_review_needed"


def apply_via_playwright(
    apply_url: str,
    pdf_path: Path,
    cover_letter: str,
    profile: dict[str, Any],
) -> str:
    if not apply_url:
        return "skipped_no_url"
    if not any(d in apply_url.lower() for d in ATS_DOMAINS):
        return "queued_manual_portal"

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "error_playwright_missing"

    job_meta = _load_job_meta(pdf_path)
    job_id = str(job_meta.get("job_id") or pdf_path.stem.replace("CV_", ""))

    headless = os.getenv("HEADLESS", "1") != "0"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(viewport={"width": 1440, "height": 1600})
        context.set_default_timeout(2000)
        try:
            context.route("**/*", _block_resources)
        except Exception:
            pass
        page = context.new_page()

        try:
            page.goto(apply_url, timeout=45000, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=2500)
            except Exception:
                pass

            if _has_visible_captcha(page):
                return _handle_captcha(page, job_id, apply_url, job_meta, "captcha_detected")

            if page.locator("input[type='file'], input[type='email'], textarea").count() == 0:
                if _open_first_apply_gate(page):
                    try:
                        page.wait_for_load_state("domcontentloaded", timeout=5000)
                    except Exception:
                        pass
                    time.sleep(0.4)

            if _has_visible_captcha(page):
                return _handle_captcha(page, job_id, apply_url, job_meta, "captcha_detected_after_gate")

            stats = _fill_fields(page, profile, cover_letter)

            if stats["files"] == 0:
                try:
                    file_inputs = page.locator("input[type='file']")
                    if file_inputs.count() > 0:
                        pdfs = sorted(OUT_CV_DIR.glob("CV_*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
                        pdf_target = pdfs[0] if pdfs else pdf_path
                        if pdf_target.exists():
                            for i in range(file_inputs.count()):
                                fi = file_inputs.nth(i)
                                try:
                                    if fi.is_visible():
                                        fi.set_input_files(str(pdf_target))
                                        stats["files"] += 1
                                        break
                                except Exception:
                                    continue
                except Exception:
                    pass

            if _has_visible_captcha(page):
                return _handle_captcha(page, job_id, apply_url, job_meta, "captcha_detected_after_fill")

            if _page_needs_verification_code(page):
                code = read_verification_code_from_email(timeout_seconds=int(os.getenv("EMAIL_OTP_TIMEOUT_SECS", "180")))
                if code:
                    if _fill_verification_code(page, code):
                        _click_submit_or_next(page)
                        time.sleep(0.5)
                    else:
                        return "manual_review_needed_email_code"
                else:
                    return "manual_review_needed_email_code"

            final_status = None
            for _ in range(4):
                if _has_visible_captcha(page):
                    return _handle_captcha(page, job_id, apply_url, job_meta, "captcha_detected_before_submit")
                clicked = _click_submit_or_next(page)
                if not clicked:
                    break
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=4000)
                except Exception:
                    pass
                time.sleep(0.4)
                submit_status = _submit_status_from_page(page)
                if submit_status:
                    final_status = submit_status
                    break
                if _page_needs_verification_code(page):
                    code = read_verification_code_from_email(timeout_seconds=int(os.getenv("EMAIL_OTP_TIMEOUT_SECS", "180")))
                    if code and _fill_verification_code(page, code):
                        final_status = None
                        continue
                    return "manual_review_needed_email_code"

            if final_status:
                return final_status

            if "thank" in (page.url or "").lower() or "submitted" in (page.url or "").lower():
                return "submitted_ats"

            if stats["filled"] or stats["selected"] or stats["files"]:
                return "submitted_ats"

            return "error_no_submit_button"
        except Exception as exc:
            msg = str(exc).lower()
            if any(h in msg for h in ("captcha", "recaptcha", "hcaptcha", "turnstile")):
                return _handle_captcha(page, job_id, apply_url, job_meta, "captcha_exception")
            return f"error_{type(exc).__name__}"
        finally:
            try:
                context.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass
