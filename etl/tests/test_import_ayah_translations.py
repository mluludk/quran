from pathlib import Path

from etl.import_ayah_translations import AyahTranslationEntry, parse_quranenc_csv


def test_parse_quranenc_csv_with_preamble(tmp_path: Path) -> None:
    csv_file = tmp_path / "quranenc.csv"
    csv_file.write_text(
        '"Translation Info:\n# Language: Indonesian\n#---------------------------",,,,\n'
        'id,sura,aya,translation,footnotes\n'
        '1,1,1,"Dengan nama Allah Yang Maha Pengasih, Maha Penyayang.",""\n'
        '2,1,2,"Segala puji bagi Allah, Tuhan seluruh alam.","Catatan kaki"\n',
        encoding="utf-8",
    )
    entries = parse_quranenc_csv(csv_file)
    assert entries == [
        AyahTranslationEntry(1, 1, "Dengan nama Allah Yang Maha Pengasih, Maha Penyayang.", ""),
        AyahTranslationEntry(1, 2, "Segala puji bagi Allah, Tuhan seluruh alam.", "Catatan kaki"),
    ]
