// あい-ちゃん, the face of the AI assistant: an original character made from the HIROSHIMA KASEI symbol. Its two arcs and
// its point are her hair, its swallow tails end her dress (she has no feet, she floats). One big eye: the AIKENSA iris.
// Pure SVG + CSS (aichan.css): nothing is loaded, and every movement stops while an inspection runs.
// Her outfits (60), animations (60) and the days with an outfit of their own are in ./aichan/.
import "./aichan.css";

import { type CSSProperties, type Ref, useId } from "react";

import type { Action } from "./aichan/actions";
import type { Outfit } from "./aichan/outfits";
import { OUTFITS } from "./aichan/outfits";
import { Cape, DRESS_PATH, DressExtras, FaceShape, FxLayer, HatShape, ItemShape, PatternDef, Scarf, star } from "./aichan/parts";

/** listen = talking mode, her name was called; think / talk = while she answers; wait = an inspection runs; sleep = she
 * cannot answer now. */
export type Mood = "idle" | "listen" | "think" | "talk" | "wait" | "sleep";

// one arc of the company symbol, traced in a field of 180 × 180 (the other one is its mirror image)
const ARC = "M82 26A71.5 71.5 0 0 0 52 157C62 163 75 167 88 167.5C75 165.5 63 161 54 154C38 142 29.5 126 29.5 108C29.5 78 48 55 74 49.5Z";
const MIRROR = "translate(180 0) scale(-1 1)";
const RED = "#B81C27";
const LINE = "#7A0F19";
const SKIN = "#FFD9BF";
const USUAL = OUTFITS.find((o) => o.id === "usual") ?? (OUTFITS[0] as Outfit);

interface Props {
  size?: number;
  mood?: Mood;
  eye?: Ref<SVGGElement>;
  outfit?: Outfit;
  /** an animation that plays now (once, ``action.ms`` long) */
  action?: Action | null;
  /** nap: asleep on the left; wake: waking up */
  phase?: "nap" | "wake" | null;
  /** no movement at all (the small pictures of the settings page) */
  still?: boolean;
}

export function AiChan({ size = 100, mood = "idle", eye, outfit = USUAL, action = null, phase = null, still = false }: Props) {
  const id = useId().replace(/[^\w-]/g, "");
  const url = (name: string) => `url(#${id}-${name})`;
  const o = outfit;
  const a = mood === "wait" ? null : action;
  const ms = a?.ms ?? 0;
  const wings = o.wings ?? ["#FFFFFF", "#CFE0F7"];
  return (
    <svg
      className="aichan"
      data-mood={mood}
      data-phase={phase ?? undefined}
      data-body={a?.body}
      data-eye={a?.eye}
      data-mouth={a?.mouth}
      data-arms={a?.arms}
      data-wings={a?.wings}
      data-still={still || undefined}
      style={{ "--act-ms": `${ms}ms` } as CSSProperties}
      width={size}
      height={size * 1.2}
      viewBox="0 0 120 144"
      aria-hidden
    >
      <defs>
        <linearGradient id={`${id}-hair`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#DB3441" />
          <stop offset="1" stopColor={RED} />
        </linearGradient>
        <linearGradient id={`${id}-dress`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={o.dress[0]} />
          <stop offset="1" stopColor={o.dress[1]} />
        </linearGradient>
        <linearGradient id={`${id}-wing`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={wings[0]} />
          <stop offset="1" stopColor={wings[1]} />
        </linearGradient>
        <radialGradient id={`${id}-iris`} cx="0.5" cy="0.62" r="0.6">
          <stop offset="0" stopColor="#C9F8FF" />
          <stop offset="0.5" stopColor="#2CC2F2" />
          <stop offset="1" stopColor="#0D4A70" />
        </radialGradient>
        <clipPath id={`${id}-ball`}>
          <ellipse cx="60" cy="63" rx="23" ry="24" />
        </clipPath>
        {o.pattern && <PatternDef id={`${id}-pat`} pattern={o.pattern} color={o.patternColor ?? "#fff"} />}
      </defs>
      {a?.fx && <FxLayer key={`b-${a.id}`} fx={a.fx} colors={a.fxColors} ms={ms} back />}
      <ellipse className="aichan-shadow" cx="60" cy="141" rx="18" ry="2.4" fill="#0A1B29" opacity=".18" />
      <g className="aichan-lean">
        <g className="aichan-act">
          <g className="aichan-float" stroke={LINE} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round">
            {o.cape && <Cape color={o.cape} />}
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
            <path d={DRESS_PATH} fill={url("dress")} stroke={o.edge} />
            {o.pattern && <path d={DRESS_PATH} fill={url("pat")} stroke="none" />}
            <DressExtras o={o} />
            {o.scarf && <Scarf color={o.scarf} />}
            {/* arms with their sleeves: they turn at the shoulder */}
            <g className="aichan-armL">
              <path d="M47 103C40 106 36 110 34 115" fill="none" stroke={SKIN} strokeWidth="5.4" />
              <path d="M49 96C44 98 41 101 39.5 105L45 109C47 106 49 104 51 103Z" fill={url("dress")} stroke={o.edge} strokeWidth="1.4" />
              {o.fur && <circle cx="41.5" cy="107" r="3" fill="#fff" stroke="#C9D3DC" strokeWidth="1" />}
            </g>
            <g className="aichan-armR">
              <path d="M73 103C81 105 86 101 90 95" fill="none" stroke={SKIN} strokeWidth="5.4" />
              <path d="M71 96C76 98 80 99 83 98L84 104.5C79 106 73 106 69 103Z" fill={url("dress")} stroke={o.edge} strokeWidth="1.4" />
              {o.fur && <circle cx="84" cy="101.5" r="3" fill="#fff" stroke="#C9D3DC" strokeWidth="1" />}
            </g>
            <ellipse cx="60" cy="56" rx="42" ry="40" fill="#A21520" stroke="none" />
            <ellipse cx="60" cy="62" rx="38.5" ry="35.5" fill="#FFE6D3" stroke="none" />
            {/* her fringe: the arcs again, with the point of the symbol between them */}
            <path
              d="M18 66C10 30 34 10.5 54.5 10.500C56 6.5 58 3 60 .5C62 3 64 6.5 65.5 10.500C86 10.5 110 30 102 66C100 52 93 41 81 35C77 33 73 31.5 69 31C69.5 36 66 43 60 48C54 43 50.5 36 51 31C47 31.5 43 33 39 35C27 41 20 52 18 66Z"
              fill={url("hair")}
            />
            <path d="M28 31C34 22 43 17 51 15.5" fill="none" stroke="#fff" strokeWidth="3.4" opacity=".5" />
            {o.head && <HatShape hat={o.head} o={o} />}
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
                  <path className="aichan-staricon" d={star(60, 65, 13, 5.6)} fill="#FFD43B" stroke="#B8860B" strokeWidth="1.2" />
                  <path className="aichan-hearticon" d="M60 76C46 67 48 54 55 54C57.5 54 59 55.5 60 57.5C61 55.5 62.5 54 65 54C72 54 74 67 60 76Z" fill="#FF4F86" stroke="#8E1D44" strokeWidth="1.2" />
                </g>
                <path d="M36 52C44 38 76 38 84 52V36H36Z" fill="#3A0A10" opacity=".13" />
                <rect className="aichan-lid" x="34" y="36" width="52" height="54" fill="#FFD3B8" />
              </g>
              <path d="M36 58C40 32 80 32 84 58" fill="none" stroke="#4A0E16" strokeWidth="4" />
              <path d="M37 53L29 50M83 53L91 50" fill="none" stroke="#4A0E16" strokeWidth="3" />
            </g>
            <path className="aichan-closed" d="M37 66C44 77 76 77 83 66M41 72L35 78M50 76L47 83M70 76L73 83M79 72L85 78" fill="none" stroke="#4A0E16" strokeWidth="3.6" />
            <path className="aichan-happy" d="M38 72C44 56 76 56 82 72" fill="none" stroke="#4A0E16" strokeWidth="4" />
            <g className="aichan-spiral" fill="none" stroke="#4A0E16" strokeWidth="2.6">
              <path d="M60 66m-2 0a2 2 0 1 1 4 0a5 5 0 1 1-10 0a8 8 0 1 1 16 0a11 11 0 1 1-22 0a14 14 0 1 1 28 0" />
            </g>
            {o.face && <FaceShape face={o.face} />}
            <path className="aichan-smile" d="M55.5 92C57.5 95 62.5 95 64.5 92" fill="none" stroke={RED} strokeWidth="2.2" />
            <path className="aichan-grin" d="M52.5 90C54 98.5 66 98.5 67.5 90Z" fill="#7A0F19" stroke={RED} strokeWidth="1.4" />
            {/* opens with the sound of her voice (voicePlayer.ts); without a sound, while she writes, it just moves */}
            <g className="aichan-mouth" stroke="none">
              <ellipse cx="60" cy="92.5" rx="9.5" ry="7.5" fill="#7A0F19" />
              <ellipse cx="60" cy="96.2" rx="6" ry="3.2" fill="#FF8FA3" />
            </g>
            {/* in her hand: it moves with her right arm, drawn over her face */}
            {o.hold && (
              <g className="aichan-armR">
                <g transform="translate(90 95)">
                  <ItemShape item={o.hold} />
                </g>
              </g>
            )}
            <g className="aichan-dots" fill={RED} stroke="#fff" strokeWidth="1">
              <circle cx="97" cy="17" r="3" />
              <circle cx="106" cy="10" r="4" />
              <circle cx="115" cy="3.5" r="2.4" />
            </g>
            <g className="aichan-hear" fill="none" stroke="#17A673" strokeWidth="3.4">
              <path d="M110 46C115 55 115 67 110 76M10 46C5 55 5 67 10 76" />
              <path d="M117 40C124 53 124 69 117 82M3 40C-4 53-4 69 3 82" />
            </g>
            <g className="aichan-zzz" fontWeight="700" fill={RED} stroke="none">
              <text x="92" y="26" fontSize="13">
                z
              </text>
              <text x="100" y="15" fontSize="16">
                z
              </text>
              <text x="109" y="3" fontSize="19">
                z
              </text>
            </g>
          </g>
        </g>
        {/* only while she flies: small points of the symbol stay behind her */}
        <g className="aichan-trail" fill="#E8505B" stroke="none">
          <path d="M44 128l2.2 4.5-2.2 4.5-2.2-4.500Z" />
          <path d="M60 132l2.6 5-2.6 5-2.6-5Z" />
          <path d="M76 127l1.9 4-1.9 4-1.9-4Z" />
        </g>
      </g>
      {a?.fx && <FxLayer key={`f-${a.id}`} fx={a.fx} colors={a.fxColors} ms={ms} back={false} />}
    </svg>
  );
}
