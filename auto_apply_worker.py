"""Gerçek ilan keşfi, ilana özel PDF CV üretimi ve çift kanallı (SMTP + ATS Playwright) başvuru motoru."""

from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

ROOT = Path(__file__).resolve().parent
OUT_CV_DIR = ROOT / "product_outputs" / "tailored_cvs"
MANUAL_REVIEW_DIR = ROOT / "product_outputs" / "manual_review"
OUT_CV_DIR.mkdir(parents=True, exist_ok=True)
MANUAL_REVIEW_DIR.mkdir(parents=True, exist_ok=True)

MANUAL_REVIEW_CSV = ROOT / "product_outputs" / "manual_review_queue.csv"
MANUAL_REVIEW_MD = MANUAL_REVIEW_DIR / "manual_review.md"

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ATS_DOMAINS = (
    "greenhouse.io",
    "lever.co",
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


def fetch_public_remote_jobs(limit_per_source: int = 50) -> list[dict[str, Any]]:
    """Ücretsiz ve açık JSON API'lerinden gerçek remote ilanları çeker."""
    jobs: list[dict[str, Any]] = []
    headers = {"User-Agent": "IlkayCareerAutopilot/2.2"}

    # 1. Remotive API
    try:
        r = requests.get("https://remotive.com/api/remote-jobs", headers=headers, timeout=20)
        if r.ok:
            for item in r.json().get("jobs", [])[:limit_per_source]:
                jobs.append({
                    "title": item.get("title", ""),
                    "company": item.get("company_name", ""),
                    "location": item.get("candidate_required_location", "Remote"),
                    "remote": True,
                    "url": item.get("url", ""),
                    "apply_url": item.get("url", ""),
                    "description": re.sub(r"<[^>]+>", " ", item.get("description", ""))[:2000],
                    "source": "remotive_api",
                })
    except Exception:
        pass

    # 2. Arbeitnow API
    try:
        r = requests.get("https://www.arbeitnow.com/api/job-board-api", headers=headers, timeout=20)
        if r.ok:
            for item in r.json().get("data", []):
                if not item.get("remote"):
                    continue
                jobs.append({
                    "title": item.get("title", ""),
                    "company": item.get("company_name", ""),
                    "location": item.get("location", "Remote"),
                    "remote": True,
                    "url": item.get("url", ""),
                    "apply_url": item.get("url", ""),
                    "description": re.sub(r"<[^>]+>", " ", item.get("description", ""))[:2000],
                    "source": "arbeitnow_api",
                })
                if len(jobs) >= limit_per_source * 2:
                    break
    except Exception:
        pass

    # 3. RemoteOK API
    try:
        r = requests.get("https://remoteok.com/api", headers=headers, timeout=20)
        if r.ok:
            for item in r.json()[1: limit_per_source + 1]:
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

    return jobs


def resolve_apply_target(url: str) -> tuple[str, str]:
    """İlan sayfasına gidip gerçek ATS linkini veya e-posta adresini bulur."""
    if not url:
        return "", ""
    low_url = url.lower()
    if any(d in low_url for d in ATS_DOMAINS):
        return url, ""

    headers = {"User-Agent": "Mozilla/5.0 (compatible; IlkayCareerAutopilot/2.2)"}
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

        # İlk Apply linkini bir kez daha takip et
        if candidates:
            r2 = requests.get(candidates[0], headers=headers, timeout=12, allow_redirects=True)
            if any(d in (r2.url or "").lower() for d in ATS_DOMAINS):
                return r2.url, ""
    except Exception:
        pass
    return url, ""


def tailor_summary_with_llm(job_title: str, company: str, jd: str, profile: dict[str, Any]) -> tuple[str, str]:
    """GEMINI_API_KEY tanımlıysa iş tanımına göre abartısız özet ve ön yazı üretir."""
    default_summary = profile.get("bio", "")
    default_cover = (
        f"Hello {company} team,\n\n"
        f"I am excited to apply for the {job_title} role. My background combines software engineering, "
        f"AI automation, and product execution with a strong remote delivery mindset.\n\n"
        f"Portfolio: {profile.get('portfolio_url', '')}\n"
        f"GitHub: {profile.get('github_url', '')}\n\n"
        f"Best regards,\n{profile.get('candidate_name', 'Ilkay Yildiz')}"
    )
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return default_summary, default_cover

    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        prompt = (
            f"Candidate profile: {profile}\n"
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


def generate_tailored_pdf(job_id: str, job_title: str, company: str, summary: str, profile: dict[str, Any]) -> Path:
    """Her ilan için ayrı, temiz ATS uyumlu PDF CV üretir."""
    pdf_path = OUT_CV_DIR / f"CV_{job_id}.pdf"
    doc = SimpleDocTemplate(str(pdf_path), pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("Title", parent=styles["Heading1"], fontSize=18, spaceAfter=6)
    sub_style = ParagraphStyle("Sub", parent=styles["Heading2"], fontSize=12, spaceBefore=10, spaceAfter=4)
    body = styles["BodyText"]

    name = profile.get("candidate_name", "Ilkay Yildiz")
    contact = f"{profile.get('location', 'Istanbul, Turkiye')} | {os.getenv('EMAIL_USER', '')} | {profile.get('github_url', '')}"
    skills = ", ".join(profile.get("skills", []))
    strengths = "<br/>".join(f"• {s}" for s in profile.get("strengths", []))

    story = [
        Paragraph(name, title_style),
        Paragraph(contact, body),
        Spacer(1, 8),
        Paragraph(f"Target Role: {job_title} — {company}", sub_style),
        Paragraph(summary, body),
        Paragraph("Core Skills", sub_style),
        Paragraph(skills, body),
        Paragraph("Highlights", sub_style),
        Paragraph(strengths, body),
    ]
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
                "email": os.getenv("EMAIL_USER", ""),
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

    title = row["job_title"] or "Untitled role"
    company = row["company"] or "Unknown company"
    markdown_line = (
        f"- **{company} — {title}** | "
        f"[continue application]({resume_url}) | "
        f"[apply page]({apply_url}) | "
        f"screenshot: `{screenshot_path}` | "
        f"reason: `{reason}`\n"
    )
    with MANUAL_REVIEW_MD.open("a", encoding="utf-8") as f:
        f.write(markdown_line)

    print(f"[manual-review] {company} | {title} | continue={resume_url} | screenshot={screenshot_path}")


def _has_visible_captcha(page) -> bool:
    """Sadece ekranda gercekten gorunur bir captcha challenge/iframe varsa True doner."""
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


def apply_via_playwright(
    apply_url: str,
    pdf_path: Path,
    cover_letter: str,
    profile: dict[str, Any],
) -> str:
    """Desteklenen ATS formlarını otomatik doldurur ve gönderir."""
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

    full_name = profile.get("candidate_name", "Ilkay Yildiz")
    parts = full_name.split(" ", 1)
    first_name = parts[0]
    last_name = parts[1] if len(parts) > 1 else ""
    email = os.getenv("EMAIL_USER", "")
    phone = os.getenv("CANDIDATE_PHONE", "")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            url_lower = apply_url.lower()
            if '/hiring-process' in url_lower or url_lower.rstrip('/').endswith('.recruitee.com'):
                return 'skipped_non_form_url'
            page.goto(apply_url, timeout=60000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)

            if _has_visible_captcha(page):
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
                    reason="captcha_detected",
                )
                return "manual_review_needed"

            # Form yoksa önce "Apply" / "Apply to Position" butonuna tıkla (Breezy, Recruitee, Ashby vb.)
            if page.locator('input[type="file"], input[type="email"]').count() == 0:
                apply_btn = page.locator(
                    'a:has-text("Apply"), button:has-text("Apply"), a:has-text("Apply to Position")'
                ).first
                if apply_btn.count() > 0:
                    apply_btn.click()
                    page.wait_for_timeout(2000)

            if _has_visible_captcha(page):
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
                    reason="captcha_detected_after_click",
                )
                return "manual_review_needed"

            for sel, val in [
                ('input[name*="first_name"], input[id*="first_name"]', first_name),
                ('input[name*="last_name"], input[id*="last_name"]', last_name),
                ('input[name="name"], input[placeholder*="Full name" i]', full_name),
                ('input[type="email"], input[name*="email"]', email),
                ('input[type="tel"], input[name*="phone"]', phone),
            ]:
                loc = page.locator(sel).first
                if val and loc.count() > 0:
                    loc.fill(val)

            file_input = page.locator('input[type="file"]').first
            if file_input.count() > 0 and pdf_path.exists():
                file_input.set_input_files(str(pdf_path))

            textarea = page.locator('textarea[name*="cover"], textarea[id*="cover"], textarea').first
            if textarea.count() > 0:
                textarea.fill(cover_letter)

            submit_btn = page.locator(
                'button[type="submit"], input[type="submit"], button:has-text("Submit Application"), button:has-text("Submit application"), button:has-text("Submit my application"), button:has-text("Send Application"), button:has-text("Apply Now"), button:has-text("Submit"), a:has-text("Submit Application")'
            ).first
            if submit_btn.count() > 0:
                submit_btn.click()
                page.wait_for_timeout(3000)
                return "submitted_ats"
            return "error_no_submit_button"
        except Exception as exc:
            return f"error_{type(exc).__name__}"
        finally:
            browser.close()
