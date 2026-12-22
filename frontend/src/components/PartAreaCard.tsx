// Settings: where a part (or a 日常点検 gauge position) is cut from the merged canvas. Shown on the live canvas;
// click the canvas to move the area there, or type x / y / w / h. Saved for this station only
// (data/settings/<station>/parts/<part>.yaml); the part file keeps the default.
import {
  Alert,
  Switch,
  Button,
  Card,
  Checkbox,
  Group,
  Image,
  List,
  Loader,
  Modal,
  MultiSelect,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
} from "@mantine/core";
import { IconArrowBackUp, IconCopy, IconDeviceFloppy, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { setOptions } from "@/cameraSets";
import { PartSelect } from "@/components/PartSelect";
import { localText, uiLang } from "@/i18n";

import {
  api,
  type GeometryCopy,
  mergeSnapshotUrl,
  type PartGeometry,
  partImageUrl,
  type RecipeInfo,
} from "@/api/client";
import { LeftoverAlert, PartFileUndo, SaveTargetBadge, usePartRefresh } from "@/components/PartFileNote";
import { WindowsFittedNote } from "@/components/WindowsFittedNote";
import { partLabel, partOptions } from "@/partLabel";

type Rect4 = [number, number, number, number];
type Quad = [number, number][];
const PREVIEW_SCALE = 0.15;

/** ``part`` / ``onPart``: a part selection shared with the page; without them the card keeps its own.
 *  ``hidePicker``: the page chooses the part (品番・レシピ管理). */
export function PartAreaCard({
  sample = null,
  part: shared,
  onPart,
  hidePicker = false,
}: {
  sample?: string | null;
  part?: string | null;
  onPart?: (id: string | null) => void;
  hidePicker?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const qc = useQueryClient();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const valid = (parts.data ?? []).filter((p) => p.valid);
  const daily = valid.filter((p) => p.kind === "daily_check");
  const [own, setOwn] = useState<string | null>(null);
  const part = shared !== undefined ? shared : own;
  const setPart = onPart ?? setOwn;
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
  const refresh = usePartRefresh();
  // a part's crop lives in the part file; RH / LH may share it there: save for this variant only?
  const [variantOnly, setVariantOnly] = useState(false);
  useEffect(() => setVariantOnly(false), [part]);
  const fileMode = g?.storage === "part_file";
  const sharedBy = (g?.applies_to ?? []).filter(Boolean);
  const variantName = part?.split("/")[1] ?? "";
  const only = fileMode && variantOnly ? { variant_only: true } : {};
  const [draft, setDraft] = useState<Rect4 | null>(null);
  const [fitted, setFitted] = useState<PartGeometry["windows_fitted"] | null>(null);
  useEffect(() => setDraft(null), [part, g?.image_rect?.join(",")]);
  const rect = draft ?? ((g?.image_rect ?? null) as Rect4 | null);
  const dirty = draft != null && g?.image_rect != null && draft.join(",") !== g.image_rect.join(",");
  const [stamp, setStamp] = useState(0);
  const [canvasError, setCanvasError] = useState(false);
  const canvasUrl = useMemo(
    () => (part ? mergeSnapshotUrl(info?.profile ?? "default", PREVIEW_SCALE, undefined, { part, sample }) : null),
    [part, info?.profile, stamp, sample],
  );
  const resultUrl = useMemo(
    () => (part ? partImageUrl(part, 1600, sample) : null),
    [part, stamp, g?.image_rect?.join(","), g?.warp_quad?.join(","), g?.rotation_deg, sample],
  );
  // a part cut with a warp: its 4 canvas corners move together (the size, and so mm/px, stays), or one corner
  // at a time (the part image grows / shrinks with the frame so mm/px stays: the server works out the size)
  const [quadDraft, setQuadDraft] = useState<Quad | null>(null);
  const [quadMode, setQuadMode] = useState<"move" | "corners">("move");
  const [dragCorner, setDragCorner] = useState<number | null>(null);
  useEffect(() => setQuadDraft(null), [part, g?.warp_quad?.join(",")]);
  const quad = quadDraft ?? ((g?.warp_quad ?? null) as Quad | null);
  const quadDirty = quadDraft != null && g?.warp_quad != null && quadDraft.join(",") !== g.warp_quad.join(",");
  const saveQuad = useMutation({
    mutationFn: (q: Quad | null) =>
      api.setPartGeometry(part ?? "", {
        warp_quad: q,
        rotation_deg: q == null ? null : rot,
        ...only,
      }),
    onSuccess: (data) => {
      qc.setQueryData(["part-geometry", part], data);
      refresh();
      setQuadDraft(null);
      setRotDraft(null);
    },
  });
  // the crop frame turned around its centre (a template board that is not perfectly level)
  const [rotDraft, setRotDraft] = useState<number | null>(null);
  useEffect(() => setRotDraft(null), [part, g?.rotation_deg]);
  const rot = rotDraft ?? g?.rotation_deg ?? 0;
  const rotDirty = rotDraft != null && rotDraft !== (g?.rotation_deg ?? 0);
  // one row of short labels (x / y / w / h / 回転, all inputs on one line); what they mean is one line below
  const rotInput = (
    <NumberInput
      label={t("settings.areaRotation")}
      value={rot}
      min={-45}
      max={45}
      step={0.1}
      decimalScale={2}
      suffix="°"
      onChange={(v) => setRotDraft(Math.max(-45, Math.min(45, Number(v) || 0)))}
    />
  );
  const [copyOpen, setCopyOpen] = useState(false);
  useEffect(() => setCanvasError(false), [canvasUrl]);

  const save = useMutation({
    mutationFn: (r: Rect4 | null) =>
      api.setPartGeometry(part ?? "", {
        image_rect: r,
        rotation_deg: r == null ? null : rot,
        ...only,
      }),
    onSuccess: (data) => {
      qc.setQueryData(["part-geometry", part], data);
      refresh(); // 日常点検: windows fitted to the new crop; parts: the undo count
      setFitted(data.windows_fitted);
      setDraft(null);
      setRotDraft(null);
    },
  });

  const calib = useQuery({ queryKey: ["calibration"], queryFn: api.calibration });
  const saveSet = useMutation({
    mutationFn: (camera_set: string) => api.setPartGeometry(part ?? "", { camera_set, ...only }),
    onSuccess: (data) => {
      qc.setQueryData(["part-geometry", part], data);
      refresh();
      void qc.invalidateQueries({ queryKey: ["parts"] }); // the merged image of this part is another one now
      setStamp((n) => n + 1);
    },
  });
  useEffect(() => saveSet.reset(), [part]); // eslint-disable-line react-hooks/exhaustive-deps
  const sets = calib.data ? setOptions(t, calib.data) : [];
  const setPicker = g && fileMode && (sets.length > 1 || !g.camera_set_known) && (
    <Stack gap="xs">
      <Select
        label={t("camSet.partSet")}
        description={t("camSet.partSetHelp")}
        w={480}
        allowDeselect={false}
        data={g.camera_set_known ? sets : [...sets, { value: g.camera_set, label: g.camera_set, disabled: true }]}
        value={g.camera_set}
        disabled={saveSet.isPending || dirty || quadDraft != null}
        onChange={(v) => v && v !== g.camera_set && saveSet.mutate(v)}
      />
      {!g.camera_set_known && <Alert color="red">{t("camSet.unknown", { name: g.camera_set })}</Alert>}
      {saveSet.error && <Alert color="red">{saveSet.error.message}</Alert>}
    </Stack>
  );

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
  /** Move the 4 corners by (dx, dy), kept inside the canvas. */
  const shiftQuad = (q: Quad, dx: number, dy: number): Quad => {
    const xs = q.map((p) => p[0]);
    const ys = q.map((p) => p[1]);
    const ddx = Math.max(-Math.min(...xs), Math.min(dx, cw - Math.max(...xs)));
    const ddy = Math.max(-Math.min(...ys), Math.min(dy, ch - Math.max(...ys)));
    return q.map(([x, y]) => [Math.round((x + ddx) * 10) / 10, Math.round((y + ddy) * 10) / 10]);
  };
  const moveQuadTo = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!quad) return;
    const box = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - box.left) / box.width) * cw;
    const y = ((e.clientY - box.top) / box.height) * ch;
    const cx = quad.reduce((s, p) => s + p[0], 0) / 4;
    const cy = quad.reduce((s, p) => s + p[1], 0) / 4;
    setQuadDraft(shiftQuad(quad, x - cx, y - cy));
  };
  const setQuadCorner = (i: 0 | 1, v: number | string) => {
    if (!quad) return;
    const d = (Number(v) || 0) - quad[0]![i];
    setQuadDraft(shiftQuad(quad, i === 0 ? d : 0, i === 1 ? d : 0));
  };
  /** The frame's width / height on the canvas (the corners' extent). */
  const quadExtent = (q: Quad): [number, number] => {
    const xs = q.map((p) => p[0]);
    const ys = q.map((p) => p[1]);
    return [Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
  };
  /** Stretch the frame to width / height ``v`` around its top-left corner (the part image size follows). */
  const setQuadExtent = (i: 0 | 1, v: number | string) => {
    if (!quad) return;
    const ext = quadExtent(quad)[i];
    const want = Number(v) || 0;
    if (ext <= 0 || want < 16) return;
    const o = quad[0]![i];
    const lim = i === 0 ? cw : ch;
    const f = Math.min(want / ext, Math.max(...quad.map((p) => (p[i] > o ? (lim - o) / (p[i] - o) : Infinity))));
    setQuadDraft(
      quad.map((p) => {
        const q = [...p] as [number, number];
        q[i] = Math.round((o + (p[i] - o) * f) * 10) / 10;
        return q;
      }) as Quad,
    );
  };
  /** One corner to (x, y) on the canvas (the frame is drawn turned by ``rot`` around its centre). */
  const setCorner = (k: number, x: number, y: number) => {
    if (!quad) return;
    const cx = quad.reduce((s, p) => s + p[0], 0) / 4;
    const cy = quad.reduce((s, p) => s + p[1], 0) / 4;
    const a = (-rot * Math.PI) / 180; // undo the drawn rotation
    const ux = cx + (x - cx) * Math.cos(a) - (y - cy) * Math.sin(a);
    const uy = cy + (x - cx) * Math.sin(a) + (y - cy) * Math.cos(a);
    const q = quad.map((p) => [...p]) as Quad;
    q[k] = [Math.round(Math.max(0, Math.min(cw, ux)) * 10) / 10, Math.round(Math.max(0, Math.min(ch, uy)) * 10) / 10];
    setQuadDraft(q);
  };
  const svgPoint = (e: React.PointerEvent<SVGSVGElement>): [number, number] => {
    const box = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - box.left) / box.width) * cw, ((e.clientY - box.top) / box.height) * ch];
  };
  // the part image size the corners give (same rule as the server: mm/px stays)
  const quadSize = (): [number, number] | null => {
    const fq = (g?.warp_quad ?? null) as Quad | null;
    const size = g?.part_image_size as [number, number] | undefined;
    if (!quad || !fq || !size) return null;
    const d = (a: [number, number], b: [number, number]) => Math.hypot(a[0] - b[0], a[1] - b[1]);
    const [tl, tr, br, bl] = quad as [number, number][];
    const [otl, otr, obr, obl] = fq as [number, number][];
    const w = Math.round((size[0] * (d(tl!, tr!) + d(bl!, br!))) / Math.max(d(otl!, otr!) + d(obl!, obr!), 1e-9));
    const h = Math.round((size[1] * (d(tl!, bl!) + d(tr!, br!))) / Math.max(d(otl!, obl!) + d(otr!, obr!), 1e-9));
    return Math.abs(w - size[0]) <= 1 && Math.abs(h - size[1]) <= 1 ? size : [Math.max(8, w), Math.max(8, h)];
  };
  const newSize = quadSize();
  const sizeChanged =
    newSize != null && g?.part_image_size != null && newSize.join(",") !== g.part_image_size.join(",");
  const fileQuad = (g?.file_warp_quad ?? null) as Quad | null;
  const label = (p: (typeof valid)[number]) => localText(p.name, lang) ?? p.id;
  const fileRect = (g?.file_image_rect ?? null) as Rect4 | null;
  // a part: saved in its part file — RH / LH sharing, undo, values left on this PC from before
  const fileBar = g && fileMode && part && (
    <Stack gap="xs">
      <Group gap="md">
        {sharedBy.length > 1 && (
          <Switch
            label={t("partFile.variantOnly", { v: variantName })}
            checked={variantOnly}
            onChange={(e) => setVariantOnly(e.currentTarget.checked)}
          />
        )}
        <PartFileUndo recipeId={part} backups={g.backups} disabled={dirty || quadDirty || rotDirty} />
        <Text size="xs" c="dimmed">
          {t("partFile.savedIn", { file: g.part_file ?? "?" })}
        </Text>
      </Group>
      <LeftoverAlert recipeId={part} show={g.leftover} />
    </Stack>
  );

  return (
    <Card withBorder>
      <Stack>
        <div>
          <Text fw={600}>{t("settings.area")}</Text>
          <Text size="sm" c="dimmed">
            {t("settings.areaHelp")}
          </Text>
        </div>
        <Group align="end" wrap="wrap" display={hidePicker ? "none" : undefined}>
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
          <PartSelect
            label={t("settings.areaPart")}
            w={480}
            value={part}
            onChange={setPart}
            data={partOptions(valid, t("nav.dailyCheck"))}
          />
        </Group>
        {geo.isLoading && <Loader size="sm" />}
        {geo.error && <Alert color="red">{String(geo.error)}</Alert>}
        {setPicker}
        {g && !g.rect_mode && quad && (
          <>
            <div
              style={{
                position: "relative",
                width: "100%",
                aspectRatio: `${cw} / ${ch}`,
                background: "#111",
                borderRadius: 4,
              }}
            >
              {canvasUrl && !canvasError && (
                <img
                  src={canvasUrl}
                  alt=""
                  onError={() => setCanvasError(true)}
                  style={{
                    position: "absolute",
                    inset: 0,
                    width: "100%",
                    height: "100%",
                    objectFit: "fill",
                  }}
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
                onClick={quadMode === "move" ? moveQuadTo : undefined}
                onPointerMove={(e) => {
                  if (dragCorner == null) return;
                  const [x, y] = svgPoint(e);
                  setCorner(dragCorner, x, y);
                }}
                onPointerUp={() => setDragCorner(null)}
                onPointerLeave={() => setDragCorner(null)}
                style={{
                  position: "absolute",
                  inset: 0,
                  width: "100%",
                  height: "100%",
                  cursor: "crosshair",
                }}
              >
                {fileQuad && fileQuad.join(",") !== quad.join(",") && (
                  <polygon
                    points={fileQuad.map((p) => p.join(",")).join(" ")}
                    fill="none"
                    stroke="#adb5bd"
                    strokeWidth={cw / 400}
                    strokeDasharray={`${cw / 100} ${cw / 150}`}
                  />
                )}
                <g
                  transform={`rotate(${rot} ${quad.reduce((s, p) => s + p[0], 0) / 4} ${quad.reduce((s, p) => s + p[1], 0) / 4})`}
                >
                  <polygon
                    points={quad.map((p) => p.join(",")).join(" ")}
                    fill="rgba(34,139,230,0.18)"
                    stroke={quadDirty || rotDirty ? "#fab005" : "#228be6"}
                    strokeWidth={cw / 250}
                  />
                  {quad.map(([x, y], i) => (
                    <circle
                      key={i}
                      cx={x}
                      cy={y}
                      r={quadMode === "corners" ? cw / 110 : cw / 160}
                      fill={quadDirty || rotDirty ? "#fab005" : "#228be6"}
                      stroke={quadMode === "corners" ? "#fff" : "none"}
                      strokeWidth={cw / 600}
                      style={{ cursor: quadMode === "corners" ? "grab" : undefined }}
                      onPointerDown={(e) => {
                        if (quadMode !== "corners") return;
                        e.stopPropagation();
                        (e.currentTarget.ownerSVGElement as SVGSVGElement | null)?.setPointerCapture(e.pointerId);
                        setDragCorner(i);
                      }}
                    />
                  ))}
                </g>
              </svg>
            </div>
            <Text size="xs" c="dimmed">
              {t("settings.areaQuadClick", {
                w: cw,
                h: ch,
                pw: g.part_image_size?.[0] ?? "?",
                ph: g.part_image_size?.[1] ?? "?",
              })}
            </Text>
            <SegmentedControl
              w="fit-content"
              value={quadMode}
              color="blue"
              onChange={(v) => setQuadMode(v as "move" | "corners")}
              data={[
                { value: "move", label: t("settings.areaQuadMove") },
                { value: "corners", label: t("settings.areaQuadCornersMode") },
              ]}
            />
            {/* both modes: position of the top-left corner, frame size, rotation */}
            <SimpleGrid cols={5} spacing="xs" maw={760}>
                {(["x", "y"] as const).map((n, i) => (
                  <NumberInput
                    key={n}
                    label={n}
                    value={quad[0]![i]}
                    step={10}
                    decimalScale={1}
                    onChange={(v) => setQuadCorner(i as 0 | 1, v)}
                  />
                ))}
                {(["w", "h"] as const).map((n, i) => (
                  <NumberInput
                    key={n}
                    label={n}
                    value={Math.round(quadExtent(quad)[i as 0 | 1] * 10) / 10}
                    min={16}
                    step={10}
                    decimalScale={1}
                    onChange={(v) => setQuadExtent(i as 0 | 1, v)}
                  />
                ))}
                {rotInput}
              </SimpleGrid>
            <Text size="xs" c="dimmed" mt={-8}>
              {t("settings.areaQuadFields")} · {t("settings.areaRotationHelp")}
            </Text>
            {quadMode === "corners" && (
              <Stack gap="xs">
                <Text size="xs" c="dimmed">
                  {t("settings.areaQuadCornersHelp")}
                </Text>
                <SimpleGrid cols={{ base: 2, md: 4 }} spacing="xs" maw={900}>
                  {quad.map(([x, y], k) => (
                    <Group key={k} gap={4} wrap="nowrap" align="end">
                      {([x, y] as const).map((v, j) => (
                        <NumberInput
                          key={j}
                          label={`${["TL", "TR", "BR", "BL"][k]} ${j === 0 ? "x" : "y"}`}
                          value={v}
                          step={5}
                          decimalScale={1}
                          w={100}
                          onChange={(n) => {
                            const q = quad.map((p) => [...p]) as Quad;
                            q[k]![j] = Math.max(0, Math.min(j === 0 ? cw : ch, Number(n) || 0));
                            setQuadDraft(q);
                          }}
                        />
                      ))}
                    </Group>
                  ))}
                </SimpleGrid>
              </Stack>
            )}
            {newSize && (
              <Text size="sm" fw={sizeChanged ? 700 : undefined} c={sizeChanged ? "yellow" : "dimmed"}>
                {sizeChanged
                  ? t("settings.areaQuadNewSize", {
                      w: newSize[0],
                      h: newSize[1],
                      ow: g.part_image_size?.[0],
                      oh: g.part_image_size?.[1],
                    })
                  : t("settings.areaQuadSize", { w: newSize[0], h: newSize[1] })}
              </Text>
            )}
            <Group gap="xs">
              <Button
                leftSection={<IconDeviceFloppy size={16} />}
                disabled={!quadDirty && !rotDirty}
                loading={saveQuad.isPending}
                onClick={() => saveQuad.mutate(quad)}
              >
                {t("common.save")}
              </Button>
              {(quadDirty || rotDirty) && (
                <Button
                  variant="default"
                  onClick={() => {
                    setQuadDraft(null);
                    setRotDraft(null);
                  }}
                >
                  {t("parts.discard")}
                </Button>
              )}
              {(fileMode ? g.local_warp_quad : g.local_warp_quad || g.rotation_deg !== 0) && (
                <Button
                  variant="light"
                  leftSection={<IconArrowBackUp size={16} />}
                  onClick={() => saveQuad.mutate(null)}
                  loading={saveQuad.isPending}
                >
                  {fileMode ? t("partFile.discardOne") : t("settings.areaBack")}
                </Button>
              )}
              <Button
                variant="light"
                leftSection={<IconCopy size={16} />}
                disabled={quadDirty || rotDirty}
                onClick={() => setCopyOpen(true)}
              >
                {t("settings.copyButton")}
              </Button>
              <Button variant="subtle" leftSection={<IconRefresh size={16} />} onClick={() => setStamp((s) => s + 1)}>
                {t("settings.areaRefresh")}
              </Button>
              <SaveTargetBadge
                storage={g.storage}
                appliesTo={variantOnly ? [variantName] : g.applies_to}
                local={fileMode ? g.leftover : g.local_warp_quad || g.rotation_deg !== 0}
              />
              <Text size="xs" c="dimmed">
                {t("settings.areaQuadCorners")}:{" "}
                {quad.map((p) => `(${p.map((v) => Math.round(v)).join(", ")})`).join(" ")}
              </Text>
            </Group>
            {fileBar}
            {saveQuad.error && <Alert color="red">{String(saveQuad.error)}</Alert>}
            <div>
              <Text size="sm" fw={500} mb={4}>
                {t("settings.areaResult")}
              </Text>
              {resultUrl && (
                <Image
                  src={resultUrl}
                  alt=""
                  radius="sm"
                  fallbackSrc=""
                  style={{
                    maxHeight: 320,
                    objectFit: "contain",
                    objectPosition: "left",
                  }}
                />
              )}
            </div>
          </>
        )}
        {g && g.rect_mode && rect && (
          <>
            <div
              style={{
                position: "relative",
                width: "100%",
                aspectRatio: `${cw} / ${ch}`,
                background: "#111",
                borderRadius: 4,
              }}
            >
              {canvasUrl && !canvasError && (
                <img
                  src={canvasUrl}
                  alt=""
                  onError={() => setCanvasError(true)}
                  style={{
                    position: "absolute",
                    inset: 0,
                    width: "100%",
                    height: "100%",
                    objectFit: "fill",
                  }}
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
                style={{
                  position: "absolute",
                  inset: 0,
                  width: "100%",
                  height: "100%",
                  cursor: "crosshair",
                }}
              >
                {fileRect && fileRect.join(",") !== rect.join(",") && (
                  <rect
                    x={fileRect[0]}
                    y={fileRect[1]}
                    width={fileRect[2]}
                    height={fileRect[3]}
                    fill="none"
                    stroke="#adb5bd"
                    strokeWidth={cw / 400}
                    strokeDasharray={`${cw / 100} ${cw / 150}`}
                  />
                )}
                <rect
                  x={rect[0]}
                  y={rect[1]}
                  width={rect[2]}
                  height={rect[3]}
                  transform={`rotate(${rot} ${rect[0] + rect[2] / 2} ${rect[1] + rect[3] / 2})`}
                  fill="rgba(34,139,230,0.18)"
                  stroke={dirty || rotDirty ? "#fab005" : "#228be6"}
                  strokeWidth={cw / 250}
                />
              </svg>
            </div>
            <Text size="xs" c="dimmed">
              {t("settings.areaClick", { w: cw, h: ch })}
            </Text>
            <SimpleGrid cols={5} spacing="xs" maw={760}>
                {(["x", "y", "w", "h"] as const).map((n, i) => (
                  <NumberInput
                    key={n}
                    label={n}
                    value={rect[i]}
                    min={0}
                    step={i < 2 ? 10 : 50}
                    onChange={(v) => set(i, v)}
                  />
                ))}
                {rotInput}
              </SimpleGrid>
            <Text size="xs" c="dimmed" mt={-8}>
              {t("settings.areaRectFields")} · {t("settings.areaRotationHelp")}
            </Text>
            <Group gap="xs">
              <Button
                leftSection={<IconDeviceFloppy size={16} />}
                disabled={!dirty && !rotDirty}
                loading={save.isPending}
                onClick={() => save.mutate(rect)}
              >
                {t("common.save")}
              </Button>
              {(dirty || rotDirty) && (
                <Button
                  variant="default"
                  onClick={() => {
                    setDraft(null);
                    setRotDraft(null);
                  }}
                >
                  {t("parts.discard")}
                </Button>
              )}
              {(fileMode ? g.local_image_rect : g.local_image_rect || g.rotation_deg !== 0) && (
                <Button
                  variant="light"
                  leftSection={<IconArrowBackUp size={16} />}
                  onClick={() => save.mutate(null)}
                  loading={save.isPending}
                >
                  {fileMode ? t("partFile.discardOne") : t("settings.areaBack")}
                </Button>
              )}
              <Button
                variant="light"
                leftSection={<IconCopy size={16} />}
                disabled={dirty || rotDirty}
                onClick={() => setCopyOpen(true)}
              >
                {t("settings.copyButton")}
              </Button>
              <Button variant="subtle" leftSection={<IconRefresh size={16} />} onClick={() => setStamp((s) => s + 1)}>
                {t("settings.areaRefresh")}
              </Button>
              <SaveTargetBadge
                storage={g.storage}
                appliesTo={variantOnly ? [variantName] : g.applies_to}
                local={fileMode ? g.leftover : g.local_image_rect || g.rotation_deg !== 0}
              />
              <Text size="xs" c="dimmed">
                {t("settings.areaFileValue")}: [{(fileRect ?? []).join(", ")}]
              </Text>
            </Group>
            {fileBar}
            {save.error && <Alert color="red">{String(save.error)}</Alert>}
            <WindowsFittedNote items={fitted} onClose={() => setFitted(null)} />
            <div>
              <Text size="sm" fw={500} mb={4}>
                {t("settings.areaResult")}
              </Text>
              {resultUrl && (
                <Image
                  src={resultUrl}
                  alt=""
                  radius="sm"
                  fallbackSrc=""
                  style={{
                    maxHeight: 320,
                    objectFit: "contain",
                    objectPosition: "left",
                  }}
                />
              )}
            </div>
          </>
        )}
      </Stack>
      {info && g && (
        <CopyAreaModal
          opened={copyOpen}
          onClose={() => setCopyOpen(false)}
          source={info}
          area={
            g.image_rect
              ? `[${g.image_rect.join(", ")}]`
              : (g.warp_quad ?? []).map((p) => `(${p.map((v) => Math.round(v)).join(", ")})`).join(" ")
          }
          size={(g.part_image_size ?? null) as [number, number] | null}
          rotation={g.rotation_deg}
          mmPerPx={g.mm_per_px}
          parts={valid}
        />
      )}
    </Card>
  );
}

/** Copy the saved crop area (and / or mm/px) of one part to others on this PC. */
function CopyAreaModal({
  opened,
  onClose,
  source,
  area,
  size,
  rotation,
  mmPerPx,
  parts,
}: {
  opened: boolean;
  onClose: () => void;
  source: RecipeInfo;
  area: string;
  size: [number, number] | null;
  rotation: number;
  mmPerPx: number;
  parts: RecipeInfo[];
}) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const qc = useQueryClient();
  const [targets, setTargets] = useState<string[]>([]);
  const [withRect, setWithRect] = useState(true);
  const [withScale, setWithScale] = useState(false);
  const [result, setResult] = useState<GeometryCopy[] | null>(null);
  // same kind only: a product's area is not a 日常点検 gauge position
  const candidates = parts.filter((p) => p.id !== source.id && p.kind === source.kind);
  // a part (part file) of another image size takes the frame with its size, at its own mm/px (the server refuses
  // a part whose windows would not fit); a 日常点検 gauge position only takes the same size
  const sameSize = (p: RecipeInfo) =>
    size != null && p.image_size?.[0] === size[0] && p.image_size?.[1] === size[1];
  const resizes = source.kind !== "daily_check";
  const fits = (p: RecipeInfo) => !withRect || resizes || sameSize(p);
  const allowed = candidates.filter(fits);
  const sameSizeParts = candidates.filter(sameSize);
  const sameVehicle = allowed.filter((p) => p.vehicle_code && p.vehicle_code === source.vehicle_code);
  const byId = new Map(parts.map((p) => [p.id, p]));
  const options = partOptions(candidates).map((o) => {
    const p = byId.get(o.value);
    if (!p || !withRect || sameSize(p)) return o;
    const s = p.image_size ? `${p.image_size[0]}×${p.image_size[1]}` : "?";
    if (fits(p)) return { ...o, label: `${o.label}  — ${t("settings.copyResize", { s })}` };
    return {
      ...o,
      label: `${o.label}  — ${t("settings.copyOtherSize", { s })}`,
      disabled: true,
    };
  });
  useEffect(() => setTargets((ts) => ts.filter((id) => allowed.some((p) => p.id === id))), [withRect]);
  useEffect(() => {
    if (opened) {
      setTargets([]);
      setResult(null);
    }
  }, [opened, source.id]);
  const copy = useMutation({
    mutationFn: () =>
      api.copyPartGeometry(source.id, {
        targets,
        area: withRect,
        mm_per_px: withScale,
      }),
    onSuccess: (res) => {
      setResult(res);
      void qc.invalidateQueries({ queryKey: ["part-geometry"] });
      void qc.invalidateQueries({ queryKey: ["daily-check"] });
    },
  });

  return (
    <Modal opened={opened} onClose={onClose} title={t("settings.copyTitle")} size="lg" centered>
      <Stack>
        <Text size="sm">
          {t("settings.copyFrom")}: <b>{partLabel(source, lang, t("nav.dailyCheck"))}</b>
        </Text>
        <Group gap="lg">
          <Checkbox
            checked={withRect}
            onChange={(e) => setWithRect(e.currentTarget.checked)}
            label={`${t("settings.copyRect")} ${area}${size ? ` · ${size[0]}×${size[1]}` : ""}${rotation ? ` · ${rotation}°` : ""}`}
          />
          <Checkbox
            checked={withScale}
            onChange={(e) => setWithScale(e.currentTarget.checked)}
            label={`mm/px (${mmPerPx.toFixed(4)})`}
          />
        </Group>
        <MultiSelect
          label={t("settings.copyTo")}
          searchable
          clearable
          value={targets}
          onChange={setTargets}
          data={options}
          maxDropdownHeight={320}
        />
        <Group gap="xs">
          {sameVehicle.length > 0 && (
            <Button size="xs" variant="default" onClick={() => setTargets(sameVehicle.map((p) => p.id))}>
              {t(withRect && !resizes ? "settings.copySameVehicle" : "settings.copyVehicleAll", {
                v: source.vehicle_code,
                n: sameVehicle.length,
              })}
            </Button>
          )}
          {withRect && (
            <Button
              size="xs"
              variant="default"
              disabled={sameSizeParts.length === 0}
              onClick={() => setTargets(sameSizeParts.map((p) => p.id))}
            >
              {t("settings.copySameSize", { n: sameSizeParts.length })}
            </Button>
          )}
          {(!withRect || resizes) && (
            <Button
              size="xs"
              variant="default"
              disabled={allowed.length === 0}
              onClick={() => setTargets(allowed.map((p) => p.id))}
            >
              {t("settings.copyAll", { n: allowed.length })}
            </Button>
          )}
        </Group>
        <Text size="xs" c="dimmed">
          {t("settings.copyHelp")}
        </Text>
        {copy.error && <Alert color="red">{String(copy.error)}</Alert>}
        {result && (
          <Alert
            color={result.every((r) => r.ok) ? "green" : "yellow"}
            title={t("settings.copyDone", {
              n: result.filter((r) => r.ok).length,
            })}
          >
            {result.some((r) => !r.ok) && (
              <List size="sm">
                {result
                  .filter((r) => !r.ok)
                  .map((r) => {
                    const p = byId.get(r.recipe_id);
                    return (
                      <List.Item key={r.recipe_id}>
                        {p ? partLabel(p, lang) : r.recipe_id}: {r.error}
                      </List.Item>
                    );
                  })}
              </List>
            )}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("settings.copyClose")}
          </Button>
          <Button
            leftSection={<IconCopy size={16} />}
            disabled={targets.length === 0 || (!withRect && !withScale)}
            loading={copy.isPending}
            onClick={() => copy.mutate()}
          >
            {t("settings.copyRun", { n: targets.length })}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
