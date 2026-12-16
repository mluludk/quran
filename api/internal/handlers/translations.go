package handlers

import (
	"strings"

	"github.com/gofiber/fiber/v2"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	DefaultTranslationSourceCode     = "qurancom_v4_id"
	DefaultAyahTranslationSourceCode = "ayah_kemenag_id"
)

type TranslationHandler struct {
	Pool *pgxpool.Pool
}

// ResolveActiveSourceCode returns the requested ?source= override if valid,
// or the current user's saved active_source_code, falling back to DefaultTranslationSourceCode.
func ResolveActiveSourceCode(c *fiber.Ctx, pool *pgxpool.Pool) string {
	if q := strings.TrimSpace(c.Query("source")); q != "" {
		return q
	}
	if q := strings.TrimSpace(c.Query("translation_source")); q != "" {
		return q
	}
	userID := CurrentUserID(c)
	var code string
	err := pool.QueryRow(c.Context(), `
		SELECT active_source_code
		FROM user_translation_preferences
		WHERE user_id = $1
	`, userID).Scan(&code)
	if err == nil && strings.TrimSpace(code) != "" {
		return code
	}
	return DefaultTranslationSourceCode
}

// ListSources handles GET /api/v1/translations/sources
func (h *TranslationHandler) ListSources(c *fiber.Ctx) error {
	c.Set("Cache-Control", "no-store")
	activeCode := ResolveActiveSourceCode(c, h.Pool)

	rows, err := h.Pool.Query(c.Context(), `
		SELECT COALESCE(s.code, s.name) AS code,
		       CASE WHEN s.display_name <> '' THEN s.display_name ELSE s.name END AS display_name,
		       COALESCE(s.description, '') AS description,
		       COALESCE(s.version, '') AS version,
		       COALESCE(s.license_reference, '') AS license_reference,
		       COALESCE(s.source_url, '') AS source_url,
		       s.is_editable,
		       s.is_default,
		       s.sort_order,
		       (SELECT COUNT(*) FROM word_translations wt WHERE wt.source_id = s.id AND wt.language_code = 'id') AS word_count
		FROM annotation_sources s
		WHERE s.code IS NOT NULL AND s.scope = 'word'
		ORDER BY s.sort_order ASC, s.id ASC
	`)
	if err != nil {
		return err
	}
	defer rows.Close()

	var sources []fiber.Map
	for rows.Next() {
		var code, displayName, desc, version, lic, srcURL string
		var isEditable, isDefault bool
		var sortOrder int16
		var wordCount int64
		if err := rows.Scan(&code, &displayName, &desc, &version, &lic, &srcURL, &isEditable, &isDefault, &sortOrder, &wordCount); err != nil {
			return err
		}
		sources = append(sources, fiber.Map{
			"code":              code,
			"display_name":      displayName,
			"description":       desc,
			"version":           version,
			"license_reference": lic,
			"source_url":        srcURL,
			"is_editable":       isEditable,
			"is_default":        isDefault,
			"sort_order":        sortOrder,
			"word_count":        wordCount,
			"is_active":         code == activeCode,
		})
	}

	return c.JSON(fiber.Map{
		"active_source_code": activeCode,
		"sources":            sources,
	})
}

// SetActiveSource handles PUT /api/v1/translations/active
func (h *TranslationHandler) SetActiveSource(c *fiber.Ctx) error {
	var body struct {
		SourceCode       string `json:"source_code"`
		ActiveSourceCode string `json:"active_source_code"`
	}
	if err := c.BodyParser(&body); err != nil {
		return fiber.NewError(fiber.StatusBadRequest, "invalid json body")
	}
	code := strings.TrimSpace(body.SourceCode)
	if code == "" {
		code = strings.TrimSpace(body.ActiveSourceCode)
	}
	if code == "" {
		return fiber.NewError(fiber.StatusBadRequest, "source_code is required")
	}

	var displayName string
	var isEditable bool
	err := h.Pool.QueryRow(c.Context(), `
		SELECT CASE WHEN display_name <> '' THEN display_name ELSE name END, is_editable
		FROM annotation_sources
		WHERE code = $1
	`, code).Scan(&displayName, &isEditable)
	if err == pgx.ErrNoRows {
		return fiber.NewError(fiber.StatusNotFound, "translation source not found")
	}
	if err != nil {
		return err
	}

	userID := CurrentUserID(c)
	_, err = h.Pool.Exec(c.Context(), `
		INSERT INTO user_translation_preferences (user_id, language_code, active_source_code, updated_at)
		VALUES ($1, 'id', $2, now())
		ON CONFLICT (user_id) DO UPDATE SET
			active_source_code = EXCLUDED.active_source_code,
			updated_at = now()
	`, userID, code)
	if err != nil {
		return err
	}

	return c.JSON(fiber.Map{
		"active_source_code": code,
		"display_name":       displayName,
		"is_editable":        isEditable,
	})
}

// UpdateWordTranslation handles PUT /api/v1/words/:id/translation
func (h *TranslationHandler) UpdateWordTranslation(c *fiber.Ctx) error {
	wordID, err := parsePositiveInt(c.Params("id"), "word id")
	if err != nil {
		return err
	}

	var body struct {
		Translation  string `json:"translation"`
		SourceCode   string `json:"source_code"`
		LanguageCode string `json:"language_code"`
	}
	if err := c.BodyParser(&body); err != nil {
		return fiber.NewError(fiber.StatusBadRequest, "invalid json body")
	}

	translation := strings.TrimSpace(body.Translation)
	if translation == "" {
		return fiber.NewError(fiber.StatusBadRequest, "translation is required")
	}

	sourceCode := strings.TrimSpace(body.SourceCode)
	if sourceCode == "" {
		sourceCode = "tadrij_editorial_id"
	}
	langCode := strings.TrimSpace(body.LanguageCode)
	if langCode == "" {
		langCode = "id"
	}

	var exists bool
	if err := h.Pool.QueryRow(c.Context(), `SELECT EXISTS(SELECT 1 FROM quran_words WHERE id = $1)`, wordID).Scan(&exists); err != nil {
		return err
	}
	if !exists {
		return fiber.NewError(fiber.StatusNotFound, "word not found")
	}

	var sourceID int64
	var isEditable bool
	var displayName string
	err = h.Pool.QueryRow(c.Context(), `
		SELECT id, is_editable, CASE WHEN display_name <> '' THEN display_name ELSE name END
		FROM annotation_sources
		WHERE code = $1
	`, sourceCode).Scan(&sourceID, &isEditable, &displayName)
	if err == pgx.ErrNoRows {
		return fiber.NewError(fiber.StatusNotFound, "translation source not found")
	}
	if err != nil {
		return err
	}
	if !isEditable {
		return fiber.NewError(fiber.StatusForbidden, "translation source is read-only; use tadrij_editorial_id for editorial edits")
	}

	userID := CurrentUserID(c)
	_, err = h.Pool.Exec(c.Context(), `
		INSERT INTO word_translations (word_id, language_code, translation, source_id, updated_by, updated_at)
		VALUES ($1, $2, $3, $4, $5, now())
		ON CONFLICT (word_id, language_code, source_id) DO UPDATE SET
			translation = EXCLUDED.translation,
			updated_by = EXCLUDED.updated_by,
			updated_at = now()
	`, wordID, langCode, translation, sourceID, userID)
	if err != nil {
		return err
	}

	return c.JSON(fiber.Map{
		"word_id":       wordID,
		"language_code": langCode,
		"source_code":   sourceCode,
		"display_name":  displayName,
		"translation":   translation,
	})
}

// ResolveActiveAyahSourceCode returns ?ayah_source= if provided,
// or the current user's saved active_ayah_source_code, falling back to DefaultAyahTranslationSourceCode.
func ResolveActiveAyahSourceCode(c *fiber.Ctx, pool *pgxpool.Pool) string {
	if q := strings.TrimSpace(c.Query("ayah_source")); q != "" {
		return q
	}
	userID := CurrentUserID(c)
	var code string
	err := pool.QueryRow(c.Context(), `
		SELECT active_ayah_source_code
		FROM user_translation_preferences
		WHERE user_id = $1
	`, userID).Scan(&code)
	if err == nil && strings.TrimSpace(code) != "" {
		return code
	}
	return DefaultAyahTranslationSourceCode
}

// ListAyahSources handles GET /api/v1/ayah-translations/sources
func (h *TranslationHandler) ListAyahSources(c *fiber.Ctx) error {
	c.Set("Cache-Control", "no-store")
	activeCode := ResolveActiveAyahSourceCode(c, h.Pool)

	rows, err := h.Pool.Query(c.Context(), `
		SELECT COALESCE(s.code, s.name) AS code,
		       CASE WHEN s.display_name <> '' THEN s.display_name ELSE s.name END AS display_name,
		       COALESCE(s.description, '') AS description,
		       COALESCE(s.version, '') AS version,
		       COALESCE(s.license_reference, '') AS license_reference,
		       COALESCE(s.source_url, '') AS source_url,
		       s.is_editable,
		       s.is_default,
		       s.sort_order,
		       (SELECT COUNT(*) FROM ayah_translations at2 WHERE at2.source_id = s.id AND at2.language_code = 'id') AS ayah_count
		FROM annotation_sources s
		WHERE s.code IS NOT NULL AND s.scope = 'ayah'
		ORDER BY s.sort_order ASC, s.id ASC
	`)
	if err != nil {
		return err
	}
	defer rows.Close()

	var sources []fiber.Map
	for rows.Next() {
		var code, displayName, desc, version, lic, srcURL string
		var isEditable, isDefault bool
		var sortOrder int16
		var ayahCount int64
		if err := rows.Scan(&code, &displayName, &desc, &version, &lic, &srcURL, &isEditable, &isDefault, &sortOrder, &ayahCount); err != nil {
			return err
		}
		sources = append(sources, fiber.Map{
			"code":              code,
			"display_name":      displayName,
			"description":       desc,
			"version":           version,
			"license_reference": lic,
			"source_url":        srcURL,
			"is_editable":       isEditable,
			"is_default":        isDefault,
			"sort_order":        sortOrder,
			"ayah_count":        ayahCount,
			"is_active":         code == activeCode,
		})
	}

	return c.JSON(fiber.Map{
		"active_ayah_source_code": activeCode,
		"sources":                 sources,
	})
}

// SetActiveAyahSource handles PUT /api/v1/ayah-translations/active
func (h *TranslationHandler) SetActiveAyahSource(c *fiber.Ctx) error {
	var body struct {
		SourceCode           string `json:"source_code"`
		ActiveAyahSourceCode string `json:"active_ayah_source_code"`
	}
	if err := c.BodyParser(&body); err != nil {
		return fiber.NewError(fiber.StatusBadRequest, "invalid json body")
	}
	code := strings.TrimSpace(body.SourceCode)
	if code == "" {
		code = strings.TrimSpace(body.ActiveAyahSourceCode)
	}
	if code == "" {
		return fiber.NewError(fiber.StatusBadRequest, "source_code is required")
	}

	var displayName string
	var isEditable bool
	err := h.Pool.QueryRow(c.Context(), `
		SELECT CASE WHEN display_name <> '' THEN display_name ELSE name END, is_editable
		FROM annotation_sources
		WHERE code = $1 AND scope = 'ayah'
	`, code).Scan(&displayName, &isEditable)
	if err == pgx.ErrNoRows {
		return fiber.NewError(fiber.StatusNotFound, "ayah translation source not found")
	}
	if err != nil {
		return err
	}

	userID := CurrentUserID(c)
	_, err = h.Pool.Exec(c.Context(), `
		INSERT INTO user_translation_preferences (user_id, language_code, active_ayah_source_code, updated_at)
		VALUES ($1, 'id', $2, now())
		ON CONFLICT (user_id) DO UPDATE SET
			active_ayah_source_code = EXCLUDED.active_ayah_source_code,
			updated_at = now()
	`, userID, code)
	if err != nil {
		return err
	}

	return c.JSON(fiber.Map{
		"active_ayah_source_code": code,
		"display_name":            displayName,
		"is_editable":             isEditable,
	})
}

// GetAyahTranslations handles GET /api/v1/ayahs/:surah/:ayah/translations
func (h *TranslationHandler) GetAyahTranslations(c *fiber.Ctx) error {
	c.Set("Cache-Control", "no-store")
	surahID, err := parsePositiveInt(c.Params("surah"), "surah")
	if err != nil {
		return err
	}
	ayahNum, err := parsePositiveInt(c.Params("ayah"), "ayah")
	if err != nil {
		return err
	}

	var ayahID int64
	err = h.Pool.QueryRow(c.Context(), `SELECT id FROM ayahs WHERE surah_id = $1 AND ayah_number = $2`, surahID, ayahNum).Scan(&ayahID)
	if err == pgx.ErrNoRows {
		return fiber.NewError(fiber.StatusNotFound, "ayah not found")
	}
	if err != nil {
		return err
	}

	rows, err := h.Pool.Query(c.Context(), `
		SELECT at2.language_code, at2.translation, COALESCE(at2.footnotes, ''),
		       COALESCE(s.code, ''), CASE WHEN s.display_name <> '' THEN s.display_name ELSE s.name END,
		       s.is_editable
		FROM ayah_translations at2
		JOIN annotation_sources s ON s.id = at2.source_id
		WHERE at2.ayah_id = $1 AND at2.language_code = 'id'
		ORDER BY s.sort_order ASC, at2.id ASC
	`, ayahID)
	if err != nil {
		return err
	}
	defer rows.Close()

	var translations []fiber.Map
	for rows.Next() {
		var lang, tr, fn, sCode, sDisplay string
		var isEditable bool
		if err := rows.Scan(&lang, &tr, &fn, &sCode, &sDisplay, &isEditable); err != nil {
			return err
		}
		translations = append(translations, fiber.Map{
			"language_code": lang,
			"translation":   tr,
			"footnotes":     fn,
			"source": fiber.Map{
				"code":         sCode,
				"display_name": sDisplay,
				"is_editable":  isEditable,
			},
		})
	}

	return c.JSON(fiber.Map{
		"ayah_id":      ayahID,
		"surah_id":     surahID,
		"ayah_number":  ayahNum,
		"translations": translations,
	})
}

// UpdateAyahTranslation handles PUT /api/v1/ayahs/:surah/:ayah/translation
func (h *TranslationHandler) UpdateAyahTranslation(c *fiber.Ctx) error {
	surahID, err := parsePositiveInt(c.Params("surah"), "surah")
	if err != nil {
		return err
	}
	ayahNum, err := parsePositiveInt(c.Params("ayah"), "ayah")
	if err != nil {
		return err
	}

	var body struct {
		Translation  string `json:"translation"`
		Footnotes    string `json:"footnotes"`
		SourceCode   string `json:"source_code"`
		LanguageCode string `json:"language_code"`
	}
	if err := c.BodyParser(&body); err != nil {
		return fiber.NewError(fiber.StatusBadRequest, "invalid json body")
	}

	translation := strings.TrimSpace(body.Translation)
	if translation == "" {
		return fiber.NewError(fiber.StatusBadRequest, "translation is required")
	}
	footnotes := strings.TrimSpace(body.Footnotes)
	sourceCode := strings.TrimSpace(body.SourceCode)
	if sourceCode == "" {
		sourceCode = "ayah_tadrij_editorial_id"
	}
	langCode := strings.TrimSpace(body.LanguageCode)
	if langCode == "" {
		langCode = "id"
	}

	var ayahID int64
	err = h.Pool.QueryRow(c.Context(), `SELECT id FROM ayahs WHERE surah_id = $1 AND ayah_number = $2`, surahID, ayahNum).Scan(&ayahID)
	if err == pgx.ErrNoRows {
		return fiber.NewError(fiber.StatusNotFound, "ayah not found")
	}
	if err != nil {
		return err
	}

	var sourceID int64
	var isEditable bool
	var displayName string
	err = h.Pool.QueryRow(c.Context(), `
		SELECT id, is_editable, CASE WHEN display_name <> '' THEN display_name ELSE name END
		FROM annotation_sources
		WHERE code = $1 AND scope = 'ayah'
	`, sourceCode).Scan(&sourceID, &isEditable, &displayName)
	if err == pgx.ErrNoRows {
		return fiber.NewError(fiber.StatusNotFound, "ayah translation source not found")
	}
	if err != nil {
		return err
	}
	if !isEditable {
		return fiber.NewError(fiber.StatusForbidden, "ayah translation source is read-only; use ayah_tadrij_editorial_id")
	}

	userID := CurrentUserID(c)
	_, err = h.Pool.Exec(c.Context(), `
		INSERT INTO ayah_translations (ayah_id, language_code, source_id, translation, footnotes, updated_by, updated_at)
		VALUES ($1, $2, $3, $4, $5, $6, now())
		ON CONFLICT (ayah_id, language_code, source_id) DO UPDATE SET
			translation = EXCLUDED.translation,
			footnotes = EXCLUDED.footnotes,
			updated_by = EXCLUDED.updated_by,
			updated_at = now()
	`, ayahID, langCode, sourceID, translation, footnotes, userID)
	if err != nil {
		return err
	}

	return c.JSON(fiber.Map{
		"ayah_id":       ayahID,
		"surah_id":      surahID,
		"ayah_number":   ayahNum,
		"language_code": langCode,
		"source_code":   sourceCode,
		"display_name":  displayName,
		"translation":   translation,
		"footnotes":     footnotes,
	})
}
