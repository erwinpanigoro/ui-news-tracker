import os
import json
import time
import urllib.parse
from datetime import datetime
from dateutil import parser as date_parser
import feedparser
from google import genai
from google.genai import types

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

# Daftar media berita arus utama (selain ini akan diklasifikasikan sebagai Homeless Media / Media Alternatif & Lokal)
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
    
    # Rentang per bulan dari 1 Jan 2026 sampai 1 Des 2026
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

    for start_str, end_str in date_ranges:
        for q in queries:
            full_q = f"{q} after:{start_str} before:{end_str}"
            encoded_q = urllib.parse.quote(full_q)
            url = f"https://news.google.com/rss/search?q={encoded_q}&hl=id&gl=ID&ceid=ID:id"
            
            feed = feedparser.parse(url)
            for entry in feed.entries:
                title = entry.title.strip()
                # Hapus duplikat berdasarkan judul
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
                
                # Bersihkan nama media di akhir judul jika ada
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
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY tidak ditemukan di GitHub Secrets.")

    client = genai.Client(api_key=api_key)
    positive_articles = []
    batch_size = 20

    for i in range(0, len(articles), batch_size):
        batch = articles[i:i + batch_size]
        items_text = "\n".join([f"{idx}. [{a['source']}] {a['title']}" for idx, a in enumerate(batch)])

        prompt = f"""
Anda adalah analis media Universitas Indonesia. Evaluasi daftar judul berita berikut.
Tugas:
1. Tentukan apakah berita tersebut bernada POSITIF atau konstruktif terkait Universitas Indonesia atau Rektor UI Prof Heri Hermansyah (is_positive: true/false). Abaikan berita negatif, kontroversi, demonstrasi, atau yang tidak relevan dengan UI.
2. Jika is_positive = true, pilih TEPAT SATU kategori paling sesuai dari daftar berikut:
{json.dumps(CATEGORIES, ensure_ascii=False)}

Kembalikan HANYA array JSON dengan format:
[
  {{"index": 0, "is_positive": true, "category": "Prestasi"}}
]

Daftar Berita:
{items_text}
"""
        try:
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1
                )
            )
            results = json.loads(response.text)
            for res in results:
                idx = res.get("index")
                if idx is not None and 0 <= idx < len(batch) and res.get("is_positive") is True:
                    cat = res.get("category", "Akademik")
                    if cat not in CATEGORIES:
                        cat = "Akademik"
                    article = batch[idx].copy()
                    article["category"] = cat
                    positive_articles.append(article)
        except Exception as e:
            print(f"Gagal memproses batch {i}: {e}")
        
        time.sleep(2)

    # Urutkan dari tanggal terbaru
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
        "last_updated": datetime.now().strftime("%d %b %Y, %H:%M WIB"),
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
