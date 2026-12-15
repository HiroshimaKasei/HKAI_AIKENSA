// あい-ちゃん, the face of the AI assistant: an original character with one big eye (the AIKENSA iris). Pure SVG + CSS
// (aichan.css): nothing is loaded, and every movement stops while an inspection runs.
import "./aichan.css";

import { type Ref, useId } from "react";

/** think / talk = while she answers; wait = an inspection runs; sleep = she cannot answer now. */
export type Mood = "idle" | "think" | "talk" | "wait" | "sleep";

export function AiChan({ size = 100, mood = "idle", eye }: { size?: number; mood?: Mood; eye?: Ref<SVGGElement> }) {
  const id = useId().replace(/[^\w-]/g, "");
  const url = (name: string) => `url(#${id}-${name})`;
  return (
    <svg className="aichan" data-mood={mood} width={size} height={size * 1.2} viewBox="0 0 120 144" aria-hidden>
      <defs>
        <linearGradient id={`${id}-hair`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#7CC6EE" />
          <stop offset="1" stopColor="#2F7FB5" />
        </linearGradient>
        <linearGradient id={`${id}-dress`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#FFFFFF" />
          <stop offset="1" stopColor="#CFE8F7" />
        </linearGradient>
        <radialGradient id={`${id}-iris`} cx="0.5" cy="0.62" r="0.6">
          <stop offset="0" stopColor="#C9F8FF" />
          <stop offset="0.5" stopColor="#2CC2F2" />
          <stop offset="1" stopColor="#0D4A70" />
        </radialGradient>
        <clipPath id={`${id}-ball`}>
          <ellipse cx="60" cy="63" rx="23" ry="24" />
        </clipPath>
      </defs>
      <ellipse className="aichan-shadow" cx="60" cy="140" rx="22" ry="3" fill="#0A1B29" opacity=".18" />
      <g className="aichan-float" stroke="#1B4F74" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round">
        <path className="aichan-tail left" d="M20 46C2 50-3 84 8 106C13 100 16 98 20 98C28 84 32 68 30 54Z" fill={url("hair")} />
        <path className="aichan-tail right" d="M100 46C118 50 123 84 112 106C107 100 104 98 100 98C92 84 88 68 90 54Z" fill={url("hair")} />
        <path d="M53 122v8M67 122v8" stroke="#F3C9B5" strokeWidth="5" />
        <path d="M50 131h6M64 131h6" stroke="#E2556B" strokeWidth="6" />
        <path className="aichan-arm" d="M45 103C36 106 32 111 31 116" fill="none" stroke="#FBE3D6" strokeWidth="6" />
        <path className="aichan-wave" d="M75 103C84 105 89 101 93 95" fill="none" stroke="#FBE3D6" strokeWidth="6" />
        <path d="M47 94H73L86 120C82 125 77 121 73 124C68 127 64 122 60 125C56 122 52 127 47 124C43 121 38 125 34 120Z" fill={url("dress")} />
        <path d="M39 113C50 118 70 118 81 113" fill="none" stroke="#6DB9E6" />
        <ellipse cx="60" cy="54" rx="45" ry="44" fill={url("hair")} />
        <ellipse cx="60" cy="62" rx="38" ry="36" fill="#FFF1E8" stroke="none" />
        <path
          d="M16 58C14 26 36 9 60 9C84 9 106 26 104 58C102 48 98 41 92 36C88 41 82 42 76 34C70 42 58 42 52 33C46 42 36 43 29 37C22 42 18 49 16 58Z"
          fill={url("hair")}
        />
        <path d="M34 22C42 15 52 13 60 14" fill="none" stroke="#fff" strokeWidth="3.5" opacity=".6" />
        <g fill="#FF8FA3" stroke="none" opacity=".7">
          <ellipse cx="31" cy="82" rx="6" ry="3.6" />
          <ellipse cx="89" cy="82" rx="6" ry="3.6" />
        </g>
        {/* the eye: white, iris (looks around), lid, lashes */}
        <g className="aichan-eye" transform="translate(60 64) scale(1.16) translate(-60 -64)">
          <ellipse cx="60" cy="63" rx="23" ry="24" fill="#fff" />
          <g clipPath={url("ball")} stroke="none">
            <g ref={eye} className="aichan-look">
              <g className="aichan-iris">
                <circle cx="60" cy="65" r="16.5" fill={url("iris")} stroke="#0A3550" strokeWidth="1.6" />
                <circle cx="60" cy="65" r="12.5" fill="none" stroke="#E6FCFF" strokeWidth="1.2" strokeDasharray="4 2.4" opacity=".75" />
                <circle cx="60" cy="65" r="7.5" fill="#06202F" />
                <circle cx="53.5" cy="57.5" r="5" fill="#fff" />
                <circle cx="67" cy="72" r="2.6" fill="#fff" opacity=".9" />
              </g>
            </g>
            <path d="M36 52C44 38 76 38 84 52V36H36Z" fill="#0A1B29" opacity=".13" />
            <rect className="aichan-lid" x="34" y="36" width="52" height="54" fill="#FFE3D3" />
          </g>
          <path d="M36 58C40 32 80 32 84 58" fill="none" stroke="#0E2F46" strokeWidth="4.2" />
          <path d="M37 53L28 49M41 45L34 38M79 45L86 38M83 53L92 49" fill="none" stroke="#0E2F46" strokeWidth="3" />
        </g>
        <path className="aichan-closed" d="M37 66C44 77 76 77 83 66M41 72L35 78M50 76L47 83M70 76L73 83M79 72L85 78" fill="none" stroke="#0E2F46" strokeWidth="3.6" />
        <path className="aichan-smile" d="M55 91C57 94.5 63 94.5 65 91" fill="none" stroke="#B23A50" strokeWidth="2.2" />
        <ellipse className="aichan-mouth" cx="60" cy="92" rx="4" ry="3" fill="#B23A50" stroke="none" />
        {/* ribbons */}
        <g fill="#FF7A93" stroke="#B23A50" strokeWidth="1.8">
          <path d="M60 11C52 1 42 0 41 7C40 14 50 17 60 11C70 17 80 14 79 7C78 0 68 1 60 11Z" />
          <circle cx="60" cy="11" r="4" fill="#FFB3C1" />
          <circle cx="20" cy="49" r="5" />
          <circle cx="100" cy="49" r="5" />
          <path d="M60 101C55 95 50 96 50 100C50 104 55 105 60 101C65 105 70 104 70 100C70 96 65 95 60 101Z" />
        </g>
        <g className="aichan-dots" fill="#2F7FB5" stroke="#fff" strokeWidth="1">
          <circle cx="96" cy="16" r="3" />
          <circle cx="105" cy="9" r="4" />
          <circle cx="114" cy="2.5" r="2.4" />
        </g>
        <text className="aichan-zzz" x="92" y="20" fontSize="18" fontWeight="700" fill="#2F7FB5" stroke="none">
          z
        </text>
      </g>
    </svg>
  );
}
