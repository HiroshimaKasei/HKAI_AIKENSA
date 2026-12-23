// 日常点検: one page, three steps. The 100 mm gauge is measured at the positions of the station's daily-check part
// file (kind: daily_check): ① centre of the left camera, ② the boundary between the cameras, ③ centre of the
// right camera. Like a part, the check cuts ONE crop of the canvas; each position is a window (left / centre /
// right) of that crop where the gauge must lie. The model sees that whole crop for every position. The page shows
// only the crop, live (as the model sees it), each position's window with a 100 mm ruler at that position's scale
// and its own measure button; below, a zoom of the current step and its result. When every position passed today the
// page says so. A measurement is an ordinary inspection of that position (PLC button or the button).
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Collapse,
  Group,
  Loader,
  Modal,
  NumberInput,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Stepper,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconAdjustmentsHorizontal,
  IconCheck,
  IconCircleCheckFilled,
  IconInfoCircle,
  IconPlayerPlay,
  IconRuler2,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { localText, type Lang, uiLang } from "@/i18n";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  api,
  partImageUrl,
  resultImageUrl,
  type AikensaEvent,
  type DailyPosition,
  type PartGeometry,
} from "@/api/client";
import { AspectFit, FitScreen, useFitScreen } from "@/components/FitScreen";
import { OperatorInputs, rejectedKey } from "@/components/OperatorInputs";
import { WindowsFittedNote } from "@/components/WindowsFittedNote";
import { useLiveJpeg } from "@/components/PartLiveView";
import { useEngineering } from "@/hooks/useEngineering";
import { playSound, useNewEvents, useProduction } from "@/hooks/useProduction";

const STATUS_COLOR: Record<string, string> = {
  OK: "green",
  NG: "red",
  RECHECK: "orange",
};
const LIVE_WIDTH = 900;

export function DailyCheckPage() {
  const { t, i18n } = useTranslation();
  const lang: Lang = uiLang(i18n.language);
  // the page fits the window: the shared crop and the zoom / result share the free height
  const fit = useFitScreen();
  const qc = useQueryClient();
  const { data: prod } = useProduction();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { unlocked } = useEngineering(); // the crop and the zone are set by an engineer
  const dc = useQuery({ queryKey: ["daily-check"], queryFn: api.dailyCheck });
  const [notice, setNotice] = useState<string | null>(null);
  const [showResult, setShowResult] = useState(false);
  const positions = dc.data?.positions ?? [];
  const ids = new Set(positions.map((p) => p.recipe_id));

  // The production part is switched to the position being measured; the part chosen before comes back when
  // the page is left.
  const before = useRef<string | null | undefined>(undefined);
  const current = useRef<string | null>(null);
  const dailyIds = useRef<Set<string>>(new Set());
  current.current = prod?.selected ?? null;
  dailyIds.current = ids;
  useEffect(() => {
    if (prod && dc.data && before.current === undefined) {
      // ?before=… : an agent opened this page and the gauge position is already selected
      before.current = prod.selected && !ids.has(prod.selected) ? prod.selected : params.get("before");
    }
  });
  useEffect(
    () => () => {
      const cur = current.current;
      if (cur && dailyIds.current.has(cur) && before.current !== undefined) {
        void api.selectPart(before.current).then((p) => qc.setQueryData(["production"], p));
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  useNewEvents((ev: AikensaEvent) => {
    const d = ev.data as Record<string, unknown>;
    if (ev.type === "inspection.result" && ids.has(String(d.recipe_id))) {
      setNotice(null);
      setShowResult(true);
      playSound(d.sound as string | null);
      void qc.invalidateQueries({ queryKey: ["daily-check"] });
    } else if (ev.type === "assistant.select_part" && !ids.has(String(d.part))) {
      // an agent selects a production part: this page would select its gauge position again, so leave it
      before.current = String(d.part);
      void navigate("/inspection");
    } else if (ev.type === "production.error") {
      setNotice(t("prod.error", { message: String(d.message ?? "") }));
    }
  });

  const choose = useMutation({
    mutationFn: async (id: string) => (prod?.selected === id ? prod : api.selectPart(id)),
    onSuccess: (p) => {
      if (p) qc.setQueryData(["production"], p);
      setShowResult(false);
    },
  });
  const measure = useMutation({
    mutationFn: async (id: string) => {
      if (prod?.selected !== id) qc.setQueryData(["production"], await api.selectPart(id));
      return api.inspect();
    },
    onSuccess: (r) => {
      if (!r.accepted) setNotice(t(rejectedKey(r.reason)));
    },
    onError: (e: Error) => setNotice(e.message),
  });

  // the step on screen: the selected position, else the first one not passed today
  const firstOpen = positions.findIndex((p) => p.today?.status !== "OK");
  const selected = positions.findIndex((p) => p.recipe_id === prod?.selected);
  const asked = positions.findIndex((p) => p.recipe_id === params.get("position")); // opened by an agent
  const step = selected >= 0 ? selected : asked >= 0 ? asked : Math.max(0, firstOpen);
  // the PLC button measures the step on screen: select it as the production part
  const stepId = positions[step]?.recipe_id;
  useEffect(() => {
    if (stepId && prod && prod.state !== "busy" && prod.selected !== stepId && selected < 0 && !choose.isPending) {
      choose.mutate(stepId);
    }
  }, [stepId, selected]); // eslint-disable-line react-hooks/exhaustive-deps

  if (dc.isLoading || !prod) return <Loader />;
  if (dc.error) return <Alert color="red">{String(dc.error)}</Alert>;
  const data = dc.data!;
  const done = positions.filter((p) => p.today?.status === "OK").length;
  const allDone = positions.length > 0 && done === positions.length;
  const busy = prod.state === "busy";
  const cur = positions[step];

  const overlay = (size: [number, number]) => (
    <PositionsOverlay
      positions={positions}
      size={size}
      step={step}
      busy={busy}
      disabled={busy || measure.isPending}
      onChoose={(id) => choose.mutate(id)}
      onMeasure={(id) => {
        setShowResult(false);
        measure.mutate(id);
      }}
    />
  );

  return (
    <FitScreen fit={fit}>
      <Group justify="space-between" wrap="nowrap">
        <Title order={2}>{t("daily.title")}</Title>
        {busy && (
          <Group gap={6}>
            <Loader size="sm" />
            <Text>{t("daily.measuring")}</Text>
          </Group>
        )}
      </Group>
      <Alert variant="light" color="blue" icon={<IconInfoCircle />} py="xs">
        <Text size="sm">{t("daily.explain")}</Text>
      </Alert>
      {data.problem && <Alert color="orange">{data.problem}</Alert>}
      {/* the result goes to MySQL with the 社員番号 like an inspection (a press without it is refused); no PPMS */}
      {prod && <OperatorInputs prod={prod} noPpms />}
      {notice && (
        <Alert color="red" withCloseButton onClose={() => setNotice(null)}>
          {notice}
        </Alert>
      )}

      {allDone ? (
        <Card
          withBorder
          padding="lg"
          bg="var(--mantine-color-green-light)"
          style={{
            borderColor: "var(--mantine-color-green-6)",
            borderWidth: 3,
          }}
        >
          <Group justify="space-between" wrap="nowrap">
            <Group wrap="nowrap">
              <IconCircleCheckFilled size={64} color="var(--mantine-color-green-6)" />
              <Stack gap={2}>
                <Text fz={30} fw={800} c="green">
                  {t("daily.allDone")}
                </Text>
                <Text>
                  {t("daily.allDoneDetail", {
                    list: positions
                      .map((p) => `${localText(p.name, lang)} ${p.today?.value_mm?.toFixed(2) ?? "—"} mm`)
                      .join(" / "),
                  })}
                </Text>
              </Stack>
            </Group>
            <Button size="lg" color="green" component={Link} to={before.current ? "/inspection" : "/parts"}>
              {t("daily.toProduction")}
            </Button>
          </Group>
        </Card>
      ) : (
        <Stepper
          active={done === positions.length ? positions.length : step}
          size="sm"
          allowNextStepsSelect
          // Mantine replaces each step's own onClick with this one: choosing a position must go through here
          onStepClick={(i) => {
            const p = positions[i];
            if (p && i !== step && !busy) choose.mutate(p.recipe_id);
          }}
        >
          {positions.map((p) => (
            <Stepper.Step
              key={p.recipe_id}
              label={localText(p.name, lang)}
              description={p.today ? `${p.today.status} ${p.today.value_mm?.toFixed(2) ?? "—"} mm` : t("daily.notYet")}
              color={p.today?.status === "OK" ? "green" : p.today ? "red" : undefined}
              completedIcon={p.today?.status === "OK" ? <IconCheck size={18} /> : undefined}
              style={{ cursor: busy ? undefined : "pointer" }}
            />
          ))}
        </Stepper>
      )}

      {/* the free height: the shared crop and the live zoom of the current position above, its result below at
          the full width (the result image is the whole crop: it needs the width to be readable) */}
      <Box
        data-keep-clear
        style={
          fit
            ? {
                flex: 1,
                minHeight: 0,
                display: "grid",
                gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)",
                gridTemplateRows: "minmax(0, 4fr) minmax(0, 5fr)",
                gridTemplateAreas: '"crop zoom" "result result"',
                gap: "var(--mantine-spacing-sm)",
              }
            : { display: "flex", flexDirection: "column", gap: "var(--mantine-spacing-sm)" }
        }
      >
      {positions[0] && (
        <Box style={fit ? { gridArea: "crop", minHeight: 0, display: "flex", flexDirection: "column" } : undefined}>
          <CropLive part={positions[0].recipe_id} overlay={overlay} fit={fit} />
        </Box>
      )}

      {cur && (
        <>
          <Card
            withBorder
            padding="sm"
            style={fit ? { gridArea: "zoom", minHeight: 0, overflowY: "auto" } : undefined}
          >
            <Stack gap={6} style={fit ? { flex: 1, minHeight: 0 } : undefined}>
              <Group justify="space-between">
                <Text fw={700}>{t("daily.zoom", { name: localText(cur.name, lang) })}</Text>
                <Group gap={4}>
                  <IconRuler2 size={16} />
                  <Text size="xs" c="dimmed">
                    {cur.spec_mm ?? 100} mm = {Math.round((cur.spec_mm ?? 100) / cur.mm_per_px)} px · {cur.mm_per_px}{" "}
                    mm/px
                  </Text>
                </Group>
              </Group>
              {cur.valid ? <LiveGauge p={cur} fit={fit} /> : <Alert color="red">{cur.error}</Alert>}
              {unlocked && <AdjustToggle p={cur} />}
            </Stack>
          </Card>
          <ResultCard p={cur} lang={lang} busy={busy} fresh={showResult} fit={fit} />
        </>
      )}
      </Box>
      <Text size="xs" c="dimmed">
        {t("daily.plcHint")}
      </Text>
    </FitScreen>
  );
}

/** The shared crop, live, as the model sees it (every position uses the same crop; only the window differs). The
 *  box keeps the crop's shape so the overlay lies exactly on the image; the measure buttons sit under it. With
 *  ``fit`` the crop is as large as the free height allows. */
function CropLive({
  part,
  overlay,
  fit,
}: {
  part: string;
  overlay: (size: [number, number]) => ReactNode;
  fit: boolean;
}) {
  const { t } = useTranslation();
  const { src, error } = useLiveJpeg(part, null, 1600, 3);
  const geo = useQuery({
    queryKey: ["part-geometry", part],
    queryFn: () => api.partGeometry(part),
    staleTime: 30_000,
  });
  const size = (geo.data?.part_image_size as [number, number] | null | undefined) ?? null;
  if (!size) return <Loader />;
  const [pw, ph] = size;
  return (
    <Box
      style={
        fit
          ? { flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }
          : { width: `min(100%, calc(50vh * ${pw / ph}))`, marginInline: "auto" }
      }
    >
      <Text size="sm" c="dimmed" mb={4} ta={fit ? "center" : undefined}>
        {t("daily.sharedCrop")}
      </Text>
      {/* the padding under the picture holds the measure buttons */}
      <AspectFit aspect={pw / ph} fit={fit} style={{ paddingBottom: 46 }}>
        <Box pos="absolute" inset={0} bg="dark.8" style={{ borderRadius: 8, overflow: "hidden" }}>
          {src && !error ? (
            <img src={src} alt={part} style={{ display: "block", width: "100%", height: "100%" }} />
          ) : (
            <Center h="100%" p="md">
              {error ? (
                <Text c="orange" ta="center" size="sm">
                  {t("daily.noImage")} ({error})
                </Text>
              ) : (
                <Loader color="gray" size="sm" />
              )}
            </Center>
          )}
        </Box>
        {overlay(size)}
      </AspectFit>
    </Box>
  );
}

/** The positions drawn on the shared crop (part-image px): a frame per position's window (colour = today's
 *  result), its 100 mm ruler, and its own measure button right under the image. */
function PositionsOverlay(props: {
  positions: DailyPosition[];
  size: [number, number];
  step: number;
  busy: boolean;
  disabled: boolean;
  onChoose: (id: string) => void;
  onMeasure: (id: string) => void;
}) {
  const { t } = useTranslation();
  const [cw, ch] = props.size;
  const u = cw / 400;
  return (
    <>
      <svg
        viewBox={`0 0 ${cw} ${ch}`}
        preserveAspectRatio="none"
        style={{
          position: "absolute",
          inset: 0,
          width: "100%",
          height: "100%",
          pointerEvents: "none",
        }}
      >
        {props.positions.map((p, i) => {
          if (!p.zone) return null;
          const [x, y, w, h] = p.zone;
          const st = p.today?.status;
          const color = st === "OK" ? "#40c057" : st ? "#fa5252" : i === props.step ? "#4dabf7" : "#fab005";
          return (
            <g key={p.recipe_id}>
              <polygon
                points={pts([
                  [x, y],
                  [x + w, y],
                  [x + w, y + h],
                  [x, y + h],
                ])}
                fill={i === props.step ? "rgba(77,171,247,0.10)" : "none"}
                stroke={color}
                strokeWidth={i === props.step ? u * 1.6 : u * 0.8}
                strokeDasharray={st ? undefined : `${u * 4} ${u * 2}`}
              />
              <text
                x={x + u * 2}
                y={y + u * 9}
                fill={color}
                fontSize={u * 9}
                fontWeight={800}
                stroke="#000"
                strokeWidth={u * 0.8}
                paintOrder="stroke"
              >
                {CIRCLED[i] ?? i + 1}
              </text>
              <RulerG
                x={x}
                y={y}
                w={w}
                h={h}
                mmPerPx={p.mm_per_px}
                spec={p.spec_mm ?? 100}
                tol={p.display_tol_mm ?? p.tol_mm ?? 1}
              />
            </g>
          );
        })}
      </svg>
      {props.positions.map((p, i) => {
        if (!p.zone) return null;
        const [x, y, w, h] = p.zone;
        const st = p.today?.status;
        return (
          <Box
            key={p.recipe_id}
            pos="absolute"
            style={{
              left: `${((x + w / 2) / cw) * 100}%`,
              top: `${((y + h) / ch) * 100}%`,
              transform: "translate(-50%, 6px)",
            }}
          >
            <Button
              size="sm"
              radius="xl"
              color={st === "OK" ? "green" : st ? "red" : i === props.step ? "hkBlue" : "gray"}
              variant={i === props.step || st ? "filled" : "default"} // "light" grey vanished on the white board
              leftSection={st === "OK" ? <IconCheck size={16} /> : <IconPlayerPlay size={16} />}
              loading={props.busy && i === props.step}
              disabled={props.disabled || !p.valid}
              onClick={() => props.onMeasure(p.recipe_id)}
              onMouseEnter={() => undefined}
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.6)" }}
            >
              {CIRCLED[i] ?? i + 1} {st ? `${p.today?.value_mm?.toFixed(2) ?? "—"} mm` : t("daily.measure")}
            </Button>
          </Box>
        );
      })}
    </>
  );
}

const CIRCLED = ["①", "②", "③", "④", "⑤", "⑥"];
const pts = (q: ReadonlyArray<ReadonlyArray<number>>) => q.map(([a, b]) => `${a},${b}`).join(" ");

/** Result of the position on screen: verdict, value, deviation and its image, as large as the space allows:
 *  the result image (verdict drawn) or the raw image as captured (both are saved with every measurement, like
 *  any inspection: data/images/<date>/<position>/). A click shows it full size. */
function ResultCard(props: { p: DailyPosition; lang: Lang; busy: boolean; fresh: boolean; fit: boolean }) {
  const { p, lang, busy, fresh, fit } = props;
  const { t } = useTranslation();
  const [kind, setKind] = useState<"kekka" | "nama">("kekka");
  const [zoom, setZoom] = useState(false);
  const last = p.today;
  const dev = last?.value_mm != null && p.spec_mm != null ? last.value_mm - p.spec_mm : null;
  const tol = p.display_tol_mm ?? p.tol_mm;
  const color = last ? (STATUS_COLOR[last.status] ?? "gray") : "gray";
  const src = last ? resultImageUrl(last.id, kind) : null;
  return (
    <Card
      withBorder
      padding="sm"
      style={{
        ...(last && fresh ? { borderColor: `var(--mantine-color-${color}-6)`, borderWidth: 3 } : {}),
        ...(fit ? { gridArea: "result", minHeight: 0 } : {}),
      }}
    >
      <Stack gap={6} style={fit ? { flex: 1, minHeight: 0 } : undefined}>
        <Group justify="space-between" wrap="nowrap" align="center">
          <Group gap="md" wrap="nowrap" align="baseline">
            <Text fw={700}>{t("daily.resultOf", { name: localText(p.name, lang) })}</Text>
            <Badge size="xl" color={color} variant={last ? "filled" : "light"} style={{ alignSelf: "center" }}>
              {busy ? t("daily.measuring") : last ? last.status : t("daily.notYet")}
            </Badge>
            <Text fz={36} fw={800} ff="monospace" lh={1} c={last ? color : "dimmed"}>
              {last?.value_mm != null ? last.value_mm.toFixed(2) : "—"}
            </Text>
            <Text size="lg">mm</Text>
            {dev != null && (
              <Text ff="monospace" size="lg" c={color}>
                ({dev >= 0 ? "+" : ""}
                {dev.toFixed(2)})
              </Text>
            )}
            <Text size="sm" c="dimmed">
              {t("daily.spec", { spec: p.spec_mm ?? 100, tol: tol ?? "-" })}
              {last ? ` · ${t("daily.at", { time: last.ts.slice(11, 19) })}` : ""}
            </Text>
          </Group>
          {last && (
            <SegmentedControl
              size="xs"
              value={kind}
              onChange={(v) => setKind(v as "kekka" | "nama")}
              data={[
                { value: "kekka", label: t("daily.showResult") },
                { value: "nama", label: t("daily.showRaw") },
              ]}
            />
          )}
        </Group>
        {src ? (
          <Tooltip label={t("daily.enlarge")} openDelay={500}>
            <Box
              onClick={() => setZoom(true)}
              style={{
                background: "#000",
                borderRadius: 4,
                cursor: "zoom-in",
                ...(fit ? { flex: 1, minHeight: 80, position: "relative" } : {}),
              }}
            >
              <img
                src={src}
                alt={kind}
                style={
                  fit
                    ? { position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain" }
                    : { width: "100%", display: "block" }
                }
              />
            </Box>
          </Tooltip>
        ) : (
          <Text size="sm" c="dimmed">
            {t("daily.howTo")}
          </Text>
        )}
      </Stack>
      <Modal opened={zoom && !!src} onClose={() => setZoom(false)} size="95%" centered withCloseButton={false} padding={4}>
        {src && (
          <img
            src={src}
            alt={kind}
            onClick={() => setZoom(false)}
            style={{ width: "100%", maxHeight: "88vh", objectFit: "contain", display: "block", cursor: "zoom-out" }}
          />
        )}
      </Modal>
    </Card>
  );
}

function AdjustToggle({ p }: { p: DailyPosition }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Group justify="flex-end">
        <Tooltip label={t("daily.adjust")}>
          <ActionIcon variant={open ? "filled" : "light"} onClick={() => setOpen((v) => !v)}>
            <IconAdjustmentsHorizontal size={18} />
          </ActionIcon>
        </Tooltip>
      </Group>
      <Collapse in={open}>
        <PositionAdjust p={p} />
      </Collapse>
    </>
  );
}

/** Live image of the position, refreshed about once a second, with the 100 mm ruler on top. */
function LiveGauge({ p, fit }: { p: DailyPosition; fit: boolean }) {
  const { t } = useTranslation();
  // only this position's window of the shared crop
  const url = () => partImageUrl(p.recipe_id, LIVE_WIDTH, null, p.zone_step);
  const [src, setSrc] = useState(url);
  const [failed, setFailed] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    setSrc(url());
    return () => window.clearTimeout(timer.current);
  }, [p.recipe_id, p.zone?.join(","), p.crop?.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const next = (delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setSrc(url()), delay);
  };
  const [w, h] = p.zone ? [p.zone[2], p.zone[3]] : p.rect ? [p.rect[2], p.rect[3]] : [1600, 1000];
  return (
    <AspectFit aspect={w / h} fit={fit}>
      <Box pos="absolute" inset={0} style={{ background: "#000", borderRadius: 4 }}>
      <img
        src={src}
        alt=""
        onLoad={() => {
          setFailed(false);
          next(700);
        }}
        onError={() => {
          setFailed(true);
          next(3000);
        }}
        style={{
          width: "100%",
          height: "100%",
          display: failed ? "none" : "block",
          objectFit: "fill",
        }}
      />
      {failed && (
        <Center pos="absolute" inset={0} p="md">
          <Text c="orange" ta="center" size="sm">
            {t("daily.noImage")}
          </Text>
        </Center>
      )}
      <svg
        viewBox={`0 0 ${w} ${h}`}
        preserveAspectRatio="none"
        style={{
          position: "absolute",
          inset: 0,
          width: "100%",
          height: "100%",
          pointerEvents: "none",
        }}
      >
        <RulerG
          x={0}
          y={0}
          w={w}
          h={h}
          mmPerPx={p.mm_per_px}
          spec={p.spec_mm ?? 100}
          tol={p.display_tol_mm ?? p.tol_mm ?? 1}
        />
      </svg>
      </Box>
    </AspectFit>
  );
}

/** A ruler of ``spec`` mm (ticks every 5 mm, labels at 0 / half / spec) centred in the box (x, y, w, h) at the
 *  position's scale, with the tolerance window (spec ± tol) at its right end: the gauge's right end must fall
 *  inside it when its left end is at 0. */
function RulerG(props: { x: number; y: number; w: number; h: number; mmPerPx: number; spec: number; tol: number }) {
  const { x: bx, y: by, w, h, mmPerPx, spec, tol } = props;
  const len = spec / mmPerPx;
  const x0 = bx + (w - len) / 2;
  const y = by + h * 0.82;
  const u = Math.max(w, h) / 160; // stroke unit, scales with the box
  const ticks = [];
  for (let mm = 0; mm <= spec + 1e-9; mm += 5) {
    const major = Math.abs(mm % 10) < 1e-9;
    const x = x0 + mm / mmPerPx;
    ticks.push(
      <line
        key={mm}
        x1={x}
        x2={x}
        y1={y}
        y2={y - (major ? (mm % 50 === 0 ? 6 : 3.5) : 2) * u}
        stroke="#ffd43b"
        strokeWidth={u * 0.35}
      />,
    );
  }
  const label = (mm: number, text: string) => (
    <text
      key={`l${mm}`}
      x={x0 + mm / mmPerPx}
      y={y - 7.5 * u}
      fill="#ffd43b"
      fontSize={5 * u}
      fontWeight={700}
      textAnchor="middle"
      stroke="#000"
      strokeWidth={u * 0.5}
      paintOrder="stroke"
    >
      {text}
    </text>
  );
  const tw = (2 * tol) / mmPerPx;
  return (
    <g>
      <rect
        x={x0 + len - tw / 2}
        y={y - 8 * u}
        width={tw}
        height={10 * u}
        fill="rgba(64,192,87,0.35)"
        stroke="#40c057"
        strokeWidth={u * 0.25}
      />
      <rect x={x0 - u} y={y - u * 0.6} width={len + 2 * u} height={u * 1.6} fill="rgba(0,0,0,0.55)" />
      <line x1={x0} x2={x0 + len} y1={y} y2={y} stroke="#ffd43b" strokeWidth={u * 0.7} />
      {ticks}
      {label(0, "0")}
      {label(spec / 2, String(spec / 2))}
      {label(spec, `${spec} mm`)}
      <text
        x={x0 + len}
        y={y + 4.5 * u}
        fill="#69db7c"
        fontSize={2.8 * u}
        textAnchor="middle"
        stroke="#000"
        strokeWidth={u * 0.4}
        paintOrder="stroke"
      >
        ±{tol}
      </text>
    </g>
  );
}

type R4 = [number, number, number, number];

/** Engineer (this PC only): the position's window inside the shared crop, and the shared crop on the canvas
 *  (one value for every position). */
function PositionAdjust({ p }: { p: DailyPosition }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["daily-check"] });
    void qc.invalidateQueries({ queryKey: ["part-geometry"] }); // the crop is shared: every position
    void qc.invalidateQueries({ queryKey: ["part-regions"] });
  };
  const geo = useQuery({
    queryKey: ["part-geometry", p.recipe_id],
    queryFn: () => api.partGeometry(p.recipe_id),
  });
  const reg = useQuery({
    queryKey: ["part-regions", p.recipe_id],
    queryFn: () => api.partRegions(p.recipe_id),
    enabled: !!p.zone_step,
  });
  const zoneStep = reg.data?.steps.find((s) => s.step === p.zone_step);
  const [fitted, setFitted] = useState<PartGeometry["windows_fitted"] | null>(null);
  const saveCrop = useMutation({
    mutationFn: (r: R4 | null) => api.setPartGeometry(p.recipe_id, { image_rect: r }),
    onSuccess: (d) => (setFitted(d.windows_fitted), refresh()),
  });
  const saveZone = useMutation({
    mutationFn: (r: R4 | null) => api.setPartRegion(p.recipe_id, p.zone_step ?? "", r),
    onSuccess: refresh,
  });
  if (!geo.data) return <Loader size="sm" />;
  const g = geo.data;
  return (
    <Stack gap="sm" mt={4} onClick={(e) => e.stopPropagation()}>
      {p.zone_step && zoneStep && (
        <RectEditor
          title={t("daily.zoneTitle")}
          hint={t("daily.zoneHint", {
            w: p.crop?.[2] ?? "?",
            h: p.crop?.[3] ?? "?",
          })}
          value={zoneStep.rect as R4}
          file={zoneStep.recipe_rect as R4}
          local={zoneStep.local}
          minSize={100}
          save={saveZone}
        />
      )}
      {g.image_rect && (
        <RectEditor
          title={t("daily.cropTitle")}
          hint={t("daily.adjustHint", {
            w: g.canvas_size[0],
            h: g.canvas_size[1],
          })}
          value={g.image_rect as R4}
          file={(g.file_image_rect ?? null) as R4 | null}
          local={g.local_image_rect}
          minSize={100}
          save={saveCrop}
        />
      )}
      <Group gap="xs">
        <Button
          size="xs"
          variant="subtle"
          component={Link}
          to={`/engineering/parts?part=${encodeURIComponent(p.recipe_id)}`}
        >
          {t("daily.scaleLink")}
        </Button>
      </Group>
      <WindowsFittedNote items={fitted} onClose={() => setFitted(null)} />
    </Stack>
  );
}

/** x / y / w / h inputs with save and "back to the part file" (this PC only). */
function RectEditor(props: {
  title: string;
  hint: string;
  value: R4;
  file: R4 | null;
  local: boolean;
  minSize: number;
  save: {
    mutate: (r: R4 | null) => void;
    isPending: boolean;
    error: Error | null;
  };
}) {
  const { t } = useTranslation();
  const [rect, setRect] = useState<R4>(props.value);
  useEffect(() => setRect([...props.value] as R4), [props.value.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const names = ["x", "y", "w", "h"];
  const dirty = rect.join(",") !== props.value.join(",");
  return (
    <Stack gap={4}>
      <Text size="sm" fw={600}>
        {props.title}
      </Text>
      <Text size="xs" c="dimmed">
        {props.hint}
      </Text>
      <SimpleGrid cols={4} spacing={6}>
        {rect.map((v, i) => (
          <NumberInput
            key={names[i]}
            size="xs"
            label={names[i]}
            value={v}
            min={i < 2 ? 0 : props.minSize}
            step={i < 2 ? 50 : 100}
            onChange={(n) => setRect((r) => r.map((x, j) => (j === i ? Number(n) || 0 : x)) as R4)}
          />
        ))}
      </SimpleGrid>
      {props.save.error && (
        <Alert color="red" py={4}>
          {props.save.error.message}
        </Alert>
      )}
      <Group gap="xs">
        <Button size="xs" onClick={() => props.save.mutate(rect)} loading={props.save.isPending} disabled={!dirty}>
          {t("common.save")}
        </Button>
        {props.local && (
          <Button size="xs" variant="light" onClick={() => props.save.mutate(null)}>
            {t("daily.backToFile")}
          </Button>
        )}
        <Text size="xs" c="dimmed">
          {props.local ? t("daily.rectLocal") : t("daily.rectFile")}: [{(props.file ?? []).join(", ")}]
        </Text>
      </Group>
    </Stack>
  );
}
