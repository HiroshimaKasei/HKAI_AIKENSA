// The pieces of あい-ちゃん's outfits and animations, drawn in her field of 120 × 144 (AiChan.tsx): hats, things in
// her hand, collars, patterns of the dress, and what flies around her during an animation. Plain SVG, no pictures.
import type { CSSProperties, ReactElement } from "react";

import type { Fx } from "./actions";
import type { Face, Hat, Item, Outfit, Pattern } from "./outfits";

const DARK = "#2B1D1D";
export const MIRROR = "translate(120 0) scale(-1 1)";

/** A star with ``n`` points around (cx, cy). */
export function star(cx: number, cy: number, r: number, inner = r * 0.45, n = 5): string {
  const pts: string[] = [];
  for (let i = 0; i < n * 2; i++) {
    const a = (Math.PI * i) / n - Math.PI / 2;
    const rr = i % 2 ? inner : r;
    pts.push(`${(cx + rr * Math.cos(a)).toFixed(2)} ${(cy + rr * Math.sin(a)).toFixed(2)}`);
  }
  return `M${pts.join("L")}Z`;
}
const heart = (cx: number, cy: number, s: number) =>
  `M${cx} ${cy + s * 0.55}C${cx - s} ${cy - s * 0.1} ${cx - s * 0.75} ${cy - s} ${cx - s * 0.32} ${cy - s}C${cx - s * 0.12} ${cy - s} ${cx} ${cy - s * 0.85} ${cx} ${cy - s * 0.7}C${cx} ${cy - s * 0.85} ${cx + s * 0.12} ${cy - s} ${cx + s * 0.32} ${cy - s}C${cx + s * 0.75} ${cy - s} ${cx + s} ${cy - s * 0.1} ${cx} ${cy + s * 0.55}Z`;

function Flower({
  x,
  y,
  r,
  color,
  center = "#FFD43B",
}: {
  x: number;
  y: number;
  r: number;
  color: string;
  center?: string;
}) {
  return (
    <g>
      {[0, 72, 144, 216, 288].map((a) => (
        <circle
          key={a}
          cx={x + r * Math.cos((a * Math.PI) / 180 - Math.PI / 2)}
          cy={y + r * Math.sin((a * Math.PI) / 180 - Math.PI / 2)}
          r={r * 0.85}
          fill={color}
        />
      ))}
      <circle cx={x} cy={y} r={r * 0.6} fill={center} />
    </g>
  );
}

function Sakura({ x, y, r, color = "#FFB7CE" }: { x: number; y: number; r: number; color?: string }) {
  return (
    <g fill={color} stroke="#D86A8E" strokeWidth={0.6}>
      {[0, 72, 144, 216, 288].map((a) => (
        <ellipse key={a} cx={x} cy={y - r * 0.62} rx={r * 0.42} ry={r * 0.62} transform={`rotate(${a} ${x} ${y})`} />
      ))}
      <circle cx={x} cy={y} r={r * 0.25} fill="#E05A87" stroke="none" />
    </g>
  );
}

function Snowflake({ x, y, r, color }: { x: number; y: number; r: number; color: string }) {
  return (
    <g stroke={color} strokeWidth={r * 0.22} strokeLinecap="round" fill="none">
      {[0, 60, 120].map((a) => (
        <path
          key={a}
          d={`M${x} ${y - r}V${y + r}M${x - r * 0.3} ${y - r * 0.75}L${x} ${y - r * 0.45}L${x + r * 0.3} ${y - r * 0.75}`}
          transform={`rotate(${a} ${x} ${y})`}
        />
      ))}
    </g>
  );
}

// ---------------------------------------------------------------- patterns of the dress
export function PatternDef({ id, pattern, color }: { id: string; pattern: Pattern; color: string }) {
  const p = (w: number, h: number, body: ReactElement, rotate = 0) => (
    <pattern
      id={id}
      width={w}
      height={h}
      patternUnits="userSpaceOnUse"
      patternTransform={rotate ? `rotate(${rotate})` : undefined}
    >
      {body}
    </pattern>
  );
  switch (pattern) {
    case "dots":
      return p(7, 7, <circle cx={3.5} cy={3.5} r={1.3} fill={color} />);
    case "stripes":
      return p(8, 6, <rect width={8} height={2} fill={color} />);
    case "vstripes":
      return p(10, 8, <rect x={4} width={2} height={8} fill={color} />);
    case "check":
      return p(8, 8, <path d="M0 0h4v4H0zM4 4h4v4H4z" fill={color} opacity={0.45} />);
    case "stars":
      return p(11, 11, <path d={star(5.5, 5.5, 2.4)} fill={color} />);
    case "hearts":
      return p(10, 10, <path d={heart(5, 5.5, 2.6)} fill={color} />);
    case "sakura":
      return p(13, 13, <Sakura x={6.5} y={6.5} r={3} color={color} />);
    case "snow":
      return p(11, 11, <Snowflake x={5.5} y={5.5} r={2.8} color={color} />);
    case "waves":
      return p(8, 5, <path d="M0 5A4 4 0 0 1 8 5M2 5A2 2 0 0 1 6 5" fill="none" stroke={color} strokeWidth={0.8} />);
    case "tiger":
      return p(9, 9, <rect width={3} height={9} fill={color} />, 30);
    case "leaves":
      return p(12, 12, <path d={star(6, 6, 3, 1.5)} fill={color} />);
    case "fireworks":
      return p(
        14,
        14,
        <g stroke={color} strokeWidth={0.8} strokeLinecap="round">
          {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => (
            <path key={a} d="M7 5V2" transform={`rotate(${a} 7 7)`} />
          ))}
        </g>,
      );
  }
}

// ---------------------------------------------------------------- collar, sash, ribbons on the dress
const DRESS = "M49 94H71C75 102 78 110 79 118C74 123 68 124 60 124C52 124 46 123 41 118C42 110 45 102 49 94Z";
export const DRESS_PATH = DRESS;

export function DressExtras({ o }: { o: Outfit }) {
  const collar = o.collar ?? "bib";
  const cc = o.collarColor ?? "#FFFFFF";
  return (
    <g strokeWidth={1.2} stroke={o.edge}>
      {o.apron && (
        <g>
          <path d="M52 104L50 96M68 104L70 96" stroke={o.apron} strokeWidth={2} />
          <path d="M51 104H69L71.5 120C64 123 56 123 48.5 120Z" fill={o.apron} stroke="#9AA5B1" strokeWidth={1} />
        </g>
      )}
      {o.trim !== null && !o.fur && (
        <path d="M42 115.5C53 120 67 120 78 115.5" fill="none" stroke={o.trim ?? "#fff"} strokeWidth={2} />
      )}
      {o.fur && (
        <g fill="#FFFFFF" stroke="#C9D3DC" strokeWidth={1}>
          <path d="M57 101H63V118H57Z" />
          <path d="M40 115C52 121 68 121 80 115L81 121C70 127 50 127 39 121Z" />
          <path d="M47 93C53 99 67 99 73 93C74 98 67 103 60 103C53 103 46 98 47 93Z" />
        </g>
      )}
      {o.obi && (
        <g>
          <path d="M44 104C52 106.5 68 106.5 76 104L77.6 112C68 114.5 52 114.5 42.4 112Z" fill={o.obi[0]} />
          <path d="M43.5 108.5C52 111 68 111 76.5 108.5" fill="none" stroke={o.obi[1]} strokeWidth={1.6} />
          <circle cx={60} cy={110.5} r={2} fill={o.obi[1]} />
        </g>
      )}
      {collar === "bib" && <path d="M50 94C51 100 55 103 60 105C65 103 69 100 70 94Z" fill={cc} strokeWidth={1.4} />}
      {collar === "sailor" && (
        <g>
          <path
            d="M47 94L39 103C46 106 53 108 60 112C67 108 74 106 81 103L73 94C69 100 65 103 60 105C55 103 51 100 47 94Z"
            fill={cc}
          />
          <path
            d="M42.5 102.6C48.5 105 54 107 60 110.3C66 107 71.5 105 77.5 102.6"
            fill="none"
            stroke={o.dress[0]}
            strokeWidth={1}
          />
        </g>
      )}
      {collar === "kimono" && (
        <g fill={cc} strokeWidth={0.9}>
          <path d="M50 94H53.5L61.5 105.5L59.5 107.5Z" />
          <path d="M66.5 94H70.5L57 113L53.5 111Z" />
        </g>
      )}
      {collar === "coat" && (
        <g fill={cc}>
          <path d="M50 94L55.5 107L60 100Z" />
          <path d="M70 94L64.5 107L60 100Z" />
          <path d="M60 100V122" fill="none" />
        </g>
      )}
      {o.tie && <path d="M58.5 100H61.5L62.6 103L60 115L57.4 103Z" fill={o.tie} strokeWidth={0.9} />}
      {o.bow && (
        <g fill={o.bow} strokeWidth={0.9}>
          <path d="M60 104C54 99 50 100.5 50.5 104C51 107.5 55 108 60 104Z" />
          <path d="M60 104C66 99 70 100.5 69.5 104C69 107.5 65 108 60 104Z" />
          <circle cx={60} cy={104} r={1.8} />
        </g>
      )}
      {o.button !== null && !o.bow && !o.tie && !o.obi && !o.fur && (
        <circle cx={60} cy={109.5} r={2} fill={o.button ?? "#FFC83D"} stroke="none" />
      )}
    </g>
  );
}

export function Scarf({ color }: { color: string }) {
  return (
    <g fill={color} stroke="#00000055" strokeWidth={1}>
      <path d="M48 98L43.5 114L50.5 113.5L54 100Z" />
      <path d="M45 92C52 98.5 68 98.5 75 92L76.5 99C68 104.5 52 104.5 43.5 99Z" />
    </g>
  );
}

export function Cape({ color }: { color: string }) {
  return (
    <path
      d="M48 96C38 108 33 122 29 133C46 137 74 137 91 133C87 122 82 108 72 96Z"
      fill={color}
      stroke="#00000066"
      strokeWidth={1.4}
    />
  );
}

// ---------------------------------------------------------------- hats and hair pins
export function HatShape({ hat, o }: { hat: Hat; o: Outfit }) {
  const s = { strokeWidth: 1.4, strokeLinejoin: "round" as const, strokeLinecap: "round" as const };
  switch (hat) {
    case "santa":
      return (
        <g {...s} stroke="#6B0F1A">
          <path d="M26 24C26 4 46-6 64-6C82-6 96 2 104 14L98 18C94 12 90 9 86 8C92 13 94 19 94 24Z" fill="#E02F44" />
          <path
            d="M22 26C30 14 90 14 98 26C98 31 94 33 90 32C76 26 44 26 30 32C26 33 22 31 22 26Z"
            fill="#fff"
            stroke="#C9D3DC"
          />
          <circle cx={102} cy={18} r={6} fill="#fff" stroke="#C9D3DC" />
        </g>
      );
    case "antlers":
      return (
        <g fill="none" stroke="#7A4A22" strokeWidth={4} strokeLinecap="round">
          {["", MIRROR].map((t) => (
            <path
              key={t}
              transform={t || undefined}
              d="M40 18C37 9 34 2 30-6M35 5C30 3 26 4 22 1M32-1C30-5 31-9 34-12"
            />
          ))}
        </g>
      );
    case "kanzashi":
      return (
        <g {...s} stroke="#B03A60">
          <path d="M93 28L96 44M89 29L90 40" stroke="#C9A227" strokeWidth={1.2} />
          <circle cx={96} cy={45} r={1.8} fill="#E03131" stroke="none" />
          <circle cx={90} cy={41} r={1.6} fill="#F2C94C" stroke="none" />
          <Flower x={90} y={24} r={4.4} color="#FF8FB1" />
          <Flower x={81} y={16} r={3} color="#FFFFFF" center="#E05A87" />
        </g>
      );
    case "witch":
      return (
        <g {...s} stroke="#140A24">
          <ellipse cx={60} cy={20} rx={52} ry={9} fill="#2A1647" />
          <path d="M34 18C40 0 50-18 70-30C64-18 68-2 86 18Z" fill="#3B2266" />
          <path d="M36 12C50 16 72 16 84 12L86 18C72 22 48 22 34 18Z" fill="#F28C28" />
          <rect x={55} y={13} width={8} height={7} rx={1} fill="#FFD43B" />
        </g>
      );
    case "catEars":
      return (
        <g {...s} stroke="#00000088">
          {["", MIRROR].map((t) => (
            <g key={t} transform={t || undefined}>
              <path d="M24 32L28 4L50 18Z" fill={o.dress[1]} />
              <path d="M29 26L31 11L44 19Z" fill="#FF9FB8" stroke="none" />
            </g>
          ))}
        </g>
      );
    case "kabuto":
      return (
        <g {...s} stroke="#0F1E3D">
          <path d="M22 26L16 36L30 30ZM98 26L104 36L90 30Z" fill="#2A4D8F" />
          <path d="M22 26L60-2L98 26Z" fill="#2A4D8F" />
          <path d="M52 10C46 2 40-6 34-14M68 10C74 2 80-6 86-14" fill="none" stroke="#F2C94C" strokeWidth={3.6} />
          <path d="M48 22L60 10L72 22Z" fill="#F2C94C" />
        </g>
      );
    case "bunny":
      return (
        <g {...s} stroke="#9AA3B5">
          {[
            [46, -14],
            [74, 14],
          ].map(([x, a]) => (
            <g key={x} transform={`rotate(${a} ${x} 14)`}>
              <ellipse cx={x} cy={-6} rx={7.5} ry={20} fill="#fff" />
              <ellipse cx={x} cy={-4} rx={3.4} ry={14} fill="#FFB3C6" stroke="none" />
            </g>
          ))}
        </g>
      );
    case "horns":
      return (
        <g {...s} stroke="#7A5C00">
          {["", MIRROR].map((t) => (
            <g key={t} transform={t || undefined}>
              <path d="M35 17L40-7L50 13Z" fill="#FFF3C4" />
              <path d="M37.5 8L46 9M39 1L44 2" stroke="#2B2200" />
            </g>
          ))}
        </g>
      );
    case "crown":
      return (
        <g {...s} stroke="#8A6A00">
          <path d="M36 16L38-4L48 8L60-8L72 8L82-4L84 16Z" fill="#F2C94C" />
          <circle cx={60} cy={6} r={3} fill="#E03131" />
          <circle cx={45} cy={11} r={2.2} fill="#3C6FC4" />
          <circle cx={75} cy={11} r={2.2} fill="#2E9E44" />
        </g>
      );
    case "flowers": {
      const at: [number, number][] = [
        [27, 28],
        [35, 18],
        [46, 12],
        [74, 12],
        [85, 18],
        [93, 28],
      ];
      const colors = ["#FF8FB1", "#FFD43B", "#FFFFFF", "#C3A6F5"];
      return (
        <g>
          {at.map(([x, y], i) => (
            <Flower key={x} x={x} y={y} r={3.2} color={colors[i % colors.length] ?? "#fff"} />
          ))}
        </g>
      );
    }
    case "sakuraPin":
      return (
        <g>
          <Sakura x={88} y={22} r={7} />
          <Sakura x={97} y={33} r={4.2} />
        </g>
      );
    case "beret":
      return (
        <g {...s} stroke="#00000088">
          <path d="M28 20C26 6 50-4 76-2C94 0 100 10 96 18C80 22 46 22 28 20Z" fill={o.dress[1]} />
          <path d="M64-3L65-8" stroke={o.dress[1]} strokeWidth={2.4} />
        </g>
      );
    case "helmet":
      return (
        <g {...s} stroke="#8A6A00">
          <path d="M24 28C24 2 96 2 96 28Z" fill="#F5C518" />
          <path d="M18 28C40 24 80 24 102 28L102 32C80 28 40 28 18 32Z" fill="#F5C518" />
          <path d="M60 4V26" fill="none" />
          <circle cx={60} cy={17} r={5} fill="#fff" stroke="none" />
          <path d="M58.6 13.5H61.4V15.6H63.5V18.4H61.4V20.5H58.6V18.4H56.5V15.6H58.6Z" fill="#2E9E44" stroke="none" />
        </g>
      );
    case "chef":
      return (
        <g {...s} stroke="#9AA5B1" fill="#fff">
          <circle cx={44} cy={2} r={12} />
          <circle cx={76} cy={2} r={12} />
          <circle cx={60} cy={-4} r={14} />
          <rect x={36} y={6} width={48} height={14} rx={4} />
        </g>
      );
    case "party":
      return (
        <g {...s} stroke="#5539A8" transform="rotate(10 62 10)">
          <path d="M46 16L62-26L78 16Z" fill="#FFD43B" />
          <path d="M51 3L71 3M55-8L67-8" stroke="#FF6FA8" strokeWidth={3} />
          <circle cx={62} cy={-27} r={4.5} fill="#FF6FA8" />
        </g>
      );
    case "graduation":
      return (
        <g {...s} stroke="#000">
          <path d="M38 18C38 8 82 8 82 18Z" fill="#1B1B24" />
          <path d="M16 6L60-8L104 6L60 20Z" fill="#1B1B24" />
          <path d="M60 6C80 8 96 10 100 24" fill="none" stroke="#F2C94C" strokeWidth={2} />
          <rect x={97.5} y={24} width={5} height={7} rx={1.4} fill="#F2C94C" stroke="none" />
        </g>
      );
    case "ribbon": {
      const c = o.bow ?? o.dress[1];
      return (
        <g {...s} stroke="#00000066" fill={c}>
          <path d="M84 14C74 2 66 6 68 14C70 22 78 20 84 14Z" />
          <path d="M84 14C94 2 102 6 100 14C98 22 90 20 84 14Z" />
          <path d="M84 14L80 27M84 14L90 27" fill="none" stroke={c} strokeWidth={2.6} />
          <circle cx={84} cy={14} r={3.2} />
        </g>
      );
    }
    case "headphones":
      return (
        <g {...s} stroke="#111">
          <path d="M20 52C20 0 100 0 100 52" fill="none" stroke="#22252E" strokeWidth={5} />
          <rect
            x={11}
            y={44}
            width={13}
            height={25}
            rx={5}
            fill={o.pattern ? (o.patternColor ?? "#EF476F") : "#EF476F"}
          />
          <rect
            x={96}
            y={44}
            width={13}
            height={25}
            rx={5}
            fill={o.pattern ? (o.patternColor ?? "#EF476F") : "#EF476F"}
          />
        </g>
      );
    case "straw":
      return (
        <g {...s} stroke="#8A6A2A">
          <ellipse cx={60} cy={20} rx={56} ry={10} fill="#E9C46A" />
          <path d="M34 18C34-2 86-2 86 18Z" fill="#E9C46A" />
          <path d="M35 12C50 16 70 16 85 12L86 18C70 21 50 21 34 18Z" fill="#D9425A" />
        </g>
      );
    case "tiara":
      return (
        <g {...s} stroke="#8A6A00">
          <path d="M40 18C46 10 54 8 60 2C66 8 74 10 80 18" fill="none" stroke="#F2C94C" strokeWidth={3} />
          <circle cx={60} cy={7} r={3.2} fill="#FF6FA8" />
          <circle cx={49} cy={12} r={1.8} fill="#7FD6F5" />
          <circle cx={71} cy={12} r={1.8} fill="#7FD6F5" />
        </g>
      );
    case "halo":
      return (
        <g fill="none">
          <ellipse cx={60} cy={-8} rx={26} ry={7} stroke="#FFF3B0" strokeWidth={8} opacity={0.5} />
          <ellipse cx={60} cy={-8} rx={26} ry={7} stroke="#FFD43B" strokeWidth={3.4} />
        </g>
      );
    case "beanie":
      return (
        <g {...s} stroke="#00000077">
          <path d="M22 30C20-2 100-2 98 30Z" fill={o.dress[0]} />
          <path d="M40 4V24M50 0V22M60-1V22M70 0V22M80 4V24" stroke="#ffffff55" />
          <path d="M20 26C40 20 80 20 100 26L100 34C80 28 40 28 20 34Z" fill={o.dress[1]} />
          <circle cx={60} cy={-4} r={7} fill="#fff" />
        </g>
      );
    case "hachimaki":
      return (
        <g {...s} stroke="#9AA5B1">
          <path d="M100 42L113 34M100 44L113 50" stroke="#fff" strokeWidth={3} />
          <path d="M19 40C38 26 82 26 101 40L101 47C82 33 38 33 19 47Z" fill="#fff" />
          <circle cx={60} cy={31.5} r={4.4} fill="#E03131" stroke="none" />
        </g>
      );
    case "starClip":
      return <path d={star(89, 22, 8)} fill="#FFD43B" stroke="#B8860B" strokeWidth={1.4} strokeLinejoin="round" />;
    case "sunflower":
      return (
        <g stroke="#B8860B" strokeWidth={0.8}>
          {Array.from({ length: 10 }, (_, i) => (
            <ellipse key={i} cx={88} cy={13} rx={2.6} ry={5} fill="#FFD23F" transform={`rotate(${i * 36} 88 20)`} />
          ))}
          <circle cx={88} cy={20} r={4.6} fill="#7A4A22" />
        </g>
      );
    case "heartBand":
      return (
        <g {...s}>
          <path d="M24 36C24 6 96 6 96 36" fill="none" stroke="#F27BA4" strokeWidth={3} />
          <path d="M44 12L40-2M76 12L80-2" stroke="#F27BA4" strokeWidth={1.6} />
          <path d={heart(40, -3, 6)} fill="#E03E62" stroke="#8E1D44" />
          <path d={heart(80, -3, 6)} fill="#FF8FB1" stroke="#8E1D44" />
        </g>
      );
    case "leafPin":
      return (
        <g>
          <path d="M88 22L93 31" stroke="#7A2E0E" strokeWidth={1.6} />
          <path d={star(88, 21, 9, 4.2)} fill="#E8590C" stroke="#8A2A06" strokeWidth={1.2} strokeLinejoin="round" />
        </g>
      );
    case "snowPin":
      return <Snowflake x={89} y={22} r={8} color="#5AB4E5" />;
    case "topHat":
      return (
        <g {...s} stroke="#000" transform="rotate(-8 60 10)">
          <path d="M42 16L44-22C54-25 66-25 76-22L78 16Z" fill="#1B1B24" />
          <path d="M43 8H77L77.4 13H42.6Z" fill="#B8152A" />
          <ellipse cx={60} cy={16} rx={31} ry={5} fill="#1B1B24" />
        </g>
      );
    case "cap":
      return (
        <g {...s} stroke="#00000088">
          <path d="M26 26C26 2 94 2 94 26Z" fill={o.collarColor ?? o.dress[1]} />
          <path d="M26 26C14 26 6 30 4 34C14 34 26 32 38 28Z" fill={o.collarColor ?? o.dress[1]} />
          <circle cx={60} cy={4} r={2.6} fill="#fff" />
        </g>
      );
    case "nightcap":
      return (
        <g {...s} stroke="#3D5E8F">
          <path d="M40 8C30 4 18 8 10 22L16 24C22 14 32 12 46 14Z" fill={o.dress[0]} />
          <path d="M26 24C26 6 94 6 94 24Z" fill={o.dress[0]} />
          <path d="M24 22C40 18 80 18 96 22L96 27C80 23 40 23 24 27Z" fill="#fff" />
          <circle cx={12} cy={26} r={5} fill="#fff" />
        </g>
      );
    case "antenna":
      return (
        <g {...s} stroke="#3F4B5C">
          <path d="M44 14L36-6M76 14L84-6" strokeWidth={2.4} />
          <circle cx={36} cy={-6} r={4} fill="#2CC2F2" />
          <circle cx={84} cy={-6} r={4} fill="#2CC2F2" />
        </g>
      );
    case "rainHat":
      return (
        <g {...s} stroke="#7A5600">
          <path d="M30 20C30 2 90 2 90 20Z" fill="#FFD23F" />
          <path d="M16 24C36 14 84 14 104 24L106 30C84 22 36 22 14 30Z" fill="#FFE070" />
        </g>
      );
    case "earmuffs":
      return (
        <g {...s}>
          <path d="M22 50C22 8 98 8 98 50" fill="none" stroke="#fff" strokeWidth={4} />
          <circle cx={17} cy={58} r={9} fill="#fff" stroke={o.scarf ?? "#5AB4E5"} strokeWidth={2.4} />
          <circle cx={103} cy={58} r={9} fill="#fff" stroke={o.scarf ?? "#5AB4E5"} strokeWidth={2.4} />
        </g>
      );
  }
}

export function FaceShape({ face }: { face: Face }) {
  if (face === "glasses")
    return (
      <g fill="none" stroke="#3D3D46" strokeWidth={2.6}>
        <circle cx={60} cy={66} r={29} />
        <path d="M31 62L19 57M89 62L101 57" />
        <path d="M44 46C48 42 54 40 58 40" stroke="#fff" strokeWidth={2} opacity={0.6} />
      </g>
    );
  return (
    <g>
      <path d="M31 62L19 57M89 62L101 57" stroke="#1B1B24" strokeWidth={2.6} />
      <path d="M30 52C30 43 90 43 90 52C90 74 78 87 60 87C42 87 30 74 30 52Z" fill="#1B1B24" opacity={0.93} />
      <path d="M40 54C44 49 52 47 58 47" fill="none" stroke="#fff" strokeWidth={2.4} opacity={0.5} />
    </g>
  );
}

// ---------------------------------------------------------------- things in her right hand (hand at 0, 0)
export function ItemShape({ item }: { item: Item }) {
  const s = { strokeWidth: 1.2, strokeLinejoin: "round" as const, strokeLinecap: "round" as const, stroke: DARK };
  switch (item) {
    case "wand":
      return (
        <g {...s}>
          <path d="M0 0L6-18" stroke="#8B5A2B" strokeWidth={2.2} />
          <path d={star(7, -22, 6.5)} fill="#FFD43B" stroke="#B8860B" />
        </g>
      );
    case "uchiwa":
      return (
        <g {...s}>
          <path d="M0 2L4-8" stroke="#C9A26A" strokeWidth={2.4} />
          <circle cx={6} cy={-17} r={9.5} fill="#fff" />
          <path d="M2-18C4-24 10-22 9-17C8-12 3-13 2-18Z" fill="#E03131" stroke="none" />
        </g>
      );
    case "sensu":
      return (
        <g {...s}>
          <path d="M0 0L-8-20A21 21 0 0 1 16-16Z" fill="#F2C94C" />
          <path d="M0 0L-2-21M0 0L4-21M0 0L10-19" stroke="#C0392B" strokeWidth={0.9} />
          <circle cx={3} cy={-15} r={3} fill="#E03131" stroke="none" />
        </g>
      );
    case "lantern":
      return (
        <g {...s}>
          <path d="M0 0L2-6" stroke="#5C4033" strokeWidth={1.6} />
          <ellipse cx={4} cy={-16} rx={10} ry={8} fill="#FFE08A" opacity={0.5} stroke="none" />
          <ellipse cx={4} cy={-16} rx={7} ry={9} fill="#F4553B" />
          <path
            d="M-2.5-21C2-22 6-22 10.5-21M-3-16H11M-2.5-11C2-10 6-10 10.5-11"
            fill="none"
            stroke="#9B2A1A"
            strokeWidth={0.8}
          />
          <rect x={0} y={-26.5} width={8} height={3} fill="#2B1D1D" stroke="none" />
          <rect x={0} y={-8.5} width={8} height={3} fill="#2B1D1D" stroke="none" />
        </g>
      );
    case "present":
      return (
        <g {...s}>
          <rect x={-3} y={-18} width={17} height={15} rx={1.5} fill="#2E8B57" />
          <path d="M5.5-18V-3M-3-10.5H14" stroke="#FFD43B" strokeWidth={2.4} />
          <path d="M5.5-18C2-23-2-21 0-18ZM5.5-18C9-23 13-21 11-18Z" fill="#FFD43B" />
        </g>
      );
    case "candyCane":
      return (
        <g fill="none" strokeLinecap="round">
          <path d="M0 2V-16C0-24 10-24 10-16" stroke="#fff" strokeWidth={4.4} />
          <path d="M0 2V-16C0-24 10-24 10-16" stroke="#E03131" strokeWidth={4.4} strokeDasharray="3 3" />
        </g>
      );
    case "umbrella":
      return (
        <g {...s}>
          <path d="M0 2C0 6-4 6-4 2M0 2V-26" fill="none" strokeWidth={1.6} />
          <path d="M-17-22C-15-39 15-39 17-22C13-25 9-25 5.5-22C2-25-2-25-5.5-22C-9-25-13-25-17-22Z" fill="#3C6FC4" />
        </g>
      );
    case "flag":
      return (
        <g {...s}>
          <path d="M0 3V-27" stroke="#8B8B8B" strokeWidth={1.6} />
          <path d="M0-27H19V-21H0Z" fill="#E03131" strokeWidth={0.8} />
          <path d="M0-21H19V-15H0Z" fill="#fff" strokeWidth={0.8} />
        </g>
      );
    case "balloon":
      return (
        <g {...s}>
          <path d="M0 0C4-8-2-14 3-21" fill="none" stroke="#777" strokeWidth={0.9} />
          <ellipse cx={4} cy={-30} rx={8} ry={10} fill="#FF6FA8" />
          <path d="M0-35C1-37 3-38 5-38" fill="none" stroke="#fff" strokeWidth={1.6} />
        </g>
      );
    case "bell":
      return (
        <g {...s}>
          <path d="M-6-5C-6-18 10-18 10-5L12-1H-8Z" fill="#F2C94C" />
          <circle cx={2} cy={1} r={2.2} fill="#C9A227" />
          <path d="M2-17C-2-21-4-17 2-16C8-17 6-21 2-17Z" fill="#E03131" />
        </g>
      );
    case "chocolate":
      return (
        <g {...s}>
          <path d={heart(5, -10, 10)} fill="#7B3F1F" />
          <path d="M5-20V-4" stroke="#FF8FB1" strokeWidth={2} />
        </g>
      );
    case "bamboo":
      return (
        <g {...s}>
          <path d="M0 4L2-32" stroke="#4E8F3A" strokeWidth={2.6} />
          <path d="M1-14L-8-20M1.5-22L10-28M1-8L9-12" stroke="#4E8F3A" strokeWidth={1.4} />
          <ellipse cx={-9} cy={-21} rx={4} ry={1.6} fill="#7CC36A" stroke="none" transform="rotate(30 -9 -21)" />
          <ellipse cx={11} cy={-29} rx={4} ry={1.6} fill="#7CC36A" stroke="none" transform="rotate(-30 11 -29)" />
          <rect x={-8} y={-18} width={3.4} height={8} fill="#E86A92" strokeWidth={0.6} />
          <rect x={7} y={-25} width={3.4} height={8} fill="#F2D16B" strokeWidth={0.6} />
          <rect x={8} y={-11} width={3.4} height={8} fill="#5AB4E5" strokeWidth={0.6} />
        </g>
      );
    case "pinwheel":
      return (
        <g {...s}>
          <path d="M0 3V-18" stroke="#8B5A2B" strokeWidth={1.6} />
          <g className="aichan-turn">
            <path d="M0-20L0-30L8-24Z" fill="#E03131" />
            <path d="M0-20L10-20L4-12Z" fill="#3C6FC4" />
            <path d="M0-20L0-10L-8-16Z" fill="#FFD43B" />
            <path d="M0-20L-10-20L-4-28Z" fill="#2E9E44" />
          </g>
          <circle cx={0} cy={-20} r={1.6} fill="#fff" />
        </g>
      );
    case "koinobori":
      return (
        <g {...s}>
          <path d="M0 4V-36" stroke="#8B5A2B" strokeWidth={2} />
          <path d="M0-34C8-38 18-36 24-32L20-30L24-28C18-24 8-24 0-28Z" fill="#E03131" />
          <circle cx={5} cy={-31} r={1.6} fill="#fff" />
          <path d="M0-24C6-27 13-26 18-23L15-21.5L18-20C13-17 6-17 0-20Z" fill="#3C6FC4" />
        </g>
      );
    case "dango":
      return (
        <g {...s}>
          <path d="M0 4L8-26" stroke="#C9A26A" strokeWidth={1.4} />
          <circle cx={3} cy={-7} r={4.6} fill="#FF9FB8" />
          <circle cx={5} cy={-15} r={4.6} fill="#FFFFFF" />
          <circle cx={7} cy={-23} r={4.6} fill="#9BD36B" />
        </g>
      );
    case "pumpkin":
      return (
        <g {...s}>
          <path d="M5-19L6-24" stroke="#3B7A2A" strokeWidth={2.4} />
          <path d="M-5-9C-5-21 16-21 16-9C16 2-5 2-5-9Z" fill="#F28C28" />
          <path d="M5.5-19C2-14 2-4 5.5 1M5.5-19C9-14 9-4 5.5 1" fill="none" stroke="#C8650F" />
          <path d="M-1-12L2-14L2-10ZM9-14L12-12L9-10ZM0-5C3-3 8-3 11-5L9-3H2Z" fill="#2B1D1D" stroke="none" />
        </g>
      );
    case "hagoita":
      return (
        <g {...s}>
          <path d="M0 2L2-6" stroke="#8B5A2B" strokeWidth={2.4} />
          <path d="M2-6C-5-12-4-30 7-33C18-30 17-12 9-6Z" fill="#E8C9A0" />
          <path d="M1-14C2-24 12-24 13-14C12-9 2-9 1-14Z" fill="#E0457B" />
          <circle cx={7} cy={-24} r={2.4} fill="#F2C94C" stroke="none" />
        </g>
      );
    case "wrench":
      return (
        <g {...s}>
          <path d="M0 0L9-17" stroke="#8C96A3" strokeWidth={3.6} />
          <path d="M5-21A6 6 0 1 0 16-18L13-17L11-21L13-24Z" fill="#8C96A3" />
        </g>
      );
    case "magnifier":
      return (
        <g {...s}>
          <path d="M0 0L7-10" stroke="#5C4033" strokeWidth={3.4} />
          <circle cx={12} cy={-17} r={8} fill="#DDF4FF" fillOpacity={0.55} stroke="#4A5568" strokeWidth={2.2} />
          <path d="M8-20C9-22 11-23 13-23" fill="none" stroke="#fff" strokeWidth={1.4} />
        </g>
      );
    case "clipboard":
      return (
        <g {...s}>
          <rect x={-3} y={-23} width={17} height={21} rx={2} fill="#C9A26A" />
          <rect x={-1} y={-20} width={13} height={16} fill="#fff" strokeWidth={0.6} />
          <rect x={2.5} y={-25} width={6} height={4} rx={1} fill="#8C96A3" />
          <path d="M1-15H10M1-11H10M1-7H7" stroke="#8C96A3" strokeWidth={0.9} />
        </g>
      );
    case "mic":
      return (
        <g {...s}>
          <path d="M0 0L4-10" stroke="#333" strokeWidth={3.2} />
          <circle cx={6} cy={-14} r={5} fill="#9AA0AA" />
          <path d="M3-15H9M4-12H8M6-18V-10" stroke="#5C626C" strokeWidth={0.6} />
        </g>
      );
    case "book":
      return (
        <g {...s}>
          <path d="M-7-15L5-11L17-15V-2L5 2L-7-2Z" fill="#B8452B" />
          <path d="M-5-14L5-10.5L15-14V-3L5 0.5L-5-3Z" fill="#fff" strokeWidth={0.6} />
          <path d="M5-10.5V0.5" strokeWidth={0.6} />
        </g>
      );
    case "sparkler":
      return (
        <g {...s}>
          <path d="M0 0L10-20" stroke="#6B4A2B" strokeWidth={1.2} />
          <g className="aichan-spark" stroke="#FFB703" strokeWidth={1.2}>
            {[0, 40, 80, 120, 160, 200, 240, 280, 320].map((a) => (
              <path key={a} d="M10-24V-29" transform={`rotate(${a} 10 -20)`} />
            ))}
            <circle cx={10} cy={-20} r={2.2} fill="#FF6B00" stroke="none" />
          </g>
        </g>
      );
    case "bouquet":
      return (
        <g {...s}>
          <path d="M0 0L-3-14M0 0L5-17M0 0L10-12" stroke="#3B7A2A" strokeWidth={1.2} />
          <Flower x={-3} y={-16} r={3} color="#FF8FB1" />
          <Flower x={6} y={-19} r={3} color="#FFD43B" />
          <Flower x={11} y={-12} r={2.8} color="#C3A6F5" />
          <path d="M-6-8L12-8L3 4Z" fill="#FFB3C6" />
        </g>
      );
    case "iceCream":
      return (
        <g {...s}>
          <path d="M-2-10L8-10L3 2Z" fill="#D9A066" />
          <circle cx={3} cy={-14} r={5.4} fill="#FF9FB8" />
          <circle cx={3} cy={-21} r={4.4} fill="#9DE0C8" />
        </g>
      );
    case "brush":
      return (
        <g {...s}>
          <path d="M0 2L10-16" stroke="#8B5A2B" strokeWidth={2.4} />
          <path d="M10-16C12-20 14-22 15-26C12-25 9-21 10-16Z" fill="#3C6FC4" />
        </g>
      );
    case "candy":
      return (
        <g {...s}>
          <path d="M0 2L4-11" stroke="#fff" strokeWidth={2} />
          <circle cx={5} cy={-17} r={7} fill="#FF8FB1" />
          <path d="M5-17C5-20 9-20 9-17C9-13 2-13 2-17C2-22 10-23 11-17" fill="none" stroke="#fff" strokeWidth={1.4} />
        </g>
      );
    case "sakuraBranch":
      return (
        <g>
          <path
            d="M0 2C4-8 6-16 14-24M6-12L12-12"
            fill="none"
            stroke="#6B4A2B"
            strokeWidth={1.8}
            strokeLinecap="round"
          />
          <Sakura x={6} y={-12} r={4} />
          <Sakura x={12} y={-21} r={4} />
          <Sakura x={15} y={-27} r={3} />
        </g>
      );
    case "pompom":
      return <circle cx={4} cy={-8} r={8} fill="#fff" stroke="#F28C28" strokeWidth={4.4} strokeDasharray="2 1.6" />;
  }
}

// ---------------------------------------------------------------- what flies around her during an animation
type Motion = "rise" | "fall" | "burst" | "twinkle" | "pop" | "swim" | "show";
interface FxSpec {
  motion: Motion;
  n: number;
  colors: string[];
  back?: boolean; // behind her (the sun, the moon, a rainbow)
  at?: [number, number]; // where a single one stands
  draw: (c: string) => ReactElement;
}

const S = { strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
const FX: Record<Fx, FxSpec> = {
  sparkles: {
    motion: "twinkle",
    n: 7,
    colors: ["#FFD43B", "#7FD6F5", "#FFFFFF"],
    draw: (c) => (
      <path d="M0-6C1-1 1-1 6 0C1 1 1 1 0 6C-1 1-1 1-6 0C-1-1-1-1 0-6Z" fill={c} stroke="#B8860B" strokeWidth={0.5} />
    ),
  },
  stars: {
    motion: "burst",
    n: 7,
    colors: ["#FFD43B", "#FFB703"],
    draw: (c) => <path d={star(0, 0, 5)} fill={c} stroke="#B8860B" strokeWidth={0.6} />,
  },
  notes: {
    motion: "rise",
    n: 5,
    colors: ["#3C6FC4", "#E0457B", "#2E9E44"],
    draw: (c) => (
      <g fill={c} stroke={c} strokeWidth={1.4} {...S}>
        <ellipse cx={-2} cy={3} rx={3} ry={2.2} transform="rotate(-20 -2 3)" stroke="none" />
        <path d="M1 3V-7C4-6 6-4 6-1" fill="none" />
      </g>
    ),
  },
  sweat: {
    motion: "pop",
    n: 1,
    colors: ["#7CC8F2"],
    at: [99, 42],
    draw: (c) => <path d="M0-6C2-2 5 1 5 4C5 8-5 8-5 4C-5 1-2-2 0-6Z" fill={c} stroke="#3B8FC4" strokeWidth={0.8} />,
  },
  exclaim: {
    motion: "pop",
    n: 1,
    colors: ["#E8590C"],
    at: [100, 12],
    draw: (c) => (
      <g fill={c}>
        <path d="M-2.2-11H2.2L1.4 3H-1.4Z" />
        <circle cx={0} cy={7.5} r={2.2} />
      </g>
    ),
  },
  question: {
    motion: "pop",
    n: 1,
    colors: ["#3C6FC4"],
    at: [100, 12],
    draw: (c) => (
      <g fill="none" stroke={c} strokeWidth={2.8} {...S}>
        <path d="M-5-7C-5-13 5-13 5-7C5-3 0-2 0 2" />
        <circle cx={0} cy={7.5} r={0.8} fill={c} />
      </g>
    ),
  },
  bulb: {
    motion: "pop",
    n: 1,
    colors: ["#FFE066"],
    at: [100, 10],
    draw: (c) => (
      <g {...S}>
        <path d="M-9-10L-12-13M9-10L12-13M0-14V-18M-11-2H-15M11-2H15" stroke="#FFB703" strokeWidth={1.6} />
        <circle cx={0} cy={-3} r={7} fill={c} stroke="#B8860B" strokeWidth={1} />
        <rect x={-3} y={4} width={6} height={4} rx={1} fill="#8C96A3" />
      </g>
    ),
  },
  hearts: {
    motion: "rise",
    n: 6,
    colors: ["#FF6FA8", "#E03E62", "#FFB3C6"],
    draw: (c) => <path d={heart(0, 0, 6)} fill={c} stroke="#8E1D44" strokeWidth={0.6} />,
  },
  bubbles: {
    motion: "rise",
    n: 7,
    colors: ["#BDE9FF"],
    draw: (c) => (
      <g>
        <circle r={4.5} fill={c} fillOpacity={0.35} stroke="#7CC8F2" strokeWidth={0.9} />
        <path d="M-2-2C-1-3 0-3 1-3" fill="none" stroke="#fff" strokeWidth={1} />
      </g>
    ),
  },
  rainbow: {
    motion: "show",
    n: 1,
    colors: ["#E03131"],
    back: true,
    at: [60, 70],
    draw: () => (
      <g fill="none" strokeWidth={4}>
        {["#E03131", "#F28C28", "#FFD43B", "#2E9E44", "#3C6FC4", "#7B5CD6"].map((c, i) => (
          <path
            key={c}
            d={`M${-64 + i * 4} 0A${64 - i * 4} ${64 - i * 4} 0 0 1 ${64 - i * 4} 0`}
            stroke={c}
            opacity={0.75}
          />
        ))}
      </g>
    ),
  },
  confetti: {
    motion: "fall",
    n: 16,
    colors: ["#FFD43B", "#FF6FA8", "#3C6FC4", "#2E9E44", "#F28C28"],
    draw: (c) => <rect x={-2.2} y={-1.2} width={4.4} height={2.6} fill={c} />,
  },
  zzz: {
    motion: "rise",
    n: 3,
    colors: ["#3C6FC4"],
    draw: (c) => <path d="M-3.5-3.5H3.5L-3.5 3.5H3.5" fill="none" stroke={c} strokeWidth={1.8} {...S} />,
  },
  gifts: {
    motion: "burst",
    n: 6,
    colors: ["#2E8B57", "#E02F44", "#3C6FC4"],
    draw: (c) => (
      <g>
        <rect x={-5} y={-4} width={10} height={9} rx={1} fill={c} stroke="#00000066" strokeWidth={0.6} />
        <path d="M0-4V5M-5 0.5H5" stroke="#FFD43B" strokeWidth={1.6} />
      </g>
    ),
  },
  snow: { motion: "fall", n: 14, colors: ["#FFFFFF"], draw: () => <Snowflake x={0} y={0} r={4} color="#8EC5F0" /> },
  bells: {
    motion: "twinkle",
    n: 4,
    colors: ["#F2C94C"],
    draw: (c) => (
      <g {...S}>
        <path d="M-5-3C-5-12 5-12 5-3L7 1H-7Z" fill={c} stroke="#8A6A00" strokeWidth={0.8} />
        <circle cx={0} cy={2.5} r={1.6} fill="#8A6A00" />
      </g>
    ),
  },
  sun: {
    motion: "show",
    n: 1,
    colors: ["#FFB703"],
    back: true,
    at: [18, 28],
    draw: (c) => (
      <g>
        <g stroke="#FFB703" strokeWidth={2.4} {...S}>
          {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => (
            <path key={a} d="M0-20V-26" transform={`rotate(${a})`} />
          ))}
        </g>
        <circle r={15} fill={c} />
        <circle r={15} fill="#E03131" opacity={0.25} />
      </g>
    ),
  },
  kite: {
    motion: "show",
    n: 1,
    colors: ["#E03131"],
    at: [106, 4],
    draw: (c) => (
      <g {...S}>
        <path d="M0 8C-3 14 3 18 0 24" fill="none" stroke="#555" strokeWidth={0.9} />
        <path d="M0-10L8 0L0 10L-8 0Z" fill={c} stroke="#7A0F19" strokeWidth={1} />
        <path d="M0-10V10M-8 0H8" stroke="#FFD43B" strokeWidth={1} />
      </g>
    ),
  },
  beans: {
    motion: "burst",
    n: 9,
    colors: ["#E9C46A"],
    draw: (c) => <ellipse rx={2.4} ry={2} fill={c} stroke="#A6812D" strokeWidth={0.6} />,
  },
  petals: {
    motion: "fall",
    n: 14,
    colors: ["#FFB7CE", "#FFD6E2", "#FF9FB8"],
    draw: (c) => <ellipse rx={2.8} ry={1.7} fill={c} stroke="#D86A8E" strokeWidth={0.4} />,
  },
  candy: {
    motion: "burst",
    n: 6,
    colors: ["#FF8FB1", "#7FD6F5", "#FFD43B"],
    draw: (c) => (
      <g>
        <path d="M-6-3L-3 0L-6 3ZM6-3L3 0L6 3Z" fill={c} />
        <circle r={3} fill={c} stroke="#fff" strokeWidth={0.8} />
      </g>
    ),
  },
  carp: {
    motion: "swim",
    n: 2,
    colors: ["#E03131", "#3C6FC4"],
    draw: (c) => (
      <g>
        <path d="M-9 0C-5-5 5-5 9 0L13-3.5V3.5L9 0C5 5-5 5-9 0Z" fill={c} stroke="#00000066" strokeWidth={0.7} />
        <circle cx={-5} cy={-1} r={1.2} fill="#fff" />
      </g>
    ),
  },
  rain: {
    motion: "fall",
    n: 16,
    colors: ["#6FA8DC"],
    draw: (c) => <path d="M0-4L-1 4" stroke={c} strokeWidth={1.6} {...S} />,
  },
  fireworks: {
    motion: "twinkle",
    n: 3,
    colors: ["#FF6FA8", "#FFD43B", "#7FD6F5"],
    draw: (c) => (
      <g stroke={c} strokeWidth={1.6} {...S}>
        {[0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330].map((a) => (
          <path key={a} d="M0-5V-13" transform={`rotate(${a})`} />
        ))}
        <circle r={2} fill={c} stroke="none" />
      </g>
    ),
  },
  fireflies: {
    motion: "twinkle",
    n: 8,
    colors: ["#FFF59D"],
    draw: (c) => (
      <g>
        <circle r={5} fill={c} opacity={0.3} />
        <circle r={2} fill={c} />
      </g>
    ),
  },
  moon: {
    motion: "show",
    n: 1,
    colors: ["#FFE58A"],
    back: true,
    at: [14, 18],
    draw: (c) => (
      <g>
        <circle r={18} fill={c} opacity={0.35} />
        <circle r={14} fill={c} stroke="#E0B84A" strokeWidth={1} />
        <circle cx={-4} cy={-3} r={2.6} fill="#E8CF6A" />
        <circle cx={5} cy={4} r={2} fill="#E8CF6A" />
      </g>
    ),
  },
  bats: {
    motion: "burst",
    n: 5,
    colors: ["#2B1D3A"],
    draw: (c) => (
      <path d="M0 0C-3-4-8-5-12-2C-9-1-8 1-8 3C-6 1-4 1-2 3L0 1L2 3C4 1 6 1 8 3C8 1 9-1 12-2C8-5 3-4 0 0Z" fill={c} />
    ),
  },
  ghosts: {
    motion: "swim",
    n: 2,
    colors: ["#FFFFFF"],
    draw: (c) => (
      <g>
        <path d="M-7 7V-2C-7-10 7-10 7-2V7L3.5 4.5L0 7L-3.5 4.5Z" fill={c} stroke="#9AA3B5" strokeWidth={0.9} />
        <circle cx={-2.5} cy={-2} r={1.2} fill="#2B1D3A" />
        <circle cx={2.5} cy={-2} r={1.2} fill="#2B1D3A" />
      </g>
    ),
  },
  leaves: {
    motion: "fall",
    n: 12,
    colors: ["#E8590C", "#F2A900", "#C92A2A"],
    draw: (c) => <path d={star(0, 0, 4.6, 2.1)} fill={c} stroke="#8A2A06" strokeWidth={0.4} />,
  },
};

/** Where each of the things starts, how far it goes, and when. */
function places(spec: FxSpec, ms: number): { x: number; y: number; style: CSSProperties }[] {
  const out = [];
  for (let i = 0; i < spec.n; i++) {
    const k = spec.n > 1 ? i / spec.n : 0;
    const wobble = ((i * 37) % 11) - 5;
    let x = 60;
    let y = 66;
    let dx = 0;
    let dy = 0;
    let r = 0;
    switch (spec.motion) {
      case "rise":
        x = 24 + ((i * 41) % 72);
        y = 62 + ((i * 23) % 30);
        dx = wobble * 2;
        break;
      case "fall":
        x = -12 + ((i * 53) % 144);
        y = -26 - ((i * 17) % 34);
        dx = wobble * 3;
        dy = 170;
        r = wobble * 50;
        break;
      case "burst": {
        const a = 2 * Math.PI * k - Math.PI / 2;
        dx = Math.cos(a) * 62;
        dy = Math.sin(a) * 62;
        r = wobble * 30;
        break;
      }
      case "twinkle": {
        const a = 2 * Math.PI * k + 0.4;
        const d = spec.n <= 4 ? 60 : 52 + ((i * 13) % 14);
        x = 60 + Math.cos(a) * d;
        y = (spec.n <= 4 ? 40 : 66) + Math.sin(a) * d * (spec.n <= 4 ? 0.6 : 1);
        break;
      }
      case "swim":
        x = -24;
        y = 14 + i * 26;
        dx = 168;
        dy = wobble;
        break;
      case "pop":
      case "show":
        [x, y] = spec.at ?? [x, y];
        break;
    }
    const delay = Math.round(k * ms * (spec.motion === "swim" ? 0.25 : 0.35));
    out.push({
      x,
      y,
      style: {
        "--dx": `${dx.toFixed(1)}px`,
        "--dy": `${dy.toFixed(1)}px`,
        "--r": `${r}deg`,
        animationDelay: `${delay}ms`,
      } as CSSProperties,
    });
  }
  return out;
}

export function FxLayer({ fx, colors, ms, back }: { fx: Fx; colors?: string[]; ms: number; back: boolean }) {
  const spec = FX[fx];
  if (!!spec.back !== back) return null;
  const palette = colors?.length ? colors : spec.colors;
  return (
    <g className={`aichan-fx fx-${spec.motion}`} style={{ "--fx-ms": ms } as CSSProperties}>
      {places(spec, ms).map((p, i) => (
        <g key={i} transform={`translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`}>
          <g className="fx-i" style={p.style}>
            {spec.draw(palette[i % palette.length] ?? "#fff")}
          </g>
        </g>
      ))}
    </g>
  );
}
