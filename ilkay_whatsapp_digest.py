import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
WA_PATH = OUT / "ilkay_gunluk_whatsapp.txt"
ONAY_MD_PATH = OUT / "ilkay_onay_listesi.md"

MAX_PER_COMPANY = 2
MAX_WA_ITEMS = 25

EXCLUDED_COMPANIES = (
    "ruby labs", "rubylabs",
)

EXCLUDED_TERMS = (
    "(amer)", "(aus)", "us only", "usa only", "canada only",
    "counsel", "lawyer", "attorney", "compliance specialist",
    "chief ", "vp ", "vice president", "director of",
)

BOOST_KEYWORDS = (
    "ai", "llm", "agent", "automation", "python", "data",
    "support engineer", "customer support", "solutions", "product",
    "operations", "growth", "marketing", "analyst", "qa",
    "evaluator", "trainer", "associate", "specialist", "engineer",
)

GLOBAL_HINTS = (
    "worldwide", "anywhere", "global", "emea", "international", "remote",
)


def extract_list(raw) -> list[dict]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        for key in ("packets", "jobs", "items", "results", "data", "queue"):
            val = raw.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


def load_items() -> list[dict]:
    for fname in ("career_application_packets.json", "career_job_feed.json"):
        p = OUT / fname
        if p.exists():
            try:
                items = extract_list(json.loads(p.read_text(encoding="utf-8", errors="replace")))
                if items:
                    return items
            except Exception:
                pass
    for fname in ("career_job_queue.csv", "manual_review_queue.csv"):
        p = OUT / fname
        if p.exists():
            try:
                with p.open("r", encoding="utf-8", errors="replace") as f:
                    items = list(csv.DictReader(f))
                if items:
                    return items
            except Exception:
                pass
    return []


def pick_first(d: dict, keys: tuple[str, ...], default: str = "") -> str:
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return str(v).strip()
    lower_map = {str(k).strip().lower(): v for k, v in d.items() if k is not None}
    for k in keys:
        v = lower_map.get(k.lower())
        if v not in (None, ""):
            return str(v).strip()
    return default


def is_allowed(company: str, title: str, url: str) -> bool:
    c_low = company.lower()
    t_low = title.lower()
    u_low = url.lower()
    if any(b in c_low or b in u_low for b in EXCLUDED_COMPANIES):
        return False
    if any(term in t_low for term in EXCLUDED_TERMS):
        return False
    return True


def score_item(item: dict, company: str, title: str, loc: str) -> float:
    base = 0.0
    raw_s = pick_first(item, ("score", "match_score", "fit_score", "total_score", "priority"), "")
    if raw_s:
        try:
            base = float(raw_s.replace("%", "").strip())
        except Exception:
            base = 0.0
    blob = f"{company} {title} {loc}".lower()
    for kw in BOOST_KEYWORDS:
        if kw in blob:
            base += 5
    for hint in GLOBAL_HINTS:
        if hint in blob:
            base += 2
    return base


def main() -> None:
    raw_items = load_items()
    cleaned = []
    seen_urls = set()

    for item in raw_items:
        title = pick_first(item, ("title", "job_title", "role", "role_title", "position", "name"), "")
        company = pick_first(item, ("company", "company_name", "organization", "employer"), "Şirket")
        loc = pick_first(item, ("location", "job_location", "region", "country"), "Remote")
        url = pick_first(item, ("apply_url", "url", "job_url", "link", "application_url"), "")
        if not url or url in seen_urls:
            continue
        if not is_allowed(company, title, url):
            continue
        seen_urls.add(url)
        cleaned.append({
            "score": score_item(item, company, title, loc),
            "company": company,
            "title": title or "Remote Pozisyon",
            "loc": loc,
            "url": url,
        })

    cleaned.sort(key=lambda x: x["score"], reverse=True)

    # Sirket basina en fazla MAX_PER_COMPANY ilan sec
    diversified = []
    company_counts: Counter[str] = Counter()
    for entry in cleaned:
        key = entry["company"].strip().lower()
        if company_counts[key] >= MAX_PER_COMPANY:
            continue
        company_counts[key] += 1
        diversified.append(entry)

    today = datetime.now().strftime("%d.%m.%Y")
    wa_lines = [
        f"İlkay — Günlük Çeşitli Global Remote İş İlanları ({today})",
        f"(Ruby Labs hariç · Şirket başına maks. {MAX_PER_COMPANY} ilan)",
        "",
    ]
    md_lines = [
        f"# İlkay Yıldız — Global Remote Başvuru Onay Listesi ({today})",
        "",
        f"Toplam farklı/çeşitli ilan: **{len(diversified)}** (toplam {len(company_counts)} farklı şirket · Ruby Labs hariç)",
        "",
        "| Şirket | Pozisyon | Lokasyon | Başvuru Linki |",
        "|---|---|---|---|",
    ]

    for i, entry in enumerate(diversified, 1):
        md_lines.append(f"| {entry['company']} | {entry['title']} | {entry['loc']} | [Başvur]({entry['url']}) |")
        if i <= MAX_WA_ITEMS:
            wa_lines.append(f"{i}) {entry['company']} — {entry['title']} ({entry['loc']})")
            wa_lines.append(entry["url"])
            wa_lines.append("")

    WA_PATH.write_text("\n".join(wa_lines).strip() + "\n", encoding="utf-8")
    ONAY_MD_PATH.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")
    print(f"[ilkay_digest] diversified={len(diversified)} unique_companies={len(company_counts)} wa={min(len(diversified), MAX_WA_ITEMS)}")


if __name__ == "__main__":
    main()
