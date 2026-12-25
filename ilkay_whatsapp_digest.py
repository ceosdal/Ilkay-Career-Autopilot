import csv
import hashlib
import html
import json
import re
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
OUT.mkdir(parents=True, exist_ok=True)

WA_PATH = OUT / "ilkay_gunluk_whatsapp.txt"
ONAY_MD_PATH = OUT / "ilkay_onay_listesi.md"
SEEN_PATH = OUT / "ilkay_seen_jobs.json"
CRM_PATH = OUT / "ilkay_basvuru_takip.csv"

MAX_PER_COMPANY = 2
MAX_WA_ITEMS = 25
TIMEOUT = 15

EXCLUDED_COMPANIES = ("ruby labs", "rubylabs")
EXCLUDED_TERMS = (
    "(amer)", "(aus)", "us only", "usa only", "canada only", "uk only",
    "counsel", "lawyer", "attorney", "compliance specialist",
    "chief ", "vp ", "vice president", "director of", "head of",
    "senior staff", "principal ", "staff engineer", "architect-snr",
    "product lead", "interpreter", "spanish", "mandarin", "cantonese",
    "toisan", "finnish", "german based", "french speaking", "german speaking",
    "deutsch", "m/w/d", "f/h", "m/f/x", "h/f", "cdi", "dispositif", "france", "french", "germany", "german", "zurich", "zürich", "berlin", "paris", "munich", "switzerland", "uk only", "us only", "nordics", "uki/", "fr/bnl", "clinical account", "medical", "obstétrique", "account executive",
)

BOOST_KEYWORDS = (
    "ai", "llm", "agent", "automation", "python", "data", "analytics",
    "support engineer", "customer support", "solutions", "product",
    "operations", "growth", "marketing", "analyst", "qa", "evaluator",
    "trainer", "annotation", "prompt", "associate", "specialist",
    "workflow", "no-code", "low-code", "zapier", "n8n", "make.com",
    "junior", "entry", "assistant", "coordinator",
)

GLOBAL_HINTS = (
    "worldwide", "anywhere", "global", "international", "emea", "europe",
    "remote", "distributed", "async",
)


def fetch_json(url: str):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (IlkayCareerAutopilot/4.0)"},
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


def parse_is_hot(date_val) -> bool:
    if not date_val:
        return False
    now = datetime.now(timezone.utc)
    try:
        if isinstance(date_val, (int, float)):
            dt = datetime.fromtimestamp(float(date_val), tz=timezone.utc)
            return (now - dt) <= timedelta(hours=24)
        s = str(date_val).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (now - dt) <= timedelta(hours=24)
    except Exception:
        return False


def is_allowed(company: str, title: str, loc: str, url: str) -> bool:
    c_low, t_low, l_low, u_low = company.lower(), title.lower(), loc.lower(), url.lower()
    if any(dom in u_low for dom in ("arbeitnow.fr/", "arbeitnow.ch/", "arbeitnow.de/")) or any(b in c_low or b in u_low for b in EXCLUDED_COMPANIES):
        return False
    if any(term in t_low or term in l_low for term in EXCLUDED_TERMS):
        return False
    return True


def score_item(company: str, title: str, loc: str, source: str, is_hot: bool) -> float:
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
    if source == "hn_hiring":
        score += 8.0
    if is_hot:
        score += 15.0
    return score


def linkedin_search_url(company: str) -> str:
    q = f'site:linkedin.com/in "{company}" ("Hiring Manager" OR "Recruiter" OR "Talent")'
    return "https://www.google.com/search?q=" + urllib.parse.quote(q)


def short_dm(company: str, title: str) -> str:
    return (
        f"Hi! I just applied for the {title} role at {company}. "
        f"I build AI/automation workflows (Python, GitHub Actions, LLM pipelines) and would love to connect briefly about how I can contribute right away."
    )


def gather_local_v2() -> list[dict]:
    items = []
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
                        "is_hot": False,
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
                "is_hot": parse_is_hot(j.get("publication_date")),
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
                "is_hot": parse_is_hot(j.get("created_at")),
            })
    return out


def gather_remoteok() -> list[dict]:
    data = fetch_json("https://remoteok.com/api")
    out = []
    if isinstance(data, list):
        for j in data[1:80]:
            if not isinstance(j, dict):
                continue
            out.append({
                "company": str(j.get("company") or "").strip(),
                "title": str(j.get("position") or "").strip(),
                "loc": str(j.get("location") or "Worldwide").strip(),
                "url": str(j.get("apply_url") or j.get("url") or "").strip(),
                "source": "remoteok",
                "is_hot": parse_is_hot(j.get("date")),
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
                "is_hot": parse_is_hot(j.get("pubDate")),
            })
    return out


def gather_hn_hiring() -> list[dict]:
    out = []
    search = fetch_json(
        "https://hn.algolia.com/api/v1/search_by_date?query=Ask+HN+Who+is+hiring&tags=story&hitsPerPage=1"
    )
    if not isinstance(search, dict) or not search.get("hits"):
        return out
    story_id = search["hits"][0].get("objectID")
    if not story_id:
        return out
    comments = fetch_json(
        f"https://hn.algolia.com/api/v1/search?tags=comment,story_{story_id}&hitsPerPage=60"
    )
    if not isinstance(comments, dict):
        return out
    for c in comments.get("hits", []):
        txt = html.unescape(re.sub(r"<[^>]+>", " ", str(c.get("comment_text") or "")))
        if "remote" not in txt.lower():
            continue
        first_line = txt.strip().splitlines()[0][:140] if txt.strip() else ""
        parts = [p.strip() for p in first_line.split("|") if p.strip()]
        if len(parts) < 2:
            continue
        company = parts[0][:60]
        title = parts[1][:90]
        cid = c.get("objectID")
        out.append({
            "company": company,
            "title": title,
            "loc": "Remote (HN)",
            "url": f"https://news.ycombinator.com/item?id={cid}",
            "source": "hn_hiring",
            "is_hot": parse_is_hot(c.get("created_at")),
        })
    return out


def update_crm(selected: list[dict]) -> None:
    existing_ids = set()
    rows = []
    if CRM_PATH.exists():
        try:
            with CRM_PATH.open("r", encoding="utf-8", errors="replace") as f:
                for r in csv.DictReader(f):
                    rows.append(r)
                    existing_ids.add(r.get("job_id", ""))
        except Exception:
            pass
    today = datetime.now().strftime("%Y-%m-%d")
    followup = (datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d")
    added = 0
    for e in selected:
        if e["id"] in existing_ids:
            continue
        rows.append({
            "job_id": e["id"],
            "eklenme_tarihi": today,
            "durum": "Bekliyor",
            "followup_tarihi": followup,
            "sirket": e["company"],
            "pozisyon": e["title"],
            "lokasyon": e["loc"],
            "kaynak": e["source"],
            "basvuru_linki": e["url"],
            "linkedin_recruiter": linkedin_search_url(e["company"]),
        })
        existing_ids.add(e["id"])
        added += 1
    fieldnames = [
        "job_id", "eklenme_tarihi", "durum", "followup_tarihi",
        "sirket", "pozisyon", "lokasyon", "kaynak",
        "basvuru_linki", "linkedin_recruiter",
    ]
    with CRM_PATH.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    seen = load_seen()
    raw = (
        gather_local_v2()
        + gather_hn_hiring()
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
            "is_hot": r["is_hot"],
            "score": score_item(company, title, loc, r["source"], r["is_hot"]),
            "is_new": jid not in seen,
        })

    candidates.sort(key=lambda x: (x["is_new"], x["is_hot"], x["score"]), reverse=True)

    diversified = []
    company_counts: Counter[str] = Counter()
    for entry in candidates:
        ckey = entry["company"].lower()
        if company_counts[ckey] >= MAX_PER_COMPANY:
            continue
        company_counts[ckey] += 1
        diversified.append(entry)

    selected_wa = diversified[:MAX_WA_ITEMS]
    for e in selected_wa:
        seen.add(e["id"])
    save_seen(seen)
    update_crm(selected_wa)

    today = datetime.now().strftime("%d.%m.%Y %H:%M")
    new_count = sum(1 for e in selected_wa if e["is_new"])
    hot_count = sum(1 for e in selected_wa if e["is_hot"])

    wa_lines = [
        f"İlkay — 7/24 Global Remote İş Listesi ({today})",
        f"Kaynak: HN · Remotive · Jobicy · RemoteOK · Arbeitnow · v2 | Yeni: {new_count} | HOT: {hot_count}",
        "",
    ]
    md_lines = [
        f"# İlkay Yıldız — 7/24 Global Remote Onay & Outreach Listesi ({today})",
        "",
        f"Toplam farklı ilan: **{len(diversified)}** ({len(company_counts)} farklı şirket · {new_count} yeni · {hot_count} HOT)",
        "",
        "| Durum | Puan | Şirket | Pozisyon | Lokasyon | Başvuru | Recruiter |",
        "|---|---:|---|---|---|---|---|",
    ]

    for i, e in enumerate(diversified, 1):
        badge = ("🔥 HOT " if e["is_hot"] else "") + ("🆕 Yeni" if e["is_new"] else "Görüldü")
        li_url = linkedin_search_url(e["company"])
        md_lines.append(
            f"| {badge} | {int(e['score'])} | {e['company']} | {e['title']} | {e['loc']} | [Başvur]({e['url']}) | [LinkedIn Ara]({li_url}) |"
        )
        if i <= MAX_WA_ITEMS:
            tags = ""
            if e["is_hot"]:
                tags += "[HOT] "
            if e["is_new"]:
                tags += "[YENİ] "
            wa_lines.append(f"{i}) {tags}{e['company']} — {e['title']} ({e['loc']})")
            wa_lines.append(f"   Başvur: {e['url']}")
            wa_lines.append(f"   Recruiter: {li_url}")
            wa_lines.append(f"   DM: {short_dm(e['company'], e['title'])}")
            wa_lines.append("")

    WA_PATH.write_text("\n".join(wa_lines).strip() + "\n", encoding="utf-8")
    ONAY_MD_PATH.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")
    print(f"[ilkay_v4] raw={len(raw)} diversified={len(diversified)} companies={len(company_counts)} new={new_count} hot={hot_count}")


if __name__ == "__main__":
    main()

