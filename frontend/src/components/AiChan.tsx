// あい-ちゃん, the face of the AI assistant: an original character made from the HIROSHIMA KASEI symbol. Its two arcs and
// its point are her hair, its swallow tails end her dress (she has no feet, she floats). One big eye: the AIKENSA iris.
// Pure SVG + CSS (aichan.css): nothing is loaded, and every movement stops while an
// inspection runs.
import "./aichan.css";

import { type Ref, useId } from "react";

/** listen = talking mode, her name was called; think / talk = while she answers; wait = an inspection runs; sleep = she
 * cannot answer now. */
export type Mood = "idle" | "listen" | "think" | "talk" | "wait" | "sleep";

// one arc of the company symbol, traced in a field of 180 × 180 (the other one is its mirror image)
const ARC = "M82 26A71.5 71.5 0 0 0 52 157C62 163 75 167 88 167.5C75 165.5 63 161 54 154C38 142 29.5 126 29.5 108C29.5 78 48 55 74 49.5Z";
const MIRROR = "translate(180 0) scale(-1 1)";
const RED = "#B81C27";
const LINE = "#7A0F19";

export function AiChan({ size = 100, mood = "idle", eye }: { size?: number; mood?: Mood; eye?: Ref<SVGGElement> }) {
  const id = useId().replace(/[^\w-]/g, "");
  const url = (name: string) => `url(#${id}-${name})`;
  return (
    <svg className="aichan" data-mood={mood} width={size} height={size * 1.2} viewBox="0 0 120 144" aria-hidden>
      <defs>
        <linearGradient id={`${id}-hair`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#DB3441" />
          <stop offset="1" stopColor={RED} />
        </linearGradient>
        <linearGradient id={`${id}-dress`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#3C6FC4" />
          <stop offset="1" stopColor="#1F3F86" />
        </linearGradient>
        <linearGradient id={`${id}-wing`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#FFFFFF" />
          <stop offset="1" stopColor="#CFE0F7" />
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
      <ellipse className="aichan-shadow" cx="60" cy="141" rx="18" ry="2.4" fill="#0A1B29" opacity=".18" />
      <g className="aichan-lean">
        <g className="aichan-float" stroke={LINE} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round">
          {/* swallow wings and the two tails of the symbol, behind her */}
          <path className="aichan-wing left" d="M49 104C40 92 22 86 4 93C10 97 13 100 15 104C18 105 20 106.5 22 109C32 114 43 114 50 111Z" fill={url("wing")} />
          <path className="aichan-wing right" d="M71 104C80 92 98 86 116 93C110 97 107 100 105 104C102 105 100 106.5 98 109C88 114 77 114 70 111Z" fill={url("wing")} />
          <g className="aichan-tails">
            <path d="M55 117C61 124 68 131 80 136C69 136 58 131 51 121Z" fill={url("hair")} />
            <path d="M65 117C59 124 52 131 40 136C51 136 62 131 69 121Z" fill={url("hair")} />
          </g>
          {/* the arcs of the symbol are her hair, all around her face */}
          <g transform="translate(-2.1 -7.5) scale(.69)" fill={url("hair")} strokeWidth="2.6">
            <path d={ARC} />
            <path d={ARC} transform={MIRROR} />
          </g>
          <path className="aichan-arm" d="M47 103C40 106 36 110 34 115" fill="none" stroke="#FFD9BF" strokeWidth="5.4" />
          <path className="aichan-wave" d="M73 103C81 105 86 101 90 95" fill="none" stroke="#FFD9BF" strokeWidth="5.4" />
          <path d="M49 94H71C75 102 78 110 79 118C74 123 68 124 60 124C52 124 46 123 41 118C42 110 45 102 49 94Z" fill={url("dress")} stroke="#1B3570" />
          <path d="M42 115.5C53 120 67 120 78 115.5" fill="none" stroke="#fff" strokeWidth="2" />
          <path d="M50 94C51 100 55 103 60 105C65 103 69 100 70 94Z" fill="#fff" stroke="#1B3570" strokeWidth="1.4" />
          <circle cx="60" cy="109.5" r="2" fill="#FFC83D" stroke="none" />
          <path d="M49 96C44 98 41 101 39.5 105L45 109C47 106 49 104 51 103Z" fill={url("dress")} stroke="#1B3570" strokeWidth="1.4" />
          <path d="M71 96C76 98 80 99 83 98L84 104.5C79 106 73 106 69 103Z" fill={url("dress")} stroke="#1B3570" strokeWidth="1.4" />
          <ellipse cx="60" cy="56" rx="42" ry="40" fill="#A21520" stroke="none" />
          <ellipse cx="60" cy="62" rx="38.5" ry="35.5" fill="#FFE6D3" stroke="none" />
          {/* her fringe: the arcs again, with the point of the symbol between them */}
          <path
            d="M18 66C10 30 34 10.5 54.5 10.500C56 6.5 58 3 60 .5C62 3 64 6.5 65.5 10.500C86 10.5 110 30 102 66C100 52 93 41 81 35C77 33 73 31.5 69 31C69.5 36 66 43 60 48C54 43 50.5 36 51 31C47 31.5 43 33 39 35C27 41 20 52 18 66Z"
            fill={url("hair")}
          />
          <path d="M28 31C34 22 43 17 51 15.5" fill="none" stroke="#fff" strokeWidth="3.4" opacity=".5" />
          <g fill="#FF8FA3" stroke="none" opacity=".65">
            <ellipse cx="30" cy="80" rx="5.6" ry="3.4" />
            <ellipse cx="90" cy="80" rx="5.6" ry="3.4" />
          </g>
          {/* the eye: white, iris (looks around), lid, lashes */}
          <g className="aichan-eye" transform="translate(60 66) scale(1.08) translate(-60 -64)">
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
              <path d="M36 52C44 38 76 38 84 52V36H36Z" fill="#3A0A10" opacity=".13" />
              <rect className="aichan-lid" x="34" y="36" width="52" height="54" fill="#FFD3B8" />
            </g>
            <path d="M36 58C40 32 80 32 84 58" fill="none" stroke="#4A0E16" strokeWidth="4" />
            <path d="M37 53L29 50M83 53L91 50" fill="none" stroke="#4A0E16" strokeWidth="3" />
          </g>
          <path className="aichan-closed" d="M37 66C44 77 76 77 83 66M41 72L35 78M50 76L47 83M70 76L73 83M79 72L85 78" fill="none" stroke="#4A0E16" strokeWidth="3.6" />
          <path className="aichan-smile" d="M55.5 92C57.5 95 62.5 95 64.5 92" fill="none" stroke={RED} strokeWidth="2.2" />
          {/* opens with the sound of her voice (voicePlayer.ts); without a sound, while she writes, it just moves */}
          <g className="aichan-mouth" stroke="none">
            <ellipse cx="60" cy="92.5" rx="9.5" ry="7.5" fill="#7A0F19" />
            <ellipse cx="60" cy="96.2" rx="6" ry="3.2" fill="#FF8FA3" />
          </g>
          <g className="aichan-dots" fill={RED} stroke="#fff" strokeWidth="1">
            <circle cx="97" cy="17" r="3" />
            <circle cx="106" cy="10" r="4" />
            <circle cx="115" cy="3.5" r="2.4" />
          </g>
          <g className="aichan-hear" fill="none" stroke="#17A673" strokeWidth="3.4">
            <path d="M110 46C115 55 115 67 110 76M10 46C5 55 5 67 10 76" />
            <path d="M117 40C124 53 124 69 117 82M3 40C-4 53-4 69 3 82" />
          </g>
          <text className="aichan-zzz" x="94" y="20" fontSize="18" fontWeight="700" fill={RED} stroke="none">
            z
          </text>
        </g>
        {/* only while she flies: small points of the symbol stay behind her */}
        <g className="aichan-trail" fill="#E8505B" stroke="none">
          <path d="M44 128l2.2 4.5-2.2 4.5-2.2-4.500Z" />
          <path d="M60 132l2.6 5-2.6 5-2.6-5Z" />
          <path d="M76 127l1.9 4-1.9 4-1.9-4Z" />
        </g>
      </g>
    </svg>
  );
}
