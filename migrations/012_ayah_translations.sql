-- 012_ayah_translations.sql
-- Multi-version ayah-level translations & editorial curation

BEGIN;

ALTER TABLE annotation_sources
  ADD COLUMN IF NOT EXISTS scope TEXT NOT NULL DEFAULT 'word';

UPDATE annotation_sources
SET scope = 'word'
WHERE code IN ('qurancom_v4_id', 'lpmq_id', 'qul_id', 'tadrij_editorial_id');

CREATE TABLE IF NOT EXISTS ayah_translations (
  id BIGSERIAL PRIMARY KEY,
  ayah_id BIGINT NOT NULL REFERENCES ayahs(id) ON DELETE CASCADE,
  language_code TEXT NOT NULL DEFAULT 'id',
  source_id BIGINT NOT NULL REFERENCES annotation_sources(id),
  translation TEXT NOT NULL,
  footnotes TEXT NOT NULL DEFAULT '',
  updated_by UUID REFERENCES users(id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (ayah_id, language_code, source_id)
);

CREATE INDEX IF NOT EXISTS idx_ayah_translations_ayah_lang
  ON ayah_translations (ayah_id, language_code, source_id);

ALTER TABLE user_translation_preferences
  ADD COLUMN IF NOT EXISTS active_ayah_source_code TEXT NOT NULL DEFAULT 'ayah_kemenag_id';

INSERT INTO annotation_sources (
  name, version, license_reference, source_url,
  code, display_name, description, is_editable, is_default, sort_order, scope
)
VALUES
  (
    'quranenc-indonesian-kemenag', '1.0',
    'Kementerian Agama RI via QuranEnc',
    'https://quranenc.com/en/browse/indonesian_kemenag',
    'ayah_kemenag_id',
    'Kemenag RI (QuranEnc)',
    'Terjemahan Al-Qur''an Bahasa Indonesia Kementerian Agama RI.',
    false, true, 1, 'ayah'
  ),
  (
    'quranenc-indonesian-complex', '1.0',
    'King Fahd Complex via QuranEnc',
    'https://quranenc.com/en/browse/indonesian_complex',
    'ayah_king_fahd_id',
    'Kompleks Raja Fahd',
    'Terjemahan Al-Qur''an Bahasa Indonesia terbitan Kompleks Raja Fahd Madinah.',
    false, false, 2, 'ayah'
  ),
  (
    'quranenc-indonesian-sabiq', '1.0',
    'PT. Sabiq via QuranEnc',
    'https://quranenc.com/en/browse/indonesian_sabiq',
    'ayah_sabiq_id',
    'PT. Sabiq',
    'Terjemahan Al-Qur''an Bahasa Indonesia terbitan PT. Sabiq.',
    false, false, 3, 'ayah'
  ),
  (
    'tadrij-ayah-editorial-id', '1.0',
    'Tadrij Internal Editorial Curation',
    '',
    'ayah_tadrij_editorial_id',
    'Tadrij Kurasi Ayat',
    'Terjemah per ayat hasil kurasi/penyelarasan editorial tim Tadrij (dapat disunting).',
    true, false, 4, 'ayah'
  )
ON CONFLICT (name, version) DO UPDATE SET
  code = EXCLUDED.code,
  display_name = EXCLUDED.display_name,
  description = EXCLUDED.description,
  is_editable = EXCLUDED.is_editable,
  is_default = EXCLUDED.is_default,
  sort_order = EXCLUDED.sort_order,
  scope = EXCLUDED.scope;

COMMIT;
