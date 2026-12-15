from pathlib import Path

from etl.import_wbw_translations import WbwEntry, parse_wbw_file


def test_parse_csv_with_columns(tmp_path: Path) -> None:
    csv_file = tmp_path / "lpmq.csv"
    csv_file.write_text(
        "surah,ayah,word,translation\n"
        "1,1,1,Dengan nama\n"
        "1,1,2,Allah\n",
        encoding="utf-8",
    )
    entries = parse_wbw_file(csv_file)
    assert entries == [
        WbwEntry(1, 1, 1, "Dengan nama"),
        WbwEntry(1, 1, 2, "Allah"),
    ]


def test_parse_qul_dict_json(tmp_path: Path) -> None:
    json_file = tmp_path / "qul.json"
    json_file.write_text(
        '{"1:1:1": {"text": "بِسْمِ", "translation": "Dengan nama"}, "1:1:2": "Allah"}',
        encoding="utf-8",
    )
    entries = parse_wbw_file(json_file)
    assert entries == [
        WbwEntry(1, 1, 1, "Dengan nama"),
        WbwEntry(1, 1, 2, "Allah"),
    ]


def test_parse_jsonl_with_location(tmp_path: Path) -> None:
    jsonl_file = tmp_path / "lpmq.jsonl"
    jsonl_file.write_text(
        '{"location": "1:1:3", "terjemah": "Yang Maha Pengasih"}\n'
        '{"location": "1:1:4", "terjemah": "Yang Maha Penyayang"}\n',
        encoding="utf-8",
    )
    entries = parse_wbw_file(jsonl_file)
    assert entries == [
        WbwEntry(1, 1, 3, "Yang Maha Pengasih"),
        WbwEntry(1, 1, 4, "Yang Maha Penyayang"),
    ]
