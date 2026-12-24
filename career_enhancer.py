from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

PROFILE_PATH = ROOT / "career_profile.json"
PACKETS_PATH = OUT / "career_application_packets.json"
ANSWERS_JSON = OUT / "career_application_answers.json"
ANSWERS_MD = OUT / "career_application_answers.md"
ATS_JSON = OUT / "career_ats_bundle.json"
ATS_MD = OUT / "career_ats_profile.md"
COVER_LETTERS_MD = OUT / "career_cover_letters.md"
QNA_JSON = OUT / "career_question_bank.json"
QNA_MD = OUT / "career_question_bank.md"
HUMANIZED_MD = OUT / "career_humanized_response_templates.md"
SUMMARY_JSON = OUT / "career_enhancer_summary.json"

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
        "Founder of Velrix AI and Velrix Media. Mechatronics background with software, automation, product, "
        "and growth experience. Strong remote contributor for engineering and automation-heavy roles."
    ),
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def load_profile() -> dict[str, Any]:
    profile = dict(DEFAULT_PROFILE)
    payload = read_json(PROFILE_PATH, {})
    if isinstance(payload, dict):
        profile.update(payload)
    return profile


def load_packets() -> list[dict[str, Any]]:
    raw = read_json(PACKETS_PATH, [])
    if not isinstance(raw, list):
        return []
    packets: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            packets.append(item)
    return packets


def split_keywords(text: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for token in re.split(r"[^a-zA-Z0-9çğıöşüÇĞİÖŞÜ]+", clean(text)):
        token = token.strip()
        if len(token) < 3:
            continue
        low = token.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(token)
    return out


def build_role_focus(job: dict[str, Any], profile: dict[str, Any]) -> str:
    title = clean(job.get("title") or "the role")
    company = clean(job.get("company") or "the company")
    remote = "remote" if job.get("remote", profile.get("remote_only", True)) else "hybrid"
    skills = ", ".join(profile.get("skills", [])[:6])
    return (
        f"I am applying for {title} at {company} because the role matches the kind of work I enjoy most: "
        f"building practical systems, moving quickly, and improving processes. I work best in {remote} environments "
        f"where I can combine product thinking, automation, and collaboration. Core skills I bring include {skills}."
    )


def build_common_answers(job: dict[str, Any], profile: dict[str, Any]) -> dict[str, str]:
    title = clean(job.get("title") or "this role")
    company = clean(job.get("company") or "your company")
    salary = clean(job.get("salary_expectation") or "open to discussion")
    language = clean(profile.get("language") or "English improving; Turkish native")
    notice = clean(profile.get("notice_period") or "immediate")
    availability = clean(profile.get("availability") or "open to full-time remote roles")
    portfolio = clean(profile.get("portfolio_url") or "")
    github = clean(profile.get("github_url") or "")
    strengths = profile.get("strengths", [])
    strengths_text = "; ".join(strengths[:3]) if strengths else "quick learning, clear execution, and strong ownership"

    return {
        "tell_me_about_yourself": (
            f"I am İlkay Yıldız, a founder with software, automation, product, and growth experience. "
            f"I like roles where I can ship quickly, improve systems, and keep learning. {strengths_text}."
        ),
        "why_this_role": build_role_focus(job, profile),
        "why_this_company": (
            f"{company} stands out to me because the role feels practical and impact-driven. "
            f"I am especially interested in teams that value ownership, remote collaboration, and iterative delivery."
        ),
        "why_remote": (
            f"I am intentionally targeting remote roles because it lets me stay focused, deliver consistently, and "
            f"work effectively across time zones. I am comfortable collaborating asynchronously and staying organized."
        ),
        "salary_expectation": f"My current expectation is around {salary}, depending on scope, benefits, and the overall package.",
        "notice_period": f"My notice period is {notice}; I am ready to move quickly for the right fit.",
        "english": f"{language}. I am actively improving my English and I am comfortable working in an English-speaking team.",
        "portfolio": f"Portfolio: {portfolio}\nGitHub: {github}",
        "strengths": (
            f"My main strengths are {strengths_text}. I like to work in a structured way and I try to make things easier for the team, not harder."
        ),
        "work_style": (
            "I prefer clear goals, fast feedback, and a calm environment. I am comfortable owning tasks end to end and keeping communication honest and direct."
        ),
        "start_date": f"I can start {notice} and I am open to aligning with your onboarding process.",
        "work_authorization": (
            "I am based in Turkey and focused on remote opportunities. I am open to discussing the practical details for the role and region."
        ),
        "why_me": (
            f"I bring a mix of engineering, automation, and product mindset. I care about execution, I learn fast, and I enjoy turning vague problems into working systems."
        ),
    }


def build_ats_bundle(job: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    title = clean(job.get("title") or "Untitled role")
    company = clean(job.get("company") or "Unknown Company")
    text = f"{title} {company} {job.get('description', '')} {job.get('snippet', '')}"
    keywords = split_keywords(text)
    skills = profile.get("skills", [])
    matched = [skill for skill in skills if skill and skill.lower() in text.lower()]
    missing = [skill for skill in skills if skill and skill.lower() not in text.lower()]
    return {
        "role": title,
        "company": company,
        "match_keywords": keywords[:20],
        "matched_skills": matched,
        "missing_skills": missing[:10],
        "fit_summary": (
            f"Strong fit for {title} because it aligns with the candidate's remote-first, automation-heavy, and product-minded background."
        ),
        "tailoring_notes": [
            "Lead with shipped systems and automation work.",
            "Use remote collaboration and English growth as a positive, honest detail.",
            "Keep the tone direct, specific, and concise.",
        ],
    }


def build_cover_letter(job: dict[str, Any], profile: dict[str, Any]) -> dict[str, str]:
    company = clean(job.get("company") or "your team")
    role = clean(job.get("title") or "the role")
    candidate = clean(profile.get("candidate_name") or "Candidate")
    salary = clean(job.get("salary_expectation") or "open to discussion")
    return {
        "short": (
            f"Hello {company} team,\n\n"
            f"I am excited to apply for {role}. My background combines software, automation, product, and growth work, "
            f"and I enjoy building useful systems quickly. I am comfortable working remotely and I care about clear, honest execution.\n\n"
            f"Best,\n{candidate}"
        ),
        "medium": (
            f"Hello {company} team,\n\n"
            f"I am applying for {role} because it matches the kind of work I do best: solving practical problems, improving workflows, "
            f"and turning ideas into working systems. I bring a remote-first mindset, a product focus, and an automation background that helps me move fast without losing quality.\n\n"
            f"I am also comfortable discussing compensation in a direct way. My current expectation is around {salary}, depending on the scope and overall package.\n\n"
            f"Best,\n{candidate}"
        ),
    }


def build_humanized_templates(profile: dict[str, Any]) -> dict[str, str]:
    candidate = clean(profile.get("candidate_name") or "Candidate")
    return {
        "introduce_yourself": (
            f"I am {candidate}. I build practical systems, enjoy learning fast, and like taking vague problems and turning them into clear workflows."
        ),
        "strength_answer": (
            "My biggest strength is that I am both technical and product-minded, so I think about what will actually help the team, not just what looks good on paper."
        ),
        "weakness_answer": (
            "One weakness I keep an eye on is that I can sometimes go deep on improving a system, so I keep myself focused by setting a clear scope and checking progress often."
        ),
        "closing": (
            "Thank you for considering my application. I would be happy to discuss the role and share more detail about my background."
        ),
    }


def main() -> None:
    profile = load_profile()
    packets = load_packets()

    application_answers: list[dict[str, Any]] = []
    ats_bundles: list[dict[str, Any]] = []
    cover_letters: list[dict[str, Any]] = []

    for packet in packets:
        bundle = build_ats_bundle(packet, profile)
        answers = build_common_answers(packet, profile)
        letters = build_cover_letter(packet, profile)

        ats_bundles.append({**packet, **bundle})
        application_answers.append({**packet, "answers": answers})
        cover_letters.append({**packet, **letters})

    qna_bank = build_humanized_templates(profile)

    write_json(ANSWERS_JSON, application_answers)
    write_json(ATS_JSON, ats_bundles)
    write_json(QNA_JSON, qna_bank)
    write_json(SUMMARY_JSON, {
        "generated_at": now(),
        "packets": len(packets),
        "answers_created": len(application_answers),
        "cover_letters_created": len(cover_letters),
    })

    answers_md = ["# Application Answers", ""]
    for item in application_answers:
        answers_md.append(f"## {clean(item.get('title'))} — {clean(item.get('company'))}")
        for key, value in item.get("answers", {}).items():
            answers_md.append(f"- **{key.replace('_', ' ').title()}**: {value}")
        answers_md.append("")

    ats_md = ["# ATS Profile", ""]
    for item in ats_bundles:
        ats_md.append(f"## {clean(item.get('title'))} — {clean(item.get('company'))}")
        ats_md.append(f"- Fit: {item.get('fit_summary')}")
        ats_md.append(f"- Matched skills: {', '.join(item.get('matched_skills', [])) or 'None'}")
        ats_md.append(f"- Tailoring notes: {', '.join(item.get('tailoring_notes', []))}")
        ats_md.append("")

    cover_md = ["# Cover Letters", ""]
    for item in cover_letters:
        cover_md.append(f"## {clean(item.get('title'))} — {clean(item.get('company'))}")
        cover_md.append(item.get("short", ""))
        cover_md.append("")
        cover_md.append("---")
        cover_md.append("")
        cover_md.append(item.get("medium", ""))
        cover_md.append("")

    qna_md = ["# Humanized Q&A Bank", ""]
    for key, value in qna_bank.items():
        qna_md.append(f"## {key.replace('_', ' ').title()}")
        qna_md.append(value)
        qna_md.append("")

    humanized_md = ["# Humanized Response Templates", ""]
    humanized_md.append(f"- {qna_bank['introduce_yourself']}")
    humanized_md.append(f"- {qna_bank['strength_answer']}")
    humanized_md.append(f"- {qna_bank['weakness_answer']}")
    humanized_md.append(f"- {qna_bank['closing']}")

    write_text(ANSWERS_MD, "\n".join(answers_md).strip() + "\n")
    write_text(ATS_MD, "\n".join(ats_md).strip() + "\n")
    write_text(COVER_LETTERS_MD, "\n".join(cover_md).strip() + "\n")
    write_text(QNA_MD, "\n".join(qna_md).strip() + "\n")
    write_text(HUMANIZED_MD, "\n".join(humanized_md).strip() + "\n")


if __name__ == "__main__":
    main()
