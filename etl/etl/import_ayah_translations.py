"""Import multi-version ayah-level translations (e.g., QuranEnc CSV/JSON).

Handles QuranEnc CSV files (which include a metadata preamble before the
`id,sura,aya,translation,footnotes` header) as well as standard CSV/JSON files,
mapping (surah_id, ayah_number) to ayahs.id and upserting into ayah_translations.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import psycopg

DEFAULT_DSN = "postgres://mushaf:mushaf_dev@127.0.0.1:55432/digital_mushaf?sslmode=disable"


@dataclass(frozen=True)
class AyahTranslationEntry:
    surah: int
    ayah: int
    translation: str
    footnotes: str = ""


def parse_quranenc_csv(path: Path) -> list[AyahTranslationEntry]:
    """Parse a QuranEnc CSV file (skipping metadata preamble before header)."""
    raw_lines = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    header_idx = None
    for idx, line in enumerate(raw_lines):
        stripped = line.strip().lower()
        if stripped.startswith("id,sura,aya,translation") or stripped.startswith("sura,aya,translation") or stripped.startswith("surah,ayah,translation"):
            header_idx = idx
            break
    if header_idx is None:
        raise ValueError(f"Could not find CSV header row (sura,aya,translation) in {path}")

    entries: list[AyahTranslationEntry] = []
    reader = csv.DictReader(io.StringIO("".join(raw_lines[header_idx:])))
    for row in reader:
        norm = {str(k).strip().lower(): (v or "") for k, v in row.items() if k is not None}
        s_raw = norm.get("sura") or norm.get("surah") or norm.get("surah_id")
        a_raw = norm.get("aya") or norm.get("ayah") or norm.get("ayah_number")
        tr = (norm.get("translation") or "").strip()
        fn = (norm.get("footnotes") or "").strip()
        if not s_raw or not a_raw or not tr:
            continue
        try:
            s, a = int(s_raw), int(a_raw)
        except ValueError:
            continue
        entries.append(AyahTranslationEntry(surah=s, ayah=a, translation=tr, footnotes=fn))
    return entries


def _chunked(seq: list[tuple[int, str, int, str, str]], size: int = 1000) -> Iterable[list[tuple[int, str, int, str, str]]]:
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def import_ayah_translations(
    source_code: str,
    input_path: Path,
    language_code: str = "id",
    database_url: str = DEFAULT_DSN,
    dry_run: bool = False,
) -> dict[str, object]:
    entries = parse_quranenc_csv(input_path)

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM annotation_sources WHERE code = %s AND scope = 'ayah'", (source_code,))
            row = cur.fetchone()
            if row is None:
                raise RuntimeError(
                    f"Ayah source code '{source_code}' not found in annotation_sources. "
                    "Run migrations/012_ayah_translations.sql first."
                )
            source_id = int(row[0])

            cur.execute("SELECT surah_id, ayah_number, id FROM ayahs")
            ayah_map: dict[tuple[int, int], int] = {
                (int(s), int(a)): int(aid) for s, a, aid in cur.fetchall()
            }

            rows: list[tuple[int, str, int, str, str]] = []
            unmatched: list[str] = []
            for e in entries:
                aid = ayah_map.get((e.surah, e.ayah))
                if aid is None:
                    unmatched.append(f"{e.surah}:{e.ayah}")
                    continue
                rows.append((aid, language_code, source_id, e.translation, e.footnotes))

            if not dry_run and rows:
                for batch in _chunked(rows):
                    cur.executemany(
                        """
                        INSERT INTO ayah_translations (ayah_id, language_code, source_id, translation, footnotes, updated_at)
                        VALUES (%s, %s, %s, %s, %s, now())
                        ON CONFLICT (ayah_id, language_code, source_id) DO UPDATE SET
                            translation = EXCLUDED.translation,
                            footnotes = EXCLUDED.footnotes,
                            updated_at = now()
                        """,
                        batch,
                    )
                conn.commit()

    return {
        "source_code": source_code,
        "language_code": language_code,
        "parsed_count": len(entries),
        "matched_count": len(rows),
        "unmatched_count": len(unmatched),
        "dry_run": dry_run,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Import QuranEnc ayah translations into ayah_translations.")
    parser.add_argument("--source", required=True, help="annotation_sources.code (e.g. ayah_kemenag_id, ayah_king_fahd_id, ayah_sabiq_id)")
    parser.add_argument("--input", required=True, type=Path, help="Path to QuranEnc CSV file")
    parser.add_argument("--lang", default="id", help="Language code (default: id)")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", DEFAULT_DSN))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    res = import_ayah_translations(
        source_code=args.source,
        input_path=args.input,
        language_code=args.lang,
        database_url=args.database_url,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
