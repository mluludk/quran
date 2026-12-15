package handlers

import (
	"strings"

	"github.com/gofiber/fiber/v2"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const DefaultTranslationSourceCode = "qurancom_v4_id"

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
		WHERE s.code IS NOT NULL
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
