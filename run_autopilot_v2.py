"""İlkay Kariyer Otopilotu v2 çalıştırıcısı.

Mevcut career_autopilot_engine.py çıktılarını bozmadan:
1. Remotive, Arbeitnow ve RemoteOK API'lerinden taze remote ilanları çeker.
2. Her ilan için Gemini (varsa) ile özet + ön yazı ve ReportLab ile gerçek PDF CV üretir.
3. E-posta varsa PDF CV ekli SMTP mail atar; Greenhouse/Lever/Ashby ise Playwright ile form doldurur.
4. Tüm sonuçları product_outputs/v2_application_log.csv ve v2_applied_ids.json dosyalarına kaydeder.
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

from auto_apply_worker import (
    apply_via_playwright,
    fetch_public_remote_jobs,
    generate_tailored_pdf,
    tailor_summary_with_llm,
)
from career_autopilot_engine import load_blacklist, load_profile, load_queries

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

APPLIED_V2_PATH = OUT / "v2_applied_ids.json"
LOG_V2_PATH = OUT / "v2_application_log.csv"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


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


def main() -> None:
    profile = load_profile()
    queries = load_queries()
    blacklist = load_blacklist(queries)
    applied = load_applied_v2()

    max_apps = int(os.getenv("CAREER_MAX_APPS_PER_RUN", "100"))
    dry_run = os.getenv("CAREER_DRY_RUN", "0") == "1"

    jobs = fetch_public_remote_jobs(limit_per_source=60)
    print(f"[v2] API'lerden cekilen toplam ilan: {len(jobs)}")

    logs: list[dict[str, Any]] = []
    processed = 0

    for job in jobs:
        if processed >= max_apps:
            break

        title = (job.get("title") or "").strip()
        company = (job.get("company") or "").strip()
        url = (job.get("apply_url") or job.get("url") or "").strip()
        desc = (job.get("description") or "").strip()
        source = job.get("source", "api")

        if not title or not url:
            continue

        job_id = make_job_id(title, company, url)
        if job_id in applied:
            continue

        if is_blacklisted(f"{title} {company} {desc}", blacklist):
            continue

        summary, cover_letter = tailor_summary_with_llm(title, company, desc, profile)
        pdf_path = generate_tailored_pdf(job_id, title, company, summary, profile)

        emails = EMAIL_RE.findall(desc)
        contact_email = emails[0].lower() if emails else ""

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
            status = apply_via_playwright(url, pdf_path, cover_letter, profile)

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
            "apply_url": url,
            "contact_email": contact_email,
            "pdf_path": str(pdf_path.relative_to(ROOT)),
        })
        processed += 1

    append_log_rows(logs)
    save_applied_v2(applied)
    print(f"[v2] Islenen ilan sayisi: {processed} | Toplam kayitli basvuru: {len(applied)}")


if __name__ == "__main__":
    main()
