// Settings: where a part (or a 日常点検 gauge position) is cut from the merged canvas. Shown on the live canvas;
// click the canvas to move the area there, or type x / y / w / h. Saved for this station only
// (data/settings/<station>/parts/<part>.yaml); the part file keeps the default.
import { Alert, Badge, Button, Card, Group, Image, Loader, NumberInput, SegmentedControl, Select, SimpleGrid, Stack, Text } from "@mantine/core";
import { IconArrowBackUp, IconDeviceFloppy, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, mergeSnapshotUrl, partImageUrl } from "@/api/client";

type Rect4 = [number, number, number, number];
const PREVIEW_SCALE = 0.15;

export function PartAreaCard() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language.startsWith("en") ? "en" : "ja";
  const qc = useQueryClient();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const valid = (parts.data ?? []).filter((p) => p.valid);
  const daily = valid.filter((p) => p.kind === "daily_check");
  const [part, setPart] = useState<string | null>(null);
  useEffect(() => {
    if (part == null && daily[0]) setPart(daily[0].id); // the 日常点検 positions first
  }, [daily.length]);
  const info = valid.find((p) => p.id === part);
  const geo = useQuery({
    queryKey: ["part-geometry", part],
    queryFn: () => api.partGeometry(part ?? ""),
    enabled: part != null,
  });
  const g = geo.data;
  const [draft, setDraft] = useState<Rect4 | null>(null);
  useEffect(() => setDraft(null), [part, g?.image_rect?.join(",")]);
  const rect = draft ?? ((g?.image_rect ?? null) as Rect4 | null);
  const dirty = draft != null && g?.image_rect != null && draft.join(",") !== g.image_rect.join(",");
  const [stamp, setStamp] = useState(0);
  const [canvasError, setCanvasError] = useState(false);
  const canvasUrl = useMemo(
    () => (part ? mergeSnapshotUrl(info?.profile ?? "default", PREVIEW_SCALE, undefined, { part }) : null),
    [part, info?.profile, stamp],
  );
  const resultUrl = useMemo(() => (part ? partImageUrl(part, 1600) : null), [part, stamp, g?.image_rect?.join(",")]);
  useEffect(() => setCanvasError(false), [canvasUrl]);

  const save = useMutation({
    mutationFn: (r: Rect4 | null) => api.setPartGeometry(part ?? "", { image_rect: r }),
    onSuccess: (data) => {
      qc.setQueryData(["part-geometry", part], data);
      void qc.invalidateQueries({ queryKey: ["daily-check"] });
      setDraft(null);
    },
  });

  const cw = g?.canvas_size[0] ?? 1;
  const ch = g?.canvas_size[1] ?? 1;
  const clamp = (r: Rect4): Rect4 => {
    const w = Math.max(16, Math.min(Math.round(r[2]), cw));
    const h = Math.max(16, Math.min(Math.round(r[3]), ch));
    return [Math.max(0, Math.min(Math.round(r[0]), cw - w)), Math.max(0, Math.min(Math.round(r[1]), ch - h)), w, h];
  };
  const set = (i: number, v: number | string) => {
    if (!rect) return;
    const r = [...rect] as Rect4;
    r[i] = Number(v) || 0;
    setDraft(clamp(r));
  };
  const moveTo = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!rect) return;
    const box = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - box.left) / box.width) * cw;
    const y = ((e.clientY - box.top) / box.height) * ch;
    setDraft(clamp([x - rect[2] / 2, y - rect[3] / 2, rect[2], rect[3]]));
  };
  const label = (p: (typeof valid)[number]) => p.name[lang] ?? p.name.ja ?? p.id;
  const fileRect = (g?.file_image_rect ?? null) as Rect4 | null;

  return (
    <Card withBorder>
      <Stack>
        <div>
          <Text fw={600}>{t("settings.area")}</Text>
          <Text size="sm" c="dimmed">
            {t("settings.areaHelp")}
          </Text>
        </div>
        <Group align="end" wrap="wrap">
          {daily.length > 0 && (
            <Stack gap={4}>
              <Text size="sm" fw={500}>
                {t("settings.areaDaily")}
              </Text>
              <SegmentedControl
                value={info?.kind === "daily_check" ? (part ?? "") : ""}
                onChange={setPart}
                data={daily.map((p) => ({ value: p.id, label: label(p) }))}
              />
            </Stack>
          )}
          <Select
            label={t("settings.areaPart")}
            searchable
            w={380}
            value={part}
            onChange={setPart}
            data={valid.map((p) => ({ value: p.id, label: `${p.kind === "daily_check" ? `${t("nav.dailyCheck")}: ` : ""}${p.id}  (${p.part_number})` }))}
          />
        </Group>
        {geo.isLoading && <Loader size="sm" />}
        {geo.error && <Alert color="red">{String(geo.error)}</Alert>}
        {g && !g.rect_mode && <Text c="dimmed">{t("settings.areaWarp")}</Text>}
        {g && g.rect_mode && rect && (
          <>
            <div style={{ position: "relative", width: "100%", aspectRatio: `${cw} / ${ch}`, background: "#111", borderRadius: 4 }}>
              {canvasUrl && !canvasError && (
                <img
                  src={canvasUrl}
                  alt=""
                  onError={() => setCanvasError(true)}
                  style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "fill" }}
                />
              )}
              {canvasError && (
                <Text c="dimmed" size="sm" style={{ position: "absolute", top: 8, left: 12 }}>
                  {t("settings.areaNoCanvas")}
                </Text>
              )}
              <svg
                viewBox={`0 0 ${cw} ${ch}`}
                preserveAspectRatio="none"
                onClick={moveTo}
                style={{ position: "absolute", inset: 0, width: "100%", height: "100%", cursor: "crosshair" }}
              >
                {fileRect && fileRect.join(",") !== rect.join(",") && (
                  <rect x={fileRect[0]} y={fileRect[1]} width={fileRect[2]} height={fileRect[3]} fill="none" stroke="#adb5bd" strokeWidth={cw / 400} strokeDasharray={`${cw / 100} ${cw / 150}`} />
                )}
                <rect x={rect[0]} y={rect[1]} width={rect[2]} height={rect[3]} fill="rgba(34,139,230,0.18)" stroke={dirty ? "#fab005" : "#228be6"} strokeWidth={cw / 250} />
              </svg>
            </div>
            <Text size="xs" c="dimmed">
              {t("settings.areaClick", { w: cw, h: ch })}
            </Text>
            <SimpleGrid cols={4} spacing="xs" maw={640}>
              {(["x", "y", "w", "h"] as const).map((n, i) => (
                <NumberInput key={n} label={n} value={rect[i]} min={0} step={i < 2 ? 10 : 50} onChange={(v) => set(i, v)} />
              ))}
            </SimpleGrid>
            <Group gap="xs">
              <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(rect)}>
                {t("common.save")}
              </Button>
              {dirty && (
                <Button variant="default" onClick={() => setDraft(null)}>
                  {t("parts.discard")}
                </Button>
              )}
              {g.local_image_rect && (
                <Button variant="light" leftSection={<IconArrowBackUp size={16} />} onClick={() => save.mutate(null)} loading={save.isPending}>
                  {t("settings.areaBack")}
                </Button>
              )}
              <Button variant="subtle" leftSection={<IconRefresh size={16} />} onClick={() => setStamp((s) => s + 1)}>
                {t("settings.areaRefresh")}
              </Button>
              <Badge variant="light" color={g.local_image_rect ? "blue" : "gray"}>
                {g.local_image_rect ? t("settings.areaLocal") : t("settings.areaFile")}
              </Badge>
              <Text size="xs" c="dimmed">
                {t("settings.areaFileValue")}: [{(fileRect ?? []).join(", ")}]
              </Text>
            </Group>
            {save.error && <Alert color="red">{String(save.error)}</Alert>}
            <div>
              <Text size="sm" fw={500} mb={4}>
                {t("settings.areaResult")}
              </Text>
              {resultUrl && <Image src={resultUrl} alt="" radius="sm" fallbackSrc="" style={{ maxHeight: 320, objectFit: "contain", objectPosition: "left" }} />}
            </div>
          </>
        )}
      </Stack>
    </Card>
  );
}
