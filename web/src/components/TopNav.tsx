"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";

const EXPLORE_ITEMS = [
  { href: "/frequency", label: "Frekuensi Kata", desc: "Statistik kata, akar & variasi bentuk" },
  { href: "/context", label: "Konteks & Semantik", desc: "Collocations & nuansa terjemahan" },
  { href: "/sarf", label: "Sarf Explorer", desc: "Wazan fi‘il (Form I–X) & tashrif" },
  { href: "/knowledge", label: "Knowledge Engine", desc: "Semantic network, tema, tafsir & catatan" },
];

export default function TopNav() {
  const pathname = usePathname();
  const [exploreOpen, setExploreOpen] = useState(false);

  const isExploreActive = EXPLORE_ITEMS.some((it) => pathname?.startsWith(it.href));

  const linkStyle = (active: boolean) => ({
    padding: "0.38rem 0.78rem",
    borderRadius: 8,
    textDecoration: "none",
    fontSize: "0.86rem",
    fontWeight: active ? 700 : 600,
    color: active ? "#0f766e" : "#44403c",
    background: active ? "#f0fdfa" : "transparent",
    border: active ? "1px solid #99f6e4" : "1px solid transparent",
  });

  return (
    <nav
      aria-label="Navigasi Utama"
      style={{
        position: "sticky",
        top: 0,
        zIndex: 50,
        background: "rgba(255, 253, 249, 0.96)",
        backdropFilter: "blur(8px)",
        borderBottom: "1px solid #e7e5e4",
      }}
    >
      <div
        style={{
          maxWidth: 1120,
          margin: "0 auto",
          padding: "0.55rem 1rem",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "0.75rem",
          flexWrap: "wrap",
        }}
      >
        <a
          href="/"
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "0.45rem",
            textDecoration: "none",
            color: "#1c1917",
            fontWeight: 800,
            fontSize: "1rem",
          }}
        >
          <span
            style={{
              display: "inline-block",
              padding: "0.15rem 0.45rem",
              borderRadius: 6,
              background: "#7c5c32",
              color: "#fff",
              fontSize: "0.74rem",
              letterSpacing: "0.04em",
            }}
          >
            TADRIJ
          </span>
          <span>Digital Mushaf</span>
        </a>

        <div style={{ display: "flex", alignItems: "center", gap: "0.25rem", flexWrap: "wrap" }}>
          <a href="/mushaf" style={linkStyle(pathname === "/mushaf")}>
            Mushaf
          </a>
          <a href="/tarjim" style={linkStyle(pathname === "/tarjim")}>
            Tarjim
          </a>
          <a href="/learn" style={linkStyle(pathname === "/learn")}>
            Belajar
          </a>

          <div
            style={{ position: "relative" }}
            onMouseLeave={() => setExploreOpen(false)}
          >
            <button
              type="button"
              onClick={() => setExploreOpen((o) => !o)}
              style={{
                ...linkStyle(isExploreActive),
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: "0.3rem",
              }}
            >
              <span>Eksplorasi</span>
              <span style={{ fontSize: "0.7rem" }}>▾</span>
            </button>

            {exploreOpen && (
              <div
                style={{
                  position: "absolute",
                  right: 0,
                  top: "100%",
                  marginTop: "0.25rem",
                  width: 260,
                  background: "#fff",
                  border: "1px solid #e7e5e4",
                  borderRadius: 12,
                  boxShadow: "0 10px 25px rgba(0,0,0,0.08)",
                  padding: "0.4rem",
                  display: "flex",
                  flexDirection: "column",
                  gap: "0.2rem",
                }}
              >
                {EXPLORE_ITEMS.map((item) => {
                  const active = pathname === item.href;
                  return (
                    <a
                      key={item.href}
                      href={item.href}
                      onClick={() => setExploreOpen(false)}
                      style={{
                        display: "block",
                        padding: "0.5rem 0.65rem",
                        borderRadius: 8,
                        textDecoration: "none",
                        background: active ? "#f0fdfa" : "transparent",
                        color: active ? "#0f766e" : "#1c1917",
                      }}
                    >
                      <div style={{ fontWeight: 700, fontSize: "0.85rem" }}>{item.label}</div>
                      <div style={{ fontSize: "0.74rem", color: "#78716c" }}>{item.desc}</div>
                    </a>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    </nav>
  );
}
