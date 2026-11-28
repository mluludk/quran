#!/usr/bin/env python3
"""Generate an ISO B6 (125mm x 176mm) Word-by-Word Juz 30 PDF (Surah 114 -> 78).

Reads:
- docs/panduan-juz30/juz30-belakang-ke-depan.csv
And queries surah metadata from PostgreSQL (or embeds it) to produce:
- docs/panduan-juz30/juz30-belakang-ke-depan-b6.html
- docs/panduan-juz30/juz30-belakang-ke-depan-b6.pdf
"""

import csv
import html
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT_DIR / "docs" / "buku" / "panduan-juz30"
CSV_PATH = OUT_DIR / "juz30-belakang-ke-depan.csv"
HTML_PATH = OUT_DIR / "juz30-belakang-ke-depan-b5.html"
PDF_PATH = OUT_DIR / "juz30-belakang-ke-depan-b5.pdf"
CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def fetch_surah_meta() -> dict[int, dict]:
    sql = """
    SELECT json_object_agg(
      id,
      json_build_object(
        'name_transliteration', name_transliteration,
        'name_arabic', name_arabic,
        'name_translation', name_translation,
        'ayah_count', ayah_count
      )
    )
    FROM surahs
    WHERE id >= 78;
    """
    res = subprocess.run(
        ["docker", "exec", "-i", "digital_mushaf_pg", "psql", "-U", "mushaf", "-d", "digital_mushaf", "-t", "-A", "-c", sql],
        check=True,
        capture_output=True,
        text=True,
    )
    raw = json.loads(res.stdout.strip())
    return {int(k): v for k, v in raw.items()}


def load_rows() -> list[dict]:
    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        # Adapt to Indonesian Mushaf conventions & standard tanwin:
        # 1. QPC open tanwin -> standard tanwin (U+064B/C/D)
        # 2. Stacked fatha + superscript alef (U+064E U+0670) -> standalone superscript alef (U+0670)
        # 3. Uthmani khah-head sukun (U+06E1) -> round sukun (U+0652)
        r["arabic_text"] = (
            r["arabic_text"]
            .replace("\u0657", "\u064b")
            .replace("\u065e", "\u064c")
            .replace("\u0656", "\u064d")
            .replace("\u064e\u0670", "\u0670")
            .replace("\u06e1", "\u0652")
            .replace("\u0671", "\u0627")
        )
    return rows


def build_html(rows: list[dict], surah_meta: dict[int, dict]) -> str:
    total_words = len(rows)
    total_new = sum(1 for r in rows if r["status"] == "BARU")
    total_repeat = total_words - total_new

    # Top 30 lemmas in Juz 30
    lemma_counts = Counter()
    lemma_sample = {}
    for r in rows:
        key = r["lemma"] or r["arabic_text"]
        lemma_counts[key] += 1
        if key not in lemma_sample:
            lemma_sample[key] = (r["arabic_text"], r["original_translation"], r["root"] or "-")

    # Group by surah (preserving 114 -> 78 order) -> ayah
    surah_order = []
    surah_ayahs: dict[int, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    surah_stats = defaultdict(lambda: {"total": 0, "baru": 0, "ulang": 0})
    for r in rows:
        sid = int(r["surah_id"])
        aid = int(r["ayah_number"])
        if sid not in surah_ayahs:
            surah_order.append(sid)
        surah_ayahs[sid][aid].append(r)
        surah_stats[sid]["total"] += 1
        if r["status"] == "BARU":
            surah_stats[sid]["baru"] += 1
        else:
            surah_stats[sid]["ulang"] += 1

    # Build top-30 rows HTML (split into two compact tables of 15 for B6 fit)
    top30 = lemma_counts.most_common(30)
    top_tables_html = []
    for chunk_idx, chunk in enumerate([top30[:15], top30[15:]]):
        trs = []
        for i, (lem, cnt) in enumerate(chunk, start=1 + chunk_idx * 15):
            ar_ex, tr_ex, rt_ex = lemma_sample[lem]
            trs.append(
                f"<tr>"
                f"<td class='num'>{i}</td>"
                f"<td class='ar-sm'>{html.escape(lem)}</td>"
                f"<td class='ar-sm'>{html.escape(ar_ex)}</td>"
                f"<td>{html.escape(tr_ex)}</td>"
                f"<td class='num'>{cnt}×</td>"
                f"</tr>"
            )
        top_tables_html.append(
            "<table class='freq-table'>"
            "<thead><tr><th>#</th><th>Dasar</th><th>Contoh</th><th>Arti</th><th>Jml</th></tr></thead>"
            f"<tbody>{''.join(trs)}</tbody></table>"
        )

    # Build surah & ayah blocks for pagination
    blocks_html = []
    for sid in surah_order:
        meta = surah_meta[sid]
        st = surah_stats[sid]
        blocks_html.append(
            f"<div class='surah-banner block' data-surah='{sid}'>"
            f"<div class='surah-top'>"
            f"<span class='surah-num'>QS. {sid}</span>"
            f"<span class='surah-latin'>{html.escape(meta['name_transliteration'])}</span>"
            f"<span class='surah-ar'>{html.escape(meta['name_arabic'])}</span>"
            f"</div>"
            f"<div class='surah-sub'>"
            f"<em>{html.escape(meta['name_translation'])}</em> · "
            f"{meta['ayah_count']} ayat · {st['total']} kata · "
            f"<strong>{st['baru']} baru</strong> · {st['ulang']} rujukan"
            f"</div>"
            f"</div>"
        )
        for aid in sorted(surah_ayahs[sid].keys()):
            words = surah_ayahs[sid][aid]
            ayah_arabic = " ".join(w["arabic_text"] for w in words)
            cards = []
            for w in words:
                ref_code = html.escape(w["ref_code"])
                ar = html.escape(w["arabic_text"])
                if w["status"] == "BARU":
                    tr = html.escape(w["original_translation"])
                    cards.append(
                        f"<div class='wcard w-new' data-new-ref='{ref_code}'>"
                        f"<div class='w-ar'>{ar}</div>"
                        f"<div class='w-tr'>{tr}</div>"
                        f"</div>"
                    )
                else:
                    first_ref = html.escape(w["first_ref"])
                    cards.append(
                        f"<div class='wcard w-rep'>"
                        f"<div class='w-ar'>{ar}</div>"
                        f"<div class='w-ref'>→ <span data-goto='{first_ref}'>hal. 999</span></div>"
                        f"</div>"
                    )
            blocks_html.append(
                f"<div class='ayah-block block'>"
                f"<div class='ayah-head'>"
                f"<span class='ayah-badge'>Ayat {aid}</span>"
                f"<div class='ayah-full' dir='rtl'>{html.escape(ayah_arabic)}</div>"
                f"</div>"
                f"<div class='word-grid' dir='rtl'>{''.join(cards)}</div>"
                f"</div>"
            )

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<title>Panduan Terjemah Kata Juz 30 (B6)</title>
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
    line-height: 1.4;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  .ar, .w-ar, .ayah-full, .surah-ar, .ar-sm {{
    font-family: "LPMQ-Misbah", serif;
    font-feature-settings: "kern" 1, "liga" 1, "mark" 1, "mkmk" 1;
    letter-spacing: 0;
  }}
  .page {{
    width: 176mm;
    height: 249.6mm;
    padding: 11mm 10mm 11mm 10mm;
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
    padding-right: 10mm;
  }}
  .page-left {{
    padding-left: 10mm;
    padding-right: 14mm;
  }}
  .page-left .page-footer {{
    flex-direction: row-reverse;
  }}
  .page:last-child {{
    page-break-after: auto;
    break-after: auto;
  }}
  .page-body {{
    flex: 1;
    overflow: hidden;
  }}
  .page-body > .block:last-child {{
    margin-bottom: 0;
    padding-bottom: 0;
    border-bottom: none;
  }}
  .page-footer {{
    height: 5.5mm;
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    font-size: 7pt;
    color: #6b7280;
    border-top: 0.4pt solid #e5e7eb;
    padding-top: 1.5mm;
    margin-top: 2mm;
  }}

  /* Cover */
  .cover {{
    justify-content: space-between;
    background: linear-gradient(160deg, #fdfbf7 0%, #f5efe2 100%);
    border: 1.5pt solid #d6c7a9;
  }}
  .cover-tag {{
    display: inline-block;
    font-size: 7.5pt;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #92400e;
    font-weight: 700;
    border-bottom: 1pt solid #d97706;
    padding-bottom: 1.5mm;
    margin-bottom: 6mm;
  }}
  .cover-title {{
    font-size: 19pt;
    line-height: 1.2;
    font-weight: 800;
    color: #111827;
    margin: 0 0 3mm 0;
  }}
  .cover-sub {{
    font-size: 9.5pt;
    line-height: 1.45;
    color: #4b5563;
    margin: 0 0 8mm 0;
  }}
  .cover-ar {{
    font-family: "LPMQ-Misbah", serif;
    font-size: 20pt;
    color: #065f46;
    text-align: center;
    margin: 6mm 0;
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
    font-size: 12pt;
    font-weight: 800;
    color: #065f46;
  }}
  .stat-lbl {{
    font-size: 7pt;
    color: #6b7280;
  }}
  .cover-foot {{
    font-size: 7.5pt;
    color: #6b7280;
    text-align: center;
  }}

  /* Intro & Bab 0 */
  h2.sec-title {{
    font-size: 10.5pt;
    color: #065f46;
    margin: 0 0 2mm 0;
    border-bottom: 0.8pt solid #065f46;
    padding-bottom: 1mm;
  }}
  .guide-box {{
    background: #f9fafb;
    border: 0.5pt solid #d1d5db;
    border-radius: 1.8mm;
    padding: 2.5mm 3mm;
    margin-bottom: 3mm;
    font-size: 7.6pt;
  }}
  .guide-box ul {{
    margin: 1.5mm 0 0 0;
    padding-left: 4mm;
  }}
  .guide-box li {{
    margin-bottom: 1mm;
  }}
  .freq-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 7.4pt;
    margin-top: 1.5mm;
  }}
  .freq-table th, .freq-table td {{
    border: 0.4pt solid #e5e7eb;
    padding: 1.1mm 1.5mm;
    text-align: left;
  }}
  .freq-table th {{
    background: #f3f4f6;
    font-weight: 700;
    color: #374151;
  }}
  .freq-table td.num {{
    text-align: center;
    color: #6b7280;
    width: 7mm;
  }}
  .freq-table td.ar-sm {{
    font-size: 10pt;
    text-align: right;
    direction: rtl;
  }}

  /* Surah Banner */
  .surah-banner {{
    background: #ecfdf5;
    border: 0.7pt solid #a7f3d0;
    border-left: 2.5pt solid #059669;
    border-radius: 1.5mm;
    padding: 2mm 2.8mm;
    margin: 0 0 2.5mm 0;
  }}
  .surah-top {{
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 2mm;
  }}
  .surah-num {{
    font-size: 7.5pt;
    font-weight: 700;
    color: #047857;
  }}
  .surah-latin {{
    font-size: 10pt;
    font-weight: 800;
    color: #064e3b;
    flex: 1;
  }}
  .surah-ar {{
    font-size: 12pt;
    color: #064e3b;
  }}
  .surah-sub {{
    font-size: 7pt;
    color: #374151;
    margin-top: 0.6mm;
  }}

  /* Ayah & Word Cards */
  .ayah-block {{
    margin-bottom: 1.8mm;
    border-bottom: 0.4pt dashed #e5e7eb;
    padding-bottom: 1.4mm;
  }}
  .ayah-head {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 2mm;
    background: #fafafa;
    border-radius: 1.2mm;
    padding: 0.9mm 1.8mm;
    margin-bottom: 1.1mm;
  }}
  .ayah-badge {{
    font-size: 6.8pt;
    font-weight: 700;
    color: #047857;
    background: #d1fae5;
    padding: 0.5mm 1.5mm;
    border-radius: 1mm;
    white-space: nowrap;
    margin-top: 0.6mm;
  }}
  .ayah-full {{
    font-size: 12.2pt;
    line-height: 1.6;
    color: #111827;
    text-align: right;
    flex: 1;
  }}
  .word-grid {{
    display: flex;
    flex-wrap: wrap;
    gap: 1.1mm;
    align-items: stretch;
  }}
  .wcard {{
    border-radius: 1.2mm;
    padding: 1.1mm 1.5mm;
    min-width: 13.5mm;
    max-width: 34mm;
    text-align: center;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }}
  .w-new {{
    background: #fffbeb;
    border: 0.6pt solid #f59e0b;
  }}
  .w-rep {{
    background: #f9fafb;
    border: 0.4pt solid #e5e7eb;
  }}
  .w-ar {{
    font-size: 11pt;
    line-height: 1.45;
    color: #111827;
  }}
  .w-tr {{
    font-size: 7pt;
    font-weight: 700;
    color: #1f2937;
    line-height: 1.2;
    margin-top: 2mm;
  }}
  .w-ref {{
    font-size: 6.4pt;
    color: #6b7280;
    line-height: 1.2;
    margin-top: 2mm;
    white-space: nowrap;
  }}
</style>
</head>
<body>

<!-- Halaman 1: Cover -->
<section class="page page-right cover">
  <div>
    <div class="cover-tag">Jilid 1 · Juz 30 (An-Nas → An-Naba') · B5</div>
    <h1 class="cover-title" style="font-size:26pt; margin-bottom:2mm;">Tadrij</h1>
    <p class="cover-sub" style="font-size:10.5pt; font-weight:600; color:#065f46; margin-bottom:3mm;">Metode Progresif Menguasai Kosakata Al-Qur’an</p>
    <p class="cover-sub" style="font-size:8.5pt; margin-bottom:6mm;">Hafal Sekali, Rujuk Berkali-kali — Kata baru ditulis penuh, kata berulang dirujuk ke halaman.</p>
    <div class="cover-ar">جُزْءُ عَمَّ يَتَسَاءَلُونَ</div>
    <div class="cover-stats">
      <div class="stat-box"><div class="stat-val">{len(surah_order)} Surah</div><div class="stat-lbl">Urutan 114 → 78</div></div>
      <div class="stat-box"><div class="stat-val">{total_words} Kata</div><div class="stat-lbl">Total teks Juz 30</div></div>
      <div class="stat-box"><div class="stat-val">{total_new} Entri</div><div class="stat-lbl">Kata baru ditulis penuh (36,6%)</div></div>
      <div class="stat-box"><div class="stat-val">{total_repeat} Kata</div><div class="stat-lbl">Dirujuk ke halaman (63,4%)</div></div>
    </div>
  </div>
  <div class="cover-foot">Seri Tadrij: 5 Jilid untuk Menguasai ~93,7% Kosakata Al-Qur'an</div>
</section>

<!-- Halaman 2: Tentang Metode Tadrij + Cara Pakai -->
<section class="page page-left">
  <div class="page-body">
    <h2 class="sec-title">Tentang Metode Tadrij</h2>
    <p style="margin:0 0 2mm 0; font-size:7.6pt; line-height:1.4;">
      <strong>Tadrij</strong> adalah metode progresif untuk menguasai kosakata Al-Qur'an secara bertahap dan sistematis (dari kata Arab <em>tadrīj</em> yang berarti “bertahap”). Berbeda dengan pendekatan biasa, Tadrij berfokus pada penguasaan <strong>lemma (kata dasar)</strong> paling sering muncul. Dengan mempelajari lima juz secara berjenjang, pembaca dapat menguasai lebih dari 93% kemunculan kata dalam seluruh mushaf.
    </p>
    <p style="margin:0 0 2.5mm 0; font-size:7.6pt; line-height:1.4;">
      Setiap kata dasar yang pertama kali muncul ditulis lengkap beserta artinya. Ketika kata yang sama muncul kembali, cukup diberikan rujukan halaman. Sistem ini melatih daya ingat aktif sekaligus mengurangi pengulangan yang tidak perlu.
    </p>
    <h2 class="sec-title">Alur 5 Jilid Metode Tadrij</h2>
    <table class="freq-table" style="margin-bottom:2.8mm;">
      <thead><tr><th>Jilid</th><th>Fokus</th><th>Cakupan Kumulatif</th></tr></thead>
      <tbody>
        <tr><td><strong>Jilid 1</strong></td><td>Juz 30 (An-Nas → An-Naba')</td><td>81,2% mushaf</td></tr>
        <tr><td>Jilid 2</td><td>Juz 1 (Al-Fatihah &amp; Al-Baqarah)</td><td>88,5% mushaf</td></tr>
        <tr><td>Jilid 3</td><td>Juz 2 (Lanjutan Al-Baqarah)</td><td>90,7% mushaf</td></tr>
        <tr><td>Jilid 4</td><td>Juz 26 (Al-Ahqaf – Qaf)</td><td>92,6% mushaf</td></tr>
        <tr><td>Jilid 5</td><td>Juz 25 (Fussilat – Al-Jatsiyah)</td><td><strong>93,7% mushaf</strong></td></tr>
      </tbody>
    </table>
    <h2 class="sec-title">Cara Menggunakan Buku Ini</h2>
    <div class="guide-box" style="margin-bottom:0;">
      <ul>
        <li><strong>Kotak Kuning (Kata Baru):</strong> Arti kata ditulis penuh. Hafalkan maknanya.</li>
        <li><strong>Kotak Abu-abu (<code>→ hal. X</code>):</strong> Kata sudah muncul di halaman <code>X</code>. Ingat dulu artinya; buka halaman rujukan jika lupa.</li>
      </ul>
    </div>
  </div>
  <div class="page-footer"><span>Metode Tadrij · Jilid 1 (Juz 30)</span><span>hal. 2</span></div>
</section>

<!-- Halaman 3: Bab 0 Bagian 1 -->
<section class="page page-right">
  <div class="page-body">
    <h2 class="sec-title">Bab 0: Kata Paling Sering di Juz 30 (1–15)</h2>
    {top_tables_html[0]}
  </div>
  <div class="page-footer"><span>Metode Tadrij · Jilid 1 (Juz 30)</span><span>hal. 3</span></div>
</section>

<!-- Halaman 4: Bab 0 Bagian 2 -->
<section class="page page-left">
  <div class="page-body">
    <h2 class="sec-title">Bab 0: Kata Paling Sering di Juz 30 (16–30)</h2>
    {top_tables_html[1]}
  </div>
  <div class="page-footer"><span>Metode Tadrij · Jilid 1 (Juz 30)</span><span>hal. 4</span></div>
</section>

<!-- Staging container for dynamic B6 pagination -->
<div id="staging">
  {''.join(blocks_html)}
</div>

<script>
(function() {{
  const staging = document.getElementById('staging');
  const blocks = Array.from(staging.children);
  staging.remove();

  // Measure available content height inside a B6 page (.page-body)
  function createPage(pageNum) {{
    const sec = document.createElement('section');
    sec.className = 'page ' + (pageNum % 2 === 1 ? 'page-right' : 'page-left');
    const body = document.createElement('div');
    body.className = 'page-body';
    const foot = document.createElement('div');
    foot.className = 'page-footer';
    foot.innerHTML = '<span>Metode Tadrij · Jilid 1 (Juz 30)</span><span>hal. ' + pageNum + '</span>';
    sec.appendChild(body);
    sec.appendChild(foot);
    document.body.appendChild(sec);
    return {{ sec, body }};
  }}

  let pageNum = 5; // Cover=1, Tentang Tadrij=2, Bab0(1)=3, Bab0(2)=4
  let current = createPage(pageNum);
  const maxBodyHeight = current.body.clientHeight;

  for (let i = 0; i < blocks.length; i++) {{
    const blk = blocks[i];
    current.body.appendChild(blk);

    // Avoid orphan surah banner at bottom if next block doesn't fit with it
    const isBanner = blk.classList.contains('surah-banner');
    let overflow = current.body.scrollHeight > maxBodyHeight;

    if (!overflow && isBanner && i + 1 < blocks.length) {{
      const nextBlk = blocks[i + 1];
      // Check whether banner + at least the head + 1st word card of next ayah fits
      const head = nextBlk.querySelector('.ayah-head');
      const firstCard = nextBlk.querySelector('.wcard');
      const probe = document.createElement('div');
      probe.className = 'ayah-block block';
      if (head) probe.appendChild(head.cloneNode(true));
      if (firstCard) {{
        const g = document.createElement('div');
        g.className = 'word-grid';
        g.setAttribute('dir', 'rtl');
        g.appendChild(firstCard.cloneNode(true));
        probe.appendChild(g);
      }}
      current.body.appendChild(probe);
      const twoOverflow = current.body.scrollHeight > maxBodyHeight;
      current.body.removeChild(probe);
      if (twoOverflow && current.body.children.length > 1) {{
        overflow = true;
      }}
    }}

    if (overflow && current.body.children.length > 1) {{
      if (blk.classList.contains('ayah-block')) {{
        const grid = blk.querySelector('.word-grid');
        const cards = Array.from(grid.children);
        const overflowCards = [];

        // Remove cards from the end until this ayah-block fits, or none left
        while (cards.length > 0 && current.body.scrollHeight > maxBodyHeight) {{
          const lastCard = cards.pop();
          grid.removeChild(lastCard);
          overflowCards.unshift(lastCard);
        }}

        if (cards.length > 0 && current.body.scrollHeight <= maxBodyHeight) {{
          // Part 1 fits on current page! Put remaining cards on next page(s)
          const badgeText = blk.querySelector('.ayah-badge') ? blk.querySelector('.ayah-badge').textContent : '';
          const contBlk = document.createElement('div');
          contBlk.className = 'ayah-block block';
          contBlk.innerHTML = `<div class="ayah-head" style="padding:0.8mm 2mm;"><span class="ayah-badge">${{badgeText}} (lanj.)</span></div><div class="word-grid" dir="rtl"></div>`;
          const contGrid = contBlk.querySelector('.word-grid');
          overflowCards.forEach((c) => contGrid.appendChild(c));
          // Insert contBlk right after i so the loop processes (and splits if needed) it next
          blocks.splice(i + 1, 0, contBlk);
          continue;
        }} else {{
          // Restore all cards and move whole block to next page
          overflowCards.forEach((c) => grid.appendChild(c));
        }}
      }}

      current.body.removeChild(blk);
      pageNum++;
      current = createPage(pageNum);
      current.body.appendChild(blk);
    }}
  }}

  // Map every [data-new-ref] to its actual printed page number
  const refToPage = {{}};
  const pages = document.querySelectorAll('section.page');
  pages.forEach((pg, idx) => {{
    const actualPage = idx + 1;
    pg.querySelectorAll('[data-new-ref]').forEach((el) => {{
      refToPage[el.getAttribute('data-new-ref')] = actualPage;
    }});
  }});

  // Replace every [data-goto] with actual "hal. X"
  document.querySelectorAll('[data-goto]').forEach((el) => {{
    const ref = el.getAttribute('data-goto');
    if (refToPage[ref]) {{
      el.textContent = 'hal. ' + refToPage[ref];
    }}
  }});
}})();
</script>
</body>
</html>
"""


def main() -> None:
    rows = load_rows()
    surah_meta = fetch_surah_meta()
    html_str = build_html(rows, surah_meta)
    HTML_PATH.write_text(html_str, encoding="utf-8")

    cmd = [
        CHROME_BIN,
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={PDF_PATH}",
        HTML_PATH.as_uri(),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    size_kb = PDF_PATH.stat().st_size / 1024.0
    print(f"Generated HTML: {HTML_PATH}")
    print(f"Generated PDF : {PDF_PATH} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
