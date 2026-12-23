// Production metrics (GET /api/production/summary): the dashboard blocks and the 出来高 line of the 検査 page.
// 稼働時間 is derived from the inspection times on the server (a gap longer than the Settings value = stopped).
import { Badge, Box, Card, Group, Paper, SimpleGrid, Stack, Table, Text, ThemeIcon, Tooltip } from "@mantine/core";
import {
  IconAlertOctagon,
  IconCamera,
  IconCheck,
  IconClipboardCheck,
  IconClockPlay,
  IconDatabase,
  IconListNumbers,
  IconPackage,
  IconPercentage,
  IconPlugConnected,
  IconPlayerPause,
  IconPlayerPlay,
  IconStopwatch,
  IconTrendingUp,
  IconX,
} from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import type { CSSProperties, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { localText, type Lang } from "@/i18n";
import type { PartRate, Production, ProductionSummary, Status } from "@/api/client";
import { useNewEvents } from "@/hooks/useProduction";
import { layoutName } from "@/layouts";
import { partNumber, usePartInfo } from "@/partLabel";


export const fmtHours = (s: number) => (s / 3600).toFixed(1);
const fmtTime = (iso: string | null | undefined) => (iso ? iso.slice(11, 16) : "—");
const fmtNum = (v: number | null | undefined, digits = 0) => (v === null || v === undefined ? "—" : v.toFixed(digits));
/** RECHECK is not NG: counted and shown on its own, in the colour of the RECHECK verdict. */
const RECHECK_COLOR = "orange";

/** The day's numbers (top row) each have their own colour (left stripe, light tint, coloured label + icon), so
 *  they are told apart at a glance; the cards below stay plain. 不良率 is red; green / red / orange also mean
 *  OK / NG / RECHECK in the counts. */
const KPI_COLOR = {
  inspected: "blue",
  defects: "red",
  active: "teal",
  output: "violet",
  cycle: "indigo",
} as const;

/** Tile style in a metric colour. */
const tint = (color: string): CSSProperties => ({
  borderLeft: `5px solid var(--mantine-color-${color}-6)`,
  backgroundColor: `color-mix(in srgb, var(--mantine-color-${color}-6) 9%, var(--mantine-color-body))`,
});

/** 不良率: NG / all inspections (%); RECHECK is not NG. */
const defectPct = (r: { ng: number; total: number }) => (r.total ? (100 * r.ng) / r.total : null);

/** OK / NG / RECHECK numbers in their verdict colours. */
function Verdicts({ ok, ng, recheck }: { ok: number; ng: number; recheck: number }) {
  return (
    <>
      <Text span inherit c="green" fw={700}>
        OK {ok}
      </Text>
      {" · "}
      <Text span inherit c="red" fw={700}>
        NG {ng}
      </Text>
      {" · "}
      <Text span inherit c={RECHECK_COLOR} fw={recheck ? 700 : undefined}>
        RECHECK {recheck}
      </Text>
    </>
  );
}

function fmtAgo(s: number | null | undefined, t: (k: string, o?: Record<string, unknown>) => string): string {
  if (s === null || s === undefined) return "—";
  if (s < 60) return t("metrics.agoSec", { n: Math.round(s) });
  if (s < 3600) return t("metrics.agoMin", { n: Math.floor(s / 60) });
  return t("metrics.agoHour", { n: (s / 3600).toFixed(1) });
}

/** Refresh the metrics as soon as an inspection result arrives (the PLC button does not go through the page). */
export function useRefreshOnResult() {
  const qc = useQueryClient();
  useNewEvents((ev) => {
    if (ev.type === "inspection.result") void qc.invalidateQueries({ queryKey: ["production", "summary"] });
  });
}

function Kpi({
  label,
  value,
  sub,
  color,
  accent,
  icon,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  color?: string;
  accent: string;
  icon: ReactNode;
}) {
  return (
    <Paper withBorder p="sm" radius="md" style={tint(accent)}>
      <Group gap={6} wrap="nowrap">
        <ThemeIcon size="sm" radius="sm" variant="light" color={accent}>
          {icon}
        </ThemeIcon>
        <Text size="sm" fw={700} c={accent}>
          {label}
        </Text>
      </Group>
      <Text fz={30} fw={800} lh={1.2} c={color}>
        {value}
      </Text>
      {sub !== undefined && (
        <Text size="xs" c="dimmed">
          {sub}
        </Text>
      )}
    </Paper>
  );
}

/** The parts with a count of their own: the selected one, or every different part of the layout. */
const countedParts = (prod: Production | undefined) =>
  prod?.layout
    ? prod.layout.parts.map((p) => ({ id: p.id, part_number: p.part_number, pack_every: p.pack_every, ppms: p.ppms, lot: p.counters.lot }))
    : prod?.part && prod.counters
      ? [{ id: prod.part.id, part_number: prod.part.part_number, pack_every: prod.part.pack_every, ppms: prod.operator.ppms, lot: prod.counters.lot }]
      : [];

/** Current part, running / stopped, operator and lot. */
export function CurrentPartBar({ prod, sum, lang }: { prod: Production | undefined; sum: ProductionSummary; lang: Lang }) {
  const { t } = useTranslation();
  const partInfo = usePartInfo();
  const layout = prod?.layout; // several parts with one press: its name instead of one part's
  const part = layout ? null : prod?.part;
  const running = sum.running;
  const counted = countedParts(prod);
  const several = counted.length > 1; // each has its own lot number and count
  const number = (p: { id: string; part_number: string }) => {
    const info = partInfo(p.id);
    return info ? partNumber(info) : p.part_number;
  };
  const lots = [...new Set(counted.map((p) => p.ppms).filter((x): x is string => !!x))].join(" · ");
  return (
    <Card withBorder padding="sm">
      <Group justify="space-between" wrap="wrap" gap="lg">
        <Group gap="sm" wrap="nowrap">
          {running ? <IconPlayerPlay size={28} color="var(--mantine-color-green-6)" /> : <IconPlayerPause size={28} color="var(--mantine-color-gray-6)" />}
          <div>
            <Text size="xs" c="dimmed">
              {t("metrics.currentPart")}
            </Text>
            <Text fz={22} fw={700} ff="monospace" lh={1.2}>
              {layout ? layoutName(layout, lang) : part ? partNumber(partInfo(part.id) ?? part) : t("prod.noPart")}
              {layout && (
                <Text span fz="md" fw={400} ff="inherit" ml="sm">
                  {t("layout.positionsN", { n: layout.positions.filter((p) => p.enabled).length })}
                </Text>
              )}
              {part && partInfo(part.id)?.vehicle_code && (
                <Badge ml="sm" variant="light" color="gray" style={{ verticalAlign: "middle" }}>
                  {partInfo(part.id)?.vehicle_code}
                </Badge>
              )}
              {part && (
                <Text span fz="md" fw={400} ff="inherit" ml="sm">
                  {localText(part.name, lang)}
                </Text>
              )}
            </Text>
          </div>
        </Group>
        <div>
          <Text size="xs" c="dimmed">
            {t("metrics.state")}
          </Text>
          <Badge size="lg" color={running ? "green" : "gray"} variant="light">
            {running ? t("metrics.running") : t("metrics.stopped")} · {t("metrics.lastInspection")} {fmtAgo(sum.since_last_s, t)}
          </Badge>
        </div>
        <div>
          <Text size="xs" c="dimmed">
            {t("metrics.operator")}
          </Text>
          <Text>
            {prod?.operator.inspector_id ?? "—"} / {(counted.length > 0 ? lots : prod?.operator.ppms) || "—"}
          </Text>
        </div>
        <div>
          <Text size="xs" c="dimmed">
            {t("metrics.lot")}
          </Text>
          {counted.length === 0 && <Text>—</Text>}
          {counted.map((p) => (
            <Text key={p.id}>
              {several && (
                <Text span inherit ff="monospace" mr="xs">
                  {number(p)}
                </Text>
              )}
              <Verdicts ok={p.lot.ok} ng={p.lot.ng} recheck={p.lot.recheck} />
            </Text>
          ))}
        </div>
      </Group>
    </Card>
  );
}

/** The day's numbers: inspections, 良品率, 稼働時間, 出来高, cycle time. */
export function KpiRow({ sum }: { sum: ProductionSummary }) {
  const { t } = useTranslation();
  const prev = sum.previous;
  const defect = defectPct(sum);
  const prevDefect = prev ? defectPct(prev) : null;
  return (
    <SimpleGrid cols={{ base: 2, sm: 3, lg: 5 }} spacing="sm">
      <Kpi
        accent={KPI_COLOR.inspected}
        icon={<IconListNumbers size={14} />}
        label={t("metrics.inspected")}
        value={sum.total}
        sub={<Verdicts ok={sum.ok} ng={sum.ng} recheck={sum.recheck} />}
      />
      <Kpi
        accent={KPI_COLOR.defects}
        icon={<IconAlertOctagon size={14} />}
        label={t("metrics.defectRate")}
        value={defect === null ? "—" : `${defect.toFixed(1)}%`}
        sub={
          <>
            <IconPercentage size={11} style={{ verticalAlign: "-1px" }} /> {t("metrics.yield")}{" "}
            {sum.yield_pct === null ? "—" : `${sum.yield_pct.toFixed(1)}%`} ·{" "}
            {prevDefect != null ? t("metrics.previous", { v: `${prevDefect.toFixed(1)}%` }) : t("metrics.noPrevious")}
          </>
        }
      />
      <Kpi
        accent={KPI_COLOR.active}
        icon={<IconClockPlay size={14} />}
        label={t("metrics.activeTime")}
        value={`${fmtHours(sum.active_s)} h`}
        sub={t("metrics.stoppedTime", { h: fmtHours(sum.stopped_s) })}
      />
      <Kpi
        accent={KPI_COLOR.output}
        icon={<IconTrendingUp size={14} />}
        label={t("metrics.output")}
        value={sum.per_hour === null ? "—" : t("metrics.perHourValue", { n: Math.round(sum.per_hour) })}
        sub={t("metrics.lastHour", { n: sum.last_hour })}
      />
      <Kpi
        accent={KPI_COLOR.cycle}
        icon={<IconStopwatch size={14} />}
        label={t("metrics.cycle")}
        value={sum.cycle_s === null ? "—" : `${sum.cycle_s.toFixed(1)} s`}
        sub={
          <>
            {t("metrics.cycleHelp")} · {t("metrics.aiTime")}{" "}
            {sum.avg_ai_ms === null ? "—" : `${(sum.avg_ai_ms / 1000).toFixed(1)} s`}
          </>
        }
      />
    </SimpleGrid>
  );
}

/** Inspections per hour, all 24 hours of the day (work may start at any time): one bar per hour (RECHECK, then
 * NG stacked on top of OK), the hour under it as 08:00 (the bar covers 08:00–08:59); hours without inspections = stopped. */
export function HourlyChart({ sum }: { sum: ProductionSummary }) {
  const { t } = useTranslation();
  const byHour = new Map(sum.hours.map((h) => [h.hour, h]));
  const hours = Array.from({ length: 24 }, (_, hour) => byHour.get(hour) ?? { hour, ok: 0, ng: 0, recheck: 0 });
  const n = (h: { ok: number; ng: number; recheck?: number }) => h.ok + h.ng + (h.recheck ?? 0);
  const max = Math.max(1, ...hours.map(n));
  const W = 960; // viewBox units; about 1:1 with the screen on the 1920 x 1080 dashboard
  const H = 180; // baseline of the bars
  const top = 16; // room for the count over the highest bar
  const bw = W / 24;
  const y = (v: number) => (v / max) * (H - top);
  const hh = (h: number) => `${String(h).padStart(2, "0")}:00`;
  return (
    <Card withBorder padding="sm">
      <Group justify="space-between" mb={4}>
        <Text fw={600}>{t("metrics.hourly")}</Text>
        <Text size="xs" c="dimmed">
          <Text span c="green.6">
            ■
          </Text>{" "}
          OK{" "}
          <Text span c="red.6">
            ■
          </Text>{" "}
          NG{" "}
          <Text span c={`${RECHECK_COLOR}.6`}>
            ■
          </Text>{" "}
          RECHECK · {t("metrics.hourlyHelp")}
        </Text>
      </Group>
      <svg viewBox={`0 0 ${W} ${H + 40}`} width="100%" role="img" aria-label={t("metrics.hourly")}>
        {hours.map((h, i) => {
          const x = i * bw + 4;
          const ok = y(h.ok);
          const ng = y(h.ng);
          const rc = y(h.recheck ?? 0);
          const cx = i * bw + bw / 2;
          return (
            <g key={h.hour}>
              <title>{t("metrics.hourTip", { from: hh(h.hour), to: `${String(h.hour).padStart(2, "0")}:59`, ok: h.ok, ng: h.ng, recheck: h.recheck ?? 0 })}</title>
              {/* the whole hour's column: hover target, every other hour shaded so the columns read as hours */}
              <rect x={i * bw} y={0} width={bw} height={H} fill={i % 2 ? "var(--mantine-color-default-hover)" : "transparent"} />
              <rect x={x} y={H - ok} width={bw - 8} height={ok} fill="var(--mantine-color-green-6)" rx={2} />
              <rect x={x} y={H - ok - ng} width={bw - 8} height={ng} fill="var(--mantine-color-red-6)" rx={1} />
              <rect x={x} y={H - ok - ng - rc} width={bw - 8} height={rc} fill={`var(--mantine-color-${RECHECK_COLOR}-6)`} rx={1} />
              {n(h) > 0 && (
                <text x={cx} y={H - ok - ng - rc - 4} textAnchor="middle" fontSize={12} fontWeight={700} fill="currentColor">
                  {n(h)}
                </text>
              )}
              <line x1={i * bw} x2={i * bw} y1={H} y2={H + 5} stroke="var(--mantine-color-dimmed)" strokeWidth={1} />
              <text x={cx} y={H + 18} textAnchor="middle" fontSize={12} fill="var(--mantine-color-dimmed)">
                {hh(h.hour)}
              </text>
            </g>
          );
        })}
        <line x1={0} x2={W} y1={H} y2={H} stroke="var(--mantine-color-dimmed)" strokeWidth={1} />
        <text x={W / 2} y={H + 36} textAnchor="middle" fontSize={12} fontWeight={600} fill="var(--mantine-color-dimmed)">
          {t("metrics.hourAxis")}
        </text>
      </svg>
    </Card>
  );
}

export function ReasonsCard({ sum, lang }: { sum: ProductionSummary; lang: Lang }) {
  const { t } = useTranslation();
  return (
    <Card withBorder padding="sm">
      <Text fw={600} mb={4}>
        {t("metrics.reasons")}
      </Text>
      {sum.reasons.length === 0 ? (
        <Text size="sm" c="dimmed">
          {t("metrics.noNg")}
        </Text>
      ) : (
        <Table striped withRowBorders={false} verticalSpacing={3}>
          <Table.Tbody>
            {sum.reasons.slice(0, 8).map((r) => (
              <Table.Tr key={r.code}>
                <Table.Td>{localText(r.text, lang) ?? r.code}</Table.Td>
                <Table.Td ta="right" fw={700}>
                  {r.count}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Card>
  );
}

/** Inspections per part of the day; ``fill``: takes the free height of a flex column and scrolls inside. */
export function PartsTable({ sum, lang, fill = false }: { sum: ProductionSummary; lang: Lang; fill?: boolean }) {
  const { t } = useTranslation();
  const partInfo = usePartInfo();
  const scroll = (table: ReactNode) =>
    fill ? (
      <Box style={{ flex: 1, minHeight: 0, overflow: "auto" }}>{table}</Box>
    ) : (
      <Table.ScrollContainer minWidth={640}>{table}</Table.ScrollContainer>
    );
  return (
    <Card withBorder padding="sm" style={fill ? { flex: 1, minHeight: 120, display: "flex", flexDirection: "column" } : undefined}>
      <Text fw={600} mb={4}>
        {t("metrics.byPart")}
      </Text>
      {sum.parts.length === 0 ? (
        <Text size="sm" c="dimmed">
          {t("metrics.noInspections")}
        </Text>
      ) : (
        scroll(
          <Table striped verticalSpacing={4} stickyHeader={fill} miw={640}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("metrics.part")}</Table.Th>
                <Table.Th ta="right">OK</Table.Th>
                <Table.Th ta="right">NG</Table.Th>
                <Table.Th ta="right">RECHECK</Table.Th>
                <Table.Th ta="right">{t("metrics.yield")}</Table.Th>
                <Table.Th ta="right">{t("metrics.activeTime")}</Table.Th>
                <Table.Th ta="right">{t("metrics.output")}</Table.Th>
                <Table.Th ta="right">{t("metrics.cycle")}</Table.Th>
                <Table.Th ta="right">{t("metrics.aiTime")}</Table.Th>
                <Table.Th ta="right">{t("metrics.timeRange")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {sum.parts.map((p) => (
                <Table.Tr key={p.recipe_id}>
                  <Table.Td>
                    <Text ff="monospace" size="sm" span>
                      {partNumber(partInfo(p.recipe_id) ?? p)}
                    </Text>{" "}
                    {partInfo(p.recipe_id)?.vehicle_code && (
                      <Badge size="xs" variant="light" color="gray">
                        {partInfo(p.recipe_id)?.vehicle_code}
                      </Badge>
                    )}{" "}
                    <Text size="xs" c="dimmed" span>
                      {localText(p.name, lang) ?? ""}
                    </Text>
                  </Table.Td>
                  <Table.Td ta="right">{p.ok}</Table.Td>
                  <Table.Td ta="right" c={p.ng ? "red" : undefined}>
                    {p.ng}
                  </Table.Td>
                  <Table.Td ta="right" c={p.recheck ? RECHECK_COLOR : undefined} fw={p.recheck ? 700 : undefined}>
                    {p.recheck}
                  </Table.Td>
                  <Table.Td ta="right">{p.yield_pct === null ? "—" : `${p.yield_pct.toFixed(1)}%`}</Table.Td>
                  <Table.Td ta="right">{fmtHours(p.active_s)} h</Table.Td>
                  <Table.Td ta="right">{p.per_hour === null ? "—" : t("metrics.perHourValue", { n: Math.round(p.per_hour) })}</Table.Td>
                  <Table.Td ta="right">{p.cycle_s === null ? "—" : `${p.cycle_s.toFixed(1)} s`}</Table.Td>
                  <Table.Td ta="right">{p.avg_ai_ms === null ? "—" : `${(p.avg_ai_ms / 1000).toFixed(1)} s`}</Table.Td>
                  <Table.Td ta="right">
                    {fmtTime(p.first_ts)}–{fmtTime(p.last_ts)}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>,
        )
      )}
    </Card>
  );
}

function Health({ ok, icon, children }: { ok: boolean | null; icon: ReactNode; children: ReactNode }) {
  const color = ok === null ? "dimmed" : ok ? "green" : "red";
  return (
    <Group gap={6} wrap="nowrap">
      <Text c={color} lh={0}>
        {icon}
      </Text>
      <Text size="sm">{children}</Text>
    </Group>
  );
}

/** Daily check, cameras, PLC, MySQL and the next 梱包 prompt in one line. */
export function HealthRow({ sum, prod, status }: { sum: ProductionSummary; prod: Production | undefined; status: Status }) {
  const { t } = useTranslation();
  const cams = status.cameras.filter((c) => c.state === "running").length;
  const mysql = prod?.mysql;
  const packed = countedParts(prod).filter((p) => p.pack_every);
  const dc = sum.daily_check;
  return (
    <Card withBorder padding="sm">
      <Group gap="xl" wrap="wrap">
        <Health ok={dc.done ? dc.ng === 0 : false} icon={dc.done ? <IconClipboardCheck size={18} /> : <IconX size={18} />}>
          {dc.done ? t("metrics.dailyDone", { time: fmtTime(dc.last_ts), ok: dc.ok, ng: dc.ng }) : t("metrics.dailyNotDone")}
        </Health>
        <Health ok={cams === status.cameras.length} icon={<IconCamera size={18} />}>
          {t("metrics.cameras", { n: cams, of: status.cameras.length })}
        </Health>
        {status.io && (
          <Health ok={status.io.connected} icon={<IconPlugConnected size={18} />}>
            {status.io.connected ? t("metrics.plcOk") : t("metrics.plcNg")}
          </Health>
        )}
        {mysql && mysql.state !== "disabled" && (
          <Tooltip label={mysql.last_error ?? ""} disabled={!mysql.last_error}>
            <div>
              <Health ok={mysql.state === "ok"} icon={<IconDatabase size={18} />}>
                {t("metrics.mysql", { n: mysql.pending })}
              </Health>
            </div>
          </Tooltip>
        )}
        {packed.map((p) => (
          <Health key={p.id} ok={null} icon={<IconPackage size={18} />}>
            {packed.length > 1 && `${p.part_number}: `}
            {t("metrics.nextPack", { n: p.pack_every! - (p.lot.ok % p.pack_every!) })}
          </Health>
        ))}
        <Health ok={null} icon={<IconCheck size={18} />}>
          {t("metrics.idleRule", { min: fmtNum(sum.idle_gap_min) })}
        </Health>
      </Group>
    </Card>
  );
}

/** 出来高 of the part on the 検査 page: parts per hour of 稼働時間 today, last 60 minutes, running time, cycle time
 * (稼働時間 / inspections = 3600 / 出来高) and the AI time of one inspection. */
export function PartRateLine({ rate }: { rate: PartRate | undefined }) {
  const { t } = useTranslation();
  // as wide as its content (Indonesian needs more for the output); a label on two lines keeps the values in one row
  const cell = (label: string, value: ReactNode, big = false) => (
    <Stack gap={0} align="center" justify="space-between">
      <Text size="xs" c="dimmed" ta="center" lh={1.2}>
        {label}
      </Text>
      <Text fz={big ? 22 : 18} fw={big ? 800 : 600} lh={1.2} style={{ whiteSpace: "nowrap" }}>
        {value}
      </Text>
    </Stack>
  );
  return (
    <Card withBorder padding="xs">
      <Group gap={8} justify="space-between" align="stretch" wrap="nowrap">
        {cell(t("metrics.output"), rate?.per_hour == null ? "—" : t("metrics.perHourValue", { n: Math.round(rate.per_hour) }), true)}
        {cell(t("metrics.lastHourShort"), t("metrics.pieces", { n: rate?.last_hour ?? 0 }))}
        {cell(t("metrics.activeTime"), `${fmtHours(rate?.active_s ?? 0)} h`)}
        {cell(t("metrics.cycle"), rate?.cycle_s == null ? "—" : `${rate.cycle_s.toFixed(1)} s`)}
        {cell(t("metrics.aiTime"), rate?.avg_ai_ms == null ? "—" : `${(rate.avg_ai_ms / 1000).toFixed(1)} s`)}
      </Group>
    </Card>
  );
}
