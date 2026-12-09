// 日常点検: one page, three steps. The 100 mm gauge is measured at the positions of the station's daily-check part
// file (kind: daily_check): ① centre of the left camera, ② the boundary between the cameras, ③ centre of the
// right camera. The live merged image shows each position with a 100 mm ruler at that position's scale and its
// own measure button; below, a zoom of the current step and its result. When every position passed today the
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
  NumberInput,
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
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, partImageUrl, resultImageUrl, type AikensaEvent, type DailyPosition } from "@/api/client";
import { MergePreview } from "@/components/MergePreview";
import { playSound, useNewEvents, useProduction } from "@/hooks/useProduction";

type Lang = "ja" | "en";
const STATUS_COLOR: Record<string, string> = { OK: "green", NG: "red", RECHECK: "orange" };
const LIVE_WIDTH = 900;

export function DailyCheckPage() {
  const { t, i18n } = useTranslation();
  const lang: Lang = i18n.language.startsWith("en") ? "en" : "ja";
  const qc = useQueryClient();
  const { data: prod } = useProduction();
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
  current.current = prod?.part?.id ?? null;
  dailyIds.current = ids;
  useEffect(() => {
    if (prod && dc.data && before.current === undefined) {
      before.current = prod.part && !ids.has(prod.part.id) ? prod.part.id : null;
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
    } else if (ev.type === "production.error") {
      setNotice(t("prod.error", { message: String(d.message ?? "") }));
    }
  });

  const choose = useMutation({
    mutationFn: async (id: string) => (prod?.part?.id === id ? prod : api.selectPart(id)),
    onSuccess: (p) => {
      if (p) qc.setQueryData(["production"], p);
      setShowResult(false);
    },
  });
  const measure = useMutation({
    mutationFn: async (id: string) => {
      if (prod?.part?.id !== id) qc.setQueryData(["production"], await api.selectPart(id));
      return api.inspect();
    },
    onSuccess: (r) => {
      if (!r.accepted) setNotice(t(r.reason === "busy" ? "prod.rejectedBusy" : "prod.rejectedNoPart"));
    },
    onError: (e: Error) => setNotice(e.message),
  });

  // the step on screen: the selected position, else the first one not passed today
  const firstOpen = positions.findIndex((p) => p.today?.status !== "OK");
  const selected = positions.findIndex((p) => p.recipe_id === prod?.part?.id);
  const step = selected >= 0 ? selected : Math.max(0, firstOpen);
  // the PLC button measures the step on screen: select it as the production part
  const stepId = positions[step]?.recipe_id;
  useEffect(() => {
    if (stepId && prod && prod.state !== "busy" && prod.part?.id !== stepId && selected < 0 && !choose.isPending) {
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
  const [cw, ch] = data.canvas_size;

  const overlay = (
    <PositionsOverlay
      positions={positions}
      canvas={[cw, ch]}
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
    <Stack gap="sm">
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
      {notice && (
        <Alert color="red" withCloseButton onClose={() => setNotice(null)}>
          {notice}
        </Alert>
      )}

      {allDone ? (
        <Card withBorder padding="lg" bg="var(--mantine-color-green-light)" style={{ borderColor: "var(--mantine-color-green-6)", borderWidth: 3 }}>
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
                      .map((p) => `${p.name[lang] ?? p.name.ja} ${p.today?.value_mm?.toFixed(2) ?? "—"} mm`)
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
        <Stepper active={done === positions.length ? positions.length : step} size="sm" allowNextStepsSelect>
          {positions.map((p, i) => (
            <Stepper.Step
              key={p.recipe_id}
              label={p.name[lang] ?? p.name.ja}
              description={p.today ? `${p.today.status} ${p.today.value_mm?.toFixed(2) ?? "—"} mm` : t("daily.notYet")}
              color={p.today?.status === "OK" ? "green" : p.today ? "red" : undefined}
              completedIcon={p.today?.status === "OK" ? <IconCheck size={18} /> : undefined}
              onClick={() => i !== step && !busy && choose.mutate(p.recipe_id)}
              style={{ cursor: busy ? undefined : "pointer" }}
            />
          ))}
        </Stepper>
      )}

      {/* the width follows the height limit, so the box keeps the canvas shape and the overlay (frames,
          ①②③, rulers) lies exactly on the image instead of being stretched */}
      <Box style={{ aspectRatio: `${cw} / ${ch}`, width: `min(100%, calc(48vh * ${cw / ch}))`, minHeight: 0, marginInline: "auto" }}>
        {data.profile && (
          <MergePreview
            profile={data.profile}
            fps={3}
            height="100%"
            overlay={overlay}
            fallback={(err) => (
              <Box h="100%" bg="dark.8" pos="relative" style={{ borderRadius: 8, overflow: "hidden" }}>
                <Center pos="absolute" top={0} left={0} right={0} h="30%" p="md">
                  <Text c="orange" ta="center" size="sm">
                    {t("daily.noImage")} ({err})
                  </Text>
                </Center>
                {overlay}
              </Box>
            )}
          />
        )}
      </Box>

      {cur && (
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
          <Card withBorder padding="sm">
            <Stack gap={6}>
              <Group justify="space-between">
                <Text fw={700}>
                  {t("daily.zoom", { name: cur.name[lang] ?? cur.name.ja })}
                </Text>
                <Group gap={4}>
                  <IconRuler2 size={16} />
                  <Text size="xs" c="dimmed">
                    {cur.spec_mm ?? 100} mm = {Math.round((cur.spec_mm ?? 100) / cur.mm_per_px)} px · {cur.mm_per_px} mm/px
                  </Text>
                </Group>
              </Group>
              {cur.valid ? <LiveGauge p={cur} /> : <Alert color="red">{cur.error}</Alert>}
              <AdjustToggle p={cur} />
            </Stack>
          </Card>
          <ResultCard p={cur} lang={lang} busy={busy} fresh={showResult} />
        </SimpleGrid>
      )}
      <Text size="xs" c="dimmed">
        {t("daily.plcHint")}
      </Text>
    </Stack>
  );
}

/** The positions drawn on the merged canvas: a frame per position (colour = today's result), its 100 mm ruler,
 *  and its own measure button right under it. */
function PositionsOverlay(props: {
  positions: DailyPosition[];
  canvas: [number, number];
  step: number;
  busy: boolean;
  disabled: boolean;
  onChoose: (id: string) => void;
  onMeasure: (id: string) => void;
}) {
  const { t } = useTranslation();
  const [cw, ch] = props.canvas;
  const u = cw / 400;
  return (
    <>
      <svg
        viewBox={`0 0 ${cw} ${ch}`}
        preserveAspectRatio="none"
        style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}
      >
        {props.positions.map((p, i) => {
          if (!p.rect) return null;
          const [x, y, w, h] = p.rect;
          const st = p.today?.status;
          const color = st === "OK" ? "#40c057" : st ? "#fa5252" : i === props.step ? "#4dabf7" : "#fab005";
          return (
            <g key={p.recipe_id}>
              <rect
                x={x}
                y={y}
                width={w}
                height={h}
                fill={i === props.step ? "rgba(77,171,247,0.10)" : "none"}
                stroke={color}
                strokeWidth={i === props.step ? u * 1.6 : u * 0.8}
                strokeDasharray={st ? undefined : `${u * 4} ${u * 2}`}
              />
              <text x={x + u * 2} y={y + u * 9} fill={color} fontSize={u * 9} fontWeight={800} stroke="#000" strokeWidth={u * 0.8} paintOrder="stroke">
                {CIRCLED[i] ?? i + 1}
              </text>
              <RulerG x={x} y={y} w={w} h={h} mmPerPx={p.mm_per_px} spec={p.spec_mm ?? 100} tol={p.display_tol_mm ?? p.tol_mm ?? 1} />
            </g>
          );
        })}
      </svg>
      {props.positions.map((p, i) => {
        if (!p.rect) return null;
        const [x, y, w, h] = p.rect;
        const st = p.today?.status;
        return (
          <Box
            key={p.recipe_id}
            pos="absolute"
            style={{ left: `${((x + w / 2) / cw) * 100}%`, top: `${((y + h) / ch) * 100}%`, transform: "translate(-50%, 6px)" }}
          >
            <Button
              size="sm"
              radius="xl"
              color={st === "OK" ? "green" : st ? "red" : i === props.step ? "hkBlue" : "gray"}
              variant={i === props.step ? "filled" : "light"}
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

/** Result of the position on screen: verdict, value, deviation and the kekka image. */
function ResultCard({ p, lang, busy, fresh }: { p: DailyPosition; lang: Lang; busy: boolean; fresh: boolean }) {
  const { t } = useTranslation();
  const last = p.today;
  const dev = last?.value_mm != null && p.spec_mm != null ? last.value_mm - p.spec_mm : null;
  const tol = p.display_tol_mm ?? p.tol_mm;
  const color = last ? STATUS_COLOR[last.status] ?? "gray" : "gray";
  return (
    <Card withBorder padding="sm" style={last && fresh ? { borderColor: `var(--mantine-color-${color}-6)`, borderWidth: 3 } : undefined}>
      <Stack gap={6}>
        <Group justify="space-between">
          <Text fw={700}>{t("daily.resultOf", { name: p.name[lang] ?? p.name.ja })}</Text>
          <Badge size="xl" color={color} variant={last ? "filled" : "light"}>
            {busy ? t("daily.measuring") : last ? last.status : t("daily.notYet")}
          </Badge>
        </Group>
        <Group gap="xs" align="baseline">
          <Text fz={44} fw={800} ff="monospace" c={last ? color : "dimmed"}>
            {last?.value_mm != null ? last.value_mm.toFixed(2) : "—"}
          </Text>
          <Text size="lg">mm</Text>
          {dev != null && (
            <Text ff="monospace" size="lg" c={color}>
              ({dev >= 0 ? "+" : ""}
              {dev.toFixed(2)})
            </Text>
          )}
        </Group>
        <Text size="sm" c="dimmed">
          {t("daily.spec", { spec: p.spec_mm ?? 100, tol: tol ?? "-" })}
          {last ? ` · ${t("daily.at", { time: last.ts.slice(11, 19) })}` : ""}
        </Text>
        {last ? (
          <Box style={{ background: "#000", borderRadius: 4 }}>
            <img src={resultImageUrl(last.id, "kekka")} alt="kekka" style={{ width: "100%", display: "block" }} />
          </Box>
        ) : (
          <Text size="sm" c="dimmed">
            {t("daily.howTo")}
          </Text>
        )}
      </Stack>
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
function LiveGauge({ p }: { p: DailyPosition }) {
  const { t } = useTranslation();
  const [src, setSrc] = useState(() => partImageUrl(p.recipe_id, LIVE_WIDTH));
  const [failed, setFailed] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    setSrc(partImageUrl(p.recipe_id, LIVE_WIDTH));
    return () => window.clearTimeout(timer.current);
  }, [p.recipe_id, p.rect?.join(",")]);
  const next = (delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setSrc(partImageUrl(p.recipe_id, LIVE_WIDTH)), delay);
  };
  const [w, h] = p.rect ? [p.rect[2], p.rect[3]] : [1600, 1000];
  return (
    <Box pos="relative" style={{ background: "#000", borderRadius: 4, aspectRatio: `${w} / ${h}` }}>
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
        style={{ width: "100%", height: "100%", display: failed ? "none" : "block", objectFit: "fill" }}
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
        style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}
      >
        <RulerG x={0} y={0} w={w} h={h} mmPerPx={p.mm_per_px} spec={p.spec_mm ?? 100} tol={p.display_tol_mm ?? p.tol_mm ?? 1} />
      </svg>
    </Box>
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
      <line key={mm} x1={x} x2={x} y1={y} y2={y - (major ? (mm % 50 === 0 ? 6 : 3.5) : 2) * u} stroke="#ffd43b" strokeWidth={u * 0.35} />,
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
      <rect x={x0 + len - tw / 2} y={y - 8 * u} width={tw} height={10 * u} fill="rgba(64,192,87,0.35)" stroke="#40c057" strokeWidth={u * 0.25} />
      <rect x={x0 - u} y={y - u * 0.6} width={len + 2 * u} height={u * 1.6} fill="rgba(0,0,0,0.55)" />
      <line x1={x0} x2={x0 + len} y1={y} y2={y} stroke="#ffd43b" strokeWidth={u * 0.7} />
      {ticks}
      {label(0, "0")}
      {label(spec / 2, String(spec / 2))}
      {label(spec, `${spec} mm`)}
      <text x={x0 + len} y={y + 4.5 * u} fill="#69db7c" fontSize={2.8 * u} textAnchor="middle" stroke="#000" strokeWidth={u * 0.4} paintOrder="stroke">
        ±{tol}
      </text>
    </g>
  );
}

/** Engineer: move / resize the canvas area of a position (saved on this PC only). */
function PositionAdjust({ p }: { p: DailyPosition }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const geo = useQuery({ queryKey: ["part-geometry", p.recipe_id], queryFn: () => api.partGeometry(p.recipe_id) });
  const [rect, setRect] = useState<[number, number, number, number] | null>(null);
  useEffect(() => {
    if (geo.data?.image_rect) setRect([...geo.data.image_rect] as [number, number, number, number]);
  }, [geo.data?.image_rect?.join(",")]);
  const save = useMutation({
    mutationFn: (r: [number, number, number, number] | null) => api.setPartGeometry(p.recipe_id, { image_rect: r }),
    onSuccess: (g) => {
      qc.setQueryData(["part-geometry", p.recipe_id], g);
      void qc.invalidateQueries({ queryKey: ["daily-check"] });
    },
  });
  if (!geo.data || !rect) return <Loader size="sm" />;
  const g = geo.data;
  const names = ["x", "y", "w", "h"];
  return (
    <Stack gap={6} mt={4} onClick={(e) => e.stopPropagation()}>
      <Text size="xs" c="dimmed">
        {t("daily.adjustHint", { w: g.canvas_size[0], h: g.canvas_size[1] })}
      </Text>
      <SimpleGrid cols={4} spacing={6}>
        {rect.map((v, i) => (
          <NumberInput
            key={names[i]}
            size="xs"
            label={names[i]}
            value={v}
            min={i < 2 ? 0 : 100}
            step={i < 2 ? 50 : 100}
            onChange={(n) => setRect((r) => (r ? (r.map((x, j) => (j === i ? Number(n) || 0 : x)) as typeof r) : r))}
          />
        ))}
      </SimpleGrid>
      {save.error && <Alert color="red" py={4}>{String(save.error)}</Alert>}
      <Group gap="xs">
        <Button size="xs" onClick={() => save.mutate(rect)} loading={save.isPending}>
          {t("common.save")}
        </Button>
        {g.local_image_rect && (
          <Button size="xs" variant="light" onClick={() => save.mutate(null)}>
            {t("daily.backToFile")}
          </Button>
        )}
        <Button size="xs" variant="subtle" component={Link} to={`/engineering/parts?part=${encodeURIComponent(p.recipe_id)}`}>
          {t("daily.scaleLink")}
        </Button>
      </Group>
      <Text size="xs" c="dimmed">
        {g.local_image_rect ? t("daily.rectLocal") : t("daily.rectFile")}: [{(g.file_image_rect ?? []).join(", ")}]
      </Text>
    </Stack>
  );
}
