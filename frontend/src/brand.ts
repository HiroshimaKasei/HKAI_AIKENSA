// HIROSHIMA KASEI corporate colours (from the company logo: letters alternate steel blue / red).
// Brand blue is the UI's primary colour. Brand red is used only for the wordmarks: OK / NG keep Mantine's green /
// red so a verdict never looks like decoration.
import type { MantineColorsTuple } from "@mantine/core";

export const BRAND = {
  blue: "#557C96",
  red: "#C8464E",
  // slightly lighter variants: the logo colours on a dark background
  blueOnDark: "#7FA3BB",
  redOnDark: "#E06A72",
} as const;

// 10 shades, light -> dark; index 6 is the logo colour
export const hkBlue: MantineColorsTuple = [
  "#eef3f6",
  "#dce6ec",
  "#b7cbd8",
  "#8faec2",
  "#7095ad",
  "#5f88a1",
  "#557c96",
  "#476a81",
  "#3b586b",
  "#2d4453",
];

export const hkRed: MantineColorsTuple = [
  "#fcecee",
  "#f6d5d8",
  "#eba9af",
  "#e07b84",
  "#d65e68",
  "#cf4f59",
  "#c8464e",
  "#a93a41",
  "#8a2f35",
  "#6b2429",
];

/** Path of the company logo file, if one is installed (frontend/public/brand/). */
export const COMPANY_LOGO_URL = "/brand/company-logo.png";
