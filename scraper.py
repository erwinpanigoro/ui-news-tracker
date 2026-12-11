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

NEGATIVE_KEYWORDS = [
    "demo", "demonstrasi", "protes", "korupsi", "skandal", "tewas",
    "kecelakaan", "bunuh diri", "pelecehan", "kekerasan", "kriminal",
    "tersangka", "ditangkap", "bentrok", "ricuh", "kontroversi", "kecam",
    "gugat", "plagiat", "pembunuhan", "narkoba", "perundungan", "bullying",
    "mogok", "kebakaran", "kritik keras", "dugaan suap", "dituntut",
    "meninggal dunia karena kecelakaan", "ditahan polisi", "pencurian"
]

CATEGORY_KEYWORDS = {
    "Rumah Sakit UI": ["rsui", "rumah sakit ui", "rumah sakit universitas indonesia", "klinik ui"],
    "Dana Abadi": ["dana abadi", "endowment", "wakaf", "donasi", "filantropi"],
    "Transformasi Digital": ["digital", "ai ", "kecerdasan buatan", "aplikasi", "teknologi informasi", "siber", "startup", "superapps", "smart campus"],
    "Kerjasama Internasional": ["kerjasama internasional", "kerja sama internasional", "kedubes", "duta besar", "mou luar", "universitas asing", "eropa", "jepang", "amerika", "australia", "singapura", "malaysia", "tiongkok", "korea"],
    "Internasionalisasi": ["internasional", "world university", "qs ", "times higher", "the wur", "peringkat dunia", "kelas dunia", "global", "mahasiswa asing", "pertukaran pelajar", "double degree"],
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


def generate_date_ranges(start_date, end_date, step_days):
    ranges = []
    cur = start_date
    while cur < end_date:
        nxt = min(cur + timedelta(days=step_days), end_date)
        ranges.append((cur.strftime("%Y-%m-%d"), nxt.strftime("%Y-%m-%d")))
        cur = nxt
    return ranges


def load_existing_data(filepath="data.json"):
    if not os.path.exists(filepath):
        return None, []
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        articles = data.get("articles", [])
        return data, articles
    except Exception as e:
        print(f"Gagal membaca {filepath} lama: {e}")
        return None, []


def fallback_classify_batch(batch):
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
        item["reviewed"] = False
        results.append(item)
    return results


def fetch_new_google_news_rss(existing_titles, existing_urls):
    start_bound = datetime(2026, 1, 1)
    end_bound = datetime(2026, 12, 31, 23, 59, 59)
    end_query = datetime(2027, 1, 1)  # Mencakup penuh hingga 31 Des 2026

    ten_day_ranges = generate_date_ranges(start_bound, end_query, 10)
    monthly_ranges = generate_date_ranges(start_bound, end_query, 30)

    search_jobs = []
    for s, e in ten_day_ranges:
        search_jobs.append(('"Universitas Indonesia"', s, e))

    specific_queries = [
        '"Rektor Universitas Indonesia" OR "Rektor UI" OR "Rektor UI Prof Heri Hermansyah" OR "Prof Heri Hermansyah"',
        '"Rumah Sakit UI" OR "RSUI"',
        '"Universitas Indonesia" (prestasi OR juara OR peringkat OR penghargaan OR beasiswa)',
        '"Universitas Indonesia" (riset OR penelitian OR peneliti OR inovasi OR "Dana Abadi" OR "Transformasi Digital")',
        '"Universitas Indonesia" (kerjasama OR internasional OR pengabdian OR fasilitas OR mahasiswa)'
    ]
    for s, e in monthly_ranges:
        for q in specific_queries:
            search_jobs.append((q, s, e))

    new_candidates = []
    seen_titles = set(existing_titles)
    seen_urls = set(existing_urls)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    for q, start_str, end_str in search_jobs:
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
            clean_title = title.rsplit(" - ", 1)[0] if " - " in title else title
            norm_title = clean_title.lower()
            link = entry.link.strip()

            # Lewati jika sudah ada di data.json (melindungi entri lama & entri ditinjau)
            if norm_title in seen_titles or link in seen_urls:
                continue

            if any(neg in norm_title for neg in NEGATIVE_KEYWORDS):
                continue

            try:
                pub_dt = date_parser.parse(entry.published).replace(tzinfo=None)
            except Exception:
                continue

            if not (start_bound <= pub_dt <= end_bound):
                continue

            seen_titles.add(norm_title)
            seen_urls.add(link)
            source_name = entry.source.title if hasattr(entry, "source") and hasattr(entry.source, "title") else "Media Online"

            new_candidates.append({
                "title": clean_title,
                "url": link,
                "date": pub_dt.strftime("%Y-%m-%d"),
                "month": pub_dt.month,
                "source": source_name,
                "media_type": classify_media_type(source_name)
            })
        time.sleep(0.3)

    print(f"Kandidat berita BARU terkumpul: {len(new_candidates)}")
    return new_candidates


def clean_json_text(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def analyze_with_gemini(articles):
    if not articles:
        print("Tidak ada kandidat berita baru untuk dianalisis AI.")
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

        prompt = f"""Evaluasi daftar judul berita terkait Universitas Indonesia / Rektor UI Prof Heri Hermansyah / RSUI.
LOLOSKAN semua berita yang bernada POSITIF, KONSTRUKTIF, atau NETRAL-INFORMATIF (prestasi, riset, inovasi, kerjasama, kegiatan kampus, RSUI, kuliah umum, pendaftaran, fasilitas, opini/komentar pakar UI yang membangun).
TOLAK HANYA berita yang jelas negatif (kriminal, kecelakaan, skandal, demonstrasi, konflik, kritik keras terhadap UI) atau sama sekali tidak menyebut/terkait UI.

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
                        article["reviewed"] = False
                        positive_articles.append(article)
                        batch_pos += 1

                print(f"Batch {i}-{i+len(batch)} (AI): {batch_pos} berita baru lolos.")
                success = True
                break
            except Exception as e:
                err_msg = str(e)
                print(f"Error batch {i} (percobaan {attempt+1}/3): {err_msg}")
                if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                    if attempt == 2:
                        print("Kuota API Gemini tercapai, beralih ke penyaring cadangan.")
                        quota_exhausted = True
                    else:
                        time.sleep(20 * (attempt + 1))
                else:
                    time.sleep(5)

        if not success:
            fb = fallback_classify_batch(batch)
            positive_articles.extend(fb)
            print(f"Batch {i}-{i+len(batch)} (Fallback): {len(fb)} berita baru lolos.")

        time.sleep(2.5)

    return positive_articles


def compute_metrics(articles):
    per_bulan = {m: 0 for m in MONTH_LABELS}
    per_kategori = {c: 0 for c in CATEGORIES}
    per_media = {"Media Berita Utama": 0, "Homeless Media / Alternatif": 0}

    for a in articles:
        m_label = MONTH_LABELS[a["month"] - 1]
        per_bulan[m_label] += 1
        cat = a.get("category", "Akademik")
        per_kategori[cat] = per_kategori.get(cat, 0) + 1
        mt = a.get("media_type", "Homeless Media / Alternatif")
        per_media[mt] = per_media.get(mt, 0) + 1

    return {
        "total_berita": len(articles),
        "per_bulan": per_bulan,
        "per_kategori": per_kategori,
        "per_media": per_media
    }


def fmt_delta(val):
    if val > 0:
        return f"+{val}"
    return str(val)


def write_diff_report(old_metrics, new_metrics, new_articles, preserved_count, reviewed_count, timestamp):
    lines = [
        f"## Pratinjau Selisih Data — {timestamp}",
        "",
        "Periksa ringkasan perubahan di bawah ini sebelum melakukan **Merge pull request** agar versi baru tayang di dashboard.",
        "",
        "### 1. Ringkasan Utama & Proteksi Entri Ditinjau",
        "| Metrik | Versi Tayang (Lama) | Versi Pratinjau (Baru) | Selisih |",
        "| :--- | :---: | :---: | :---: |",
        f"| **Total Berita** | {old_metrics['total_berita']} | {new_metrics['total_berita']} | **{fmt_delta(new_metrics['total_berita'] - old_metrics['total_berita'])}** |",
        f"| **Media Berita Utama** | {old_metrics['per_media'].get('Media Berita Utama', 0)} | {new_metrics['per_media'].get('Media Berita Utama', 0)} | {fmt_delta(new_metrics['per_media'].get('Media Berita Utama', 0) - old_metrics['per_media'].get('Media Berita Utama', 0))} |",
        f"| **Homeless Media / Alternatif** | {old_metrics['per_media'].get('Homeless Media / Alternatif', 0)} | {new_metrics['per_media'].get('Homeless Media / Alternatif', 0)} | {fmt_delta(new_metrics['per_media'].get('Homeless Media / Alternatif', 0) - old_metrics['per_media'].get('Homeless Media / Alternatif', 0))} |",
        "",
        f"- **Entri lama dipertahankan utuh:** `{preserved_count}` (0 dihapus, 0 diubah kategorinya)",
        f"- **Entri berstatus ditinjau (`reviewed: true`) terkunci:** `{reviewed_count}`",
        f"- **Entri baru ditambahkan:** `{len(new_articles)}`",
        "",
        "### 2. Selisih per Bulan (2026)",
        "| Bulan | Lama | Baru | Selisih |",
        "| :--- | :---: | :---: | :---: |"
    ]

    for m in MONTH_LABELS:
        o = old_metrics["per_bulan"].get(m, 0)
        n = new_metrics["per_bulan"].get(m, 0)
        if o != n or m == "Des":
            lines.append(f"| {m} 2026 | {o} | {n} | **{fmt_delta(n - o)}** |")

    lines.extend([
        "",
        "### 3. Selisih per Kategori",
        "| Kategori | Lama | Baru | Selisih |",
        "| :--- | :---: | :---: | :---: |"
    ])

    for c in CATEGORIES:
        o = old_metrics["per_kategori"].get(c, 0)
        n = new_metrics["per_kategori"].get(c, 0)
        if o != n:
            lines.append(f"| {c} | {o} | {n} | **{fmt_delta(n - o)}** |")

    if not any(old_metrics["per_kategori"].get(c, 0) != new_metrics["per_kategori"].get(c, 0) for c in CATEGORIES):
        lines.append("| *(Tidak ada perubahan kategori)* | - | - | 0 |")

    lines.extend(["", f"### 4. Daftar Berita Baru ({len(new_articles)} entri)"])
    if not new_articles:
        lines.append("_Tidak ada berita baru yang ditambahkan pada proses penarikan ini._")
    else:
        lines.extend([
            "| Tanggal | Kategori | Media | Judul |",
            "| :--- | :--- | :--- | :--- |"
        ])
        sorted_new = sorted(new_articles, key=lambda x: x["date"], reverse=True)
        for a in sorted_new[:50]:
            safe_title = a["title"].replace("|", "-")
            lines.append(f"| {a['date']} | {a['category']} | {a['source']} | [{safe_title}]({a['url']}) |")
        if len(sorted_new) > 50:
            lines.append(f"\n_...dan {len(sorted_new) - 50} berita baru lainnya di `data.json`._")

    with open("diff_report.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("Laporan selisih disimpan ke diff_report.md.")


if __name__ == "__main__":
    timestamp = datetime.now(WIB).strftime("%d %b %Y, %H:%M WIB")
    old_data, existing_articles = load_existing_data("data.json")

    old_metrics = old_data["metrics"] if old_data and "metrics" in old_data else compute_metrics(existing_articles)
    existing_titles = {a["title"].strip().lower() for a in existing_articles}
    existing_urls = {a["url"].strip() for a in existing_articles}
    reviewed_count = sum(1 for a in existing_articles if a.get("reviewed") is True)

    new_candidates = fetch_new_google_news_rss(existing_titles, existing_urls)
    new_positive = analyze_with_gemini(new_candidates)

    # Gabungkan tanpa menghapus atau mengubah entri lama
    merged_articles = existing_articles + new_positive
    merged_articles.sort(key=lambda x: x["date"], reverse=True)

    new_metrics = compute_metrics(merged_articles)
    write_diff_report(
        old_metrics=old_metrics,
        new_metrics=new_metrics,
        new_articles=new_positive,
        preserved_count=len(existing_articles),
        reviewed_count=reviewed_count,
        timestamp=timestamp
    )

    if new_positive or not old_data:
        output = {
            "last_updated": timestamp,
            "metrics": new_metrics,
            "articles": merged_articles
        }
        with open("data.json", "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)
        print(f"Selesai! {len(new_positive)} berita baru ditambahkan. Total: {len(merged_articles)} berita.")
    else:
        print("Tidak ada berita baru. File data.json tidak diubah.")
