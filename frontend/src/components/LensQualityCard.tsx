// The saved lens calibration of one camera: where on the image it is backed by board corners (green), thinly
// backed (yellow), not backed at all (red: the lens model is extrapolated there) or fits badly (orange), the
// reprojection error of every corner, the saved views and the lens values. Helps to decide whether to add
// views and calibrate again, and to debug a bad merge.
import { Alert, Badge, Box, Card, Group, Loader, SegmentedControl, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, lensViewUrl, snapshotUrl, type LensQuality } from "@/api/client";

const LEVEL_FILL: Record<string, string> = {
  good: "rgba(64,192,87,0.30)",
  thin: "rgba(250,176,5,0.38)",
  none: "rgba(250,82,82,0.42)",
  poor: "rgba(253,126,20,0.50)",
};
const REGIONS = ["topLeft", "top", "topRight", "left", "center", "right", "bottomLeft", "bottom", "bottomRight"];

const fmt = (v: number | null | undefined, d = 2) => (v == null ? "-" : v.toFixed(d));

function pointColor(err: number, limit: number) {
  if (err <= limit * 0.5) return "#40c057";
  if (err <= limit) return "#fab005";
  return "#fa5252";
}

/** Image regions (3 x 3) that have cells which are not "good". */
function weakRegions(q: NonNullable<LensQuality["quality"]>) {
  const [cols, rows] = q.grid;
  const found = new Set<string>();
  q.level.forEach((row, r) =>
    row.forEach((lv, c) => {
      if (lv === "good") return;
      const rr = Math.min(2, Math.floor((r / rows) * 3));
      const cc = Math.min(2, Math.floor((c / cols) * 3));
      found.add(REGIONS[rr * 3 + cc]!);
    }),
  );
  return REGIONS.filter((x) => found.has(x));
}

export function LensQualityCard({ cameraId }: { cameraId: string }) {
  const { t } = useTranslation();
  const q = useQuery({
    queryKey: ["lens-quality", cameraId],
    queryFn: () => api.lensQuality(cameraId),
    staleTime: 60_000,
    retry: false,
  });
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("calib.lensMapTitle", { cam: cameraId })}</Title>
          {q.data && <Summary d={q.data} />}
        </Group>
        {q.isLoading && (
          <Group gap="xs">
            <Loader size="sm" />
            <Text size="sm" c="dimmed">
              {t("calib.lensMapLoading")}
            </Text>
          </Group>
        )}
        {q.error && <Alert color="red">{q.error instanceof Error ? q.error.message : String(q.error)}</Alert>}
        {q.data && <LensMap d={q.data} cameraId={cameraId} />}
      </Stack>
    </Card>
  );
}

function Summary({ d }: { d: LensQuality }) {
  const { t } = useTranslation();
  const poor = d.rms_px != null && d.rms_px > d.max_rms_px;
  return (
    <Group gap={6}>
      <Badge color={d.problem ? "red" : "green"}>{d.problem ? t("calib.lensStale") : t("calib.lensInUse")}</Badge>
      <Badge color={poor ? "red" : "green"} variant="light">
        RMS {fmt(d.rms_px, 3)} px
      </Badge>
      {d.quality && (
        <Badge color={d.quality.covered >= 0.85 ? "green" : d.quality.covered >= 0.6 ? "yellow" : "red"} variant="light">
          {t("calib.lensCovered", { pct: Math.round(d.quality.covered * 100) })}
        </Badge>
      )}
    </Group>
  );
}

function LensMap({ d, cameraId }: { d: LensQuality; cameraId: string }) {
  const { t } = useTranslation();
  const [bg, setBg] = useState<string>(d.files.length ? "0" : "live");
  const [showPoints, setShowPoints] = useState(true);
  const q = d.quality;
  const [w, h] = d.image_size;
  const k = d.camera_matrix;
  const bgUrl = bg === "live" ? snapshotUrl(cameraId, 1280) : bg === "none" ? null : lensViewUrl(cameraId, Number(bg), d.record_id);
  const regions = q ? weakRegions(q) : [];
  const dot = Math.max(w, h) / 280;

  return (
    <Stack gap="sm">
      {d.problem && (
        <Alert color="red" variant="light" py={6}>
          {d.problem}
        </Alert>
      )}
      {d.views_rotated && (
        <Alert color="blue" variant="light" py={6}>
          {t("calib.lensConverted")}
        </Alert>
      )}
      {!q && d.error && (
        <Alert color="gray" variant="light" py={6}>
          {t("calib.lensNoViews", { reason: d.error })}
        </Alert>
      )}
      <SimpleGrid cols={{ base: 1, xl: 2 }} spacing="md">
        <Stack gap="xs">
          <Group gap="xs">
            <SegmentedControl
              size="xs"
              value={bg}
              onChange={setBg}
              data={[
                ...d.files.map((_, i) => ({ value: String(i), label: `#${i + 1}` })),
                { value: "live", label: t("calib.lensBgLive") },
                { value: "none", label: t("calib.lensBgNone") },
              ]}
            />
            {q && (
              <SegmentedControl
                size="xs"
                value={showPoints ? "pts" : "cells"}
                onChange={(v) => setShowPoints(v === "pts")}
                data={[
                  { value: "pts", label: t("calib.lensPoints") },
                  { value: "cells", label: t("calib.lensCellsOnly") },
                ]}
              />
            )}
          </Group>
          <Box style={{ position: "relative", width: "100%", aspectRatio: `${w} / ${h}`, background: "#111", borderRadius: 6, overflow: "hidden" }}>
            {bgUrl && (
              <img
                src={bgUrl}
                alt=""
                style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "fill", opacity: 0.75 }}
              />
            )}
            <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}>
              {q &&
                q.level.map((row, r) =>
                  row.map((lv, c) => {
                    const cw = w / q.grid[0];
                    const ch = h / q.grid[1];
                    const err = q.error_px[r]?.[c];
                    return (
                      <g key={`${r}-${c}`}>
                        <rect
                          x={c * cw}
                          y={r * ch}
                          width={cw}
                          height={ch}
                          fill={LEVEL_FILL[lv]}
                          stroke="rgba(255,255,255,0.25)"
                          strokeWidth={dot / 3}
                        >
                          <title>
                            {t(`calib.lensLevel.${lv}`)} · {t("calib.lensCellViews", { n: q.views[r]?.[c] ?? 0 })} ·{" "}
                            {q.corners[r]?.[c] ?? 0} pts · {err == null ? "-" : `${err.toFixed(2)} px`}
                          </title>
                        </rect>
                        {!showPoints && (
                          <text
                            x={c * cw + cw / 2}
                            y={r * ch + ch / 2}
                            fill="white"
                            fontSize={ch / 4}
                            textAnchor="middle"
                            dominantBaseline="middle"
                            style={{ paintOrder: "stroke", stroke: "black", strokeWidth: ch / 40 }}
                          >
                            {q.views[r]?.[c] ?? 0}
                          </text>
                        )}
                      </g>
                    );
                  }),
                )}
              {q &&
                showPoints &&
                q.points.map(([x, y, e], i) => <circle key={i} cx={x} cy={y} r={dot} fill={pointColor(e, d.max_rms_px)} />)}
              <circle cx={k[0]?.[2] ?? w / 2} cy={k[1]?.[2] ?? h / 2} r={dot * 3} fill="none" stroke="#4dabf7" strokeWidth={dot} />
              <line x1={w / 2 - dot * 6} y1={h / 2} x2={w / 2 + dot * 6} y2={h / 2} stroke="white" strokeWidth={dot / 2} />
              <line x1={w / 2} y1={h / 2 - dot * 6} x2={w / 2} y2={h / 2 + dot * 6} stroke="white" strokeWidth={dot / 2} />
            </svg>
          </Box>
          <Group gap="md">
            {(["good", "thin", "poor", "none"] as const).map((lv) => (
              <Group key={lv} gap={4}>
                <Box w={14} h={14} style={{ background: LEVEL_FILL[lv], border: "1px solid #888", borderRadius: 3 }} />
                <Text size="xs">{t(`calib.lensLevel.${lv}`, { n: q?.good_views ?? 3 })}</Text>
              </Group>
            ))}
            <Text size="xs" c="dimmed">
              {t("calib.lensMarks")}
            </Text>
          </Group>
        </Stack>

        <Stack gap="sm">
          {q && (
            <Alert color={regions.length ? "yellow" : "green"} variant="light">
              {regions.length
                ? t("calib.lensWeak", { list: regions.map((r) => t(`calib.region.${r}`)).join("、") })
                : t("calib.lensAllGood")}
            </Alert>
          )}
          <Table withRowBorders={false} fz="sm" verticalSpacing={2}>
            <Table.Tbody>
              <Table.Tr>
                <Table.Td c="dimmed">{t("calib.rms")}</Table.Td>
                <Table.Td>
                  {fmt(d.rms_px, 3)} px ({t("calib.lensLimit", { v: d.max_rms_px })})
                </Table.Td>
              </Table.Tr>
              <Table.Tr>
                <Table.Td c="dimmed">fx / fy</Table.Td>
                <Table.Td>
                  {fmt(k[0]?.[0], 1)} / {fmt(k[1]?.[1], 1)}
                  {d.std_fx_fy_cx_cy && ` (±${fmt(d.std_fx_fy_cx_cy[0], 1)})`}
                </Table.Td>
              </Table.Tr>
              <Table.Tr>
                <Table.Td c="dimmed">cx / cy</Table.Td>
                <Table.Td>
                  {fmt(k[0]?.[2], 1)} / {fmt(k[1]?.[2], 1)}{" "}
                  <Text span size="xs" c="dimmed">
                    ({t("calib.lensCentreOff", { dx: fmt((k[0]?.[2] ?? 0) - (w - 1) / 2, 0), dy: fmt((k[1]?.[2] ?? 0) - (h - 1) / 2, 0) })})
                  </Text>
                </Table.Td>
              </Table.Tr>
              <Table.Tr>
                <Table.Td c="dimmed">{t("calib.distortion")}</Table.Td>
                <Table.Td ff="monospace">{d.dist_coeffs.map((x) => x.toFixed(4)).join(", ")}</Table.Td>
              </Table.Tr>
              {q && (
                <Table.Tr>
                  <Table.Td c="dimmed">{t("calib.lensShift")}</Table.Td>
                  <Table.Td>
                    {t("calib.lensShiftValue", { edge: fmt(q.edge_shift_px, 1), corners: q.corner_shift_px.map((x) => x.toFixed(1)).join(" / ") })}
                  </Table.Td>
                </Table.Tr>
              )}
              <Table.Tr>
                <Table.Td c="dimmed">{t("calib.lensViewsDir")}</Table.Td>
                <Table.Td ff="monospace" fz="xs">
                  {d.views_dir ?? "-"}
                </Table.Td>
              </Table.Tr>
            </Table.Tbody>
          </Table>
          {q && (
            <Stack gap={4}>
              <Text size="sm" fw={600}>
                {t("calib.perView")}
              </Text>
              {q.view_rms_px.map((e, i) => {
                const pct = e == null ? 0 : Math.min(100, (e / (d.max_rms_px * 1.5)) * 100);
                const color = e == null ? "gray" : e <= d.max_rms_px * 0.5 ? "green" : e <= d.max_rms_px ? "yellow" : "red";
                return (
                  <Group
                    key={i}
                    gap="xs"
                    wrap="nowrap"
                    style={{ cursor: "pointer", opacity: bg === String(i) || bg === "live" || bg === "none" ? 1 : 0.7 }}
                    onClick={() => setBg(String(i))}
                  >
                    <Text size="xs" w={28} fw={bg === String(i) ? 700 : 400}>
                      #{i + 1}
                    </Text>
                    <Box style={{ flex: 1, height: 10, background: "var(--mantine-color-default-border)", borderRadius: 5 }}>
                      <Box
                        style={{ width: `${pct}%`, height: 10, borderRadius: 5, background: `var(--mantine-color-${color}-filled)` }}
                      />
                    </Box>
                    <Text size="xs" w={70} ta="right" ff="monospace">
                      {e == null ? t("calib.lensPoseFail") : `${e.toFixed(3)} px`}
                    </Text>
                  </Group>
                );
              })}
              <Text size="xs" c="dimmed">
                {t("calib.lensViewHint")}
              </Text>
            </Stack>
          )}
        </Stack>
      </SimpleGrid>
    </Stack>
  );
}
