#!/usr/bin/env python3
"""Generate an ISO B6 (125mm x 176mm) Tadrij Mushaf-style (15-line, no boxes) PDF.

Usage:
  python3 etl/generate_tadrij_mushaf_pdf.py --jilid 2 --juz 1
"""

import argparse
import html
import json
import re
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
FONT_PATH = ROOT_DIR / "docs" / "buku" / "panduan-juz30" / "AmiriQuran-Regular.ttf"
CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

JUZ_TITLES = {
    1: "Juz 1 (Al-Fatihah & Al-Baqarah 1–141)",
    2: "Juz 2 (Al-Baqarah 142–252)",
    25: "Juz 25 (Fussilat 47 – Al-Jatsiyah)",
    26: "Juz 26 (Al-Ahqaf – Adz-Dzariyat 30)",
}


def normalize_indonesian_mushaf(text: str) -> str:
    return (
        text.replace("\u0657", "\u064b")
        .replace("\u065e", "\u064c")
        .replace("\u0656", "\u064d")
        .replace("\u064e\u0670", "\u0670")
        .replace("\u06e1", "\u0652")
        .replace("\u0671", "\u0627")
    )


def fetch_mushaf_juz(juz: int) -> list[dict]:
    sql = f"""
    WITH lines AS (
      SELECT
        mp.page_number,
        ml.line_number,
        ml.line_type,
        ml.is_centered,
        mli.position_in_line,
        mli.item_type,
        mli.word_id,
        mli.surah_id,
        mli.display_text,
        s.name_transliteration AS surah_latin,
        s.name_arabic AS surah_arabic,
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
        ) AS primary_lemma
      FROM mushaf_pages mp
      JOIN mushaf_lines ml ON ml.page_id = mp.id
      JOIN mushaf_line_items mli ON mli.line_id = ml.id
      LEFT JOIN surahs s ON s.id = mli.surah_id
      LEFT JOIN quran_words qw ON qw.id = mli.word_id
      LEFT JOIN word_translations wt ON wt.word_id = qw.id AND wt.language_code = 'id'
      WHERE mp.edition_id = 1 AND mp.juz_number = {juz}
    )
    SELECT json_agg(row_to_json(t) ORDER BY t.page_number ASC, t.line_number ASC, t.position_in_line ASC)
    FROM lines t;
    """
    res = subprocess.run(
        ["docker", "exec", "-i", "digital_mushaf_pg", "psql", "-U", "mushaf", "-d", "digital_mushaf", "-t", "-A", "-c", sql],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(res.stdout.strip())


def build_html(jilid: int, juz: int, rows: list[dict]) -> str:
    # Group into pages -> lines -> items
    pages_dict: dict[int, dict[int, dict]] = {}
    for r in rows:
        p = r["page_number"]
        l = r["line_number"]
        pages_dict.setdefault(p, {})
        if l not in pages_dict[p]:
            pages_dict[p][l] = {
                "line_type": r["line_type"],
                "is_centered": r["is_centered"],
                "items": [],
            }
        pages_dict[p][l]["items"].append(r)

    mushaf_pages = sorted(pages_dict.keys())
    intro_pages = 2  # Page 1: Cover, Page 2: Tentang Tadrij & Cara Baca

    seen_lemmas: dict[str, int] = {}
    total_words = 0
    total_new = 0
    total_repeat = 0

    # First pass to assign BARU vs ULANG and book page numbers
    page_rendered_html = []
    for idx, mp_num in enumerate(mushaf_pages):
        book_page = intro_pages + idx + 1
        lines_html = []
        for ln_num in sorted(pages_dict[mp_num].keys()):
            ln = pages_dict[mp_num][ln_num]
            ltype = ln["line_type"]
            centered = ln["is_centered"]
            items = ln["items"]

            if ltype == "surah_name":
                it = items[0]
                s_id = it.get("surah_id") or ""
                s_lat = html.escape(it.get("surah_latin") or "")
                s_ar = html.escape(it.get("surah_arabic") or "")
                lines_html.append(
                    f"<div class='m-line m-surah'>"
                    f"<span class='m-surah-lat'>QS. {s_id}. {s_lat}</span>"
                    f"<span class='m-surah-ar'>{s_ar}</span>"
                    f"</div>"
                )
                continue

            if ltype == "basmallah":
                bsm = normalize_indonesian_mushaf(items[0].get("display_text") or "بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ")
                lines_html.append(f"<div class='m-line m-basmala' dir='rtl'>{html.escape(bsm)}</div>")
                continue

            # Regular ayah line
            units_html = []
            for it in items:
                itype = it["item_type"]
                if itype == "ayah_end":
                    num_ar = html.escape(it.get("display_text") or "")
                    units_html.append(
                        f"<span class='w-end'><span class='w-end-mark'>﴿{num_ar}﴾</span></span>"
                    )
                elif itype == "word":
                    total_words += 1
                    raw_ar = it.get("arabic_text") or ""
                    ar = html.escape(normalize_indonesian_mushaf(raw_ar))
                    key = it.get("primary_lemma") or it.get("normalized_search_text") or raw_ar
                    if key not in seen_lemmas:
                        seen_lemmas[key] = book_page
                        total_new += 1
                        tr = html.escape(it.get("translation") or "")
                        units_html.append(
                            f"<span class='w-unit w-new'>"
                            f"<span class='w-ar'>{ar}</span>"
                            f"<span class='w-sub w-tr'>{tr}</span>"
                            f"</span>"
                        )
                    else:
                        total_repeat += 1
                        ref_pg = seen_lemmas[key]
                        units_html.append(
                            f"<span class='w-unit w-rep'>"
                            f"<span class='w-ar'>{ar}</span>"
                            f"<span class='w-sub w-ref'>hal. {ref_pg}</span>"
                            f"</span>"
                        )

            cls_align = "m-center" if centered else "m-justify"
            lines_html.append(f"<div class='m-line {cls_align}' dir='rtl'>{''.join(units_html)}</div>")

        # RTL binding: odd pages are on the right (gutter on left), even pages on the left (gutter on right)
        side_cls = "page-right" if (book_page % 2 == 1) else "page-left"
        page_rendered_html.append(
            f"<section class='page {side_cls}'>"
            f"<div class='mushaf-head'>"
            f"<span>Mushaf hal. {mp_num}</span>"
            f"<span>Juz {juz}</span>"
            f"</div>"
            f"<div class='mushaf-body'>{''.join(lines_html)}</div>"
            f"<div class='page-footer'>"
            f"<span>Tadrij · Jilid {jilid}</span>"
            f"<span>hal. {book_page}</span>"
            f"</div>"
            f"</section>"
        )

    juz_label = JUZ_TITLES.get(juz, f"Juz {juz}")
    pct_new = (100.0 * total_new / total_words) if total_words else 0.0
    pct_rep = (100.0 * total_repeat / total_words) if total_words else 0.0

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<title>Tadrij Jilid {jilid} — Juz {juz} (Mushaf 15 Baris B6)</title>
<style>
  @font-face {{
    font-family: "LPMQ-Misbah";
    src: url("file:///Users/mluludk/Library/Fonts/LPMQ%20IsepMisbah.ttf") format("truetype");
    font-weight: normal;
    font-style: normal;
  }}
  @page {{
    size: 176mm 250mm;
    margin: 0;
  }}
  * {{
    box-sizing: border-box;
  }}
  body {{
    margin: 0;
    padding: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    color: #1f2937;
    background: #ffffff;
    font-size: 9.5pt;
    line-height: 1.35;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  .w-ar, .m-basmala, .m-surah-ar, .w-end-mark, .cover-ar {{
    font-family: "LPMQ-Misbah", serif;
    font-feature-settings: "kern" 1, "liga" 1, "mark" 1, "mkmk" 1;
    letter-spacing: 0;
  }}
  .page {{
    width: 176mm;
    height: 249.6mm;
    padding: 9mm 10.5mm 9mm 10.5mm;
    position: relative;
    overflow: hidden;
    page-break-after: always;
    break-after: page;
    display: flex;
    flex-direction: column;
  }}
  /* Posisi jilid kanan (RTL): ganjil di kanan (jilid kiri), genap di kiri (jilid kanan) */
  .page-right {{
    padding-left: 14mm;
    padding-right: 9.5mm;
  }}
  .page-left {{
    padding-left: 9.5mm;
    padding-right: 14mm;
  }}
  .page-left .page-footer,
  .page-left .mushaf-head {{
    flex-direction: row-reverse;
  }}
  .page:last-child {{
    page-break-after: auto;
    break-after: auto;
  }}

  /* Cover */
  .cover {{
    justify-content: space-between;
    background: linear-gradient(160deg, #fdfbf7 0%, #f5efe2 100%);
    border: 1.5pt solid #d6c7a9;
    padding: 11mm 10mm;
  }}
  .cover-tag {{
    display: inline-block;
    font-size: 7.5pt;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #92400e;
    font-weight: 700;
    border-bottom: 1pt solid #d97706;
    padding-bottom: 1.5mm;
    margin-bottom: 5mm;
  }}
  .cover-title {{
    font-size: 26pt;
    line-height: 1.15;
    font-weight: 800;
    color: #111827;
    margin: 0 0 2mm 0;
  }}
  .cover-sub-main {{
    font-size: 10.5pt;
    font-weight: 600;
    color: #065f46;
    margin: 0 0 3mm 0;
  }}
  .cover-sub {{
    font-size: 8.5pt;
    line-height: 1.45;
    color: #4b5563;
    margin: 0 0 6mm 0;
  }}
  .cover-ar {{
    font-size: 18pt;
    color: #065f46;
    text-align: center;
    margin: 5mm 0;
    padding: 4mm 0;
    border-top: 0.6pt solid #d6c7a9;
    border-bottom: 0.6pt solid #d6c7a9;
  }}
  .cover-stats {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 2.5mm;
    margin-top: 4mm;
  }}
  .stat-box {{
    background: #ffffff;
    border: 0.5pt solid #e5dec9;
    border-radius: 2mm;
    padding: 2.5mm 3mm;
  }}
  .stat-val {{
    font-size: 11.5pt;
    font-weight: 800;
    color: #065f46;
  }}
  .stat-lbl {{
    font-size: 6.8pt;
    color: #6b7280;
  }}
  .cover-foot {{
    font-size: 7.5pt;
    color: #6b7280;
    text-align: center;
  }}

  /* Intro */
  h2.sec-title {{
    font-size: 10pt;
    color: #065f46;
    margin: 0 0 2mm 0;
    border-bottom: 0.8pt solid #065f46;
    padding-bottom: 1mm;
  }}
  .intro-p {{
    margin: 0 0 2.5mm 0;
    font-size: 7.8pt;
    line-height: 1.45;
  }}
  .legend-row {{
    display: flex;
    gap: 4mm;
    margin: 3mm 0;
    padding: 2.5mm 3mm;
    background: #f9fafb;
    border-radius: 1.5mm;
  }}
  .legend-sample {{
    flex: 1;
    text-align: center;
  }}

  /* Mushaf 15-line clean interlinear (NO BOXES) */
  .mushaf-head {{
    height: 5.5mm;
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 8pt;
    color: #4b5563;
    border-bottom: 0.5pt solid #e5e7eb;
    margin-bottom: 1.5mm;
    flex-shrink: 0;
  }}
  .mushaf-body {{
    flex: 1;
    min-height: 0;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 0.5mm 0;
  }}
  .m-line {{
    display: flex;
    align-items: flex-start;
    gap: 0.8mm;
  }}
  .m-justify {{
    justify-content: space-between;
  }}
  .m-center {{
    justify-content: center;
    gap: 3mm;
  }}
  .m-surah {{
    justify-content: space-between;
    align-items: center;
    padding: 0.8mm 3mm;
    border-top: 0.7pt solid #a7f3d0;
    border-bottom: 0.7pt solid #a7f3d0;
    background: #f0fdf4;
  }}
  .m-surah-lat {{
    font-size: 9pt;
    font-weight: 700;
    color: #065f46;
  }}
  .m-surah-ar {{
    font-size: 13.5pt;
    color: #064e3b;
  }}
  .m-basmala {{
    justify-content: center;
    font-size: 13pt;
    color: #111827;
    line-height: 1.3;
  }}
  .w-unit {{
    display: inline-flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
  }}
  .w-ar {{
    font-size: 13.5pt;
    line-height: 1.35;
    color: #111827;
    white-space: nowrap;
  }}
  .w-sub {{
    margin-top: 1mm;
    line-height: 1.08;
  }}
  .w-tr {{
    font-size: 6pt;
    font-weight: 700;
    color: #064e3b;
    max-width: 21mm;
    overflow-wrap: break-word;
    word-break: normal;
  }}
  .w-ref {{
    font-size: 5.8pt;
    color: #4b5563;
    white-space: nowrap;
  }}
  .w-end {{
    display: inline-flex;
    align-items: center;
    padding-top: 0.6mm;
  }}
  .w-end-mark {{
    font-size: 11pt;
    color: #047857;
  }}
  .page-footer {{
    height: 5.5mm;
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    font-size: 8pt;
    color: #4b5563;
    border-top: 0.5pt solid #e5e7eb;
    padding-top: 0.8mm;
    margin-top: 1mm;
    flex-shrink: 0;
  }}
</style>
</head>
<body>

<!-- Halaman 1: Cover (sisi kanan pada mode buku R2L) -->
<section class="page page-right cover">
  <div>
    <div class="cover-tag">Jilid {jilid} · {html.escape(juz_label)} · B5</div>
    <h1 class="cover-title">Tadrij</h1>
    <p class="cover-sub-main">Metode Progresif Menguasai Kosakata Al-Qur’an</p>
    <p class="cover-sub">Format Mushaf 15 Baris Tanpa Kotak — Arah Baca &amp; Buka Halaman dari Kanan.</p>
    <div class="cover-ar">ذَٰلِكَ ٱلْكِتَٰبُ لَا رَيْبَ فِيهِ</div>
    <div class="cover-stats">
      <div class="stat-box"><div class="stat-val">{len(mushaf_pages)} Hal.</div><div class="stat-lbl">Halaman Mushaf 15 Baris</div></div>
      <div class="stat-box"><div class="stat-val">{total_words} Kata</div><div class="stat-lbl">Total kata di Juz {juz}</div></div>
      <div class="stat-box"><div class="stat-val">{total_new} Entri</div><div class="stat-lbl">Kata baru ({pct_new:.1f}%)</div></div>
      <div class="stat-box"><div class="stat-val">{total_repeat} Kata</div><div class="stat-lbl">Rujuk halaman ({pct_rep:.1f}%)</div></div>
    </div>
  </div>
  <div class="cover-foot">Seri Tadrij: 5 Jilid untuk Menguasai ~93,7% Kosakata Al-Qur'an</div>
</section>

<!-- Halaman 2: Pengantar & Cara Membaca (sisi kiri) -->
<section class="page page-left">
  <div>
    <h2 class="sec-title">Tentang Metode Tadrij</h2>
    <p class="intro-p">
      <strong>Tadrij</strong> adalah metode progresif untuk menguasai kosakata Al-Qur’an secara bertahap (dari kata Arab <em>tadrīj</em>: bertahap). Fokusnya adalah penguasaan <strong>lemma (kata dasar)</strong> dengan beban hafalan yang terus menurun di tiap jilid.
    </p>
    <h2 class="sec-title">Format Mushaf 15 Baris Tanpa Kotak</h2>
    <p class="intro-p">
      Setiap halaman di jilid ini mengikuti tata letak <strong>Mushaf 15 Baris</strong> dan dibuka <strong>dari kanan ke kiri</strong> seperti mushaf Al-Qur'an:
    </p>
    <div class="legend-row">
      <div class="legend-sample">
        <div class="w-ar" style="font-size:13pt;">ٱلْكِتَٰبُ</div>
        <div class="w-sub w-tr" style="font-size:7pt; max-width:none;">kitab itu</div>
        <div style="font-size:6.5pt; color:#4b5563; margin-top:1.5mm;"><strong>Hijau tebal:</strong> Kata baru<br/>(hafalkan artinya)</div>
      </div>
      <div class="legend-sample">
        <div class="w-ar" style="font-size:13pt;">ٱلْكِتَٰبُ</div>
        <div class="w-sub w-ref" style="font-size:7pt;">hal. 4</div>
        <div style="font-size:6.5pt; color:#4b5563; margin-top:1.5mm;"><strong>Abu-abu:</strong> Kata ulang<br/>(rujuk halaman pertama)</div>
      </div>
    </div>
  </div>
  <div class="page-footer"><span>Tadrij · Jilid {jilid} (Juz {juz})</span><span>hal. 2</span></div>
</section>

{''.join(page_rendered_html)}

</body>
</html>
"""


def add_pdf_r2l_direction(pdf_path: Path) -> None:
    """Append an incremental PDF update setting /ViewerPreferences << /Direction /R2L >>."""
    data = pdf_path.read_bytes()
    m_cat = re.search(rb"(\d+)\s+0\s+obj\s*<<(.*?/Type\s*/Catalog.*?)>>", data, re.S)
    m_xref = re.search(rb"startxref\s+(\d+)\s+%%EOF", data)
    if not m_cat or not m_xref:
        return
    cat_num = int(m_cat.group(1))
    cat_dict = m_cat.group(2)
    prev_xref = int(m_xref.group(1))
    m_size = re.search(rb"/Size\s+(\d+)", data[prev_xref:])
    if not m_size:
        return
    size_val = int(m_size.group(1))

    # Avoid corrupting if Chrome used XRef stream (no classic 'xref' keyword at prev_xref)
    if not data[prev_xref:].lstrip().startswith(b"xref"):
        return

    new_cat_dict = cat_dict + b" /ViewerPreferences << /Direction /R2L >>"
    obj_offset = len(data)
    obj_bytes = f"{cat_num} 0 obj\n<<".encode() + new_cat_dict + b">>\nendobj\n"
    xref_offset = obj_offset + len(obj_bytes)
    xref_bytes = (
        f"xref\n{cat_num} 1\n{obj_offset:010d} 00000 n \n"
        f"trailer\n<< /Size {size_val} /Root {cat_num} 0 R /Prev {prev_xref} >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode()
    pdf_path.write_bytes(data + b"\n" + obj_bytes + xref_bytes)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jilid", type=int, default=2)
    parser.add_argument("--juz", type=int, default=1)
    args = parser.parse_args()

    out_dir = ROOT_DIR / "docs" / "buku" / f"tadrij-jilid{args.jilid}-juz{args.juz}"
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"tadrij-jilid{args.jilid}-juz{args.juz}-b5.html"
    pdf_path = out_dir / f"tadrij-jilid{args.jilid}-juz{args.juz}-b5.pdf"

    rows = fetch_mushaf_juz(args.juz)
    html_str = build_html(args.jilid, args.juz, rows)
    html_path.write_text(html_str, encoding="utf-8")

    subprocess.run(
        [
            CHROME_BIN,
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    print(f"Generated HTML: {html_path}")
    print(f"Generated PDF : {pdf_path} ({pdf_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
