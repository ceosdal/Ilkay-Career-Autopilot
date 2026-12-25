import csv
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "product_outputs"
PACKETS_PATH = OUT / "career_application_packets.json"
QUEUE_PATH = OUT / "career_job_queue.csv"
WA_PATH = OUT / "ilkay_gunluk_whatsapp.txt"
ONAY_MD_PATH = OUT / "ilkay_onay_listesi.md"


def load_items() -> list[dict]:
    items: list[dict] = []
    if PACKETS_PATH.exists():
        try:
            raw = json.loads(PACKETS_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                items = raw
        except Exception:
            pass
    if not items and QUEUE_PATH.exists():
        try:
            with QUEUE_PATH.open("r", encoding="utf-8", errors="replace") as f:
                items = list(csv.DictReader(f))
        except Exception:
            pass
    return items


def main() -> None:
    items = load_items()
    def get_score(x: dict) -> float:
        try:
            return float(x.get("score") or x.get("match_score") or 0)
        except Exception:
            return 0.0

    items.sort(key=get_score, reverse=True)
    today = datetime.now().strftime("%d.%m.%Y")

    # 1) WhatsApp listesi (ilk 20 en yuksek puanli ilan)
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
        title = str(item.get("title") or item.get("role") or "").strip()
        company = str(item.get("company") or "").strip()
        loc = str(item.get("location") or "Remote").strip()
        url = str(item.get("apply_url") or item.get("url") or "").strip()
        score = item.get("score") or item.get("match_score") or ""
        if not url:
            continue
        md_lines.append(f"| {score} | {company} | {title} | {loc} | [Başvur]({url}) |")
        if count_wa < 20:
            count_wa += 1
            wa_lines.append(f"{count_wa}) [{score} puan] {company} — {title} ({loc})")
            wa_lines.append(url)
            wa_lines.append("")

    WA_PATH.write_text("\n".join(wa_lines).strip() + "\n", encoding="utf-8")
    ONAY_MD_PATH.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")
    print(f"[ilkay_digest] wa={count_wa} md_total={len(items)}")


if __name__ == "__main__":
    main()
