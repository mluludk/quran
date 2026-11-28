package handlers

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/gofiber/fiber/v2"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	DefaultUserID     = "00000000-0000-0000-0000-000000000001"
	SessionCookieName = "mushaf_sid"
	oauthStateCookie  = "mushaf_oauth_state"
)

type AuthHandler struct {
	Pool *pgxpool.Pool
}

// CurrentUserID returns the resolved user_id from Fiber locals, falling back to DefaultUserID.
func CurrentUserID(c *fiber.Ctx) string {
	if v, ok := c.Locals("user_id").(string); ok && v != "" {
		return v
	}
	return DefaultUserID
}

func randomUUID() (string, error) {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	b[6] = (b[6] & 0x0f) | 0x40
	b[8] = (b[8] & 0x3f) | 0x80
	return fmt.Sprintf("%08x-%04x-%04x-%04x-%012x", b[0:4], b[4:6], b[6:8], b[8:10], b[10:16]), nil
}

func randomToken(nBytes int) (raw string, hash string, err error) {
	b := make([]byte, nBytes)
	if _, err := rand.Read(b); err != nil {
		return "", "", err
	}
	raw = hex.EncodeToString(b)
	sum := sha256.Sum256([]byte(raw))
	hash = hex.EncodeToString(sum[:])
	return raw, hash, nil
}

func hashToken(raw string) string {
	sum := sha256.Sum256([]byte(raw))
	return hex.EncodeToString(sum[:])
}

func (h *AuthHandler) issueSessionCookie(c *fiber.Ctx, userID string) error {
	rawTok, tokHash, err := randomToken(32)
	if err != nil {
		return err
	}
	sessID, err := randomUUID()
	if err != nil {
		return err
	}
	expires := time.Now().Add(30 * 24 * time.Hour)
	ua := c.Get("User-Agent")
	if len(ua) > 200 {
		ua = ua[:200]
	}

	_, err = h.Pool.Exec(c.Context(), `
		INSERT INTO user_sessions (id, user_id, token_hash, user_agent, expires_at)
		VALUES ($1, $2, $3, $4, $5)
	`, sessID, userID, tokHash, ua, expires)
	if err != nil {
		return err
	}

	c.Cookie(&fiber.Cookie{
		Name:     SessionCookieName,
		Value:    rawTok,
		Expires:  expires,
		HTTPOnly: true,
		SameSite: "Lax",
		Path:     "/",
	})
	return nil
}

// AuthMiddleware resolves user_id from Session Cookie, Bearer token, or X-Device-Id header.
func (h *AuthHandler) AuthMiddleware() fiber.Handler {
	return func(c *fiber.Ctx) error {
		token := strings.TrimSpace(c.Cookies(SessionCookieName))
		if token == "" {
			auth := strings.TrimSpace(c.Get("Authorization"))
			if strings.HasPrefix(strings.ToLower(auth), "bearer ") {
				token = strings.TrimSpace(auth[7:])
			}
		}

		if token != "" {
			var uid string
			err := h.Pool.QueryRow(c.Context(), `
				SELECT user_id::text
				FROM user_sessions
				WHERE token_hash = $1 AND expires_at > now()
				LIMIT 1
			`, hashToken(token)).Scan(&uid)
			if err == nil && uid != "" {
				c.Locals("user_id", uid)
				c.Locals("has_session", true)
				return c.Next()
			}
		}

		if devID := strings.TrimSpace(c.Get("X-Device-Id")); devID != "" && len(devID) <= 128 {
			uid, err := h.getOrCreateDeviceUser(c.Context(), devID)
			if err == nil && uid != "" {
				c.Locals("user_id", uid)
				return c.Next()
			}
		}

		c.Locals("user_id", DefaultUserID)
		return c.Next()
	}
}

func (h *AuthHandler) getOrCreateDeviceUser(ctx context.Context, deviceID string) (string, error) {
	var uid string
	err := h.Pool.QueryRow(ctx, `
		SELECT user_id::text FROM user_identities WHERE provider = 'device' AND provider_subject = $1
	`, deviceID).Scan(&uid)
	if err == nil && uid != "" {
		return uid, nil
	}

	newUID, err := randomUUID()
	if err != nil {
		return "", err
	}
	_, err = h.Pool.Exec(ctx, `
		INSERT INTO users (id, is_anonymous, display_name) VALUES ($1, true, 'Perangkat Tamu')
		ON CONFLICT (id) DO NOTHING
	`, newUID)
	if err != nil {
		return "", err
	}
	_, err = h.Pool.Exec(ctx, `
		INSERT INTO user_identities (user_id, provider, provider_subject)
		VALUES ($1, 'device', $2)
		ON CONFLICT (provider, provider_subject) DO NOTHING
	`, newUID, deviceID)
	if err != nil {
		return "", err
	}
	_ = h.Pool.QueryRow(ctx, `
		SELECT user_id::text FROM user_identities WHERE provider = 'device' AND provider_subject = $1
	`, deviceID).Scan(&uid)
	return uid, nil
}

func googleConfig() (clientID, clientSecret, redirectURI, frontendURL string) {
	clientID = strings.TrimSpace(os.Getenv("GOOGLE_CLIENT_ID"))
	clientSecret = strings.TrimSpace(os.Getenv("GOOGLE_CLIENT_SECRET"))
	redirectURI = strings.TrimSpace(os.Getenv("GOOGLE_REDIRECT_URI"))
	if redirectURI == "" {
		redirectURI = "http://localhost:18080/api/v1/auth/google/callback"
	}
	frontendURL = strings.TrimSpace(os.Getenv("FRONTEND_URL"))
	if frontendURL == "" {
		frontendURL = "http://localhost:13000"
	}
	return
}

func (h *AuthHandler) GetMe(c *fiber.Ctx) error {
	uid := CurrentUserID(c)
	var isAnon bool
	var email, displayName, avatarURL string
	err := h.Pool.QueryRow(c.Context(), `
		SELECT is_anonymous, COALESCE(email,''), display_name, COALESCE(avatar_url,'')
		FROM users WHERE id = $1
	`, uid).Scan(&isAnon, &email, &displayName, &avatarURL)
	if err != nil {
		isAnon = true
		displayName = "Pembelajar Lokal"
	}
	cid, csec, _, _ := googleConfig()
	hasSess, _ := c.Locals("has_session").(bool)

	return c.JSON(fiber.Map{
		"user_id":           uid,
		"is_anonymous":      isAnon,
		"has_session":       hasSess,
		"email":             email,
		"display_name":      displayName,
		"avatar_url":        avatarURL,
		"google_configured": cid != "" && csec != "",
	})
}

func (h *AuthHandler) CreateAnonymousSession(c *fiber.Ctx) error {
	var body struct {
		DeviceID string `json:"device_id"`
	}
	_ = c.BodyParser(&body)
	devID := strings.TrimSpace(body.DeviceID)
	if devID == "" {
		devID = strings.TrimSpace(c.Get("X-Device-Id"))
	}

	var uid string
	var err error
	if devID != "" && len(devID) <= 128 {
		uid, err = h.getOrCreateDeviceUser(c.Context(), devID)
	} else {
		uid, err = randomUUID()
		if err == nil {
			_, err = h.Pool.Exec(c.Context(), `
				INSERT INTO users (id, is_anonymous, display_name) VALUES ($1, true, 'Pembelajar Tamu')
			`, uid)
		}
	}
	if err != nil {
		return err
	}

	if err := h.issueSessionCookie(c, uid); err != nil {
		return err
	}
	c.Locals("user_id", uid)
	c.Locals("has_session", true)
	return h.GetMe(c)
}

func (h *AuthHandler) Logout(c *fiber.Ctx) error {
	if token := strings.TrimSpace(c.Cookies(SessionCookieName)); token != "" {
		_, _ = h.Pool.Exec(c.Context(), `DELETE FROM user_sessions WHERE token_hash = $1`, hashToken(token))
	}
	c.Cookie(&fiber.Cookie{
		Name:     SessionCookieName,
		Value:    "",
		Expires:  time.Now().Add(-1 * time.Hour),
		HTTPOnly: true,
		SameSite: "Lax",
		Path:     "/",
	})
	return c.JSON(fiber.Map{"ok": true})
}

func (h *AuthHandler) GoogleLogin(c *fiber.Ctx) error {
	cid, csec, redirectURI, _ := googleConfig()
	if cid == "" || csec == "" {
		return c.Status(fiber.StatusNotImplemented).JSON(fiber.Map{
			"error": "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are not configured on server",
		})
	}
	state, _, err := randomToken(16)
	if err != nil {
		return err
	}
	c.Cookie(&fiber.Cookie{
		Name:     oauthStateCookie,
		Value:    state,
		Expires:  time.Now().Add(10 * time.Minute),
		HTTPOnly: true,
		SameSite: "Lax",
		Path:     "/",
	})
	authURL := "https://accounts.google.com/o/oauth2/v2/auth?" + url.Values{
		"client_id":     {cid},
		"redirect_uri":  {redirectURI},
		"response_type": {"code"},
		"scope":         {"openid email profile"},
		"state":         {state},
		"access_type":   {"online"},
	}.Encode()
	return c.Redirect(authURL, fiber.StatusTemporaryRedirect)
}

func (h *AuthHandler) GoogleCallback(c *fiber.Ctx) error {
	cid, csec, redirectURI, frontendURL := googleConfig()
	if cid == "" || csec == "" {
		return fiber.NewError(fiber.StatusNotImplemented, "Google OAuth not configured")
	}

	state := c.Query("state")
	if state == "" || state != c.Cookies(oauthStateCookie) {
		return fiber.NewError(fiber.StatusBadRequest, "invalid oauth state")
	}
	code := c.Query("code")
	if code == "" {
		return fiber.NewError(fiber.StatusBadRequest, "missing oauth code")
	}

	// Exchange code for token
	resp, err := http.PostForm("https://oauth2.googleapis.com/token", url.Values{
		"code":          {code},
		"client_id":     {cid},
		"client_secret": {csec},
		"redirect_uri":  {redirectURI},
		"grant_type":    {"authorization_code"},
	})
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	var tok struct {
		AccessToken string `json:"access_token"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&tok); err != nil || tok.AccessToken == "" {
		return fiber.NewError(fiber.StatusBadGateway, "failed to exchange Google token")
	}

	// Fetch userinfo
	req, _ := http.NewRequest("GET", "https://www.googleapis.com/oauth2/v3/userinfo", nil)
	req.Header.Set("Authorization", "Bearer "+tok.AccessToken)
	uResp, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer uResp.Body.Close()
	var gUser struct {
		Sub     string `json:"sub"`
		Email   string `json:"email"`
		Name    string `json:"name"`
		Picture string `json:"picture"`
	}
	if err := json.NewDecoder(uResp.Body).Decode(&gUser); err != nil || gUser.Sub == "" {
		return fiber.NewError(fiber.StatusBadGateway, "failed to read Google profile")
	}

	currentUID := CurrentUserID(c)
	var existingGoogleUID string
	_ = h.Pool.QueryRow(c.Context(), `
		SELECT user_id::text FROM user_identities WHERE provider = 'google' AND provider_subject = $1
	`, gUser.Sub).Scan(&existingGoogleUID)

	targetUID := existingGoogleUID
	if targetUID == "" {
		// Upgrade current anonymous user if it is not DefaultUserID; otherwise create a new user
		if currentUID != DefaultUserID {
			var isAnon bool
			_ = h.Pool.QueryRow(c.Context(), `SELECT is_anonymous FROM users WHERE id = $1`, currentUID).Scan(&isAnon)
			if isAnon {
				targetUID = currentUID
				_, _ = h.Pool.Exec(c.Context(), `
					UPDATE users SET is_anonymous = false, email = $2, display_name = $3, avatar_url = $4, updated_at = now()
					WHERE id = $1
				`, targetUID, gUser.Email, gUser.Name, gUser.Picture)
			}
		}
		if targetUID == "" {
			var err error
			targetUID, err = randomUUID()
			if err != nil {
				return err
			}
			_, err = h.Pool.Exec(c.Context(), `
				INSERT INTO users (id, is_anonymous, email, display_name, avatar_url)
				VALUES ($1, false, $2, $3, $4)
			`, targetUID, gUser.Email, gUser.Name, gUser.Picture)
			if err != nil {
				return err
			}
		}
		_, _ = h.Pool.Exec(c.Context(), `
			INSERT INTO user_identities (user_id, provider, provider_subject)
			VALUES ($1, 'google', $2)
			ON CONFLICT (provider, provider_subject) DO NOTHING
		`, targetUID, gUser.Sub)
	} else if currentUID != DefaultUserID && currentUID != targetUID {
		// Merge anonymous progress into existing Google account
		_ = h.mergeAnonymousUser(c.Context(), currentUID, targetUID)
	}

	if err := h.issueSessionCookie(c, targetUID); err != nil {
		return err
	}
	return c.Redirect(frontendURL, fiber.StatusTemporaryRedirect)
}

func (h *AuthHandler) mergeAnonymousUser(ctx context.Context, fromUID, toUID string) error {
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)

	_, _ = tx.Exec(ctx, `
		INSERT INTO learning_word_progress (user_id, normalized_word, mastery_level, correct_count, wrong_count, interval_days, ease_factor, next_review_at, last_practiced_at)
		SELECT $2, normalized_word, mastery_level, correct_count, wrong_count, interval_days, ease_factor, next_review_at, last_practiced_at
		FROM learning_word_progress WHERE user_id = $1
		ON CONFLICT (user_id, normalized_word) DO UPDATE
		SET mastery_level = GREATEST(learning_word_progress.mastery_level, EXCLUDED.mastery_level),
		    correct_count = learning_word_progress.correct_count + EXCLUDED.correct_count,
		    wrong_count = learning_word_progress.wrong_count + EXCLUDED.wrong_count,
		    updated_at = now()
	`, fromUID, toUID)
	_, _ = tx.Exec(ctx, `UPDATE knowledge_notes SET user_id = $2 WHERE user_id = $1`, fromUID, toUID)
	_, _ = tx.Exec(ctx, `UPDATE vocab_collections SET user_id = $2 WHERE user_id = $1`, fromUID, toUID)
	_, _ = tx.Exec(ctx, `UPDATE vocab_items SET user_id = $2 WHERE user_id = $1`, fromUID, toUID)
	_, _ = tx.Exec(ctx, `UPDATE bookmarks SET user_id = $2 WHERE user_id = $1`, fromUID, toUID)
	_, _ = tx.Exec(ctx, `DELETE FROM learning_word_progress WHERE user_id = $1`, fromUID)
	return tx.Commit(ctx)
}
