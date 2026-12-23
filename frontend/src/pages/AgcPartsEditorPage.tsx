// 品番・レシピ管理 on an AGC machine (branch agc): one AGC part file at a time. The positions of the tray and the two
// tray markers are dragged on a fresh camera picture (corners, or the whole shape); the checks are edited per phase
// (セット / テープ / 再検査). テスト inspects a fresh frame with the edited values (nothing saved, nothing to the PLC);
// 保存 checks and saves (the old file is kept: 履歴 puts it back).
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Group,
  Image,
  Loader,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconDeviceFloppy, IconHistory, IconPhoto, IconRestore, IconScan } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type AgcPartTest, type AgcPhase } from "@/api/client";
import { type AgcPosition, SideText, StatusBadge } from "@/components/AgcTray";
import { localText, uiLang } from "@/i18n";

type Pt = [number, number];
type Quad = [Pt, Pt, Pt, Pt]; // top-left, bottom-left, bottom-right, top-right
type Side = { enabled: boolean; model: string; dx_range: [number, number]; pad?: number[] };
type Phase = {
  left: Side;
  right: Side;
  center?: { enabled: boolean; model: string } | null;
  yolo_conf: number;
  persist_counts?: boolean;
  iv4_bypass?: boolean;
  [k: string]: unknown;
};
type Part = {
  id: string;
  plc_code: number;
  result_part: number;
  name: { ja: string; en?: string | null; id?: string | null };
  positions: Quad[];
  tray: { check: boolean; left: Quad; right: Quad; expected_ids: [number, number]; [k: string]: unknown };
  set: Phase;
  tape: Phase;
  reinspection: { persist_counts: boolean };  // re-inspection = the tape checks exactly
  models: Record<string, { task: string }>;
  [k: string]: unknown;
};
type ShapeId = { kind: "pos"; i: number } | { kind: "marker"; side: "left" | "right" };
type CheckPhase = "set" | "tape"; // re-inspection has no checks of its own: it runs the tape checks
const PHASES: CheckPhase[] = ["set", "tape"];
const centerFits = (p: Part, ph: CheckPhase) => p.models[p[ph].center?.model ?? ""]?.task === "classify";

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

export function AgcPartsEditorPage() {
  const { t } = useTranslation();
  const lang = uiLang();
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["agcStatus"], queryFn: api.agcStatus, refetchInterval: 5000 });
  const [partId, setPartId] = useState<string | null>(null);
  const [draft, setDraft] = useState<Part | null>(null);
  const [phase, setPhase] = useState<CheckPhase>("set");
  const [frame, setFrame] = useState<{ url: string; w: number; h: number } | null>(null);
  const [frameErr, setFrameErr] = useState<string | null>(null);
  const [test, setTest] = useState<AgcPartTest | null>(null);
  const parts = st.data?.parts ?? [];
  useEffect(() => {
    if (!partId && parts.length) setPartId(st.data?.part?.id ?? parts[0]?.id ?? null);
  }, [parts.length]);

  const part = useQuery({
    queryKey: ["agcPart", partId],
    queryFn: () => api.agcPart(partId!) as Promise<Part>,
    enabled: !!partId,
  });
  const hist = useQuery({
    queryKey: ["agcPartHistory", partId],
    queryFn: () => api.agcPartHistory(partId!),
    enabled: !!partId,
  });
  useEffect(() => {
    if (part.data) setDraft(clone(part.data));
    setTest(null);
  }, [part.data]);

  const loadFrame = async () => {
    setFrameErr(null);
    try {
      const r = await fetch(`/api/agc/frame.jpg?width=1536&v=${Date.now()}`);
      if (!r.ok) throw new Error(await r.text());
      const w = Number(r.headers.get("X-Frame-Width"));
      const h = Number(r.headers.get("X-Frame-Height"));
      const url = URL.createObjectURL(await r.blob());
      setFrame((old) => {
        if (old) URL.revokeObjectURL(old.url);
        return { url, w, h };
      });
    } catch (e) {
      setFrameErr(errText(e));
    }
  };
  useEffect(() => {
    void loadFrame();
  }, []);

  const save = useMutation({
    mutationFn: () => api.saveAgcPart(draft!.id, draft as unknown as Record<string, unknown>) as Promise<Part>,
    onSuccess: (p) => {
      qc.setQueryData(["agcPart", p.id], p);
      void qc.invalidateQueries({ queryKey: ["agcPartHistory", p.id] });
      void qc.invalidateQueries({ queryKey: ["agcStatus"] });
    },
  });
  const restore = useMutation({
    mutationFn: (stamp: string) => api.restoreAgcPart(partId!, stamp) as Promise<Part>,
    onSuccess: (p) => {
      qc.setQueryData(["agcPart", p.id], p);
      void qc.invalidateQueries({ queryKey: ["agcPartHistory", p.id] });
    },
  });
  const runTest = useMutation({
    mutationFn: () => api.testAgcPart(draft as unknown as Record<string, unknown>, phase),
    onSuccess: setTest,
  });

  const dirty = !!draft && !!part.data && JSON.stringify(draft) !== JSON.stringify(part.data);
  const setPhaseVal = (f: (p: Phase) => void) =>
    setDraft((d) => {
      if (!d) return d;
      const n = clone(d);
      f(n[phase]);
      return n;
    });

  return (
    <Stack>
      <Group justify="space-between" wrap="wrap">
        <Group gap="md" align="baseline">
          <Title order={2}>{t("nav.partsEditor")}</Title>
          <Text c="dimmed" size="sm">
            {t("agc.edHelp")}
          </Text>
        </Group>
        <Group>
          <Select
            w={260}
            data={parts.map((p) => ({ value: p.id, label: `${localText(p.name, lang) ?? p.id} (PLC ${p.plc_code})` }))}
            value={partId}
            allowDeselect={false}
            onChange={(v) => {
              if (dirty && !window.confirm(t("agc.edDiscard"))) return;
              setPartId(v);
            }}
          />
          {dirty && <Badge color="orange">{t("agc.edUnsaved")}</Badge>}
        </Group>
      </Group>
      {parts.length === 0 && st.data && <Alert color="orange">{t("agc.noParts")}</Alert>}
      {part.error && <Alert color="red">{errText(part.error)}</Alert>}
      {(save.error ?? restore.error ?? runTest.error) && (
        <Alert color="red">{errText(save.error ?? restore.error ?? runTest.error)}</Alert>
      )}

      {draft && (
        <Box style={{ display: "grid", gap: "var(--mantine-spacing-md)", gridTemplateColumns: "minmax(0, 1fr) 460px" }}>
          <Card withBorder padding="sm">
            <Group justify="space-between" mb="xs">
              <Text fw={700}>{t("agc.edImage")}</Text>
              <Button size="xs" variant="default" leftSection={<IconPhoto size={14} />} onClick={() => void loadFrame()}>
                {t("agc.edNewImage")}
              </Button>
            </Group>
            {frameErr && <Alert color="red">{frameErr}</Alert>}
            {frame ? (
              <ShapeCanvas frame={frame} part={draft} onChange={setDraft} />
            ) : (
              !frameErr && <Loader />
            )}
            <Text size="xs" c="dimmed" mt={4}>
              {t("agc.edDragHelp")}
            </Text>
          </Card>

          <Stack gap="sm">
            <Tabs defaultValue="checks" keepMounted={false}>
              <Tabs.List mb="sm">
                <Tabs.Tab value="checks">{t("agc.edChecks")}</Tabs.Tab>
                <Tabs.Tab value="basic">{t("agc.edBasic")}</Tabs.Tab>
                <Tabs.Tab value="markers">{t("agc.markers")}</Tabs.Tab>
                <Tabs.Tab value="history" leftSection={<IconHistory size={14} />}>
                  {t("agc.edHistory")}
                </Tabs.Tab>
              </Tabs.List>

              <Tabs.Panel value="checks">
                <Stack gap="sm">
                  <SegmentedControl
                    value={phase}
                    onChange={(v) => setPhase(v as CheckPhase)}
                    data={PHASES.map((p) => ({
                      value: p,
                      label: p === "tape" ? t("agc.edTapeAndRe") : t(`agc.phase_${p}`),
                    }))}
                  />
                  {phase === "tape" && (
                    <Text size="xs" c="dimmed">
                      {t("agc.edReSame")}
                    </Text>
                  )}
                  {(["left", "right"] as const).map((sd) => {
                    const c = draft[phase][sd];
                    return (
                      <Card key={sd} withBorder padding="xs">
                        <Group justify="space-between" mb={4}>
                          <Text fw={600}>{t(sd === "left" ? "agc.edLeft" : "agc.edRight")}</Text>
                          <Switch
                            label={t("agc.edCheckOn")}
                            checked={c.enabled}
                            onChange={(e) => {
                              const on = e.currentTarget.checked;
                              setPhaseVal((p) => {
                                p[sd].enabled = on;
                              });
                            }}
                          />
                        </Group>
                        <Group grow>
                          {[0, 1].map((k) => (
                            <NumberInput
                              key={k}
                              label={k === 0 ? t("agc.edDxMin") : t("agc.edDxMax")}
                              value={c.dx_range[k]}
                              decimalScale={1}
                              step={1}
                              disabled={!c.enabled}
                              onChange={(v) =>
                                setPhaseVal((p) => {
                                  p[sd].dx_range[k] = Number(v) || 0;
                                })
                              }
                            />
                          ))}
                        </Group>
                        <Text size="xs" c="dimmed" mt={2}>
                          {t("agc.edModel", { model: c.model })}
                        </Text>
                      </Card>
                    );
                  })}
                  {draft[phase].center && (
                    <Switch
                      label={t("agc.edCenter")}
                      // the models of the old AGC are detectors: this check needs a classifier
                      description={t(centerFits(draft, phase) ? "agc.edCenterHelp" : "agc.edCenterNoModel")}
                      disabled={!centerFits(draft, phase) && !draft[phase].center!.enabled}
                      checked={draft[phase].center!.enabled}
                      onChange={(e) => {
                        const on = e.currentTarget.checked;
                        setPhaseVal((p) => {
                          p.center!.enabled = on;
                        });
                      }}
                    />
                  )}
                  <NumberInput
                    label={t("agc.edConf")}
                    description={t("agc.edConfHelp")}
                    value={draft[phase].yolo_conf}
                    min={0.01}
                    max={0.99}
                    step={0.05}
                    decimalScale={2}
                    w={200}
                    onChange={(v) =>
                      setPhaseVal((p) => {
                        p.yolo_conf = Number(v) || 0.2;
                      })
                    }
                  />
                  {phase !== "set" && (
                    <Switch
                      label={t("agc.edIv4")}
                      description={t("agc.edIv4Help")}
                      checked={!!draft[phase].iv4_bypass}
                      onChange={(e) => {
                        const on = e.currentTarget.checked;
                        setPhaseVal((p) => {
                          p.iv4_bypass = on;
                        });
                      }}
                    />
                  )}
                  <Text size="xs" c="dimmed">
                    {draft[phase].persist_counts ? t("agc.edCounts") : t("agc.edNoCounts")}
                  </Text>
                  {phase === "tape" && (
                    <Switch
                      label={t("agc.edReCounts")}
                      description={t("agc.edReCountsHelp")}
                      checked={!!draft.reinspection?.persist_counts}
                      onChange={(e) => {
                        const on = e.currentTarget.checked;
                        setDraft((d) => (d ? { ...d, reinspection: { persist_counts: on } } : d));
                      }}
                    />
                  )}
                </Stack>
              </Tabs.Panel>

              <Tabs.Panel value="basic">
                <Stack gap="sm">
                  <TextInput label={t("agc.edId")} value={draft.id} disabled />
                  {(["ja", "en", "id"] as const).map((l) => (
                    <TextInput
                      key={l}
                      label={`${t("agc.edName")} (${l})`}
                      value={draft.name[l] ?? ""}
                      onChange={(e) => {
                        const v = e.currentTarget.value;
                        setDraft((d) => (d ? { ...d, name: { ...d.name, [l]: l === "ja" ? v : v || null } } : d));
                      }}
                    />
                  ))}
                  <Group grow>
                    <NumberInput
                      label={t("agc.edPlcCode")}
                      description={t("agc.edPlcCodeHelp")}
                      value={draft.plc_code}
                      min={1}
                      max={65535}
                      allowDecimal={false}
                      onChange={(v) => setDraft((d) => (d ? { ...d, plc_code: Number(v) || 1 } : d))}
                    />
                    <NumberInput
                      label={t("agc.edResultPart")}
                      description={t("agc.edResultPartHelp")}
                      value={draft.result_part}
                      allowDecimal={false}
                      onChange={(v) => setDraft((d) => (d ? { ...d, result_part: Number(v) || 0 } : d))}
                    />
                  </Group>
                  <Table fz="xs" verticalSpacing={1}>
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>#</Table.Th>
                        <Table.Th>{t("agc.edCorners")}</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {draft.positions.map((q, i) => (
                        <Table.Tr key={i}>
                          <Table.Td>{i + 1}</Table.Td>
                          <Table.Td ff="monospace">{q.map((p) => `${Math.round(p[0])},${Math.round(p[1])}`).join("  ")}</Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Stack>
              </Tabs.Panel>

              <Tabs.Panel value="markers">
                <Stack gap="sm">
                  <Switch
                    label={t("agc.edMarkerCheck")}
                    description={t("agc.edMarkerCheckHelp")}
                    checked={draft.tray.check}
                    onChange={(e) => {
                      const on = e.currentTarget.checked;
                      setDraft((d) => (d ? { ...d, tray: { ...d.tray, check: on } } : d));
                    }}
                  />
                  <Group grow>
                    {[0, 1].map((k) => (
                      <NumberInput
                        key={k}
                        label={k === 0 ? t("agc.edMarkerIdL") : t("agc.edMarkerIdR")}
                        value={draft.tray.expected_ids[k]}
                        min={0}
                        allowDecimal={false}
                        onChange={(v) =>
                          setDraft((d) => {
                            if (!d) return d;
                            const ids = [...d.tray.expected_ids] as [number, number];
                            ids[k] = Number(v) || 0;
                            return { ...d, tray: { ...d.tray, expected_ids: ids } };
                          })
                        }
                      />
                    ))}
                  </Group>
                </Stack>
              </Tabs.Panel>

              <Tabs.Panel value="history">
                <Stack gap={4}>
                  <Text size="sm" c="dimmed">
                    {t("agc.edHistoryHelp")}
                  </Text>
                  {(hist.data ?? []).length === 0 && (
                    <Text size="sm" c="dimmed">
                      {t("agc.edHistoryNone")}
                    </Text>
                  )}
                  {(hist.data ?? []).map((h) => (
                    <Group key={h} justify="space-between">
                      <Text ff="monospace" size="sm">
                        {`${h.slice(0, 4)}-${h.slice(4, 6)}-${h.slice(6, 8)} ${h.slice(9, 11)}:${h.slice(11, 13)}:${h.slice(13, 15)}`}
                      </Text>
                      <Button
                        size="xs"
                        variant="default"
                        loading={restore.isPending && restore.variables === h}
                        onClick={() => window.confirm(t("agc.edRestoreConfirm")) && restore.mutate(h)}
                      >
                        {t("agc.edRestore")}
                      </Button>
                    </Group>
                  ))}
                </Stack>
              </Tabs.Panel>
            </Tabs>

            <Card withBorder padding="sm">
              <Group>
                <Button
                  leftSection={<IconScan size={16} />}
                  variant="light"
                  loading={runTest.isPending}
                  onClick={() => runTest.mutate()}
                >
                  {t("agc.edTest", { phase: t(`agc.phase_${phase}`) })}
                </Button>
                <Button
                  leftSection={<IconDeviceFloppy size={16} />}
                  disabled={!dirty}
                  loading={save.isPending}
                  onClick={() => save.mutate()}
                >
                  {t("agc.setSave")}
                </Button>
                <Button
                  variant="default"
                  leftSection={<IconRestore size={16} />}
                  disabled={!dirty}
                  onClick={() => part.data && setDraft(clone(part.data))}
                >
                  {t("agc.edUndo")}
                </Button>
                {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
              </Group>
              <Text size="xs" c="dimmed" mt={4}>
                {t("agc.edTestHelp")}
              </Text>
            </Card>
          </Stack>
        </Box>
      )}

      {test && <TestResult test={test} phase={phase} />}
    </Stack>
  );
}

/** The camera picture with the positions (green) and the tray markers (violet) as draggable shapes. */
function ShapeCanvas({
  frame,
  part,
  onChange,
}: {
  frame: { url: string; w: number; h: number };
  part: Part;
  onChange: (f: (p: Part | null) => Part | null) => void;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ shape: ShapeId; corner: number | null; start: Pt; orig: Quad } | null>(null);
  const r = Math.max(frame.w, frame.h) / 160; // handle radius in frame pixels

  const toFrame = (e: React.PointerEvent): Pt => {
    const el = svg.current!;
    const pt = el.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const p = pt.matrixTransform(el.getScreenCTM()!.inverse());
    return [Math.max(0, Math.min(frame.w, p.x)), Math.max(0, Math.min(frame.h, p.y))];
  };
  const quadOf = (p: Part, s: ShapeId): Quad => (s.kind === "pos" ? p.positions[s.i]! : p.tray[s.side]);
  const begin = (e: React.PointerEvent, shape: ShapeId, corner: number | null) => {
    e.stopPropagation();
    (e.target as Element).setPointerCapture(e.pointerId);
    drag.current = { shape, corner, start: toFrame(e), orig: clone(quadOf(part, shape)) };
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const [x, y] = toFrame(e);
    const dx = x - d.start[0];
    const dy = y - d.start[1];
    const q = d.orig.map((p, i) =>
      d.corner === null || d.corner === i ? [Math.round(p[0] + dx), Math.round(p[1] + dy)] : p,
    ) as Quad;
    onChange((p) => {
      if (!p) return p;
      const n = clone(p);
      if (d.shape.kind === "pos") n.positions[d.shape.i] = q;
      else n.tray[d.shape.side] = q;
      return n;
    });
  };
  const end = () => {
    drag.current = null;
  };

  const shape = (q: Quad, id: ShapeId, color: string, label: string) => (
    <g key={label}>
      <polygon
        points={q.map((p) => p.join(",")).join(" ")}
        fill={color}
        fillOpacity={0.12}
        stroke={color}
        strokeWidth={r / 3}
        style={{ cursor: "move" }}
        onPointerDown={(e) => begin(e, id, null)}
      />
      <text x={q[0][0] + r} y={q[0][1] - r / 2} fill={color} fontSize={r * 3} fontWeight={700}>
        {label}
      </text>
      {q.map((p, i) => (
        <circle
          key={i}
          cx={p[0]}
          cy={p[1]}
          r={r}
          fill={color}
          stroke="white"
          strokeWidth={r / 4}
          style={{ cursor: "crosshair" }}
          onPointerDown={(e) => begin(e, id, i)}
        />
      ))}
    </g>
  );

  return (
    <Box style={{ position: "relative" }}>
      <svg
        ref={svg}
        viewBox={`0 0 ${frame.w} ${frame.h}`}
        style={{ width: "100%", display: "block", touchAction: "none", userSelect: "none" }}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
      >
        <image href={frame.url} x={0} y={0} width={frame.w} height={frame.h} />
        {part.positions.map((q, i) => shape(q, { kind: "pos", i }, "#40c057", String(i + 1)))}
        {shape(part.tray.left, { kind: "marker", side: "left" }, "#be4bdb", "L")}
        {shape(part.tray.right, { kind: "marker", side: "right" }, "#be4bdb", "R")}
      </svg>
    </Box>
  );
}

function TestResult({ test, phase }: { test: AgcPartTest; phase: AgcPhase }) {
  const { t } = useTranslation();
  const result = test.result as { positions?: AgcPosition[]; ok?: number; ng?: number; markers?: (number | null)[] };
  const kind = phase === "set" ? "set" : "tape";
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Title order={4}>{t("agc.edTestResult", { phase: t(`agc.phase_${phase}`) })}</Title>
        <Text size="sm" c="dimmed">
          OK {result.ok ?? 0} · NG {result.ng ?? 0} · {Math.round(test.duration_ms)} ms
        </Text>
      </Group>
      <Stack gap="xs">
        {(result.positions ?? []).map((p, i) => (
          <Group key={p.index} wrap="nowrap" gap="sm">
            <Text fw={700} w={24} ta="center">
              {p.index}
            </Text>
            <Image src={`data:image/jpeg;base64,${test.strips[i]}`} fit="contain" style={{ flex: 1, minWidth: 0 }} />
            <Stack gap={2} w={140}>
              <StatusBadge st={p.state === "absent" ? "absent" : `${kind}_${p.state}`} size="lg" />
              <SideText pos={p} />
            </Stack>
          </Group>
        ))}
        <SimpleGrid cols={2} w={260}>
          {test.markers.map((m, i) => (
            <Stack key={i} gap={2} align="center">
              <Image src={`data:image/jpeg;base64,${m}`} w={110} h={110} fit="contain" />
              <Text size="xs" c="dimmed">
                {i === 0 ? t("agc.markerLeft") : t("agc.markerRight")}
                {result.markers?.[i] != null ? ` · ${result.markers[i]}` : ""}
              </Text>
            </Stack>
          ))}
        </SimpleGrid>
      </Stack>
    </Card>
  );
}
