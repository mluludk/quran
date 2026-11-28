#!/usr/bin/env python3
"""Generate Juz 30 word-by-word translation book draft (Surah 114 -> 78).

Outputs:
- docs/panduan-juz30/juz30-belakang-ke-depan.csv
- docs/panduan-juz30/juz30-belakang-ke-depan.md
"""

import csv
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT_DIR / "docs" / "panduan-juz30"

SQL = """
WITH j30 AS (
  SELECT
    s.id AS surah_id,
    s.name_transliteration,
    s.name_arabic,
    s.name_translation,
    s.ayah_count,
    a.ayah_number,
    qw.word_number,
    qw.id AS word_id,
    qw.arabic_text,
    qw.normalized_search_text,
    COALESCE(wt.translation, '') AS translation,
    (
      SELECT l.arabic_text
      FROM word_morphology wm
      JOIN lemmas l ON l.id = wm.lemma_id
      WHERE wm.word_id = qw.id
      ORDER BY
        (wm.root_id IS NOT NULL) DESC,
        (wm.pos NOT IN ('P', 'DET', 'CONJ', 'REM', 'INTG', 'NEG', 'EMPH', 'CERT', 'RES', 'PREV', 'SUP', 'RSLT', 'CAUS', 'CIRC', 'EXL', 'EQ', 'INC', 'AMD', 'ANS', 'AVR', 'EXH', 'EXP', 'FUT', 'INL', 'INT', 'PRO', 'RET', 'SUR', 'VOC')) DESC,
        wm.segment_number ASC
      LIMIT 1
    ) AS primary_lemma,
    (
      SELECT r.arabic_text
      FROM word_morphology wm
      JOIN roots r ON r.id = wm.root_id
      WHERE wm.word_id = qw.id
      ORDER BY wm.segment_number ASC
      LIMIT 1
    ) AS primary_root
  FROM quran_words qw
  JOIN ayahs a ON a.id = qw.ayah_id
  JOIN surahs s ON s.id = a.surah_id
  LEFT JOIN word_translations wt ON wt.word_id = qw.id AND wt.language_code = 'id'
  WHERE a.juz_number = 30
)
SELECT json_agg(row_to_json(t) ORDER BY t.surah_id DESC, t.ayah_number ASC, t.word_number ASC)
FROM j30 t;
"""


def fetch_juz30_rows() -> list[dict]:
    cmd = [
        "docker",
        "exec",
        "-i",
        "digital_mushaf_pg",
        "psql",
        "-U",
        "mushaf",
        "-d",
        "digital_mushaf",
        "-t",
        "-A",
        "-c",
        SQL,
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads(res.stdout.strip())


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = fetch_juz30_rows()

    # Count lemma frequency across Juz 30 for Bab 0 suggestion
    lemma_counts = Counter()
    lemma_sample = {}
    for r in rows:
        key = r["primary_lemma"] or r["normalized_search_text"] or r["arabic_text"]
        lemma_counts[key] += 1
        if key not in lemma_sample:
            lemma_sample[key] = (r["arabic_text"], r["translation"], r["primary_root"] or "")

    # Track first occurrence in 114 -> 78 order
    seen_lemmas: dict[str, dict] = {}
    processed = []
    surah_meta = {}
    surah_stats = defaultdict(lambda: {"total": 0, "baru": 0, "ulang": 0})

    for r in rows:
        sid = r["surah_id"]
        surah_meta[sid] = {
            "name_transliteration": r["name_transliteration"],
            "name_arabic": r["name_arabic"],
            "name_translation": r["name_translation"],
            "ayah_count": r["ayah_count"],
        }
        key = r["primary_lemma"] or r["normalized_search_text"] or r["arabic_text"]
        ref_code = f"{sid}:{r['ayah_number']}:{r['word_number']}"
        surah_stats[sid]["total"] += 1

        if key not in seen_lemmas:
            seen_lemmas[key] = {
                "ref_code": ref_code,
                "surah_id": sid,
                "surah_name": r["name_transliteration"],
                "arabic_text": r["arabic_text"],
                "translation": r["translation"],
            }
            status = "BARU"
            first_ref = ref_code
            display_translation = r["translation"]
            surah_stats[sid]["baru"] += 1
        else:
            status = "ULANG"
            first_ref = seen_lemmas[key]["ref_code"]
            display_translation = f"→ hal. [REF:{first_ref}]"
            surah_stats[sid]["ulang"] += 1

        processed.append(
            {
                "surah_id": sid,
                "surah_name": r["name_transliteration"],
                "ayah_number": r["ayah_number"],
                "word_number": r["word_number"],
                "ref_code": ref_code,
                "arabic_text": r["arabic_text"],
                "lemma": r["primary_lemma"] or "",
                "root": r["primary_root"] or "",
                "status": status,
                "first_ref": first_ref,
                "translation_or_ref": display_translation,
                "original_translation": r["translation"],
            }
        )

    # Write CSV
    csv_path = OUT_DIR / "juz30-belakang-ke-depan.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "surah_id",
                "surah_name",
                "ayah_number",
                "word_number",
                "ref_code",
                "arabic_text",
                "lemma",
                "root",
                "status",
                "first_ref",
                "translation_or_ref",
                "original_translation",
            ],
        )
        writer.writeheader()
        writer.writerows(processed)

    # Write Markdown draft
    md_path = OUT_DIR / "juz30-belakang-ke-depan.md"
    total_words = len(processed)
    total_new = sum(1 for x in processed if x["status"] == "BARU")
    total_repeat = total_words - total_new

    lines = [
        "# Draf Panduan Terjemah Kata Juz 30 (Urutan 114 → 78)",
        "",
        f"- **Total Surah:** {len(surah_meta)} surah (An-Nas s.d. An-Naba')",
        f"- **Total Kata:** {total_words} kata",
        f"- **Entri Kata Baru (ditulis penuh):** {total_new} kata dasar/entri ({100.0 * total_new / total_words:.1f}%)",
        f"- **Entri Kata Berulang (diganti referensi halaman):** {total_repeat} kata ({100.0 * total_repeat / total_words:.1f}%)",
        "",
        "> **Catatan Produksi:** Kode `[REF:Surah:Ayat:Kata]` menandai lokasi kemunculan pertama kata dasar (*lemma*) tersebut. Saat tata letak buku final sudah jadi, cukup ganti `[REF:...]` dengan nomor halaman cetak yang sesuai.",
        "",
        "---",
        "",
        "## Bab 0 (Saran): 30 Kata Paling Sering Muncul di Juz 30",
        "",
        "| No | Kata Dasar (Lemma) | Contoh Kata | Akar | Terjemah | Frekuensi di Juz 30 |",
        "|---:|---|---|---|---|---:|",
    ]

    for idx, (lem, cnt) in enumerate(lemma_counts.most_common(30), start=1):
        sample_ar, sample_tr, sample_root = lemma_sample[lem]
        lines.append(f"| {idx} | {lem} | {sample_ar} | {sample_root or '-'} | {sample_tr} | {cnt} |")

    lines.extend(["", "---", ""])

    current_surah = None
    for item in processed:
        sid = item["surah_id"]
        if sid != current_surah:
            current_surah = sid
            meta = surah_meta[sid]
            st = surah_stats[sid]
            lines.extend(
                [
                    f"## QS. {sid}. {meta['name_transliteration']} ({meta['name_arabic']}) — *{meta['name_translation']}*",
                    "",
                    f"**Ayat:** {meta['ayah_count']} | **Total Kata:** {st['total']} | **Kata Baru:** {st['baru']} | **Referensi Ulang:** {st['ulang']}",
                    "",
                    "| Ayat:Kata | Arab | Lemma | Akar | Status | Terjemah / Referensi Halaman |",
                    "|---|---|---|---|---|---|",
                ]
            )
        badge = "**BARU**" if item["status"] == "BARU" else "Ulang"
        lines.append(
            f"| {item['ayah_number']}:{item['word_number']} | {item['arabic_text']} | {item['lemma'] or '-'} | {item['root'] or '-'} | {badge} | {item['translation_or_ref']} |"
        )
        # Add blank line after last word of surah handled naturally by next surah header
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Generated: {csv_path} ({total_words} rows)")
    print(f"Generated: {md_path} (BARU={total_new}, ULANG={total_repeat})")


if __name__ == "__main__":
    main()
