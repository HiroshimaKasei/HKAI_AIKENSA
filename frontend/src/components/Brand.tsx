// Wordmarks in the HIROSHIMA KASEI logo style: capital letters alternating brand blue / red.
import { Box, useComputedColorScheme } from "@mantine/core";
import { useState } from "react";
import { BRAND, COMPANY_LOGO_URL } from "@/brand";

export function Wordmark({ text, size = 24, spacing = 0.06 }: { text: string; size?: number; spacing?: number }) {
  const dark = useComputedColorScheme("dark") === "dark";
  const colours = dark ? [BRAND.blueOnDark, BRAND.redOnDark] : [BRAND.blue, BRAND.red];
  let i = 0;
  return (
    <Box
      component="span"
      aria-label={text}
      style={{
        fontSize: size,
        fontWeight: 800,
        letterSpacing: `${spacing}em`,
        lineHeight: 1,
        whiteSpace: "nowrap",
        fontFamily: "'Segoe UI', 'Arial', sans-serif",
      }}
    >
      {[...text].map((ch, k) => {
        if (ch === " ") return <span key={k}>&nbsp;</span>;
        const colour = colours[i++ % 2];
        return (
          <span key={k} aria-hidden style={{ color: colour }}>
            {ch}
          </span>
        );
      })}
    </Box>
  );
}

/** The company logo image when installed in frontend/public/brand/, otherwise the company name in the logo style. */
export function CompanyLogo({ height = 22 }: { height?: number }) {
  const [missing, setMissing] = useState(false);
  if (missing) return <Wordmark text="HIROSHIMA KASEI" size={Math.round(height * 0.62)} spacing={0.04} />;
  return <img src={COMPANY_LOGO_URL} alt="HIROSHIMA KASEI" style={{ height, display: "block" }} onError={() => setMissing(true)} />;
}
