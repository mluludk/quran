package handlers

import (
	"math/rand"
	"strings"

	"github.com/gofiber/fiber/v2"
	"github.com/jackc/pgx/v5/pgxpool"
)

type LearnHandler struct {
	Pool *pgxpool.Pool
}

const legacyDefaultUserID = DefaultUserID

func (h *LearnHandler) GetSummary(c *fiber.Ctx) error {
	uid := CurrentUserID(c)
	var totalUnique, mastered, learning, dueReview, totalCorrect, totalWrong int
	err := h.Pool.QueryRow(c.Context(), `
		SELECT
		  (SELECT count(DISTINCT normalized_search_text) FROM quran_words WHERE normalized_search_text <> ''),
		  (SELECT count(*) FROM learning_word_progress WHERE user_id = $1 AND mastery_level >= 2),
		  (SELECT count(*) FROM learning_word_progress WHERE user_id = $1 AND mastery_level = 1),
		  (SELECT count(*) FROM learning_word_progress WHERE user_id = $1 AND next_review_at IS NOT NULL AND next_review_at <= now()),
		  COALESCE((SELECT sum(correct_count) FROM learning_word_progress WHERE user_id = $1), 0),
		  COALESCE((SELECT sum(wrong_count) FROM learning_word_progress WHERE user_id = $1), 0)
	`, uid).Scan(&totalUnique, &mastered, &learning, &dueReview, &totalCorrect, &totalWrong)
	if err != nil {
		return err
	}

	rows, err := h.Pool.Query(c.Context(), `
		SELECT a.juz_number,
		       count(DISTINCT w.normalized_search_text) AS unique_words,
		       count(DISTINCT CASE WHEN lp.mastery_level >= 2 THEN w.normalized_search_text END) AS mastered_words,
		       count(DISTINCT CASE WHEN lp.mastery_level = 1 THEN w.normalized_search_text END) AS learning_words
		FROM quran_words w
		JOIN ayahs a ON a.id = w.ayah_id
		LEFT JOIN learning_word_progress lp
		  ON lp.normalized_word = w.normalized_search_text AND lp.user_id = $1
		WHERE a.juz_number IS NOT NULL AND w.normalized_search_text <> ''
		GROUP BY a.juz_number
		ORDER BY a.juz_number
	`, uid)
	if err != nil {
		return err
	}
	defer rows.Close()

	var juzStats []fiber.Map
	juzMap := map[int16][2]int{}
	for rows.Next() {
		var juz int16
		var uniq, mast, lrn int
		if err := rows.Scan(&juz, &uniq, &mast, &lrn); err != nil {
			return err
		}
		juzMap[juz] = [2]int{uniq, mast + lrn}
		juzStats = append(juzStats, fiber.Map{
			"juz_number":     juz,
			"unique_words":   uniq,
			"mastered_words": mast,
			"learning_words": lrn,
		})
	}

	learningPath := buildTadrijLearningPath(mastered+learning, juzMap)

	return c.JSON(fiber.Map{
		"total_unique_words": totalUnique,
		"mastered_words":     mastered,
		"learning_words":     learning,
		"due_review_count":   dueReview,
		"total_correct":      totalCorrect,
		"total_wrong":        totalWrong,
		"juz_progress":       juzStats,
		"learning_path":      learningPath,
	})
}

func (h *LearnHandler) GetDeck(c *fiber.Ctx) error {
	mode := c.Query("mode", "frequency")
	juz := c.QueryInt("juz", 30)
	page := c.QueryInt("page", 1)
	onlyNew := c.Query("only_new", "false") == "true"
	limit, offset := parsePagination(c)

	var query string
	var args []any

	switch mode {
	case "juz":
		if onlyNew {
			query = `
				WITH first_occ AS (
					SELECT normalized_search_text, MIN(id) AS first_id
					FROM quran_words
					WHERE normalized_search_text <> ''
					GROUP BY normalized_search_text
				),
				juz_words AS (
					SELECT w.normalized_search_text, MIN(w.id) AS sample_word_id, count(*) AS freq
					FROM quran_words w
					JOIN ayahs a ON a.id = w.ayah_id
					JOIN first_occ fo ON fo.normalized_search_text = w.normalized_search_text AND fo.first_id = w.id
					WHERE a.juz_number = $1
					GROUP BY w.normalized_search_text
				)
				SELECT sw.id, jw.normalized_search_text, sw.arabic_text, wt.translation,
				       COALESCE((SELECT r.arabic_text FROM word_morphology wm JOIN roots r ON r.id = wm.root_id WHERE wm.word_id = sw.id AND wm.root_id IS NOT NULL ORDER BY wm.segment_number LIMIT 1), '') AS root_text,
				       a.surah_id, s.name_arabic, a.ayah_number,
				       (SELECT mp.page_number FROM mushaf_line_items li JOIN mushaf_lines ml ON ml.id = li.line_id JOIN mushaf_pages mp ON mp.id = ml.page_id WHERE li.word_id = sw.id LIMIT 1) AS page_number,
				       jw.freq, COALESCE(lp.mastery_level, 0) AS mastery_level
				FROM juz_words jw
				JOIN quran_words sw ON sw.id = jw.sample_word_id
				JOIN ayahs a ON a.id = sw.ayah_id
				JOIN surahs s ON s.id = a.surah_id
				JOIN word_translations wt ON wt.word_id = sw.id AND wt.language_code = 'id'
				LEFT JOIN learning_word_progress lp ON lp.normalized_word = jw.normalized_search_text AND lp.user_id = $2
				WHERE wt.translation <> ''
				ORDER BY COALESCE(lp.mastery_level, 0) ASC, jw.freq DESC, sw.id ASC
				LIMIT $3 OFFSET $4
			`
		} else {
			query = `
				WITH juz_words AS (
					SELECT w.normalized_search_text, MIN(w.id) AS sample_word_id, count(*) AS freq
					FROM quran_words w
					JOIN ayahs a ON a.id = w.ayah_id
					WHERE a.juz_number = $1 AND w.normalized_search_text <> ''
					GROUP BY w.normalized_search_text
				)
				SELECT sw.id, jw.normalized_search_text, sw.arabic_text, wt.translation,
				       COALESCE((SELECT r.arabic_text FROM word_morphology wm JOIN roots r ON r.id = wm.root_id WHERE wm.word_id = sw.id AND wm.root_id IS NOT NULL ORDER BY wm.segment_number LIMIT 1), '') AS root_text,
				       a.surah_id, s.name_arabic, a.ayah_number,
				       (SELECT mp.page_number FROM mushaf_line_items li JOIN mushaf_lines ml ON ml.id = li.line_id JOIN mushaf_pages mp ON mp.id = ml.page_id WHERE li.word_id = sw.id LIMIT 1) AS page_number,
				       jw.freq, COALESCE(lp.mastery_level, 0) AS mastery_level
				FROM juz_words jw
				JOIN quran_words sw ON sw.id = jw.sample_word_id
				JOIN ayahs a ON a.id = sw.ayah_id
				JOIN surahs s ON s.id = a.surah_id
				JOIN word_translations wt ON wt.word_id = sw.id AND wt.language_code = 'id'
				LEFT JOIN learning_word_progress lp ON lp.normalized_word = jw.normalized_search_text AND lp.user_id = $2
				WHERE wt.translation <> ''
				ORDER BY COALESCE(lp.mastery_level, 0) ASC, jw.freq DESC, sw.id ASC
				LIMIT $3 OFFSET $4
			`
		}
		args = []any{juz, CurrentUserID(c), limit, offset}

	case "due":
		query = `
			WITH freq_words AS (
				SELECT normalized_search_text, MIN(id) AS sample_word_id, count(*) AS freq
				FROM quran_words
				WHERE normalized_search_text <> ''
				GROUP BY normalized_search_text
			)
			SELECT sw.id, fw.normalized_search_text, sw.arabic_text, wt.translation,
			       COALESCE((SELECT r.arabic_text FROM word_morphology wm JOIN roots r ON r.id = wm.root_id WHERE wm.word_id = sw.id AND wm.root_id IS NOT NULL ORDER BY wm.segment_number LIMIT 1), '') AS root_text,
			       a.surah_id, s.name_arabic, a.ayah_number,
			       (SELECT mp.page_number FROM mushaf_line_items li JOIN mushaf_lines ml ON ml.id = li.line_id JOIN mushaf_pages mp ON mp.id = ml.page_id WHERE li.word_id = sw.id LIMIT 1) AS page_number,
			       fw.freq, lp.mastery_level
			FROM learning_word_progress lp
			JOIN freq_words fw ON fw.normalized_search_text = lp.normalized_word
			JOIN quran_words sw ON sw.id = fw.sample_word_id
			JOIN ayahs a ON a.id = sw.ayah_id
			JOIN surahs s ON s.id = a.surah_id
			JOIN word_translations wt ON wt.word_id = sw.id AND wt.language_code = 'id'
			WHERE lp.user_id = $1 AND lp.next_review_at IS NOT NULL AND lp.next_review_at <= now() AND wt.translation <> ''
			ORDER BY lp.next_review_at ASC, lp.wrong_count DESC
			LIMIT $2 OFFSET $3
		`
		args = []any{CurrentUserID(c), limit, offset}

	case "adaptive":
		query = `
			WITH freq_words AS (
				SELECT normalized_search_text, MIN(id) AS sample_word_id, count(*) AS freq
				FROM quran_words
				WHERE normalized_search_text <> ''
				GROUP BY normalized_search_text
			)
			SELECT sw.id, fw.normalized_search_text, sw.arabic_text, wt.translation,
			       COALESCE((SELECT r.arabic_text FROM word_morphology wm JOIN roots r ON r.id = wm.root_id WHERE wm.word_id = sw.id AND wm.root_id IS NOT NULL ORDER BY wm.segment_number LIMIT 1), '') AS root_text,
			       a.surah_id, s.name_arabic, a.ayah_number,
			       (SELECT mp.page_number FROM mushaf_line_items li JOIN mushaf_lines ml ON ml.id = li.line_id JOIN mushaf_pages mp ON mp.id = ml.page_id WHERE li.word_id = sw.id LIMIT 1) AS page_number,
			       fw.freq, COALESCE(lp.mastery_level, 0) AS mastery_level
			FROM freq_words fw
			JOIN quran_words sw ON sw.id = fw.sample_word_id
			JOIN ayahs a ON a.id = sw.ayah_id
			JOIN surahs s ON s.id = a.surah_id
			JOIN word_translations wt ON wt.word_id = sw.id AND wt.language_code = 'id'
			LEFT JOIN learning_word_progress lp ON lp.normalized_word = fw.normalized_search_text AND lp.user_id = $1
			WHERE wt.translation <> ''
			ORDER BY
			  CASE WHEN lp.next_review_at IS NOT NULL AND lp.next_review_at <= now() THEN 0 ELSE 1 END ASC,
			  CASE WHEN COALESCE(lp.mastery_level, 0) = 1 THEN 0 WHEN COALESCE(lp.mastery_level, 0) = 0 THEN 1 ELSE 2 END ASC,
			  COALESCE(lp.wrong_count - lp.correct_count, 0) DESC,
			  fw.freq DESC
			LIMIT $2 OFFSET $3
		`
		args = []any{CurrentUserID(c), limit, offset}

	case "page":
		query = `
			WITH page_words AS (
				SELECT w.normalized_search_text, MIN(w.id) AS sample_word_id, count(*) AS freq
				FROM mushaf_pages mp
				JOIN mushaf_lines ml ON ml.page_id = mp.id
				JOIN mushaf_line_items li ON li.line_id = ml.id
				JOIN quran_words w ON w.id = li.word_id
				WHERE mp.page_number = $1 AND w.normalized_search_text <> ''
				GROUP BY w.normalized_search_text
			)
			SELECT sw.id, pw.normalized_search_text, sw.arabic_text, wt.translation,
			       COALESCE((SELECT r.arabic_text FROM word_morphology wm JOIN roots r ON r.id = wm.root_id WHERE wm.word_id = sw.id AND wm.root_id IS NOT NULL ORDER BY wm.segment_number LIMIT 1), '') AS root_text,
			       a.surah_id, s.name_arabic, a.ayah_number,
			       $1::smallint AS page_number,
			       pw.freq, COALESCE(lp.mastery_level, 0) AS mastery_level
			FROM page_words pw
			JOIN quran_words sw ON sw.id = pw.sample_word_id
			JOIN ayahs a ON a.id = sw.ayah_id
			JOIN surahs s ON s.id = a.surah_id
			JOIN word_translations wt ON wt.word_id = sw.id AND wt.language_code = 'id'
			LEFT JOIN learning_word_progress lp ON lp.normalized_word = pw.normalized_search_text AND lp.user_id = $2
			WHERE wt.translation <> ''
			ORDER BY sw.id ASC
			LIMIT $3 OFFSET $4
		`
		args = []any{page, CurrentUserID(c), limit, offset}

	default: // frequency (80/20)
		query = `
			WITH freq_words AS (
				SELECT normalized_search_text, MIN(id) AS sample_word_id, count(*) AS freq
				FROM quran_words
				WHERE normalized_search_text <> ''
				GROUP BY normalized_search_text
			)
			SELECT sw.id, fw.normalized_search_text, sw.arabic_text, wt.translation,
			       COALESCE((SELECT r.arabic_text FROM word_morphology wm JOIN roots r ON r.id = wm.root_id WHERE wm.word_id = sw.id AND wm.root_id IS NOT NULL ORDER BY wm.segment_number LIMIT 1), '') AS root_text,
			       a.surah_id, s.name_arabic, a.ayah_number,
			       (SELECT mp.page_number FROM mushaf_line_items li JOIN mushaf_lines ml ON ml.id = li.line_id JOIN mushaf_pages mp ON mp.id = ml.page_id WHERE li.word_id = sw.id LIMIT 1) AS page_number,
			       fw.freq, COALESCE(lp.mastery_level, 0) AS mastery_level
			FROM freq_words fw
			JOIN quran_words sw ON sw.id = fw.sample_word_id
			JOIN ayahs a ON a.id = sw.ayah_id
			JOIN surahs s ON s.id = a.surah_id
			JOIN word_translations wt ON wt.word_id = sw.id AND wt.language_code = 'id'
			LEFT JOIN learning_word_progress lp ON lp.normalized_word = fw.normalized_search_text AND lp.user_id = $1
			WHERE wt.translation <> ''
			ORDER BY COALESCE(lp.mastery_level, 0) ASC, fw.freq DESC
			LIMIT $2 OFFSET $3
		`
		args = []any{CurrentUserID(c), limit, offset}
	}

	rows, err := h.Pool.Query(c.Context(), query, args...)
	if err != nil {
		return err
	}
	defer rows.Close()

	// Pool of distractor translations grouped by POS (V, N, P)
	dRows, err := h.Pool.Query(c.Context(), `
		WITH ranked AS (
			SELECT DISTINCT ON (wm.pos, wt.translation)
			       COALESCE(wm.pos, 'N') AS pos,
			       wt.translation
			FROM word_translations wt
			JOIN word_morphology wm ON wm.word_id = wt.word_id
			WHERE wt.language_code = 'id'
			  AND wt.translation <> ''
			  AND wm.pos IN ('V', 'N', 'P')
			  AND (wm.root_id IS NOT NULL OR wm.pos = 'P')
			ORDER BY wm.pos, wt.translation, wt.word_id
		),
		capped AS (
			SELECT pos, translation, ROW_NUMBER() OVER (PARTITION BY pos ORDER BY random()) AS rn
			FROM ranked
		)
		SELECT pos, translation FROM capped WHERE rn <= 300
	`)
	if err != nil {
		return err
	}
	poolByPOS := map[string][]string{}
	var poolAll []string
	for dRows.Next() {
		var p, t string
		if err := dRows.Scan(&p, &t); err == nil {
			poolByPOS[p] = append(poolByPOS[p], t)
			poolAll = append(poolAll, t)
		}
	}
	dRows.Close()

	type rawCard struct {
		wid      int64
		normWord string
		ar       string
		tr       string
		rootTxt  string
		surahID  int16
		sName    string
		ayahNum  int16
		pageNum  *int16
		freq     int
		mastery  int16
	}
	var rawCards []rawCard
	var wordIDs []int64
	for rows.Next() {
		var rc rawCard
		if err := rows.Scan(&rc.wid, &rc.normWord, &rc.ar, &rc.tr, &rc.rootTxt, &rc.surahID, &rc.sName, &rc.ayahNum, &rc.pageNum, &rc.freq, &rc.mastery); err != nil {
			return err
		}
		rawCards = append(rawCards, rc)
		wordIDs = append(wordIDs, rc.wid)
	}

	// Lookup primary POS for each card word
	posByWord := map[int64]string{}
	if len(wordIDs) > 0 {
		pRows, err := h.Pool.Query(c.Context(), `
			SELECT DISTINCT ON (wm.word_id) wm.word_id, COALESCE(wm.pos, '')
			FROM word_morphology wm
			WHERE wm.word_id = ANY($1)
			ORDER BY wm.word_id,
			  (wm.root_id IS NOT NULL) DESC,
			  (wm.pos NOT IN ('P','DET','CONJ','REM','INTG','NEG','EMPH')) DESC,
			  wm.segment_number ASC
		`, wordIDs)
		if err == nil {
			for pRows.Next() {
				var wid int64
				var p string
				if err := pRows.Scan(&wid, &p); err == nil {
					posByWord[wid] = p
				}
			}
			pRows.Close()
		}
	}

	// Lookup same-POS sibling translations in the same surah (starting with same ayah) for near-meaning distractors
	ctxPoolByWord := map[int64][]string{}
	if len(wordIDs) > 0 {
		cRows, err := h.Pool.Query(c.Context(), `
			WITH target_words AS (
				SELECT DISTINCT ON (wm.word_id)
				       qw.id AS word_id,
				       qw.ayah_id,
				       a.surah_id,
				       qw.normalized_search_text,
				       COALESCE(wm.pos, '') AS pos
				FROM quran_words qw
				JOIN ayahs a ON a.id = qw.ayah_id
				JOIN word_morphology wm ON wm.word_id = qw.id
				WHERE qw.id = ANY($1)
				ORDER BY wm.word_id,
				  (wm.root_id IS NOT NULL) DESC,
				  (wm.pos NOT IN ('P','DET','CONJ','REM','INTG','NEG','EMPH')) DESC,
				  wm.segment_number ASC
			)
			SELECT DISTINCT ON (tw.word_id, wt2.translation)
			       tw.word_id, wt2.translation
			FROM target_words tw
			JOIN ayahs a2 ON a2.surah_id = tw.surah_id
			JOIN quran_words qw2 ON qw2.ayah_id = a2.id AND qw2.id <> tw.word_id
			JOIN word_translations wt2 ON wt2.word_id = qw2.id AND wt2.language_code = 'id'
			JOIN LATERAL (
				SELECT wm2.pos
				FROM word_morphology wm2
				WHERE wm2.word_id = qw2.id
				ORDER BY (wm2.root_id IS NOT NULL) DESC,
				         (wm2.pos NOT IN ('P','DET','CONJ','REM','INTG','NEG','EMPH')) DESC,
				         wm2.segment_number ASC
				LIMIT 1
			) p2 ON true
			WHERE tw.pos <> ''
			  AND p2.pos = tw.pos
			  AND wt2.translation <> ''
			  AND qw2.normalized_search_text <> tw.normalized_search_text
			LIMIT 800
		`, wordIDs)
		if err == nil {
			for cRows.Next() {
				var wid int64
				var tr string
				if err := cRows.Scan(&wid, &tr); err == nil {
					ctxPoolByWord[wid] = append(ctxPoolByWord[wid], tr)
				}
			}
			cRows.Close()
		}
	}

	var cards []fiber.Map
	for _, rc := range rawCards {
		pos := posByWord[rc.wid]
		posPool := poolByPOS[pos]
		choices := pickNearMeaningChoices(rc.tr, ctxPoolByWord[rc.wid], posPool, poolAll)
		cards = append(cards, fiber.Map{
			"word_id":         rc.wid,
			"normalized_word": rc.normWord,
			"arabic_text":     rc.ar,
			"translation_id":  rc.tr,
			"root":            rc.rootTxt,
			"pos":             pos,
			"surah_id":        rc.surahID,
			"surah_name":      rc.sName,
			"ayah_number":     rc.ayahNum,
			"page_number":     rc.pageNum,
			"frequency":       rc.freq,
			"mastery_level":   rc.mastery,
			"choices":         choices,
		})
	}

	return c.JSON(fiber.Map{
		"mode":  mode,
		"cards": cards,
	})
}

func indoPrefix(s string) string {
	low := strings.ToLower(strings.TrimSpace(s))
	for _, p := range []string{"meng", "meny", "memb", "mend", "men", "mem", "me", "ber", "per", "ter", "di", "pe", "ke"} {
		if strings.HasPrefix(low, p) && len(low) > len(p)+2 {
			return p
		}
	}
	return ""
}

func scoreDistractor(correct, cand string, inContext bool) int {
	cLow := strings.ToLower(strings.TrimSpace(correct))
	dLow := strings.ToLower(strings.TrimSpace(cand))
	if cLow == dLow || dLow == "" {
		return -100
	}
	score := rand.Intn(2) // slight variety across sessions
	if inContext {
		score += 3
	}
	cp := indoPrefix(cLow)
	if cp != "" && cp == indoPrefix(dLow) {
		score += 6
	}
	if len(strings.Fields(cLow)) == len(strings.Fields(dLow)) {
		score += 2
	}
	diff := len(cLow) - len(dLow)
	if diff < 0 {
		diff = -diff
	}
	if diff <= 5 {
		score += 1
	}
	return score
}

func pickNearMeaningChoices(correct string, contextPool, posPool, fallbackPool []string) []string {
	type scored struct {
		text  string
		score int
	}
	seen := map[string]bool{strings.ToLower(strings.TrimSpace(correct)): true}
	var candidates []scored

	addPool := func(pool []string, inContext bool) {
		for _, cand := range pool {
			key := strings.ToLower(strings.TrimSpace(cand))
			if seen[key] {
				continue
			}
			seen[key] = true
			candidates = append(candidates, scored{
				text:  cand,
				score: scoreDistractor(correct, cand, inContext),
			})
		}
	}

	addPool(contextPool, true)
	// Sample up to 60 from posPool for speed + variety
	if len(posPool) > 0 {
		perm := rand.Perm(len(posPool))
		limit := 60
		if len(perm) < limit {
			limit = len(perm)
		}
		sample := make([]string, 0, limit)
		for i := 0; i < limit; i++ {
			sample = append(sample, posPool[perm[i]])
		}
		addPool(sample, false)
	}

	// Sort descending by score (simple selection of top 3)
	choices := []string{correct}
	for k := 0; k < 3 && len(candidates) > 0; k++ {
		bestIdx := 0
		for i := 1; i < len(candidates); i++ {
			if candidates[i].score > candidates[bestIdx].score {
				bestIdx = i
			}
		}
		choices = append(choices, candidates[bestIdx].text)
		candidates[bestIdx] = candidates[len(candidates)-1]
		candidates = candidates[:len(candidates)-1]
	}

	if len(choices) < 4 {
		return buildChoicesWithFallback(correct, posPool, fallbackPool)
	}

	rand.Shuffle(len(choices), func(i, j int) {
		choices[i], choices[j] = choices[j], choices[i]
	})
	return choices
}

func buildChoicesWithFallback(correct string, primaryPool, fallbackPool []string) []string {
	choices := []string{correct}
	seen := map[string]bool{correct: true}
	pickFrom := func(pool []string) {
		if len(pool) == 0 {
			return
		}
		for tries := 0; tries < 60 && len(choices) < 4; tries++ {
			cand := pool[rand.Intn(len(pool))]
			if !seen[cand] {
				seen[cand] = true
				choices = append(choices, cand)
			}
		}
	}
	pickFrom(primaryPool)
	if len(choices) < 4 {
		pickFrom(fallbackPool)
	}
	rand.Shuffle(len(choices), func(i, j int) {
		choices[i], choices[j] = choices[j], choices[i]
	})
	return choices
}

func buildChoices(correct string, pool []string) []string {
	return buildChoicesWithFallback(correct, pool, nil)
}

func (h *LearnHandler) SubmitAnswer(c *fiber.Ctx) error {
	var body struct {
		NormalizedWord string `json:"normalized_word"`
		IsCorrect      bool   `json:"is_correct"`
	}
	if err := c.BodyParser(&body); err != nil || strings.TrimSpace(body.NormalizedWord) == "" {
		return fiber.NewError(fiber.StatusBadRequest, "normalized_word is required")
	}

	var mastery int16
	var correctCnt, wrongCnt, intervalDays int
	var easeFactor float64
	err := h.Pool.QueryRow(c.Context(), `
		INSERT INTO learning_word_progress (
			user_id, normalized_word, mastery_level, correct_count, wrong_count,
			interval_days, ease_factor, next_review_at, last_practiced_at
		)
		VALUES (
			$1, $2,
			CASE WHEN $3 THEN 1 ELSE 0 END,
			CASE WHEN $3 THEN 1 ELSE 0 END,
			CASE WHEN $3 THEN 0 ELSE 1 END,
			1,
			CASE WHEN $3 THEN 2.50 ELSE 2.30 END,
			now() + interval '1 day',
			now()
		)
		ON CONFLICT (user_id, normalized_word) DO UPDATE
		SET correct_count = learning_word_progress.correct_count + CASE WHEN $3 THEN 1 ELSE 0 END,
		    wrong_count = learning_word_progress.wrong_count + CASE WHEN $3 THEN 0 ELSE 1 END,
		    interval_days = CASE
		      WHEN NOT $3 THEN 1
		      WHEN learning_word_progress.interval_days <= 1 THEN 3
		      WHEN learning_word_progress.interval_days <= 3 THEN 6
		      ELSE LEAST(180, ROUND(learning_word_progress.interval_days * learning_word_progress.ease_factor)::int)
		    END,
		    ease_factor = CASE
		      WHEN $3 THEN LEAST(3.00, learning_word_progress.ease_factor + 0.05)
		      ELSE GREATEST(1.30, learning_word_progress.ease_factor - 0.20)
		    END,
		    mastery_level = CASE
		      WHEN $3 THEN LEAST(2, learning_word_progress.mastery_level + 1)
		      ELSE 1
		    END,
		    next_review_at = now() + (
		      CASE
		        WHEN NOT $3 THEN 1
		        WHEN learning_word_progress.interval_days <= 1 THEN 3
		        WHEN learning_word_progress.interval_days <= 3 THEN 6
		        ELSE LEAST(180, ROUND(learning_word_progress.interval_days * learning_word_progress.ease_factor)::int)
		      END || ' days'
		    )::interval,
		    last_practiced_at = now(),
		    updated_at = now()
		RETURNING mastery_level, correct_count, wrong_count, interval_days, ease_factor::float8
	`, CurrentUserID(c), strings.TrimSpace(body.NormalizedWord), body.IsCorrect).Scan(&mastery, &correctCnt, &wrongCnt, &intervalDays, &easeFactor)
	if err != nil {
		return err
	}

	_ = h.recordDailyStudy(c.Context(), CurrentUserID(c), body.IsCorrect)

	return c.JSON(fiber.Map{
		"normalized_word": body.NormalizedWord,
		"mastery_level":   mastery,
		"correct_count":   correctCnt,
		"wrong_count":     wrongCnt,
		"interval_days":   intervalDays,
		"ease_factor":     easeFactor,
	})
}
