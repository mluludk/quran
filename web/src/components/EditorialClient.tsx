"use client";

import { useCallback, useEffect, useState } from "react";
import {
  fetchAyahDetail,
  fetchAyahTranslations,
  fetchAyahTranslationSources,
  fetchSurahs,
  fetchTranslationSources,
  fetchWordTranslations,
  setActiveAyahTranslationSource,
  setActiveTranslationSource,
  updateAyahTranslation,
  updateWordTranslation,
  type AyahDetailResponse,
  type AyahTranslationSource,
  type AyahTranslationVersion,
  type SurahSummary,
  type TranslationSource,
  type WordTranslationVersion,
} from "@/lib/api";

export default function EditorialClient() {
  const [sources, setSources] = useState<TranslationSource[]>([]);
  const [activeSource, setActiveSource] = useState<string>("qurancom_v4_id");
  const [surahs, setSurahs] = useState<SurahSummary[]>([]);
  const [surahId, setSurahId] = useState<number>(1);
  const [ayahNum, setAyahNum] = useState<number>(1);
  const [ayahData, setAyahData] = useState<AyahDetailResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [selectedWordId, setSelectedWordId] = useState<number | null>(null);
  const [wordVersions, setWordVersions] = useState<WordTranslationVersion[]>([]);
  const [draftTranslation, setDraftTranslation] = useState<string>("");
  const [saving, setSaving] = useState<boolean>(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  const [ayahSources, setAyahSources] = useState<AyahTranslationSource[]>([]);
  const [activeAyahSource, setActiveAyahSource] = useState<string>("ayah_kemenag_id");
  const [ayahVersions, setAyahVersions] = useState<AyahTranslationVersion[]>([]);
  const [draftAyahTranslation, setDraftAyahTranslation] = useState<string>("");
  const [savingAyah, setSavingAyah] = useState<boolean>(false);
  const [saveAyahMsg, setSaveAyahMsg] = useState<string | null>(null);

  const loadSources = useCallback(() => {
    fetchTranslationSources()
      .then((res) => {
        setSources(res.sources ?? []);
        if (res.active_source_code) setActiveSource(res.active_source_code);
      })
      .catch(() => {});
    fetchAyahTranslationSources()
      .then((res) => {
        setAyahSources(res.sources ?? []);
        if (res.active_ayah_source_code) setActiveAyahSource(res.active_ayah_source_code);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    fetchSurahs().then(setSurahs).catch(() => {});
    loadSources();
  }, [loadSources]);

  const loadAyah = useCallback(async (s: number, a: number, src: string, ayahSrc: string) => {
    setLoading(true);
    setError(null);
    setSelectedWordId(null);
    setWordVersions([]);
    setSaveMessage(null);
    setSaveAyahMsg(null);
    try {
      const [res, versionsRes] = await Promise.all([
        fetchAyahDetail(s, a, src, ayahSrc),
        fetchAyahTranslations(s, a),
      ]);
      setAyahData(res);
      const vList = versionsRes.translations ?? [];
      setAyahVersions(vList);
      const editorialAyah = vList.find((item) => item.source.code === "ayah_tadrij_editorial_id");
      setDraftAyahTranslation(editorialAyah?.translation ?? res.ayah_translation ?? "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal memuat ayat");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAyah(surahId, ayahNum, activeSource, activeAyahSource);
  }, [surahId, ayahNum, activeSource, activeAyahSource, loadAyah]);

  async function handleSelectWord(wordId: number, fallbackTranslation: string) {
    setSelectedWordId(wordId);
    setSaveMessage(null);
    try {
      const res = await fetchWordTranslations(wordId);
      const list = res.translations ?? [];
      setWordVersions(list);
      const editorial = list.find((item) => item.source.code === "tadrij_editorial_id");
      setDraftTranslation(editorial?.translation ?? fallbackTranslation);
    } catch {
      setWordVersions([]);
      setDraftTranslation(fallbackTranslation);
    }
  }

  async function handleSaveEditorial(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedWordId || !draftTranslation.trim()) return;
    setSaving(true);
    setSaveMessage(null);
    try {
      await updateWordTranslation(selectedWordId, draftTranslation.trim(), "tadrij_editorial_id");
      setSaveMessage("Tersimpan ke Tadrij Kurasi Editorial.");
      const [refreshedWord] = await Promise.all([
        fetchWordTranslations(selectedWordId),
        loadAyah(surahId, ayahNum, activeSource, activeAyahSource),
      ]);
      setWordVersions(refreshedWord.translations ?? []);
      setSelectedWordId(selectedWordId);
      loadSources();
    } catch (err) {
      setSaveMessage(err instanceof Error ? err.message : "Gagal menyimpan terjemah");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveAyahEditorial(e: React.FormEvent) {
    e.preventDefault();
    if (!draftAyahTranslation.trim()) return;
    setSavingAyah(true);
    setSaveAyahMsg(null);
    try {
      await updateAyahTranslation(surahId, ayahNum, draftAyahTranslation.trim(), "", "ayah_tadrij_editorial_id");
      setSaveAyahMsg("Terjemah ayat tersimpan ke Tadrij Kurasi Ayat.");
      await loadAyah(surahId, ayahNum, activeSource, activeAyahSource);
      loadSources();
    } catch (err) {
      setSaveAyahMsg(err instanceof Error ? err.message : "Gagal menyimpan terjemah ayat");
    } finally {
      setSavingAyah(false);
    }
  }

  const currentSurah = surahs.find((s) => s.id === surahId);
  const maxAyah = currentSurah?.ayah_count ?? 7;

  return (
    <main style={{ maxWidth: 1120, margin: "0 auto", padding: "1.5rem 1rem 3rem" }}>
      <header style={{ marginBottom: "1.25rem" }}>
        <h1 style={{ fontSize: "1.55rem", fontWeight: 800, margin: "0 0 0.35rem", color: "#1c1917" }}>
          Editor &amp; Perbandingan Terjemah Per Kata
        </h1>
        <p style={{ margin: 0, color: "#57534e", fontSize: "0.92rem" }}>
          Pilih versi terjemah aktif, bandingkan antar sumber (Quran.com API v4, LPMQ, QUL), dan sunting kurasi editorial Tadrij.
        </p>
      </header>

      {/* Sources overview & active switcher */}
      <section
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: "0.75rem",
          marginBottom: "1.5rem",
        }}
      >
        {sources.map((src) => {
          const active = src.code === activeSource;
          return (
            <div
              key={src.code}
              style={{
                background: active ? "#f0fdfa" : "#fff",
                border: active ? "1.5px solid #0f766e" : "1px solid #e7e5e4",
                borderRadius: 12,
                padding: "0.85rem 1rem",
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
                gap: "0.5rem",
              }}
            >
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                  <strong style={{ fontSize: "0.92rem", color: "#1c1917" }}>{src.display_name}</strong>
                  {src.is_editable && (
                    <span style={{ fontSize: "0.7rem", fontWeight: 700, padding: "0.12rem 0.45rem", borderRadius: 999, background: "#fef3c7", color: "#92400e" }}>
                      Editable
                    </span>
                  )}
                </div>
                <p style={{ margin: "0.3rem 0 0", fontSize: "0.78rem", color: "#57534e", lineHeight: 1.4 }}>
                  {src.description}
                </p>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "0.25rem" }}>
                <span style={{ fontSize: "0.75rem", color: "#78716c" }}>
                  {src.word_count.toLocaleString("id-ID")} kata
                </span>
                <button
                  type="button"
                  disabled={active}
                  onClick={() => {
                    setActiveSource(src.code);
                    setActiveTranslationSource(src.code).then(loadSources).catch(() => {});
                  }}
                  style={{
                    padding: "0.3rem 0.65rem",
                    borderRadius: 8,
                    border: active ? "1px solid #0f766e" : "1px solid #d6cfc2",
                    background: active ? "#0f766e" : "#fff",
                    color: active ? "#fff" : "#1c1917",
                    fontSize: "0.78rem",
                    fontWeight: 600,
                    cursor: active ? "default" : "pointer",
                  }}
                >
                  {active ? "Aktif" : "Aktifkan"}
                </button>
              </div>
            </div>
          );
        })}
      </section>

      {/* Surah & Ayah Picker */}
      <section
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: "0.6rem",
          alignItems: "center",
          background: "#fff",
          border: "1px solid #e7e5e4",
          borderRadius: 12,
          padding: "0.8rem 1rem",
          marginBottom: "1.25rem",
        }}
      >
        <label style={{ fontSize: "0.84rem", fontWeight: 600, color: "#44403c" }}>
          Surah:
          <select
            value={surahId}
            onChange={(e) => {
              setSurahId(Number(e.target.value));
              setAyahNum(1);
            }}
            style={{ marginLeft: "0.45rem", padding: "0.38rem 0.55rem", borderRadius: 8, border: "1px solid #d6cfc2" }}
          >
            {surahs.map((s) => (
              <option key={s.id} value={s.id}>
                {s.id}. {s.name_transliteration}
              </option>
            ))}
          </select>
        </label>

        <label style={{ fontSize: "0.84rem", fontWeight: 600, color: "#44403c" }}>
          Ayat:
          <input
            type="number"
            min={1}
            max={maxAyah}
            value={ayahNum}
            onChange={(e) => {
              const v = Number(e.target.value);
              if (v >= 1 && v <= maxAyah) setAyahNum(v);
            }}
            style={{ marginLeft: "0.45rem", width: 70, padding: "0.38rem 0.5rem", borderRadius: 8, border: "1px solid #d6cfc2" }}
          />
        </label>

        <button
          type="button"
          disabled={ayahNum <= 1}
          onClick={() => setAyahNum((a) => Math.max(1, a - 1))}
          style={{ padding: "0.38rem 0.7rem", borderRadius: 8, border: "1px solid #d6cfc2", background: "#fff", cursor: "pointer" }}
        >
          ← Ayat Sebelumnya
        </button>
        <button
          type="button"
          disabled={ayahNum >= maxAyah}
          onClick={() => setAyahNum((a) => Math.min(maxAyah, a + 1))}
          style={{ padding: "0.38rem 0.7rem", borderRadius: 8, border: "1px solid #d6cfc2", background: "#fff", cursor: "pointer" }}
        >
          Ayat Berikutnya →
        </button>
      </section>

      {error && (
        <div style={{ padding: "0.75rem 1rem", borderRadius: 10, background: "#fef2f2", color: "#991b1b", marginBottom: "1rem" }}>
          {error}
        </div>
      )}

      {loading ? (
        <p style={{ color: "#78716c" }}>Memuat kata-kata ayat...</p>
      ) : (
        <>
          {/* Ayah-level Translation Comparison & Editor */}
          <section
            style={{
              background: "#fff",
              border: "1px solid #e7e5e4",
              borderRadius: 14,
              padding: "1rem 1.15rem",
              marginBottom: "1.25rem",
            }}
          >
            <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", marginBottom: "0.75rem" }}>
              <strong style={{ fontSize: "0.95rem", color: "#7c5c32" }}>
                Terjemah Per Ayat — QS. {surahId}:{ayahNum}
              </strong>
              {ayahSources.length > 0 && (
                <label style={{ fontSize: "0.8rem", color: "#57534e", display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                  Versi aktif:
                  <select
                    value={activeAyahSource}
                    onChange={(e) => {
                      const code = e.target.value;
                      setActiveAyahSource(code);
                      setActiveAyahTranslationSource(code).then(loadSources).catch(() => {});
                    }}
                    style={{ padding: "0.3rem 0.5rem", borderRadius: 8, border: "1px solid #7c5c32", background: "#fffbeb", color: "#7c5c32", fontWeight: 600 }}
                  >
                    {ayahSources.map((src) => (
                      <option key={src.code} value={src.code}>
                        {src.display_name} ({src.ayah_count.toLocaleString("id-ID")} ayat)
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: "0.65rem", marginBottom: "0.85rem" }}>
              {ayahVersions.map((av) => (
                <div
                  key={av.source.code}
                  style={{
                    padding: "0.65rem 0.8rem",
                    borderRadius: 10,
                    background: av.source.code === "ayah_tadrij_editorial_id" ? "#fffbeb" : "#fafaf9",
                    border: av.source.code === activeAyahSource ? "1.5px solid #7c5c32" : "1px solid #e7e5e4",
                  }}
                >
                  <div style={{ fontSize: "0.73rem", fontWeight: 700, color: "#7c5c32", marginBottom: "0.25rem" }}>
                    {av.source.display_name}
                  </div>
                  <div style={{ fontSize: "0.85rem", color: "#1c1917", lineHeight: 1.5 }}>
                    {av.translation}
                  </div>
                </div>
              ))}
            </div>

            <form onSubmit={handleSaveAyahEditorial} style={{ display: "flex", flexWrap: "wrap", gap: "0.6rem", alignItems: "center" }}>
              <input
                type="text"
                value={draftAyahTranslation}
                onChange={(e) => setDraftAyahTranslation(e.target.value)}
                placeholder="Sunting terjemah ayat versi Tadrij Kurasi Ayat..."
                style={{
                  flex: "1 1 320px",
                  padding: "0.5rem 0.7rem",
                  borderRadius: 8,
                  border: "1px solid #d6cfc2",
                  fontSize: "0.88rem",
                }}
              />
              <button
                type="submit"
                disabled={savingAyah || !draftAyahTranslation.trim()}
                style={{
                  padding: "0.5rem 0.9rem",
                  borderRadius: 8,
                  border: "none",
                  background: "#7c5c32",
                  color: "#fff",
                  fontWeight: 700,
                  fontSize: "0.84rem",
                  cursor: savingAyah ? "wait" : "pointer",
                }}
              >
                {savingAyah ? "Menyimpan..." : "Simpan Kurasi Ayat"}
              </button>
              {saveAyahMsg && (
                <span style={{ fontSize: "0.8rem", color: "#0f766e", fontWeight: 600 }}>{saveAyahMsg}</span>
              )}
            </form>
          </section>

        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.5fr) minmax(280px, 1fr)", gap: "1.25rem", alignItems: "start" }}>
          {/* Word cards (RTL) */}
          <div
            dir="rtl"
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: "0.7rem",
              background: "#fff",
              border: "1px solid #e7e5e4",
              borderRadius: 14,
              padding: "1.1rem",
            }}
          >
            {(ayahData?.words ?? []).map((w) => {
              const selected = selectedWordId === w.word_id;
              return (
                <button
                  key={w.word_id}
                  type="button"
                  onClick={() => handleSelectWord(w.word_id, w.translation_id)}
                  style={{
                    minWidth: 110,
                    padding: "0.7rem 0.85rem",
                    borderRadius: 10,
                    border: selected ? "2px solid #0f766e" : "1px solid #e7e5e4",
                    background: selected ? "#f0fdfa" : "#fafaf9",
                    cursor: "pointer",
                    textAlign: "center",
                    display: "flex",
                    flexDirection: "column",
                    gap: "0.35rem",
                  }}
                >
                  <span
                    style={{
                      fontFamily: "var(--font-arabic-ui), 'Amiri Quran', 'Scheherazade New', serif",
                      fontSize: "1.65rem",
                      lineHeight: 1.5,
                      color: "#1c1917",
                    }}
                  >
                    {w.arabic_text}
                  </span>
                  <span dir="ltr" style={{ fontSize: "0.78rem", color: "#44403c", fontWeight: 600 }}>
                    {w.translation_id || "—"}
                  </span>
                  <span dir="ltr" style={{ fontSize: "0.68rem", color: "#a8a29e" }}>
                    #{w.word_number} · ID {w.word_id}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Editorial Inspector & Editor Panel */}
          <aside
            style={{
              background: "#fff",
              border: "1px solid #e7e5e4",
              borderRadius: 14,
              padding: "1.1rem",
            }}
          >
            {!selectedWordId ? (
              <p style={{ margin: 0, color: "#78716c", fontSize: "0.88rem" }}>
                Klik salah satu kata di sebelah kiri untuk membandingkan terjemah antar sumber dan menyunting versi kurasi editorial Tadrij.
              </p>
            ) : (
              <div>
                <h2 style={{ fontSize: "1.02rem", fontWeight: 700, margin: "0 0 0.75rem", color: "#1c1917" }}>
                  Perbandingan &amp; Kurasi Kata #{selectedWordId}
                </h2>

                <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem", marginBottom: "1rem" }}>
                  {wordVersions.length === 0 ? (
                    <span style={{ fontSize: "0.82rem", color: "#78716c" }}>Belum ada data terjemah tersimpan.</span>
                  ) : (
                    wordVersions.map((wv) => (
                      <div
                        key={wv.source.code || wv.source.name}
                        style={{
                          padding: "0.55rem 0.7rem",
                          borderRadius: 8,
                          background: wv.source.code === "tadrij_editorial_id" ? "#fffbeb" : "#fafaf9",
                          border: "1px solid #e7e5e4",
                        }}
                      >
                        <div style={{ fontSize: "0.73rem", fontWeight: 700, color: "#57534e" }}>
                          {wv.source.display_name || wv.source.name}
                        </div>
                        <div style={{ fontSize: "0.9rem", color: "#1c1917", marginTop: "0.15rem" }}>
                          {wv.translation}
                        </div>
                      </div>
                    ))
                  )}
                </div>

                <form onSubmit={handleSaveEditorial} style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
                  <label style={{ fontSize: "0.82rem", fontWeight: 700, color: "#1c1917" }}>
                    Terjemah Kurasi Tadrij (`tadrij_editorial_id`)
                    <input
                      type="text"
                      value={draftTranslation}
                      onChange={(e) => setDraftTranslation(e.target.value)}
                      placeholder="Masukkan terjemah per kata..."
                      style={{
                        display: "block",
                        width: "100%",
                        marginTop: "0.35rem",
                        padding: "0.55rem 0.7rem",
                        borderRadius: 8,
                        border: "1px solid #d6cfc2",
                        fontSize: "0.9rem",
                        boxSizing: "border-box",
                      }}
                    />
                  </label>
                  <button
                    type="submit"
                    disabled={saving || !draftTranslation.trim()}
                    style={{
                      padding: "0.55rem 0.9rem",
                      borderRadius: 8,
                      border: "none",
                      background: "#0f766e",
                      color: "#fff",
                      fontWeight: 700,
                      fontSize: "0.86rem",
                      cursor: saving ? "wait" : "pointer",
                    }}
                  >
                    {saving ? "Menyimpan..." : "Simpan Kurasi Editorial"}
                  </button>
                  {saveMessage && (
                    <span style={{ fontSize: "0.8rem", color: "#0f766e", fontWeight: 600 }}>{saveMessage}</span>
                  )}
                </form>
              </div>
            )}
          </aside>
        </div>
        </>
      )}
    </main>
  );
}
