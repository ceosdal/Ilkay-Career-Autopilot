import csv
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
WA_PATH = OUT / "ilkay_gunluk_whatsapp.txt"
ONAY_MD_PATH = OUT / "ilkay_onay_listesi.md"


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


def main() -> None:
    items = load_items()

    def get_score(x: dict) -> float:
        for k in ("score", "match_score", "fit_score", "priority"):
            v = x.get(k)
            if v not in (None, ""):
                try:
                    return float(v)
                except Exception:
                    pass
        return 0.0

    items.sort(key=get_score, reverse=True)
    today = datetime.now().strftime("%d.%m.%Y")

    wa_lines = [
        f"İlkay — Günlük Uygun İş İlanları ({today})",
        "Tıklayıp doğrudan inceleyebilir / onaylayabilirsin:",
        "",
    ]
    md_lines = [
        f"# İlkay Yıldız — Başvuru Onay Listesi ({today})",
        "",
        f"Toplam sıralanan ilan: **{len(items)}**",
        "",
        "| Puan | Şirket | Pozisyon | Lokasyon | Başvuru Linki |",
        "|---:|---|---|---|---|",
    ]

    count_wa = 0
    for item in items:
        title = str(item.get("title") or item.get("role") or item.get("position") or "").strip()
        company = str(item.get("company") or item.get("organization") or "").strip()
        loc = str(item.get("location") or "Remote").strip()
        url = str(item.get("apply_url") or item.get("url") or item.get("link") or "").strip()
        score = get_score(item)
        score_str = f"{int(score)}" if score.is_integer() else f"{score:.1f}"
        if not url:
            continue
        md_lines.append(f"| {score_str} | {company} | {title} | {loc} | [Başvur]({url}) |")
        if count_wa < 20:
            count_wa += 1
            wa_lines.append(f"{count_wa}) [{score_str} puan] {company} — {title} ({loc})")
            wa_lines.append(url)
            wa_lines.append("")

    WA_PATH.write_text("\n".join(wa_lines).strip() + "\n", encoding="utf-8")
    ONAY_MD_PATH.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")
    print(f"[ilkay_digest] wa={count_wa} md_total={len(items)}")


if __name__ == "__main__":
    main()
