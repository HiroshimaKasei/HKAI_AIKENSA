// あい-ちゃん's 60 animations: a movement of her body, arms, eye and mouth, and things around her (hearts, snow …).
// She plays one by chance now and then while she stands still; on the days in calendar.ts mostly one of that day.
// Each part is a CSS animation of aichan.css (only transform and opacity) and stops at once when an inspection starts.
import type { Lang3 } from "./calendar.ts";

export type Body =
  | "hop"
  | "hop3"
  | "jump"
  | "spin"
  | "roll"
  | "flip"
  | "nod"
  | "bow"
  | "dance"
  | "sway"
  | "zoom"
  | "dive"
  | "loop"
  | "wobble"
  | "shiver"
  | "pulse"
  | "twirl"
  | "dizzy"
  | "stretch"
  | "sneeze"
  | "tilt"
  | "jitter"
  | "drift"
  | "rise"
  | "dash"
  | "swing"
  | "wake";
export type Eye = "happy" | "closed" | "wink" | "star" | "heart" | "big" | "dizzy" | "up" | "wake";
export type Mouth = "open" | "grin" | "yawn";
export type Arms = "up" | "cheer" | "clap" | "wave" | "salute" | "hug" | "throw";
export type Fx =
  | "sparkles"
  | "stars"
  | "notes"
  | "sweat"
  | "exclaim"
  | "question"
  | "bulb"
  | "hearts"
  | "bubbles"
  | "rainbow"
  | "confetti"
  | "zzz"
  | "gifts"
  | "snow"
  | "bells"
  | "sun"
  | "kite"
  | "beans"
  | "petals"
  | "candy"
  | "carp"
  | "rain"
  | "fireworks"
  | "fireflies"
  | "moon"
  | "bats"
  | "ghosts"
  | "leaves";

export interface Action {
  id: string;
  name: Lang3;
  ms: number;
  body?: Body;
  eye?: Eye;
  mouth?: Mouth;
  arms?: Arms;
  wings?: "fast";
  fx?: Fx;
  fxColors?: string[];
  event?: string;
  /** false: only when it is asked for (waking up, a new outfit) */
  random?: boolean;
}

const N = (ja: string, en: string, id: string): Lang3 => ({ ja, en, id });

export const ACTIONS: Action[] = [
  // ---- played when something happens ----
  {
    id: "wake",
    name: N("おはよう", "Good morning", "Selamat pagi"),
    ms: 3400,
    body: "wake",
    eye: "wake",
    mouth: "yawn",
    arms: "up",
    fx: "sparkles",
    random: false,
  },
  {
    id: "change",
    name: N("お着がえ", "New outfit", "Ganti baju"),
    ms: 1800,
    body: "twirl",
    eye: "happy",
    fx: "sparkles",
    random: false,
  },

  // ---- any day ----
  { id: "wave", name: N("手をふる", "Wave", "Melambai"), ms: 2400, arms: "wave", eye: "happy", mouth: "grin" },
  { id: "hop", name: N("ぴょん", "Hop", "Lompat kecil"), ms: 1300, body: "hop", eye: "happy" },
  {
    id: "jump",
    name: N("大ジャンプ", "Big jump", "Lompat tinggi"),
    ms: 1600,
    body: "jump",
    arms: "up",
    eye: "happy",
    fx: "sparkles",
  },
  { id: "spin", name: N("くるっと回る", "Turn around", "Berputar"), ms: 1500, body: "spin", eye: "happy" },
  { id: "roll", name: N("でんぐり返し", "Roll", "Berguling"), ms: 1700, body: "roll", eye: "closed", fx: "stars" },
  { id: "flip", name: N("宙返り", "Somersault", "Salto"), ms: 1800, body: "flip", arms: "up", fx: "sparkles" },
  { id: "nod", name: N("うなずく", "Nod", "Mengangguk"), ms: 1500, body: "nod", eye: "happy" },
  { id: "bow", name: N("おじぎ", "Bow", "Membungkuk"), ms: 2200, body: "bow", eye: "closed" },
  {
    id: "dance",
    name: N("ダンス", "Dance", "Menari"),
    ms: 3200,
    body: "dance",
    arms: "cheer",
    eye: "happy",
    fx: "notes",
  },
  {
    id: "sing",
    name: N("歌う", "Sing", "Bernyanyi"),
    ms: 3200,
    body: "sway",
    eye: "happy",
    mouth: "open",
    fx: "notes",
  },
  {
    id: "zoom",
    name: N("ぐーっと近づく", "Come closer", "Mendekat"),
    ms: 1800,
    body: "zoom",
    eye: "big",
    mouth: "grin",
  },
  {
    id: "peekaboo",
    name: N("いないいないばあ", "Peekaboo", "Ciluk ba"),
    ms: 2200,
    body: "dive",
    eye: "big",
    mouth: "open",
  },
  { id: "loop", name: N("ループ飛行", "Loop", "Terbang memutar"), ms: 2000, body: "loop", wings: "fast", fx: "stars" },
  { id: "wobble", name: N("ふらふら", "Wobble", "Sempoyongan"), ms: 2200, body: "wobble", eye: "dizzy" },
  { id: "shiver", name: N("ぶるぶる", "Shiver", "Menggigil"), ms: 1600, body: "shiver", eye: "closed", fx: "sweat" },
  { id: "love", name: N("ハート", "Heart", "Hati"), ms: 2400, body: "pulse", eye: "heart", fx: "hearts" },
  {
    id: "ballet",
    name: N("バレエ", "Ballet", "Balet"),
    ms: 2200,
    body: "twirl",
    arms: "up",
    eye: "closed",
    fx: "sparkles",
  },
  { id: "dizzy", name: N("目が回る", "Dizzy", "Pusing"), ms: 2400, body: "dizzy", eye: "dizzy", fx: "stars" },
  {
    id: "stretch",
    name: N("のび", "Stretch", "Peregangan"),
    ms: 2400,
    body: "stretch",
    arms: "up",
    eye: "closed",
    mouth: "yawn",
  },
  {
    id: "sneeze",
    name: N("くしゃみ", "Sneeze", "Bersin"),
    ms: 1800,
    body: "sneeze",
    eye: "closed",
    mouth: "open",
    fx: "sweat",
  },
  { id: "curious", name: N("首をかしげる", "Wonder", "Bertanya-tanya"), ms: 2200, body: "tilt", fx: "question" },
  { id: "idea", name: N("ひらめき", "Idea", "Ide"), ms: 1800, body: "hop", eye: "big", fx: "bulb" },
  {
    id: "surprise",
    name: N("びっくり", "Surprise", "Terkejut"),
    ms: 1600,
    body: "jitter",
    eye: "big",
    mouth: "open",
    fx: "exclaim",
  },
  {
    id: "clap",
    name: N("拍手", "Clap", "Tepuk tangan"),
    ms: 2000,
    arms: "clap",
    eye: "happy",
    mouth: "grin",
    fx: "sparkles",
  },
  { id: "salute", name: N("敬礼", "Salute", "Hormat"), ms: 2000, arms: "salute", body: "nod" },
  { id: "hug", name: N("ぎゅー", "Hug", "Peluk"), ms: 2200, arms: "hug", eye: "happy", fx: "hearts" },
  { id: "wink", name: N("ウインク", "Wink", "Kedip"), ms: 1500, eye: "wink", mouth: "grin", fx: "sparkles" },
  {
    id: "bubbles",
    name: N("しゃぼん玉", "Soap bubbles", "Gelembung sabun"),
    ms: 3200,
    body: "drift",
    mouth: "open",
    fx: "bubbles",
  },
  { id: "rainbow", name: N("にじ", "Rainbow", "Pelangi"), ms: 3000, body: "rise", eye: "happy", fx: "rainbow" },
  {
    id: "hooray",
    name: N("ばんざい", "Hooray", "Hore"),
    ms: 2200,
    body: "jump",
    arms: "up",
    mouth: "grin",
    fx: "confetti",
  },
  {
    id: "yawn",
    name: N("あくび", "Yawn", "Menguap"),
    ms: 2400,
    body: "stretch",
    eye: "closed",
    mouth: "yawn",
    fx: "zzz",
  },
  {
    id: "starry",
    name: N("キラキラ", "Sparkly eye", "Mata berbinar"),
    ms: 2000,
    body: "hop",
    eye: "star",
    fx: "sparkles",
  },
  { id: "dash", name: N("ダッシュ", "Dash", "Melesat"), ms: 1600, body: "dash", wings: "fast", fx: "sweat" },

  // ---- the days of calendar.ts ----
  {
    id: "xmas-gifts",
    name: N("プレゼント", "Presents", "Hadiah"),
    ms: 2400,
    event: "christmas",
    body: "jump",
    arms: "up",
    eye: "happy",
    fx: "gifts",
  },
  {
    id: "xmas-snow",
    name: N("雪のダンス", "Snow dance", "Tarian salju"),
    ms: 3400,
    event: "christmas",
    body: "dance",
    arms: "cheer",
    mouth: "grin",
    fx: "snow",
  },
  {
    id: "xmas-bells",
    name: N("ジングルベル", "Jingle bells", "Lonceng"),
    ms: 3000,
    event: "christmas",
    body: "sway",
    arms: "wave",
    mouth: "open",
    fx: "bells",
  },
  {
    id: "xmas-sleigh",
    name: N("空をかける", "Sky ride", "Terbang di langit"),
    ms: 2200,
    event: "christmas",
    body: "loop",
    wings: "fast",
    eye: "happy",
    fx: "stars",
    fxColors: ["#FFD43B", "#FFFFFF"],
  },
  {
    id: "ny-bow",
    name: N("あけましておめでとう", "Happy New Year", "Selamat Tahun Baru"),
    ms: 2600,
    event: "newyear",
    body: "bow",
    eye: "closed",
    fx: "sparkles",
    fxColors: ["#F2C94C", "#E03131"],
  },
  {
    id: "ny-sunrise",
    name: N("初日の出", "First sunrise", "Matahari pertama"),
    ms: 3200,
    event: "newyear",
    body: "rise",
    eye: "happy",
    fx: "sun",
  },
  {
    id: "ny-kite",
    name: N("たこあげ", "Kite", "Layang-layang"),
    ms: 3200,
    event: "newyear",
    body: "swing",
    arms: "up",
    fx: "kite",
  },
  {
    id: "setsubun-beans",
    name: N("豆まき", "Bean throwing", "Melempar kacang"),
    ms: 2200,
    event: "setsubun",
    body: "hop",
    arms: "throw",
    mouth: "open",
    fx: "beans",
  },
  {
    id: "valentine-hearts",
    name: N("ハートをどうぞ", "Hearts for you", "Hati untukmu"),
    ms: 2400,
    event: "valentine",
    arms: "hug",
    eye: "wink",
    fx: "hearts",
  },
  {
    id: "hina-peach",
    name: N("桃の花", "Peach blossoms", "Bunga persik"),
    ms: 3200,
    event: "hina",
    body: "sway",
    eye: "happy",
    fx: "petals",
    fxColors: ["#FF9FB8", "#FFD6E2"],
  },
  {
    id: "whiteday-candy",
    name: N("キャンディ", "Candy", "Permen"),
    ms: 2200,
    event: "whiteday",
    body: "hop",
    arms: "up",
    fx: "candy",
  },
  {
    id: "hanami-petals",
    name: N("花ふぶき", "Cherry petals", "Kelopak sakura"),
    ms: 3200,
    event: "hanami",
    body: "twirl",
    eye: "happy",
    fx: "petals",
  },
  {
    id: "kodomo-carp",
    name: N("こいのぼり", "Carp streamers", "Bendera ikan koi"),
    ms: 3200,
    event: "kodomo",
    body: "swing",
    eye: "happy",
    fx: "carp",
  },
  {
    id: "tsuyu-rain",
    name: N("雨ふり", "Rain", "Hujan"),
    ms: 3000,
    event: "tsuyu",
    body: "shiver",
    eye: "up",
    fx: "rain",
  },
  {
    id: "tanabata-stars",
    name: N("願いごと", "Wish on the stars", "Permohonan"),
    ms: 3200,
    event: "tanabata",
    body: "rise",
    eye: "star",
    fx: "stars",
  },
  {
    id: "summer-fireworks",
    name: N("花火", "Fireworks", "Kembang api"),
    ms: 3400,
    event: "summer",
    eye: "big",
    mouth: "open",
    fx: "fireworks",
  },
  {
    id: "obon-fireflies",
    name: N("ほたる", "Fireflies", "Kunang-kunang"),
    ms: 3400,
    event: "obon",
    body: "drift",
    eye: "happy",
    fx: "fireflies",
  },
  {
    id: "obon-dance",
    name: N("盆おどり", "Bon dance", "Tari Bon"),
    ms: 3400,
    event: "obon",
    body: "dance",
    arms: "cheer",
    fx: "notes",
  },
  {
    id: "merdeka-flag",
    name: N("ムルデカ！", "Merdeka!", "Merdeka!"),
    ms: 2400,
    event: "merdeka",
    body: "hop",
    arms: "wave",
    mouth: "grin",
    fx: "confetti",
    fxColors: ["#E03131", "#FFFFFF"],
  },
  {
    id: "tsukimi-moon",
    name: N("お月さま", "The moon", "Bulan purnama"),
    ms: 3200,
    event: "tsukimi",
    body: "tilt",
    eye: "happy",
    fx: "moon",
  },
  {
    id: "tsukimi-hop",
    name: N("うさぎとび", "Rabbit hops", "Lompatan kelinci"),
    ms: 2400,
    event: "tsukimi",
    body: "hop3",
    eye: "happy",
    fx: "stars",
    fxColors: ["#FFE58A"],
  },
  {
    id: "halloween-bats",
    name: N("こうもり", "Bats", "Kelelawar"),
    ms: 2400,
    event: "halloween",
    body: "shiver",
    eye: "big",
    fx: "bats",
  },
  {
    id: "halloween-ghost",
    name: N("おばけ", "Ghosts", "Hantu"),
    ms: 3000,
    event: "halloween",
    body: "wobble",
    eye: "big",
    mouth: "open",
    fx: "ghosts",
  },
  {
    id: "momiji-leaves",
    name: N("落ち葉", "Falling leaves", "Daun berguguran"),
    ms: 3200,
    event: "momiji",
    body: "twirl",
    eye: "happy",
    fx: "leaves",
  },
  {
    id: "omisoka-bell",
    name: N("除夜の鐘", "Temple bell", "Lonceng kuil"),
    ms: 3000,
    event: "omisoka",
    body: "bow",
    eye: "closed",
    fx: "bells",
    fxColors: ["#C9A227"],
  },
];

export const actionById = (id: string) => ACTIONS.find((a) => a.id === id);
