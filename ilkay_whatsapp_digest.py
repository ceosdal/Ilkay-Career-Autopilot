import csv
import hashlib
import json
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

WA_PATH = OUT / "ilkay_gunluk_whatsapp.txt"
ONAY_MD_PATH = OUT / "ilkay_onay_listesi.md"
SEEN_PATH = OUT / "ilkay_seen_jobs.json"

MAX_PER_COMPANY = 2
MAX_WA_ITEMS = 30
TIMEOUT = 15

EXCLUDED_COMPANIES = ("ruby labs", "rubylabs")
EXCLUDED_TERMS = (
    "(amer)", "(aus)", "us only", "usa only", "canada only", "uk only",
    "counsel", "lawyer", "attorney", "compliance specialist",
    "chief ", "vp ", "vice president", "director of", "head of legal",
    "senior staff", "principal ", "staff engineer",
)

BOOST_KEYWORDS = (
    "ai", "llm", "agent", "automation", "python", "data", "analytics",
    "support engineer", "customer support", "solutions", "product",
    "operations", "growth", "marketing", "analyst", "qa", "evaluator",
    "trainer", "annotation", "prompt", "associate", "specialist",
    "workflow", "no-code", "low-code", "zapier", "n8n", "make.com",
)

GLOBAL_HINTS = (
    "worldwide", "anywhere", "global", "international", "emea", "europe",
    "remote", "distributed", "async",
)


def fetch_json(url: str):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (IlkayCareerAutopilot/3.0)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def make_id(company: str, title: str, url: str) -> str:
    raw = f"{company.strip().lower()}|{title.strip().lower()}|{url.strip().lower()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def load_seen() -> set[str]:
    if SEEN_PATH.exists():
        try:
            data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return set(str(x) for x in data)
        except Exception:
            pass
    return set()


def save_seen(seen: set[str]) -> None:
    SEEN_PATH.write_text(json.dumps(sorted(seen), indent=2), encoding="utf-8")


def is_allowed(company: str, title: str, loc: str, url: str) -> bool:
    c_low = company.lower()
    t_low = title.lower()
    l_low = loc.lower()
    u_low = url.lower()
    if any(b in c_low or b in u_low for b in EXCLUDED_COMPANIES):
        return False
    if any(term in t_low or term in l_low for term in EXCLUDED_TERMS):
        return False
    return True


def score_item(company: str, title: str, loc: str, source: str) -> float:
    blob = f"{company} {title} {loc}".lower()
    score = 10.0
    for kw in BOOST_KEYWORDS:
        if kw in blob:
            score += 6.0
    for hint in GLOBAL_HINTS:
        if hint in blob:
            score += 2.0
    if "worldwide" in blob or "anywhere" in blob:
        score += 10.0
    if source == "local_v2":
        score += 5.0
    return score


def gather_local_v2() -> list[dict]:
    items: list[dict] = []
    for fname in ("career_job_queue.csv", "manual_review_queue.csv"):
        p = OUT / fname
        if not p.exists():
            continue
        try:
            with p.open("r", encoding="utf-8", errors="replace") as f:
                for row in csv.DictReader(f):
                    url = (row.get("apply_url") or row.get("url") or "").strip()
                    if not url:
                        continue
                    items.append({
                        "company": (row.get("company") or "Şirket").strip(),
                        "title": (row.get("job_title") or row.get("title") or "").strip(),
                        "loc": (row.get("location") or "Remote").strip(),
                        "url": url,
                        "source": "local_v2",
                    })
        except Exception:
            pass
    return items


def gather_remotive() -> list[dict]:
    data = fetch_json("https://remotive.com/api/remote-jobs?limit=80")
    out = []
    if isinstance(data, dict):
        for j in data.get("jobs", []):
            out.append({
                "company": str(j.get("company_name") or "").strip(),
                "title": str(j.get("title") or "").strip(),
                "loc": str(j.get("candidate_required_location") or "Worldwide").strip(),
                "url": str(j.get("url") or "").strip(),
                "source": "remotive",
            })
    return out


def gather_arbeitnow() -> list[dict]:
    data = fetch_json("https://www.arbeitnow.com/api/job-board-api")
    out = []
    if isinstance(data, dict):
        for j in data.get("data", []):
            if not j.get("remote"):
                continue
            out.append({
                "company": str(j.get("company_name") or "").strip(),
                "title": str(j.get("title") or "").strip(),
                "loc": str(j.get("location") or "Remote").strip(),
                "url": str(j.get("url") or "").strip(),
                "source": "arbeitnow",
            })
    return out


def gather_remoteok() -> list[dict]:
    data = fetch_json("https://remoteok.com/api")
    out = []
    if isinstance(data, list):
        for j in data[1:80]:
            if not isinstance(j, dict):
                continue
            url = str(j.get("apply_url") or j.get("url") or "").strip()
            out.append({
                "company": str(j.get("company") or "").strip(),
                "title": str(j.get("position") or "").strip(),
                "loc": str(j.get("location") or "Worldwide").strip(),
                "url": url,
                "source": "remoteok",
            })
    return out


def gather_jobicy() -> list[dict]:
    data = fetch_json("https://jobicy.com/api/v2/remote-jobs?count=50&geo=anywhere")
    out = []
    if isinstance(data, dict):
        for j in data.get("jobs", []):
            out.append({
                "company": str(j.get("companyName") or "").strip(),
                "title": str(j.get("jobTitle") or "").strip(),
                "loc": str(j.get("jobGeo") or "Anywhere").strip(),
                "url": str(j.get("url") or "").strip(),
                "source": "jobicy",
            })
    return out


def main() -> None:
    seen = load_seen()
    raw = (
        gather_local_v2()
        + gather_remotive()
        + gather_jobicy()
        + gather_remoteok()
        + gather_arbeitnow()
    )

    candidates = []
    local_dedup = set()
    for r in raw:
        company = r["company"] or "Şirket"
        title = r["title"]
        loc = r["loc"] or "Remote"
        url = r["url"]
        if not title or not url:
            continue
        if not is_allowed(company, title, loc, url):
            continue
        jid = make_id(company, title, url)
        if jid in local_dedup:
            continue
        local_dedup.add(jid)
        candidates.append({
            "id": jid,
            "company": company,
            "title": title,
            "loc": loc,
            "url": url,
            "source": r["source"],
            "score": score_item(company, title, loc, r["source"]),
            "is_new": jid not in seen,
        })

    # Once yeni (daha once gosterilmemis) ilanlar, sonra en yuksek puan
    candidates.sort(key=lambda x: (x["is_new"], x["score"]), reverse=True)

    diversified = []
    company_counts: Counter[str] = Counter()
    for entry in candidates:
        ckey = entry["company"].lower()
        if company_counts[ckey] >= MAX_PER_COMPANY:
            continue
        company_counts[ckey] += 1
        diversified.append(entry)

    # Yeni secilen ilk MAX_WA_ITEMS ilani hafizaya ekle ki bir daha aynisi gelmesin
    selected_wa = diversified[:MAX_WA_ITEMS]
    for e in selected_wa:
        seen.add(e["id"])
    save_seen(seen)

    today = datetime.now().strftime("%d.%m.%Y %H:%M")
    new_count = sum(1 for e in selected_wa if e["is_new"])

    wa_lines = [
        f"İlkay — 7/24 Global Remote İş Listesi ({today})",
        f"Kaynak: Remotive · Jobicy · RemoteOK · Arbeitnow · v2 | Yeni: {new_count} | Ruby Labs hariç",
        "",
    ]
    md_lines = [
        f"# İlkay Yıldız — 7/24 Global Remote Onay Listesi ({today})",
        "",
        f"Toplam taranan farklı ilan: **{len(diversified)}** ({len(company_counts)} farklı şirket · {new_count} yeni ilan)",
        "",
        "| Yeni mi | Puan | Şirket | Pozisyon | Lokasyon | Kaynak | Başvuru |",
        "|---|---:|---|---|---|---|---|",
    ]

    for i, e in enumerate(diversified, 1):
        badge = "🆕 Yeni" if e["is_new"] else "Görüldü"
        md_lines.append(
            f"| {badge} | {int(e['score'])} | {e['company']} | {e['title']} | {e['loc']} | {e['source']} | [Başvur]({e['url']}) |"
        )
        if i <= MAX_WA_ITEMS:
            tag = "[YENİ] " if e["is_new"] else ""
            wa_lines.append(f"{i}) {tag}{e['company']} — {e['title']} ({e['loc']})")
            wa_lines.append(e["url"])
            wa_lines.append("")

    WA_PATH.write_text("\n".join(wa_lines).strip() + "\n", encoding="utf-8")
    ONAY_MD_PATH.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")
    print(f"[ilkay_7x24] raw={len(raw)} diversified={len(diversified)} companies={len(company_counts)} new_in_wa={new_count}")


if __name__ == "__main__":
    main()
