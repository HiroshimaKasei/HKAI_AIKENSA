// 検査ビルダー: inspection layouts (backend domain/layout.py) = which parts one press inspects and where they lie on
// the merged canvas. Positions are dragged on the canvas picture (arrow keys: 1 px, with Shift 10 px) or typed.
// テスト inspects all positions once without storing anything; 検査に使う selects the layout for 検査.
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Checkbox,
  Grid,
  Group,
  Loader,
  Modal,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconArrowBackUp,
  IconArrowDown,
  IconArrowUp,
  IconCopy,
  IconDeviceFloppy,
  IconFlask,
  IconLayoutColumns,
  IconLayoutGrid,
  IconLayoutRows,
  IconPlayerPlay,
  IconPlus,
  IconRefresh,
  IconTrash,
} from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type PointerEvent as ReactPointerEvent, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  api,
  type InspectionLayout,
  type LayoutPart,
  type LayoutPosition,
  type LayoutProblem,
  type LayoutRow,
  type LayoutTest,
  mergeSnapshotUrl,
} from "@/api/client";
import { setOf, setOptions } from "@/cameraSets";
import { CalibrationNotReady } from "@/components/CalibrationNotReady";
import { CanvasSourcePicker } from "@/components/CanvasSourcePicker";
import { type PitchTable, PitchStrip } from "@/components/InspectionPieces";
import { PartSelect } from "@/components/PartSelect";
import { useProduction } from "@/hooks/useProduction";
import { type Lang, localText, uiLang } from "@/i18n";
import {
  addPositions,
  arranged,
  type Arrangement,
  boxOf,
  frameOf,
  layoutKey,
  layoutName,
  movedTo,
  type Placing,
  positionColor,
  positionLabel,
  type Pt,
  STATE_COLOR,
  useLayouts,
} from "@/layouts";
import { partLabel, partNumber, partOptions, usePartInfo } from "@/partLabel";

const MAX_POSITIONS = 16; // domain/layout.py
const PREVIEW_W = 1600; // px of the canvas picture

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function InspectionBuilderPage() {
  const { t, i18n } = useTranslation();
  const lang: Lang = uiLang(i18n.language);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const list = useLayouts();
  const frames = useQuery({ queryKey: ["layouts", "parts"], queryFn: api.layoutParts });
  const { data: prod } = useProduction();
  const rows = list.data?.layouts ?? [];
  const [draft, setDraft] = useState<InspectionLayout | null>(null);
  const [selected, setSelected] = useState(0);
  const [removing, setRemoving] = useState(false);
  const [test, setTest] = useState<LayoutTest | null>(null);
  const [samples, setSamples] = useState<Record<string, string | null>>({});

  const wanted = params.get("id");
  const saved = rows.find((r) => r.layout.id === draft?.id)?.layout ?? null;
  const isNew = draft?.id === "L0";
  const dirty = draft != null && JSON.stringify(draft) !== JSON.stringify(saved);
  const show = (l: InspectionLayout | null) => {
    setDraft(l);
    setSelected(0);
    setTest(null);
    save.reset();
    use.reset();
    run.reset();
    setParams(l && l.id !== "L0" ? { id: l.id } : {}, { replace: true });
  };
  // the layout of the address (link on 検査), else the one in use, else the first
  useEffect(() => {
    if (draft || !list.data) return;
    const first = rows.find((r) => r.layout.id === wanted) ?? rows.find((r) => r.selected) ?? rows[0];
    if (first) show(first.layout);
  }, [list.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const after = () => {
    void qc.invalidateQueries({ queryKey: ["layouts"] });
    void qc.invalidateQueries({ queryKey: ["production"] });
  };
  const put = (row: LayoutRow) => {
    // in the list at once, so the draft is not "changed" until the list is loaded again
    qc.setQueryData<Awaited<ReturnType<typeof api.layouts>>>(["layouts"], (old) =>
      old && { ...old, layouts: [...old.layouts.filter((r) => r.layout.id !== row.layout.id), row] },
    );
    setDraft(row.layout);
    setParams({ id: row.layout.id }, { replace: true });
    after();
  };
  const save = useMutation({
    mutationFn: (l: InspectionLayout) => (l.id === "L0" ? api.createLayout(l) : api.saveLayout(l)),
    onSuccess: put,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteLayout(id),
    onSuccess: (data) => {
      qc.setQueryData(["layouts"], data);
      setRemoving(false);
      show(data.layouts[0]?.layout ?? null);
      after();
    },
  });
  const use = useMutation({
    mutationFn: (id: string) => api.selectPart(layoutKey(id)),
    onSuccess: (data) => {
      qc.setQueryData(["production"], data);
      void qc.invalidateQueries({ queryKey: ["layouts"] });
      navigate("/inspection");
    },
  });
  const run = useMutation({
    mutationFn: (l: InspectionLayout) => {
      const chosen = Object.entries(samples).filter((e): e is [string, string] => e[1] != null);
      return api.testLayout(l, Object.fromEntries(chosen));
    },
    onMutate: () => setTest(null),
    onSuccess: setTest,
  });

  // what is wrong with the layout as it is on the screen now
  const complete = draft != null && draft.name.ja.trim() !== "" && draft.positions.some((p) => p.enabled);
  const [checked] = useDebouncedValue(draft, 250);
  const check = useQuery({
    queryKey: ["layouts", "check", checked],
    queryFn: () => api.checkLayout(checked!),
    enabled: complete && checked != null && checked.name.ja.trim() !== "" && checked.positions.some((p) => p.enabled),
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });
  const problems = complete ? (check.data ?? []) : [];
  const usable = complete && check.isSuccess && !problems.some((p) => p.level === "error");

  const fresh = (): InspectionLayout => ({
    schema: 1,
    id: "L0",
    name: { ja: t("layout.newName", { n: rows.length + 1 }), en: null, id: null },
    positions: [],
    arrangement: "vertical",
    columns: 2,
    result_hold_s: null,
    timer: null,
  });
  const change = (v: Partial<InspectionLayout>) => setDraft((d) => d && { ...d, ...v });
  const setPosition = (i: number, v: LayoutPosition) =>
    setDraft((d) => d && { ...d, positions: d.positions.map((p, k) => (k === i ? v : p)) });
  const inUse = draft != null && prod?.selected === layoutKey(draft.id);

  if (list.error) return <Alert color="red">{errText(list.error)}</Alert>;
  if (!list.data || !frames.data) return <Loader />;

  return (
    <Stack>
      <Title order={2}>{t("layout.title")}</Title>
      <Text c="dimmed">{t("layout.help")}</Text>
      {list.data.broken.length > 0 && (
        <Alert color="orange">{t("layout.broken", { list: list.data.broken.join(", ") })}</Alert>
      )}

      <Card withBorder>
        <Group justify="space-between" align="flex-end">
          <Group align="flex-end">
            <Select
              label={t("layout.choose")}
              placeholder={rows.length ? undefined : t("layout.none")}
              w={360}
              allowDeselect={false}
              disabled={dirty || rows.length === 0}
              data={rows.map((r) => ({
                value: r.layout.id,
                label: `${layoutName(r.layout, lang)}${r.selected ? ` (${t("layout.inUse")})` : ""}`,
              }))}
              value={draft && !isNew ? draft.id : null}
              onChange={(v) => v && show(rows.find((r) => r.layout.id === v)?.layout ?? null)}
            />
            <Button variant="light" leftSection={<IconPlus size={16} />} disabled={dirty} onClick={() => show(fresh())}>
              {t("layout.new")}
            </Button>
            <Button
              variant="default"
              leftSection={<IconCopy size={16} />}
              disabled={!saved || dirty}
              onClick={() =>
                saved && show({ ...saved, id: "L0", name: { ja: t("layout.copyOf", { name: saved.name.ja }), en: null, id: null } })
              }
            >
              {t("layout.copy")}
            </Button>
            <Button
              variant="light"
              color="red"
              leftSection={<IconTrash size={16} />}
              disabled={!saved || inUse}
              title={inUse ? t("layout.deleteInUse") : undefined}
              onClick={() => setRemoving(true)}
            >
              {t("layout.delete")}
            </Button>
          </Group>
          {draft && (
            <Group>
              {dirty && <Badge color="yellow">{t("calib.adjUnsaved")}</Badge>}
              <Button
                variant="default"
                leftSection={<IconArrowBackUp size={16} />}
                disabled={!dirty || save.isPending}
                onClick={() => show(saved ?? rows[0]?.layout ?? null)}
              >
                {t("layout.revert")}
              </Button>
              <Button
                leftSection={<IconDeviceFloppy size={16} />}
                disabled={!dirty || !usable}
                loading={save.isPending}
                onClick={() => save.mutate(draft)}
              >
                {t("layout.save")}
              </Button>
              <Button
                color="green"
                leftSection={<IconPlayerPlay size={16} />}
                disabled={dirty || !usable || prod?.state === "busy"}
                loading={use.isPending}
                onClick={() => (inUse ? navigate("/inspection") : use.mutate(draft.id))}
              >
                {t(inUse ? "prod.backToInspection" : "layout.use")}
              </Button>
            </Group>
          )}
        </Group>
        {(save.error || use.error) && (
          <Alert color="red" mt="sm">
            {errText(save.error ?? use.error)}
          </Alert>
        )}
        {dirty && inUse && (
          <Text size="sm" c="orange" mt="xs">
            {t("layout.saveInUse")}
          </Text>
        )}
      </Card>

      {!draft && <Alert color="blue">{t("layout.empty")}</Alert>}
      {draft && (
        <>
          <Grid>
            <Grid.Col span={{ base: 12, lg: 7 }}>
              <CanvasEditor
                positions={draft.positions}
                parts={frames.data}
                selected={selected}
                onSelect={setSelected}
                onChange={setPosition}
                samples={samples}
                onSamples={setSamples}
                problems={problems}
              />
            </Grid.Col>
            <Grid.Col span={{ base: 12, lg: 5 }}>
              <Stack>
                <Problems problems={problems} positions={draft.positions} error={check.error} />
                <Positions
                  draft={draft}
                  parts={frames.data}
                  selected={selected}
                  onSelect={setSelected}
                  onChange={(positions, sel) => {
                    change({ positions });
                    if (sel != null) setSelected(sel);
                  }}
                  problems={problems}
                  lang={lang}
                />
                <LayoutSettings draft={draft} onChange={change} />
              </Stack>
            </Grid.Col>
          </Grid>
          <Card withBorder>
            <Stack>
              <Group justify="space-between">
                <div>
                  <Title order={4}>{t("layout.test")}</Title>
                  <Text size="sm" c="dimmed">
                    {t("layout.testHelp")}
                  </Text>
                </div>
                <Button
                  size="md"
                  leftSection={<IconFlask size={18} />}
                  disabled={!usable}
                  loading={run.isPending}
                  onClick={() => run.mutate(draft)}
                >
                  {t("layout.testRun")}
                </Button>
              </Group>
              {run.error && <Alert color="red">{errText(run.error)}</Alert>}
              {test && <TestResult test={test} positions={draft.positions} lang={lang} />}
            </Stack>
          </Card>
        </>
      )}

      <Modal opened={removing} onClose={() => setRemoving(false)} title={t("layout.delete")} centered>
        <Text mb="md">{saved && t("layout.deleteConfirm", { name: layoutName(saved, lang) })}</Text>
        {remove.error && (
          <Alert color="red" mb="md">
            {errText(remove.error)}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setRemoving(false)}>
            {t("prod.cancel")}
          </Button>
          <Button color="red" loading={remove.isPending} onClick={() => saved && remove.mutate(saved.id)}>
            {t("layout.delete")}
          </Button>
        </Group>
      </Modal>
    </Stack>
  );
}

/** The merged canvas with the frame of every position. */
function CanvasEditor({
  positions,
  parts,
  selected,
  onSelect,
  onChange,
  samples,
  onSamples,
  problems,
}: {
  positions: LayoutPosition[];
  parts: LayoutPart[];
  selected: number;
  onSelect: (i: number) => void;
  onChange: (i: number, p: LayoutPosition) => void;
  samples: Record<string, string | null>;
  onSamples: (s: Record<string, string | null>) => void;
  problems: LayoutProblem[];
}) {
  const { t } = useTranslation();
  const calib = useQuery({ queryKey: ["calibration"], queryFn: api.calibration });
  const [view, setView] = useState("default"); // camera set on the picture
  const current = positions[selected];
  useEffect(() => {
    if (current) setView(current.camera_set);
  }, [selected, current?.camera_set]); // eslint-disable-line react-hooks/exhaustive-deps
  const sets = calib.data ? setOptions(t, calib.data) : [];
  const size = setOf(calib.data, view).canvas;
  const canvas: Pt = [size?.width ?? 1, size?.height ?? 1];
  const byId = useMemo(() => new Map(parts.map((p) => [p.recipe_id, p])), [parts]);
  const sample = samples[view] ?? null;
  const [stamp, setStamp] = useState(0);
  const [failed, setFailed] = useState<string | null>(null);
  const url = useMemo(
    () => (size ? mergeSnapshotUrl(view, Math.min(1, PREVIEW_W / size.width), undefined, { sample }) : null),
    [view, sample, stamp, size?.width],
  );
  useEffect(() => setFailed(null), [url]);

  // drag: where the pointer went down on the canvas, and where the position was then
  const drag = useRef<{ i: number; at: Pt; from: Pt } | null>(null);
  const svg = useRef<SVGSVGElement | null>(null);
  const point = (e: ReactPointerEvent): Pt => {
    const b = svg.current!.getBoundingClientRect();
    return [((e.clientX - b.left) / b.width) * canvas[0], ((e.clientY - b.top) / b.height) * canvas[1]];
  };
  const down = (e: ReactPointerEvent, i: number) => {
    e.preventDefault();
    svg.current?.focus({ preventScroll: true });
    svg.current?.setPointerCapture(e.pointerId);
    onSelect(i);
    drag.current = { i, at: point(e), from: [positions[i]!.x, positions[i]!.y] };
  };
  const move = (e: ReactPointerEvent) => {
    const d = drag.current;
    const p = d && positions[d.i];
    if (!d || !p) return;
    const [x, y] = point(e);
    onChange(d.i, movedTo(p, d.from[0] + x - d.at[0], d.from[1] + y - d.at[1], byId.get(p.part), canvas));
  };
  const key = (e: React.KeyboardEvent) => {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!step || !current || current.camera_set !== view) return;
    e.preventDefault();
    const n = e.shiftKey ? 10 : 1;
    onChange(selected, movedTo(current, current.x + step[0]! * n, current.y + step[1]! * n, byId.get(current.part), canvas));
  };

  const bad = new Set(problems.filter((p) => p.level === "error").map((p) => p.no));
  const u = canvas[0] / 100; // stroke / text unit
  const drawn = positions
    .map((p, i) => ({ p, i, q: p.camera_set === view ? frameOf(p, byId.get(p.part)) : null }))
    .filter((d): d is { p: LayoutPosition; i: number; q: Pt[] } => d.q != null)
    .sort((a, b) => Number(a.i === selected) - Number(b.i === selected)); // the selected one on top

  return (
    <Stack gap="sm">
      <CanvasSourcePicker profile={view} value={sample} onChange={(v) => onSamples({ ...samples, [view]: v })} />
      <Card withBorder padding="sm">
        <Group justify="space-between" mb="xs">
          {sets.length > 1 ? (
            <SegmentedControl value={view} onChange={setView} data={sets} aria-label={t("camSet.choose")} />
          ) : (
            <Text fw={600}>{t("layout.canvas")}</Text>
          )}
          <Group gap="sm">
            <Text size="sm" c="dimmed">
              {canvas[0]} × {canvas[1]} px
            </Text>
            <Button size="xs" variant="default" leftSection={<IconRefresh size={14} />} onClick={() => setStamp((n) => n + 1)}>
              {t("layout.reload")}
            </Button>
          </Group>
        </Group>
        {failed != null ? (
          <CalibrationNotReady profile={view} message={failed} status={calib.data} height={360} />
        ) : (
          <Box pos="relative" bg="dark.8" style={{ aspectRatio: `${canvas[0]} / ${canvas[1]}`, borderRadius: 6, overflow: "hidden" }}>
            {url && (
              <img
                src={url}
                alt={view}
                draggable={false}
                style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
                onError={() =>
                  // the server's own words
                  void fetch(url)
                    .then(async (r) => (r.ok ? "" : ((await r.json()) as { detail?: string }).detail ?? r.statusText))
                    .catch((e) => errText(e))
                    .then((m) => setFailed(m || t("layout.noCanvas")))
                }
              />
            )}
            <svg
              ref={svg}
              tabIndex={0}
              aria-label={t("layout.canvas")}
              viewBox={`0 0 ${canvas[0]} ${canvas[1]}`}
              style={{ position: "absolute", inset: 0, width: "100%", height: "100%", touchAction: "none", outline: "none" }}
              onPointerMove={move}
              onPointerUp={() => (drag.current = null)}
              onPointerCancel={() => (drag.current = null)}
              onKeyDown={key}
            >
              {drawn.map(({ p, i, q }) => {
                const color = positionColor(i);
                const on = i === selected;
                const [x0, y0] = boxOf(q);
                return (
                  <g key={i} opacity={p.enabled ? 1 : 0.45} style={{ cursor: "move" }} onPointerDown={(e) => down(e, i)}>
                    <polygon
                      points={q.map((a) => a.join(",")).join(" ")}
                      fill={color}
                      fillOpacity={on ? 0.22 : 0.08}
                      stroke={bad.has(i + 1) ? "#fa5252" : color}
                      strokeWidth={on ? u * 0.45 : u * 0.22}
                      strokeDasharray={p.enabled ? undefined : `${u} ${u * 0.6}`}
                    />
                    <text
                      x={x0 + u * 0.6}
                      y={Math.max(y0 + u * 2.4, u * 2.4)}
                      fill={color}
                      fontSize={u * 2.2}
                      fontWeight={800}
                      stroke="#000"
                      strokeWidth={u * 0.35}
                      paintOrder="stroke"
                      style={{ userSelect: "none" }}
                    >
                      {positionLabel(p, i + 1)}
                    </text>
                  </g>
                );
              })}
            </svg>
          </Box>
        )}
        <Text size="sm" c="dimmed" mt="xs">
          {t("layout.dragHelp")}
        </Text>
      </Card>
      {current && current.camera_set === view && failed == null && (
        <PositionZoom key={selected} p={current} no={selected + 1} part={byId.get(current.part)} canvas={canvas} sample={sample} stamp={stamp} />
      )}
    </Stack>
  );
}

/** The selected frame and a little around it, large enough to place it exactly. */
function PositionZoom({
  p,
  no,
  part,
  canvas,
  sample,
  stamp,
}: {
  p: LayoutPosition;
  no: number;
  part: LayoutPart | undefined;
  canvas: Pt;
  sample: string | null;
  stamp: number;
}) {
  const q = frameOf(p, part);
  const [x0, y0, x1, y1] = q ? boxOf(q) : [0, 0, 1, 1];
  const pad = Math.max(60, (y1 - y0) * 0.35);
  const x = Math.max(0, Math.floor(x0 - pad / 2));
  const y = Math.max(0, Math.floor(y0 - pad));
  const w = Math.min(canvas[0], Math.ceil(x1 + pad / 2)) - x;
  const h = Math.min(canvas[1], Math.ceil(y1 + pad)) - y;
  // the picture follows once the position rests; the frame is drawn at once
  const [crop] = useDebouncedValue(`${x},${y},${w},${h}`, 300);
  const [cx, cy, cw, ch] = crop.split(",").map(Number) as [number, number, number, number];
  const url = useMemo(
    () =>
      cw > 0 && ch > 0
        ? mergeSnapshotUrl(p.camera_set, Math.min(1, PREVIEW_W / cw), { x: cx, y: cy, w: cw, h: ch }, { part: p.part, sample })
        : null,
    [crop, p.camera_set, p.part, sample, stamp],
  );
  if (!q || !url) return null;
  return (
    <Card withBorder padding="sm">
      <Text fw={600} mb={4}>
        {positionLabel(p, no)}
      </Text>
      <Box pos="relative" bg="dark.8" style={{ aspectRatio: `${cw} / ${ch}`, width: `min(100%, ${Math.round((420 * cw) / ch)}px)`, margin: "0 auto" }}>
        <img src={url} alt="" style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }} />
        <svg viewBox={`${cx} ${cy} ${cw} ${ch}`} style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}>
          <polygon points={q.map((a) => a.join(",")).join(" ")} fill="none" stroke={positionColor(no - 1)} strokeWidth={cw / 400} />
        </svg>
      </Box>
    </Card>
  );
}

function Problems({ problems, positions, error }: { problems: LayoutProblem[]; positions: LayoutPosition[]; error: unknown }) {
  const { t } = useTranslation();
  if (error) return <Alert color="red">{errText(error)}</Alert>;
  if (positions.length === 0) return <Alert color="blue">{t("layout.addFirst")}</Alert>;
  if (!positions.some((p) => p.enabled)) return <Alert color="red">{t("layout.allOff")}</Alert>;
  if (problems.length === 0) return null;
  const isBad = problems.some((p) => p.level === "error");
  return (
    <Alert color={isBad ? "red" : "orange"} variant="light" py={8}>
      {problems.map((p) => (
        <Text key={`${p.no}${p.code}${p.detail}`} size="sm" c={p.level === "error" ? "red" : "orange"}>
          {positionLabel(positions[p.no - 1] ?? {}, p.no)}: {t(`layout.problem.${p.code}`, { detail: p.detail ?? "" })}
        </Text>
      ))}
    </Alert>
  );
}

function Positions({
  draft,
  parts,
  selected,
  onSelect,
  onChange,
  problems,
  lang,
}: {
  draft: InspectionLayout;
  parts: LayoutPart[];
  selected: number;
  onSelect: (i: number) => void;
  onChange: (positions: LayoutPosition[], selected?: number) => void;
  problems: LayoutProblem[];
  lang: Lang;
}) {
  const { t } = useTranslation();
  const all = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const calib = useQuery({ queryKey: ["calibration"], queryFn: api.calibration });
  const info = usePartInfo();
  const byId = useMemo(() => new Map(parts.map((p) => [p.recipe_id, p])), [parts]);
  const options = partOptions((all.data ?? []).filter((p) => byId.has(p.id)), undefined, lang);
  const sets = calib.data ? setOptions(t, calib.data) : [];
  const rows = draft.positions;
  const canvasOfSet = (set: string): Pt => {
    const c = setOf(calib.data, set).canvas;
    return [c?.width ?? Infinity, c?.height ?? Infinity];
  };
  const canvasOf = (p: LayoutPosition) => canvasOfSet(p.camera_set);
  const change = (i: number, v: Partial<LayoutPosition>) => onChange(rows.map((p, k) => (k === i ? { ...p, ...v } : p)));

  // 並べ方: for the positions that are added and for 並べ直す
  const [how, setHow] = useState<Placing>({ arrangement: "vertical", columns: 2, gap: [null, null] });
  const [part, setPart] = useState<string | null>(null);
  const [count, setCount] = useState(1);
  const choose = (id: string | null) => {
    setPart(id);
    const c = id && rows.length === 0 ? (byId.get(id)?.corners as Pt[] | undefined) : undefined;
    if (!c) return;
    const [x0, y0, x1, y1] = boxOf(c);
    // the first part: long strips lie under each other, tall ones side by side
    setHow((h) => (h.arrangement === "grid" ? h : { ...h, arrangement: x1 - x0 >= y1 - y0 ? "vertical" : "horizontal" }));
  };
  const room = MAX_POSITIONS - rows.length;
  const add = () => {
    const f = part ? byId.get(part) : undefined;
    if (!f) return;
    onChange([...rows, ...addPositions(draft, f, Math.min(count, room), canvasOfSet, how)], rows.length);
  };
  // the positions on the canvas of the selected one
  const set = rows[selected]?.camera_set;
  const together = rows.filter((p) => p.camera_set === set);
  const rearrange = () => {
    if (set == null) return;
    const next = arranged(together, (id) => byId.get(id), canvasOfSet(set), how);
    onChange(rows.map((p) => (p.camera_set === set ? next[together.indexOf(p)]! : p)));
  };
  const setGap = (i: 0 | 1, v: number | string) => {
    const n = v === "" ? null : Number(v);
    if (n === null || Number.isFinite(n)) setHow((h) => ({ ...h, gap: i === 0 ? [n, h.gap[1]] : [h.gap[0], n] }));
  };
  const swap = (i: number, d: number) => {
    const next = [...rows];
    [next[i], next[i + d]] = [next[i + d]!, next[i]!];
    onChange(next, i + d);
  };

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("layout.positions")}</Title>
          <Text size="sm" c="dimmed">
            {rows.length} / {MAX_POSITIONS}
          </Text>
        </Group>
        {rows.map((p, i) => {
          const on = i === selected;
          const f = byId.get(p.part);
          const known = info(p.part);
          const mine = problems.filter((x) => x.no === i + 1);
          return (
            <Card
              key={i}
              withBorder
              padding="xs"
              style={{ borderLeft: `8px solid ${positionColor(i)}`, cursor: on ? undefined : "pointer" }}
              bg={on ? "var(--mantine-color-default-hover)" : undefined}
              onClick={() => !on && onSelect(i)}
            >
              <Group justify="space-between" wrap="nowrap">
                <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
                  <Text fw={800}>P{i + 1}</Text>
                  <Text ff="monospace" fw={600} truncate c={p.enabled ? undefined : "dimmed"}>
                    {known ? partNumber(known) : p.part}
                  </Text>
                  {p.label && <Text truncate>{p.label}</Text>}
                  {!p.enabled && <Badge color="gray">{t("layout.state.OFF")}</Badge>}
                  {mine.length > 0 && (
                    <Badge color={mine.some((x) => x.level === "error") ? "red" : "orange"}>{t("layout.look")}</Badge>
                  )}
                </Group>
                <Group gap={4} wrap="nowrap" onClick={(e) => e.stopPropagation()}>
                  <Text size="sm" c="dimmed" ff="monospace" style={{ whiteSpace: "nowrap" }}>
                    {Math.round(p.x)}, {Math.round(p.y)}
                  </Text>
                  <ActionIcon variant="subtle" disabled={i === 0} aria-label={t("layout.up")} title={t("layout.up")} onClick={() => swap(i, -1)}>
                    <IconArrowUp size={16} />
                  </ActionIcon>
                  <ActionIcon
                    variant="subtle"
                    disabled={i === rows.length - 1}
                    aria-label={t("layout.down")}
                    title={t("layout.down")}
                    onClick={() => swap(i, 1)}
                  >
                    <IconArrowDown size={16} />
                  </ActionIcon>
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    aria-label={t("layout.removePosition")}
                    title={t("layout.removePosition")}
                    onClick={() => onChange(rows.filter((_, k) => k !== i), Math.max(0, i < selected || i === rows.length - 1 ? selected - 1 : selected))}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Group>
              </Group>
              {on && (
                <Stack gap="xs" mt="xs">
                  <PartSelect
                    label={t("layout.part")}
                    data={options}
                    value={byId.has(p.part) ? p.part : null}
                    error={byId.has(p.part) ? undefined : t("dio.unknownPart", { part: p.part })}
                    onChange={(v) => v && change(i, { part: v })}
                  />
                  <SimpleGrid cols={3} spacing="xs">
                    <NumberInput label="X (px)" value={p.x} allowDecimal={false}
                      onChange={(v) => setNumber(v, (n) => change(i, { x: n }))}
                      onBlur={() => change(i, movedTo(p, p.x, p.y, f, canvasOf(p)))} />
                    <NumberInput label="Y (px)" value={p.y} allowDecimal={false}
                      onChange={(v) => setNumber(v, (n) => change(i, { y: n }))}
                      onBlur={() => change(i, movedTo(p, p.x, p.y, f, canvasOf(p)))} />
                    <NumberInput label={t("layout.rotation")} value={p.rotation} min={-45} max={45} step={0.1} decimalScale={2} suffix="°"
                      onChange={(v) => setNumber(v, (n) => change(i, { rotation: Math.max(-45, Math.min(45, n)) }))} />
                  </SimpleGrid>
                  <SimpleGrid cols={2} spacing="xs">
                    <TextInput
                      label={t("layout.label")}
                      placeholder={`P${i + 1}`}
                      maxLength={40}
                      value={p.label ?? ""}
                      onChange={(e) => change(i, { label: e.currentTarget.value || null })}
                    />
                    {sets.length > 1 || !sets.some((s) => s.value === p.camera_set) ? (
                      <Select
                        label={t("camSet.choose")}
                        allowDeselect={false}
                        data={sets}
                        value={p.camera_set}
                        onChange={(v) => v && change(i, { camera_set: v })}
                      />
                    ) : null}
                  </SimpleGrid>
                  <Select
                    label={t("layout.emptyRule")}
                    description={t("layout.emptyHelp")}
                    allowDeselect={false}
                    data={[
                      { value: "ng", label: t("layout.emptyNg") },
                      { value: "skip", label: t("layout.emptySkip") },
                    ]}
                    value={p.empty}
                    onChange={(v) => v && change(i, { empty: v as LayoutPosition["empty"] })}
                  />
                  <Checkbox label={t("layout.enabled")} checked={p.enabled} onChange={(e) => change(i, { enabled: e.currentTarget.checked })} />
                </Stack>
              )}
            </Card>
          );
        })}

        <Card withBorder padding="xs">
          <Stack gap="xs">
            <Text fw={600}>{t("layout.arrange")}</Text>
            <ArrangementPicker
              value={how.arrangement}
              columns={how.columns}
              onChange={(v) => setHow((h) => ({ ...h, ...v }))}
            />
            <Group align="flex-end" gap="xs">
              {how.arrangement !== "vertical" && (
                <NumberInput label={t("layout.gapX")} w={150} min={0} allowDecimal={false} placeholder={t("layout.gapAuto")}
                  value={how.gap[0] ?? ""} onChange={(v) => setGap(0, v)} />
              )}
              {how.arrangement !== "horizontal" && (
                <NumberInput label={t("layout.gapY")} w={150} min={0} allowDecimal={false} placeholder={t("layout.gapAuto")}
                  value={how.gap[1] ?? ""} onChange={(v) => setGap(1, v)} />
              )}
              <Button variant="default" disabled={together.length < 2} onClick={rearrange}>
                {t("layout.rearrange")}
              </Button>
            </Group>
            <Text size="xs" c="dimmed">
              {t("layout.arrangeHelp")}
            </Text>
          </Stack>
        </Card>

        <Card withBorder padding="xs">
          <Stack gap="xs">
            <Text fw={600}>{t("layout.add")}</Text>
            <PartSelect placeholder={t("acq.choosePart")} data={options} value={part} onChange={choose} />
            <Group align="flex-end" gap="xs">
              <NumberInput label={t("layout.count")} w={90} min={1} max={Math.max(1, room)} allowDecimal={false} value={count}
                onChange={(v) => setCount(Math.max(1, Math.min(MAX_POSITIONS, Number(v) || 1)))} />
              <Button leftSection={<IconPlus size={16} />} disabled={!part || room < 1} onClick={add}>
                {t("layout.addRun")}
              </Button>
            </Group>
            <Text size="xs" c="dimmed">
              {t(room < 1 ? "layout.full" : "layout.addHelp", { n: MAX_POSITIONS })}
            </Text>
          </Stack>
        </Card>
      </Stack>
    </Card>
  );
}

/** A number field reports "" / "-" while it is being typed: leave the value alone until it is a number. */
const setNumber = (v: number | string, set: (n: number) => void) => {
  const n = typeof v === "number" ? v : Number.parseFloat(v);
  if (Number.isFinite(n)) set(n);
};

/** 縦 / 横 / グリッド, with the number of columns for the grid. */
function ArrangementPicker({
  value,
  columns,
  onChange,
}: {
  value: Arrangement;
  columns: number;
  onChange: (v: { arrangement?: Arrangement; columns?: number }) => void;
}) {
  const { t } = useTranslation();
  const icons = { vertical: IconLayoutRows, horizontal: IconLayoutColumns, grid: IconLayoutGrid };
  return (
    <Group gap="xs" wrap="nowrap">
      <SegmentedControl
        style={{ flex: 1 }}
        value={value}
        onChange={(v) => onChange({ arrangement: v as Arrangement })}
        data={(["vertical", "horizontal", "grid"] as const).map((a) => {
          const Icon = icons[a];
          return {
            value: a,
            label: (
              <Group gap={6} justify="center" wrap="nowrap">
                <Icon size={18} />
                {t(`layout.${a}`)}
              </Group>
            ),
          };
        })}
      />
      {value === "grid" && (
        <NumberInput
          aria-label={t("layout.columns")}
          w={110}
          min={1}
          max={8}
          allowDecimal={false}
          suffix={` ${t("layout.columns")}`}
          value={columns}
          onChange={(v) => setNumber(v, (n) => onChange({ columns: Math.max(1, Math.min(8, Math.round(n))) }))}
        />
      )}
    </Group>
  );
}

function LayoutSettings({ draft, onChange }: { draft: InspectionLayout; onChange: (v: Partial<InspectionLayout>) => void }) {
  const { t } = useTranslation();
  const name = (key: "ja" | "en" | "id", v: string) => onChange({ name: { ...draft.name, [key]: key === "ja" ? v : v || null } });
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Title order={4}>{t("layout.settings")}</Title>
        <TextInput
          label={t("layout.nameJa")}
          required
          maxLength={80}
          value={draft.name.ja}
          error={draft.name.ja.trim() ? undefined : t("layout.needName")}
          onChange={(e) => name("ja", e.currentTarget.value)}
        />
        <SimpleGrid cols={2} spacing="xs">
          <TextInput label="English" maxLength={80} value={draft.name.en ?? ""} onChange={(e) => name("en", e.currentTarget.value)} />
          <TextInput label="Bahasa Indonesia" maxLength={80} value={draft.name.id ?? ""} onChange={(e) => name("id", e.currentTarget.value)} />
        </SimpleGrid>
        <div>
          <Text size="sm" fw={500} mb={4}>
            {t("layout.arrangeScreen")}
          </Text>
          <ArrangementPicker value={draft.arrangement} columns={draft.columns} onChange={onChange} />
        </div>
        <SimpleGrid cols={2} spacing="xs">
          <NumberInput
            label={t("layout.hold")}
            placeholder={t("layout.holdDefault")}
            min={0}
            max={600}
            suffix=" s"
            value={draft.result_hold_s ?? ""}
            onChange={(v) => onChange({ result_hold_s: v === "" ? null : Math.max(0, Math.min(600, Number(v) || 0)) })}
          />
        </SimpleGrid>
        <Group align="flex-end">
          <Switch
            label={t("prod.timer")}
            checked={draft.timer?.enabled ?? false}
            mb={8}
            onChange={(e) => onChange({ timer: { enabled: e.currentTarget.checked, seconds: draft.timer?.seconds ?? 60 } })}
          />
          {draft.timer?.enabled && (
            <NumberInput
              label={t("layout.timerSeconds")}
              w={200}
              min={1}
              max={3600}
              suffix=" s"
              value={draft.timer.seconds}
              onChange={(v) => setNumber(v, (n) => onChange({ timer: { enabled: true, seconds: Math.max(1, Math.min(3600, n)) } }))}
            />
          )}
        </Group>
      </Stack>
    </Card>
  );
}

function TestResult({ test, positions, lang }: { test: LayoutTest; positions: LayoutPosition[]; lang: Lang }) {
  const { t } = useTranslation();
  const info = usePartInfo();
  return (
    <Stack>
      <Group>
        <Badge size="xl" color={STATE_COLOR[test.status]}>
          {t(`layout.state.${test.status}`)}
        </Badge>
        <Text c="dimmed">{t("layout.testNote")}</Text>
      </Group>
      {test.positions.map((r) => {
        const part = info(r.part);
        const m = r.measurements as PitchTable;
        return (
          <Card key={r.no} withBorder padding="sm">
            <Group mb="xs" gap="sm">
              <Text fw={800} size="lg">
                {positionLabel(positions[r.no - 1] ?? {}, r.no)}
              </Text>
              <Badge size="lg" color={STATE_COLOR[r.state]}>
                {t(`layout.state.${r.state}`)}
              </Badge>
              <Text>{part ? partLabel(part, lang) : r.part}</Text>
              {r.state !== "OK" && <Text fw={700}>{r.state === "EMPTY" ? t("layout.emptyVision") : (localText(r.message, lang) ?? r.reason ?? "")}</Text>}
              <Text size="sm" c="dimmed" ml="auto">
                {t("prod.duration", { ms: Math.round(r.duration_ms) })}
              </Text>
            </Group>
            <Center bg="dark.8" style={{ borderRadius: 6, overflow: "hidden" }}>
              <img
                src={`data:image/jpeg;base64,${r.image_jpeg_b64}`}
                alt={`P${r.no}`}
                style={{ maxWidth: "100%", maxHeight: 360, objectFit: "contain" }}
              />
            </Center>
            {!!m.values?.length && <PitchStrip spec={null} m={m} />}
          </Card>
        );
      })}
    </Stack>
  );
}
