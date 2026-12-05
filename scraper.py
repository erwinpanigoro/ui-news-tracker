import os
import re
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

# Kata kunci penyaring cadangan (jika kuota API Gemini sedang habis)
NEGATIVE_KEYWORDS = [
    "demo", "demonstrasi", "protes", "korupsi", "skandal", "tewas",
    "kecelakaan", "bunuh diri", "pelecehan", "kekerasan", "kriminal",
    "tersangka", "ditangkap", "bentrok", "ricuh", "kontroversi", "kecam",
    "gugat", "plagiat", "pembunuhan", "narkoba", "perundungan", "bullying",
    "mogok", "kebakaran", "kritik keras", "dugaan suap", "dituntut"
]

CATEGORY_KEYWORDS = {
    "Rumah Sakit UI": ["rsui", "rumah sakit ui", "rumah sakit universitas indonesia", "klinik ui"],
    "Dana Abadi": ["dana abadi", "endowment", "wakaf", "donasi", "filantropi"],
    "Transformasi Digital": ["digital", "ai ", "kecerdasan buatan", "aplikasi", "teknologi informasi", "siber", "startup", "superapps", "smart campus"],
    "Kerjasama Internasional": ["internasional", "luar negeri", "global", "dunia", "kedubes", "duta besar", "mou luar", "universitas asing", "eropa", "jepang", "amerika", "australia", "singapura", "malaysia", "tiongkok", "korea"],
    "Internasionalisasi": ["world university", "qs ", "times higher", "the wur", "peringkat dunia", "kelas dunia", "mahasiswa asing", "pertukaran pelajar", "double degree"],
    "Kerjasama Pemerintah, Swasta dan Stakeholder lainnya": ["kerjasama", "kerja sama", "mou", "kolaborasi", "sinergi", "kemitraan", "kementerian", "pemprov", "pemkot", "bumn", "swasta", "industri", "perusahaan", "bank", "stakeholder"],
    "Riset Berdampak Tinggi": ["inovasi", "paten", "hilirisasi", "vaksin", "temuan baru", "terobosan", "berdampak tinggi", "prototipe"],
    "Peneliti": ["peneliti", "guru besar", "profesor", "pakar ui", "ilmuwan", "doktor"],
    "Penelitian": ["penelitian", "studi", "jurnal", "publikasi", "survei", "kajian"],
    "Riset": ["riset", "laboratorium", "lab ", "eksperimen"],
    "Pengabdian Masyarakat": ["pengabdian", "pengmas", "masyarakat", "desa", "baksos", "bakti sosial", "sosial", "pemberdayaan", "bantuan", "lingkungan", "kesehatan masyarakat"],
    "Fasilitas Kampus": ["fasilitas", "gedung", "perpustakaan", "asrama", "bus kuning", "bikun", "infrastruktur", "taman", "stadion", "hutan ui", "danau ui"],
    "Prestasi": ["prestasi", "juara", "penghargaan", "award", "terbaik", "peringkat", "medali", "menang", "unggul", "rekor", "apresiasi"],
    "Mahasiswa": ["mahasiswa", "bem", "wisuda", "beasiswa", "ospek", "okk", "ukm", "lomba", "komunitas mahasiswa"],
    "Kehidupan Kampus": ["kampus", "depok", "salemba", "festival", "dies natalis", "acara", "pameran", "olahraga", "seni", "budaya"],
    "Akademik": ["akademik", "kuliah", "fakultas", "prodi", "kurikulum", "snbt", "snbp", "simak", "pendaftaran", "rektor", "seminar", "webinar", "pendidikan", "dosen"]
}

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

def classify_media_type(source_name: str) -> str:
    s = source_name.lower()
    for m in MAINSTREAM_MEDIA:
        if m in s:
            return "Media Berita Utama"
    return "Homeless Media / Alternatif"

def fallback_classify_batch(batch):
    """Penyaring cadangan otomatis jika API Gemini sedang terkena limit kuota."""
    results = []
    for a in batch:
        t = a["title"].lower()
        if any(neg in t for neg in NEGATIVE_KEYWORDS):
            continue
        chosen_cat = "Akademik"
        for cat, kws in CATEGORY_KEYWORDS.items():
            if any(kw in t for kw in kws):
                chosen_cat = cat
                break
        item = a.copy()
        item["category"] = chosen_cat
        results.append(item)
    return results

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
            time.sleep(0.6)

    print(f"Total berita mentah terkumpul: {len(raw_articles)}")
    return raw_articles

def clean_json_text(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()

def analyze_with_gemini(articles):
    if not articles:
        print("Tidak ada berita mentah untuk dianalisis.")
        return []

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY tidak ditemukan, menggunakan penyaring cadangan.")
        return fallback_classify_batch(articles)

    client = genai.Client(api_key=api_key)
    positive_articles = []
    batch_size = 80
    quota_exhausted = False

    for i in range(0, len(articles), batch_size):
        batch = articles[i:i + batch_size]

        if quota_exhausted:
            fb = fallback_classify_batch(batch)
            positive_articles.extend(fb)
            print(f"Batch {i}-{i+len(batch)} (Fallback): {len(fb)} berita lolos.")
            continue

        items_text = "\n".join([f"{idx}. {a['title']}" for idx, a in enumerate(batch)])

        prompt = f"""Evaluasi daftar judul berita terkait Universitas Indonesia / Rektor UI Prof Heri Hermansyah.
Pilih semua berita yang bernada POSITIF, KONSTRUKTIF, atau NETRAL-INFORMATIF (prestasi, riset, kerjasama, kegiatan kampus, kuliah umum, pendaftaran, fasilitas, opini konstruktif).
TOLAK berita negatif (kriminal, kecelakaan, skandal, demonstrasi, konflik, kritik keras) atau yang tidak relevan dengan UI.

Untuk HANYA berita yang LOLOS, pilih TEPAT SATU kategori dari:
{json.dumps(CATEGORIES, ensure_ascii=False)}

Kembalikan HANYA array JSON ringkas (berisi berita yang lolos saja):
[{{"i": 0, "c": "Prestasi"}}]

Daftar Berita:
{items_text}
"""
        success = False
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.1
                    )
                )
                raw_text = clean_json_text(response.text)
                data = json.loads(raw_text)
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
                    idx_val = res.get("i", res.get("index"))
                    cat_val = res.get("c", res.get("category", "Akademik"))
                    try:
                        idx = int(idx_val)
                    except (TypeError, ValueError):
                        continue

                    if 0 <= idx < len(batch):
                        cat = cat_val if cat_val in CATEGORIES else "Akademik"
                        article = batch[idx].copy()
                        article["category"] = cat
                        positive_articles.append(article)
                        batch_pos += 1

                print(f"Batch {i}-{i+len(batch)} (AI): {batch_pos} berita lolos.")
                success = True
                break
            except Exception as e:
                err_msg = str(e)
                print(f"Error batch {i} (percobaan {attempt+1}/3): {err_msg}")
                if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                    if attempt == 2:
                        print("Kuota API Gemini tercapai, beralih ke penyaring cadangan untuk sisa batch.")
                        quota_exhausted = True
                    else:
                        time.sleep(25 * (attempt + 1))
                else:
                    time.sleep(5)

        if not success:
            fb = fallback_classify_batch(batch)
            positive_articles.extend(fb)
            print(f"Batch {i}-{i+len(batch)} (Fallback): {len(fb)} berita lolos.")

        time.sleep(4)

    positive_articles.sort(key=lambda x: x["date"], reverse=True)
    return positive_articles

def build_metrics_and_save(articles):
    if not articles and os.path.exists("data.json"):
        print("Peringatan: 0 berita ditemukan. Mempertahankan data.json lama agar tidak tertimpa.")
        return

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
    print(f"Selesai! {len(articles)} berita positif/informatif disimpan ke data.json.")

if __name__ == "__main__":
    raw = fetch_google_news_rss()
    positive = analyze_with_gemini(raw)
    build_metrics_and_save(positive)
