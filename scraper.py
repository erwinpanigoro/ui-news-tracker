import os
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from dateutil import parser as date_parser
import feedparser
from google import genai
from google.genai import types

WIB = timezone(timedelta(hours=7))

# Konfigurasi Kategori & Kata Kunci
CATEGORIES = [
    "Prestasi",
    "Akademik",
    "Internasionalisasi",
    "Kerjasama Pemerintah, Swasta dan Stakeholder lainnya",
    "Kerjasama Internasional",
    "Dana Abadi",
    "Pengabdian Masyarakat",
    "Kehidupan Kampus",
    "Mahasiswa",
    "Transformasi Digital",
    "Fasilitas Kampus",
    "Rumah Sakit UI",
    "Riset",
    "Riset Berdampak Tinggi",
    "Peneliti",
    "Penelitian"
]

MAINSTREAM_MEDIA = [
    "kompas", "detik", "tempo", "antara", "cnn indonesia", "cnbc indonesia",
    "republika", "liputan6", "tribun", "bisnis", "kontan", "sindonews",
    "okezone", "kumparan", "katadata", "media indonesia", "suara.com",
    "viva", "idn times", "tirto", "jpnn", "jawa pos", "pikiran rakyat",
    "metrotv", "inews", "tvone", "merdeka", "kapanlagi", "investor",
    "beritasatu", "the jakarta post", "koran jakarta", "rri", "ui.ac.id"
]

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

def classify_media_type(source_name: str) -> str:
    s = source_name.lower()
    for m in MAINSTREAM_MEDIA:
        if m in s:
            return "Media Berita Utama"
    return "Homeless Media / Alternatif"

def fetch_google_news_rss():
    queries = [
        '"Universitas Indonesia"',
        '"Rektor Universitas Indonesia" OR "Rektor UI" OR "Rektor UI Prof Heri Hermansyah" OR "Prof Heri Hermansyah"'
    ]

    date_ranges = [
        ("2026-01-01", "2026-02-01"),
        ("2026-02-01", "2026-03-01"),
        ("2026-03-01", "2026-04-01"),
        ("2026-04-01", "2026-05-01"),
        ("2026-05-01", "2026-06-01"),
        ("2026-06-01", "2026-07-01"),
        ("2026-07-01", "2026-08-01"),
        ("2026-08-01", "2026-09-01"),
        ("2026-09-01", "2026-10-01"),
        ("2026-10-01", "2026-11-01"),
        ("2026-11-01", "2026-12-02"),
    ]

    raw_articles = []
    seen_titles = set()
    start_bound = datetime(2026, 1, 1)
    end_bound = datetime(2026, 12, 1, 23, 59, 59)

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    for start_str, end_str in date_ranges:
        for q in queries:
            full_q = f"{q} after:{start_str} before:{end_str}"
            encoded_q = urllib.parse.quote(full_q)
            url = f"https://news.google.com/rss/search?q={encoded_q}&hl=id&gl=ID&ceid=ID:id"

            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=20) as resp:
                    feed = feedparser.parse(resp.read())
            except Exception as e:
                print(f"Gagal ambil RSS ({start_str}): {e}")
                continue

            for entry in feed.entries:
                title = entry.title.strip()
                norm_title = title.lower()
                if norm_title in seen_titles:
                    continue

                try:
                    pub_dt = date_parser.parse(entry.published).replace(tzinfo=None)
                except Exception:
                    continue

                if not (start_bound <= pub_dt <= end_bound):
                    continue

                seen_titles.add(norm_title)
                source_name = entry.source.title if hasattr(entry, "source") and hasattr(entry.source, "title") else "Media Online"
                clean_title = title.rsplit(" - ", 1)[0] if " - " in title else title

                raw_articles.append({
                    "title": clean_title,
                    "url": entry.link,
                    "date": pub_dt.strftime("%Y-%m-%d"),
                    "month": pub_dt.month,
                    "source": source_name,
                    "media_type": classify_media_type(source_name)
                })
            time.sleep(0.5)

    print(f"Total berita mentah terkumpul: {len(raw_articles)}")
    return raw_articles

def analyze_with_gemini(articles):
    if not articles:
        print("Tidak ada berita mentah untuk dianalisis.")
        return []

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY tidak ditemukan di GitHub Secrets.")

    client = genai.Client(api_key=api_key)
    positive_articles = []
    batch_size = 50

    for i in range(0, len(articles), batch_size):
        batch = articles[i:i + batch_size]
        items_text = "\n".join([f"{idx}. [{a['source']}] {a['title']}" for idx, a in enumerate(batch)])

        prompt = f"""
Anda adalah analis media Universitas Indonesia. Tugas Anda adalah menyaring berita yang bersifat netral, informatif, konstruktif, atau positif terkait Universitas Indonesia atau Rektor UI Prof Heri Hermansyah. 

Kriteria inklusi (is_positive: true):
- Semua berita positif (prestasi, riset, kerjasama, penghargaan, inovasi, dll).
- Semua berita netral-informatif yang membangun (kegiatan kampus, acara diskusi, kuliah umum, pendaftaran mahasiswa baru, pengumuman fasilitas, dll).
- Berita kunjungan, pertemuan, atau komentar akademis Rektor/tokoh UI.
- Artikel opini atau liputan kegiatan mahasiswa/peneliti yang tidak mengandung kritik merusak/sentimen buruk.

Kriteria eksklusi (is_positive: false):
- Berita kriminal, kecelakaan, atau skandal di lingkungan kampus.
- Demonstrasi, konflik, kontroversi politik, atau kritik keras yang berpotensi merusak citra kampus.
- Berita yang sama sekali tidak ada hubungannya dengan UI.

Berdasarkan judul-judul berikut, tentukan status "is_positive" (true/false) dan pilih TEPAT SATU kategori paling sesuai dari daftar berikut:
{json.dumps(CATEGORIES, ensure_ascii=False)}

Kembalikan HANYA array JSON valid dengan format:
[
  {{"index": 0, "is_positive": true, "category": "Kategori Terpilih"}}
]

Daftar Berita:
{items_text}
"""
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.15
                    )
                )
                data = json.loads(response.text)
                if isinstance(data, dict):
                    results = next((v for v in data.values() if isinstance(v, list)), [])
                elif isinstance(data, list):
                    results = data
                else:
                    results = []

                batch_pos = 0
                for res in results:
                    if not isinstance(res, dict):
                        continue
                    try:
                        idx = int(res.get("index"))
                    except (TypeError, ValueError):
                        continue

                    is_pos = res.get("is_positive")
                    if isinstance(is_pos, str):
                        is_pos = is_pos.lower() == "true"

                    if 0 <= idx < len(batch) and is_pos is True:
                        cat = res.get("category", "Akademik")
                        if cat not in CATEGORIES:
                            cat = "Akademik"
                        article = batch[idx].copy()
                        article["category"] = cat
                        positive_articles.append(article)
                        batch_pos += 1

                print(f"Batch {i}-{i+len(batch)}: {batch_pos} berita positif/informatif ditemukan.")
                break
            except Exception as e:
                print(f"Error batch {i} (percobaan {attempt+1}/3): {e}")
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    time.sleep(20 * (attempt + 1))
                else:
                    time.sleep(5)

        time.sleep(4)

    positive_articles.sort(key=lambda x: x["date"], reverse=True)
    return positive_articles

def build_metrics_and_save(articles):
    per_bulan = {m: 0 for m in MONTH_LABELS}
    per_kategori = {c: 0 for c in CATEGORIES}
    per_media = {"Media Berita Utama": 0, "Homeless Media / Alternatif": 0}

    for a in articles:
        m_label = MONTH_LABELS[a["month"] - 1]
        per_bulan[m_label] += 1
        per_kategori[a["category"]] = per_kategori.get(a["category"], 0) + 1
        per_media[a["media_type"]] = per_media.get(a["media_type"], 0) + 1

    output = {
        "last_updated": datetime.now(WIB).strftime("%d %b %Y, %H:%M WIB"),
        "metrics": {
            "total_berita": len(articles),
            "per_bulan": per_bulan,
            "per_kategori": per_kategori,
            "per_media": per_media
        },
        "articles": articles
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"Selesai! {len(articles)} berita positif disimpan ke data.json.")

if __name__ == "__main__":
    raw = fetch_google_news_rss()
    positive = analyze_with_gemini(raw)
    build_metrics_and_save(positive)
