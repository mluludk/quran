"""Import multi-version word-by-word translations (LPMQ, QUL, Tadrij Editorial).

Supports CSV/TSV, JSON (list of records or QUL-style {"1:1:1": ...} dict),
and JSONL files, mapping (surah, ayah, word_number) to quran_words.id and
upserting into word_translations for the specified annotation_sources.code.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import psycopg

DEFAULT_DSN = "postgres://mushaf:mushaf_dev@127.0.0.1:55432/digital_mushaf?sslmode=disable"

_SURAH_KEYS = ("surah_id", "surah", "sura", "chapter_id")
_AYAH_KEYS = ("ayah_number", "ayah", "aya", "verse_number")
_WORD_KEYS = ("word_number", "word", "word_pos", "position")
_LOC_KEYS = ("location", "word_key", "key", "verse_word_key")
_TEXT_KEYS = ("translation", "text", "meaning", "terjemah", "translation_id", "id")


@dataclass(frozen=True)
class WbwEntry:
    surah: int
    ayah: int
    word: int
    translation: str


def _first_present(row: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def _parse_location(raw: str) -> tuple[int, int, int] | None:
    parts = str(raw).strip().split(":")
    if len(parts) != 3:
        return None
    try:
        s, a, w = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if s <= 0 or a <= 0 or w <= 0:
        return None
    return s, a, w


def _extract_entry(row: dict) -> WbwEntry | None:
    loc_raw = _first_present(row, _LOC_KEYS)
    coords: tuple[int, int, int] | None = None
    if loc_raw is not None:
        coords = _parse_location(str(loc_raw))
    else:
        s_raw = _first_present(row, _SURAH_KEYS)
        a_raw = _first_present(row, _AYAH_KEYS)
        w_raw = _first_present(row, _WORD_KEYS)
        if s_raw is not None and a_raw is not None and w_raw is not None:
            try:
                coords = (int(s_raw), int(a_raw), int(w_raw))
            except ValueError:
                coords = None

    if coords is None:
        return None

    tr_raw = _first_present(row, _TEXT_KEYS)
    if tr_raw is None:
        return None
    tr = str(tr_raw).strip()
    if not tr:
        return None

    return WbwEntry(surah=coords[0], ayah=coords[1], word=coords[2], translation=tr)


def parse_wbw_file(path: Path) -> list[WbwEntry]:
    """Parse a CSV, TSV, JSON, or JSONL file into normalized WbwEntry items."""
    suffix = path.suffix.lower()
    entries: list[WbwEntry] = []

    if suffix in (".csv", ".tsv"):
        delimiter = "\t" if suffix == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delimiter)
            for row in reader:
                norm_row = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
                entry = _extract_entry(norm_row)
                if entry is not None:
                    entries.append(entry)
        return entries

    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            # Support QUL dict format: {"1:1:1": "Dengan nama"} or {"1:1:1": {"translation": "..."}}
            for k, val in payload.items():
                coords = _parse_location(k)
                if coords is None:
                    continue
                if isinstance(val, str):
                    tr = val.strip()
                elif isinstance(val, dict):
                    norm_val = {str(dk).strip().lower(): dv for dk, dv in val.items()}
                    raw_tr = _first_present(norm_val, _TEXT_KEYS)
                    tr = str(raw_tr).strip() if raw_tr is not None else ""
                else:
                    tr = ""
                if tr:
                    entries.append(WbwEntry(coords[0], coords[1], coords[2], tr))
            return entries
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict):
                    norm_row = {str(k).strip().lower(): v for k, v in item.items()}
                    entry = _extract_entry(norm_row)
                    if entry is not None:
                        entries.append(entry)
            return entries
        raise ValueError(f"Unsupported JSON root type in {path}: {type(payload).__name__}")

    if suffix == ".jsonl":
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                if isinstance(item, dict):
                    norm_row = {str(k).strip().lower(): v for k, v in item.items()}
                    entry = _extract_entry(norm_row)
                    if entry is not None:
                        entries.append(entry)
        return entries

    raise ValueError(f"Unsupported file extension '{suffix}'. Use .csv, .tsv, .json, or .jsonl.")


def _chunked(seq: list[tuple[int, str, str, int]], size: int = 2000) -> Iterable[list[tuple[int, str, str, int]]]:
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def import_translations(
    source_code: str,
    input_path: Path,
    language_code: str = "id",
    database_url: str = DEFAULT_DSN,
    dry_run: bool = False,
) -> dict[str, object]:
    entries = parse_wbw_file(input_path)

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM annotation_sources WHERE code = %s", (source_code,))
            row = cur.fetchone()
            if row is None:
                raise RuntimeError(
                    f"Source code '{source_code}' not found in annotation_sources. "
                    "Run migrations/011_translation_versions.sql first."
                )
            source_id = int(row[0])

            cur.execute(
                """
                SELECT a.surah_id, a.ayah_number, w.word_number, w.id
                FROM quran_words w
                JOIN ayahs a ON a.id = w.ayah_id
                """
            )
            word_map: dict[tuple[int, int, int], int] = {
                (int(s), int(a), int(w)): int(wid) for s, a, w, wid in cur.fetchall()
            }

            matched_rows: list[tuple[int, str, str, int]] = []
            unmatched_keys: list[str] = []
            for e in entries:
                wid = word_map.get((e.surah, e.ayah, e.word))
                if wid is None:
                    unmatched_keys.append(f"{e.surah}:{e.ayah}:{e.word}")
                    continue
                matched_rows.append((wid, language_code, e.translation, source_id))

            if not dry_run and matched_rows:
                for batch in _chunked(matched_rows):
                    cur.executemany(
                        """
                        INSERT INTO word_translations (word_id, language_code, translation, source_id, updated_at)
                        VALUES (%s, %s, %s, %s, now())
                        ON CONFLICT (word_id, language_code, source_id) DO UPDATE SET
                            translation = EXCLUDED.translation,
                            updated_at = now()
                        """,
                        batch,
                    )
                conn.commit()

    return {
        "source_code": source_code,
        "language_code": language_code,
        "parsed_count": len(entries),
        "matched_count": len(matched_rows),
        "unmatched_count": len(unmatched_keys),
        "unmatched_samples": unmatched_keys[:5],
        "dry_run": dry_run,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import word-by-word translations into word_translations for a given source code."
    )
    parser.add_argument(
        "--source",
        required=True,
        help="annotation_sources.code target (e.g. lpmq_id, qul_id, tadrij_editorial_id)",
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Path to .csv, .tsv, .json, or .jsonl translation dataset",
    )
    parser.add_argument("--lang", default="id", help="Language code (default: id)")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", DEFAULT_DSN),
        help="PostgreSQL connection string",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and validate mappings without writing to PostgreSQL",
    )
    args = parser.parse_args()

    result = import_translations(
        source_code=args.source,
        input_path=args.input,
        language_code=args.lang,
        database_url=args.database_url,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
