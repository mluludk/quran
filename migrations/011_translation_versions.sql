-- 011_translation_versions.sql
-- Multi-version word-by-word translations & editorial curation support

BEGIN;

ALTER TABLE annotation_sources
  ADD COLUMN IF NOT EXISTS code TEXT UNIQUE,
  ADD COLUMN IF NOT EXISTS display_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS is_editable BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS is_default BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS sort_order SMALLINT NOT NULL DEFAULT 100;

ALTER TABLE word_translations
  ADD COLUMN IF NOT EXISTS updated_by UUID REFERENCES users(id),
  ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

CREATE INDEX IF NOT EXISTS idx_word_translations_source_lang
  ON word_translations (source_id, language_code, word_id);

CREATE TABLE IF NOT EXISTS user_translation_preferences (
  user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  language_code TEXT NOT NULL DEFAULT 'id',
  active_source_code TEXT NOT NULL DEFAULT 'qurancom_v4_id',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Seed 4 Indonesian WBW translation sources
INSERT INTO annotation_sources (
  name, version, license_reference, source_url,
  code, display_name, description, is_editable, is_default, sort_order
)
VALUES
  (
    'quran-com-v4-wbw-id', 'v4',
    'Open Islamic data (verify upstream attribution)',
    'https://api.quran.com/api/v4',
    'qurancom_v4_id',
    'Quran.com API v4',
    'Terjemah per kata bawaan dari Quran.com API v4 (Bahasa Indonesia).',
    false, true, 1
  ),
  (
    'lpmq-kemenag-wbw-id', '1.0',
    'Lajnah Pentashihan Mushaf Al-Qur''an (Kemenag RI)',
    'https://quran.kemenag.go.id',
    'lpmq_id',
    'LPMQ Kemenag',
    'Terjemah per kata mengacu standar LPMQ Kementerian Agama RI.',
    false, false, 2
  ),
  (
    'qul-wbw-id', '1.0',
    'Tarteel QUL (Quranic Universal Library)',
    'https://qul.tarteel.ai',
    'qul_id',
    'QUL (Quranic Universal Library)',
    'Terjemah per kata dari dataset QUL Tarteel.',
    false, false, 3
  ),
  (
    'tadrij-editorial-id', '1.0',
    'Tadrij Internal Editorial Curation',
    '',
    'tadrij_editorial_id',
    'Tadrij Kurasi Editorial',
    'Terjemah per kata hasil kurasi editorial tim Tadrij (dapat disunting).',
    true, false, 4
  )
ON CONFLICT (name, version) DO UPDATE SET
  code = EXCLUDED.code,
  display_name = EXCLUDED.display_name,
  description = EXCLUDED.description,
  is_editable = EXCLUDED.is_editable,
  is_default = EXCLUDED.is_default,
  sort_order = EXCLUDED.sort_order;

-- Default preference for default local user
INSERT INTO user_translation_preferences (user_id, language_code, active_source_code)
VALUES ('00000000-0000-0000-0000-000000000001', 'id', 'qurancom_v4_id')
ON CONFLICT (user_id) DO NOTHING;

COMMIT;
