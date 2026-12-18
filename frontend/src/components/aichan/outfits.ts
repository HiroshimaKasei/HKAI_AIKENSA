// あい-ちゃん's 60 outfits. One is chosen by chance when she wakes up (and every two hours); on the days in
// calendar.ts she wears one of that day. Her hair (the company symbol) and her skin never change; the clothes always
// have another colour than her skin, and no outfit carries a logo or text. Drawn by parts.tsx.
import type { Lang3, Season } from "./calendar.ts";

export type Collar = "bib" | "sailor" | "kimono" | "coat" | "none";
export type Pattern =
  | "dots"
  | "stripes"
  | "vstripes"
  | "check"
  | "stars"
  | "hearts"
  | "sakura"
  | "snow"
  | "waves"
  | "tiger"
  | "leaves"
  | "fireworks";
export type Hat =
  | "santa"
  | "antlers"
  | "kanzashi"
  | "witch"
  | "catEars"
  | "kabuto"
  | "bunny"
  | "horns"
  | "crown"
  | "flowers"
  | "sakuraPin"
  | "beret"
  | "helmet"
  | "chef"
  | "party"
  | "graduation"
  | "ribbon"
  | "headphones"
  | "straw"
  | "tiara"
  | "halo"
  | "beanie"
  | "hachimaki"
  | "starClip"
  | "sunflower"
  | "heartBand"
  | "leafPin"
  | "snowPin"
  | "topHat"
  | "cap"
  | "nightcap"
  | "antenna"
  | "rainHat"
  | "earmuffs";
export type Face = "glasses" | "sunglasses";
export type Item =
  | "wand"
  | "uchiwa"
  | "sensu"
  | "lantern"
  | "present"
  | "candyCane"
  | "umbrella"
  | "flag"
  | "balloon"
  | "bell"
  | "chocolate"
  | "bamboo"
  | "pinwheel"
  | "koinobori"
  | "dango"
  | "pumpkin"
  | "hagoita"
  | "wrench"
  | "magnifier"
  | "clipboard"
  | "mic"
  | "book"
  | "sparkler"
  | "bouquet"
  | "iceCream"
  | "brush"
  | "candy"
  | "sakuraBranch"
  | "pompom";

export interface Outfit {
  id: string;
  name: Lang3;
  /** dress (and sleeves): gradient from top to bottom, and its outline */
  dress: [string, string];
  edge: string;
  collar?: Collar; // default bib
  collarColor?: string; // default white
  trim?: string | null; // line at the hem, default white; null = none
  fur?: boolean; // thick white edge (サンタ)
  bow?: string; // ribbon at the chest
  tie?: string;
  button?: string | null; // default gold; null = none
  obi?: [string, string]; // kimono sash: band, knot
  apron?: string;
  pattern?: Pattern;
  patternColor?: string;
  wings?: [string, string];
  scarf?: string;
  cape?: string;
  head?: Hat;
  face?: Face;
  hold?: Item;
  event?: string;
  season?: Season;
  random?: boolean;
}

const N = (ja: string, en: string, id: string): Lang3 => ({ ja, en, id });

export const OUTFITS: Outfit[] = [
  // ---- the days of calendar.ts ----
  {
    id: "furisode",
    name: N("振袖", "Furisode", "Furisode"),
    event: "newyear",
    dress: ["#E0457B", "#A8245A"],
    edge: "#6E1238",
    collar: "kimono",
    obi: ["#F4C542", "#E07A1F"],
    pattern: "sakura",
    patternColor: "#FFE3EE",
    head: "kanzashi",
    hold: "hagoita",
    button: null,
  },
  {
    id: "haregi",
    name: N("晴れ着 (青)", "Haregi (blue)", "Haregi (biru)"),
    event: "newyear",
    dress: ["#3A5BB8", "#22357A"],
    edge: "#152452",
    collar: "kimono",
    obi: ["#E8C547", "#C0392B"],
    pattern: "waves",
    patternColor: "#BFD4FF",
    head: "kanzashi",
    hold: "sensu",
    button: null,
  },
  {
    id: "oni",
    name: N("鬼", "Oni", "Oni"),
    event: "setsubun",
    dress: ["#F5C400", "#D49B00"],
    edge: "#5A4300",
    pattern: "tiger",
    patternColor: "#2B2200",
    collar: "none",
    head: "horns",
    button: null,
    trim: "#2B2200",
  },
  {
    id: "valentine",
    name: N("バレンタイン", "Valentine", "Valentine"),
    event: "valentine",
    dress: ["#F27BA4", "#C94377"],
    edge: "#7C1F45",
    pattern: "hearts",
    patternColor: "#FFE0EC",
    head: "heartBand",
    hold: "chocolate",
    bow: "#8E1D44",
  },
  {
    id: "hina",
    name: N("おひなさま", "Hina doll", "Boneka Hina"),
    event: "hina",
    dress: ["#D9425A", "#8C1F3B"],
    edge: "#5A1024",
    collar: "kimono",
    collarColor: "#F7E3A1",
    obi: ["#4F7A3A", "#F2C94C"],
    pattern: "sakura",
    patternColor: "#FFD6E2",
    head: "tiara",
    hold: "sensu",
    button: null,
  },
  {
    id: "whiteday",
    name: N("ホワイトデー", "White Day", "White Day"),
    event: "whiteday",
    dress: ["#F5F7FB", "#C9D4E6"],
    edge: "#6C7A93",
    collarColor: "#BFE3F7",
    bow: "#5AB4E5",
    head: "ribbon",
    hold: "candy",
    trim: "#5AB4E5",
  },
  {
    id: "sakura",
    name: N("さくら", "Sakura", "Sakura"),
    event: "hanami",
    dress: ["#F7A8C4", "#E07AA0"],
    edge: "#8A3557",
    pattern: "sakura",
    patternColor: "#FFFFFF",
    head: "sakuraPin",
    hold: "sakuraBranch",
    bow: "#B8456F",
  },
  {
    id: "kabuto",
    name: N("かぶと", "Kabuto", "Kabuto"),
    event: "kodomo",
    dress: ["#2F7D57", "#1C5139"],
    edge: "#0F3324",
    collar: "kimono",
    obi: ["#1F3F86", "#F2C94C"],
    head: "kabuto",
    hold: "koinobori",
    button: null,
  },
  {
    id: "raincoat",
    name: N("レインコート", "Raincoat", "Jas hujan"),
    event: "tsuyu",
    dress: ["#FFD23F", "#F0A500"],
    edge: "#7A5600",
    collar: "coat",
    collarColor: "#FFE79A",
    head: "rainHat",
    hold: "umbrella",
    button: "#1F3F86",
  },
  {
    id: "tanabata",
    name: N("七夕のゆかた", "Tanabata yukata", "Yukata Tanabata"),
    event: "tanabata",
    dress: ["#23306B", "#141C45"],
    edge: "#0A0F2B",
    collar: "kimono",
    obi: ["#F2D16B", "#E86A92"],
    pattern: "stars",
    patternColor: "#FFE58A",
    head: "starClip",
    hold: "bamboo",
    button: null,
  },
  {
    id: "yukata",
    name: N("ゆかた", "Yukata", "Yukata"),
    event: "summer",
    dress: ["#F4F1E8", "#D8D2C0"],
    edge: "#6B6555",
    collar: "kimono",
    collarColor: "#2D4E9E",
    obi: ["#D9425A", "#F2C94C"],
    pattern: "fireworks",
    patternColor: "#3B6FD8",
    head: "kanzashi",
    hold: "uchiwa",
    button: null,
  },
  {
    id: "jinbei",
    name: N("じんべい", "Jinbei", "Jinbei"),
    event: "summer",
    dress: ["#3E8FC7", "#245F8A"],
    edge: "#123A57",
    collar: "kimono",
    obi: ["#1B3570", "#1B3570"],
    pattern: "waves",
    patternColor: "#D6ECFA",
    head: "hachimaki",
    hold: "sparkler",
    button: null,
  },
  {
    id: "bon",
    name: N("盆おどり", "Bon dance", "Tari Bon"),
    event: "obon",
    dress: ["#2D4E9E", "#1B2F63"],
    edge: "#0E1A3A",
    collar: "kimono",
    obi: ["#F2C94C", "#D9425A"],
    pattern: "dots",
    patternColor: "#FFFFFF",
    head: "hachimaki",
    hold: "lantern",
    button: null,
  },
  {
    id: "merdeka",
    name: N("紅白 (メルデカ)", "Red and white (Merdeka)", "Merah putih (Merdeka)"),
    event: "merdeka",
    dress: ["#FFFFFF", "#E6E9EF"],
    edge: "#8C1D1D",
    collarColor: "#E03131",
    trim: "#E03131",
    bow: "#E03131",
    head: "cap",
    hold: "flag",
  },
  {
    id: "tsukimi",
    name: N("お月見うさぎ", "Moon rabbit", "Kelinci bulan"),
    event: "tsukimi",
    dress: ["#5C4B9B", "#3A2E6B"],
    edge: "#221A42",
    pattern: "stars",
    patternColor: "#FFE58A",
    head: "bunny",
    hold: "dango",
  },
  {
    id: "witch",
    name: N("魔女", "Witch", "Penyihir"),
    event: "halloween",
    dress: ["#4B2A7B", "#2A1647"],
    edge: "#160A28",
    collar: "none",
    trim: "#F28C28",
    head: "witch",
    hold: "pumpkin",
    wings: ["#4B3A60", "#22162F"],
    cape: "#1A1026",
    button: "#F28C28",
  },
  {
    id: "blackcat",
    name: N("黒ねこ", "Black cat", "Kucing hitam"),
    event: "halloween",
    dress: ["#2B2B33", "#141418"],
    edge: "#000000",
    trim: "#F28C28",
    head: "catEars",
    hold: "candy",
    bow: "#F28C28",
    button: null,
  },
  {
    id: "momiji",
    name: N("もみじ", "Maple", "Maple"),
    event: "momiji",
    dress: ["#E06A2A", "#A63F12"],
    edge: "#5C2006",
    pattern: "leaves",
    patternColor: "#FFD08A",
    head: "leafPin",
    hold: "book",
    scarf: "#7A2E0E",
  },
  {
    id: "santa",
    name: N("サンタ", "Santa", "Sinterklas"),
    event: "christmas",
    dress: ["#E02F44", "#A3152A"],
    edge: "#5C0A16",
    fur: true,
    collar: "none",
    trim: null,
    button: null,
    head: "santa",
    hold: "present",
  },
  {
    id: "reindeer",
    name: N("トナカイ", "Reindeer", "Rusa kutub"),
    event: "christmas",
    dress: ["#9A6234", "#6B4021"],
    edge: "#3B2210",
    collarColor: "#F5E6D3",
    scarf: "#2E8B57",
    head: "antlers",
    hold: "bell",
    button: "#E02F44",
  },
  {
    id: "xmastree",
    name: N("ツリー", "Christmas tree", "Pohon Natal"),
    event: "christmas",
    dress: ["#2E8B57", "#1B5E3A"],
    edge: "#0E3520",
    pattern: "dots",
    patternColor: "#FFD43B",
    trim: "#FFD43B",
    head: "starClip",
    hold: "candyCane",
    bow: "#E02F44",
  },
  {
    id: "hanten",
    name: N("はんてん", "Hanten", "Hanten"),
    event: "omisoka",
    dress: ["#2D4E9E", "#1B2F63"],
    edge: "#0E1A3A",
    collar: "kimono",
    collarColor: "#1B1B1B",
    pattern: "check",
    patternColor: "#8FB0F0",
    head: "beanie",
    hold: "bell",
    button: null,
  },

  // ---- any day (some only in their season) ----
  { id: "usual", name: N("いつもの服", "Usual dress", "Baju biasa"), dress: ["#3C6FC4", "#1F3F86"], edge: "#1B3570" },
  {
    id: "sailor",
    name: N("セーラー服", "Sailor uniform", "Seragam pelaut"),
    dress: ["#24356B", "#16214A"],
    edge: "#0B1430",
    collar: "sailor",
    bow: "#D9425A",
    button: null,
  },
  {
    id: "inspector",
    name: N("検査員", "Inspector", "Inspektor"),
    dress: ["#FFFFFF", "#DDE5EE"],
    edge: "#5C6B80",
    collar: "coat",
    collarColor: "#C9D6E6",
    face: "glasses",
    hold: "magnifier",
    button: "#5C6B80",
  },
  {
    id: "worker",
    name: N("作業服", "Work wear", "Baju kerja"),
    dress: ["#5D7A99", "#3D5570"],
    edge: "#22324A",
    collar: "coat",
    collarColor: "#8FA8C2",
    head: "helmet",
    hold: "wrench",
    trim: "#F2C94C",
    button: null,
  },
  {
    id: "chef",
    name: N("コック", "Chef", "Koki"),
    dress: ["#FFFFFF", "#E3E7EC"],
    edge: "#6B7685",
    collar: "coat",
    scarf: "#D9425A",
    head: "chef",
    apron: "#F0F3F6",
    button: "#6B7685",
  },
  {
    id: "cafe",
    name: N("カフェ", "Café", "Kafe"),
    dress: ["#7B4A2D", "#55311C"],
    edge: "#2E190C",
    apron: "#FFF8EE",
    bow: "#2E190C",
    head: "ribbon",
  },
  {
    id: "track",
    name: N("ジャージ", "Tracksuit", "Baju olahraga"),
    dress: ["#2F9E6E", "#1E6B4A"],
    edge: "#0F3A28",
    pattern: "vstripes",
    patternColor: "#FFFFFF",
    collar: "coat",
    head: "hachimaki",
    button: null,
  },
  {
    id: "pajamas",
    name: N("パジャマ", "Pajamas", "Piyama"),
    dress: ["#A8C8F0", "#7FA6DB"],
    edge: "#3D5E8F",
    pattern: "stars",
    patternColor: "#FFF4B8",
    head: "nightcap",
    button: "#FFF4B8",
  },
  {
    id: "magician",
    name: N("マジシャン", "Magician", "Pesulap"),
    dress: ["#232634", "#11131C"],
    edge: "#000000",
    collar: "coat",
    tie: "#D9425A",
    head: "topHat",
    hold: "wand",
    cape: "#7A1222",
    button: null,
  },
  {
    id: "princess",
    name: N("プリンセス", "Princess", "Putri"),
    dress: ["#F29BC2", "#D263A0"],
    edge: "#7A2654",
    trim: "#FFD43B",
    bow: "#FFD43B",
    head: "tiara",
    hold: "wand",
  },
  {
    id: "fairy",
    name: N("ようせい", "Fairy", "Peri"),
    dress: ["#7FD6B5", "#3FAE88"],
    edge: "#1D5E47",
    trim: "#FFFFFF",
    head: "flowers",
    hold: "wand",
    wings: ["#E8FFF7", "#A8EED6"],
  },
  {
    id: "detective",
    name: N("たんてい", "Detective", "Detektif"),
    dress: ["#A6834F", "#7A5C32"],
    edge: "#3F2E14",
    pattern: "check",
    patternColor: "#5E4524",
    collar: "coat",
    head: "beret",
    hold: "magnifier",
    button: "#3F2E14",
  },
  {
    id: "musician",
    name: N("ミュージシャン", "Musician", "Musisi"),
    dress: ["#2B2D42", "#15161F"],
    edge: "#000000",
    pattern: "stripes",
    patternColor: "#EF476F",
    head: "headphones",
    hold: "mic",
    button: null,
  },
  {
    id: "painter",
    name: N("画家", "Painter", "Pelukis"),
    dress: ["#F4F1E8", "#DCD6C6"],
    edge: "#4A4538",
    pattern: "stripes",
    patternColor: "#3C6FC4",
    scarf: "#D9425A",
    head: "beret",
    hold: "brush",
    button: null,
  },
  {
    id: "pilot",
    name: N("パイロット", "Pilot", "Pilot"),
    dress: ["#1F3B70", "#122548"],
    edge: "#08142B",
    collar: "coat",
    tie: "#F2C94C",
    head: "cap",
    button: "#F2C94C",
    trim: "#F2C94C",
  },
  {
    id: "idol",
    name: N("アイドル", "Idol", "Idola"),
    dress: ["#FF6FA8", "#E03E83"],
    edge: "#7C1645",
    pattern: "dots",
    patternColor: "#FFFFFF",
    bow: "#FFFFFF",
    head: "starClip",
    hold: "mic",
  },
  {
    id: "cheer",
    name: N("チアリーダー", "Cheerleader", "Pemandu sorak"),
    dress: ["#F28C28", "#C8650F"],
    edge: "#5C2D04",
    pattern: "vstripes",
    patternColor: "#FFFFFF",
    head: "ribbon",
    hold: "pompom",
    button: null,
  },
  {
    id: "catgirl",
    name: N("ねこみみ", "Cat ears", "Telinga kucing"),
    dress: ["#9AA3B5", "#6E778A"],
    edge: "#363C4A",
    bow: "#F27BA4",
    head: "catEars",
    button: null,
  },
  {
    id: "angel",
    name: N("天使", "Angel", "Malaikat"),
    dress: ["#FFFFFF", "#E6EEF8"],
    edge: "#7F8EA8",
    trim: "#FFD43B",
    head: "halo",
    hold: "wand",
    wings: ["#FFFFFF", "#F3F0D8"],
  },
  {
    id: "royal",
    name: N("王さま", "Royal", "Raja"),
    dress: ["#6A3FA0", "#43246E"],
    edge: "#22103D",
    trim: "#FFD43B",
    head: "crown",
    cape: "#B8152A",
    button: "#FFD43B",
  },
  {
    id: "robot",
    name: N("ロボット", "Robot", "Robot"),
    dress: ["#B8C4D2", "#8494A8"],
    edge: "#3F4B5C",
    pattern: "check",
    patternColor: "#9FB0C4",
    head: "antenna",
    collar: "none",
    button: "#2CC2F2",
  },
  {
    id: "office",
    name: N("スーツ", "Suit", "Jas"),
    dress: ["#4A5160", "#2E333E"],
    edge: "#15181E",
    collar: "coat",
    tie: "#3C6FC4",
    face: "glasses",
    hold: "clipboard",
    button: null,
  },
  {
    id: "denim",
    name: N("デニム", "Denim", "Denim"),
    dress: ["#4A78B0", "#2D5283"],
    edge: "#173053",
    trim: "#F2C94C",
    head: "cap",
    button: "#C9A227",
  },
  {
    id: "bookworm",
    name: N("図書委員", "Bookworm", "Kutu buku"),
    dress: ["#6B8E5A", "#4A6B3D"],
    edge: "#253820",
    collar: "bib",
    bow: "#7B4A2D",
    face: "glasses",
    hold: "book",
  },
  {
    id: "party",
    name: N("パーティー", "Party", "Pesta"),
    dress: ["#7B5CD6", "#5539A8"],
    edge: "#2A1A5E",
    pattern: "dots",
    patternColor: "#FFD43B",
    head: "party",
    hold: "balloon",
  },
  {
    id: "violet",
    name: N("すみれ色", "Violet dots", "Titik ungu"),
    dress: ["#9B6BD1", "#6E43A8"],
    edge: "#36205A",
    pattern: "dots",
    patternColor: "#F3E8FF",
    bow: "#F3E8FF",
    head: "ribbon",
  },
  {
    id: "starry",
    name: N("星空", "Starry night", "Langit berbintang"),
    dress: ["#1E2A5E", "#0E1636"],
    edge: "#050A1C",
    pattern: "stars",
    patternColor: "#FFE58A",
    head: "starClip",
    hold: "wand",
  },
  {
    id: "mint",
    name: N("ミントのしま", "Mint stripes", "Garis mint"),
    dress: ["#8EDDC8", "#5CBFA5"],
    edge: "#22604F",
    pattern: "stripes",
    patternColor: "#FFFFFF",
    head: "headphones",
  },
  // spring
  {
    id: "graduation",
    name: N("卒業式", "Graduation", "Wisuda"),
    season: "spring",
    dress: ["#2B2D42", "#15161F"],
    edge: "#000000",
    collar: "coat",
    head: "graduation",
    hold: "clipboard",
    button: null,
    trim: "#F2C94C",
  },
  {
    id: "picnic",
    name: N("ピクニック", "Picnic", "Piknik"),
    season: "spring",
    dress: ["#9BD36B", "#6BAA3D"],
    edge: "#2F5A14",
    pattern: "check",
    patternColor: "#FFFFFF",
    head: "flowers",
    hold: "bouquet",
  },
  {
    id: "pinwheel",
    name: N("かざぐるま", "Pinwheel", "Kincir"),
    season: "spring",
    dress: ["#5FB7E8", "#3A8DC4"],
    edge: "#174A6E",
    pattern: "dots",
    patternColor: "#FFFFFF",
    head: "ribbon",
    hold: "pinwheel",
  },
  // summer
  {
    id: "sundress",
    name: N("ひまわり", "Sunflower dress", "Gaun bunga matahari"),
    season: "summer",
    dress: ["#FFD23F", "#EFA800"],
    edge: "#6B4A00",
    collarColor: "#FFFFFF",
    head: "sunflower",
    hold: "iceCream",
    button: null,
  },
  {
    id: "beach",
    name: N("ビーチ", "Beach", "Pantai"),
    season: "summer",
    dress: ["#4DC9D6", "#1F99A8"],
    edge: "#0D4A52",
    pattern: "stripes",
    patternColor: "#FFFFFF",
    head: "straw",
    face: "sunglasses",
    hold: "iceCream",
    button: null,
  },
  {
    id: "marine",
    name: N("マリン", "Marine", "Laut"),
    season: "summer",
    dress: ["#FFFFFF", "#E3EDF7"],
    edge: "#1F3F86",
    collar: "sailor",
    collarColor: "#1F3F86",
    bow: "#D9425A",
    head: "straw",
    button: null,
  },
  // autumn
  {
    id: "knit",
    name: N("ニット", "Knit", "Rajut"),
    season: "autumn",
    dress: ["#C9A227", "#9C7A12"],
    edge: "#4D3B05",
    pattern: "vstripes",
    patternColor: "#E8C95A",
    head: "beret",
    hold: "book",
    button: null,
  },
  {
    id: "harvest",
    name: N("おいもほり", "Harvest", "Panen"),
    season: "autumn",
    dress: ["#8C5A9E", "#5E3A6E"],
    edge: "#2D1638",
    apron: "#F5E6C8",
    head: "straw",
    scarf: "#E06A2A",
  },
  // winter
  {
    id: "coat",
    name: N("ダッフルコート", "Duffle coat", "Mantel"),
    season: "winter",
    dress: ["#2E7D5B", "#1C5440"],
    edge: "#0B2A1F",
    collar: "coat",
    scarf: "#D9425A",
    head: "beanie",
    button: "#F5E6D3",
  },
  {
    id: "snow",
    name: N("ゆきんこ", "Snow girl", "Gadis salju"),
    season: "winter",
    dress: ["#E8F3FF", "#BCD6F2"],
    edge: "#4A6A93",
    pattern: "snow",
    patternColor: "#7FA6DB",
    head: "earmuffs",
    scarf: "#5AB4E5",
    trim: "#5AB4E5",
  },
];
