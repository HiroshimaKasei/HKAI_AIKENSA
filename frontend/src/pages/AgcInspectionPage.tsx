// 検査 on an AGC machine (branch agc; legacy screen AGC_LINE.ui): the PLC chooses the part and sends the
// instructions (1 セット, 2 テープ, 3 再検査) over Modbus; this page shows the 5 positions of the tray, what each gave,
// lot / serial, the counters and the tape camera. The buttons inspect from the screen: shown and stored, never sent
// to the PLC.
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Group,
  Image,
  Select,
  SimpleGrid,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconPlugConnected,
  IconPlugConnectedX,
  IconScan,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { agcStripUrl, api, type AgcPhase, type AgcStatus } from "@/api/client";
import { FitScreen, useFitScreen } from "@/components/FitScreen";
import { LivePreview } from "@/components/LivePreview";
import { OperatorInputs } from "@/components/OperatorInputs";
import { useNewEvents, useProduction } from "@/hooks/useProduction";
import { localText, uiLang } from "@/i18n";

const STATUS_COLOR: Record<string, string> = {
  absent: "orange",
  set_ok: "green",
  set_ng: "red",
  tape_ok: "teal",
  tape_ng: "red",
};

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

type Position = {
  index: number;
  state: string;
  check?: {
    left: { state: string; dx: number | null };
    right: { state: string; dx: number | null };
    center: { ok: boolean }[] | null;
  } | null;
};

/** The phase whose pictures stand for the current result (the newest of them). */
function currentPhase(s: AgcStatus): AgcPhase | null {
  if (!s.statuses.some((x) => x)) return null;
  const phases = Object.values(s.last).sort((a, b) => (a.ts < b.ts ? 1 : -1));
  return phases[0]?.phase ?? null;
}

export function AgcInspectionPage() {
  const { t } = useTranslation();
  const lang = uiLang();
  const qc = useQueryClient();
  const fit = useFitScreen("75em");
  const q = useQuery({
    queryKey: ["agcStatus"],
    queryFn: api.agcStatus,
    refetchInterval: 1000,
  });
  const prod = useProduction();
  const [tick, setTick] = useState(0);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const id = window.setInterval(() => setTick((n) => n + 1), 700);
    return () => window.clearInterval(id);
  }, []);
  useNewEvents((ev) => {
    if (ev.type.startsWith("agc."))
      void qc.invalidateQueries({ queryKey: ["agcStatus"] });
    if (ev.type === "agc.error")
      setError(String((ev.data as { message?: string }).message ?? ""));
    if (ev.type === "agc.result") setError(null);
  });
  const inspect = useMutation({
    mutationFn: (phase: AgcPhase) => api.agcInspect(phase),
  });
  const adjust = useMutation({
    mutationFn: ([ok, ng]: [number, number]) => api.agcAdjust(ok, ng),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["agcStatus"] }),
  });
  const reset = useMutation({
    mutationFn: () => api.agcReset(),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["agcStatus"] }),
  });
  const manual = useMutation({
    mutationFn: (part: string | null) => api.agcManualPart(part),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["agcStatus"] }),
  });

  const s = q.data;
  if (!s) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const phase = currentPhase(s);
  const view = phase ? s.last[phase] : null;
  const positions =
    (view?.result as { positions?: Position[] } | undefined)?.positions ?? [];
  const n = s.part?.positions ?? 5;
  const c = s.counters;
  const plc = s.server;
  const mutErr = inspect.error ?? adjust.error ?? reset.error ?? manual.error;
  const instr = s.plc?.instruction ?? 0;
  const instrKey =
    ["instr0", "instr1", "instr2", "instr3", "instr4", "instr5"][instr] ??
    "instrOther";

  return (
    <FitScreen fit={fit} minHeight={700}>
      {/* the part, lot, serial and the PLC */}
      <Card withBorder padding="sm">
        <Group justify="space-between" wrap="nowrap">
          <Group gap="xl" wrap="nowrap">
            <Stack gap={0}>
              <Text size="sm" c="dimmed">
                {t("agc.part")}
                {s.manual_part && (
                  <Badge ml="xs" color="orange" size="sm">
                    {t("agc.manualBadge")}
                  </Badge>
                )}
              </Text>
              <Title order={2}>
                {s.part ? localText(s.part.name, lang) : t("agc.noPart")}
              </Title>
            </Stack>
            <Stack gap={0}>
              <Text size="sm" c="dimmed">
                {t("agc.lot")}
              </Text>
              <Text size="xl" fw={700} ff="monospace">
                {s.lot ?? "—"}
              </Text>
            </Stack>
            <Stack gap={0}>
              <Text size="sm" c="dimmed">
                {t("agc.serial")}
              </Text>
              <Text size="xl" fw={700} ff="monospace">
                {s.serial ?? "—"}
              </Text>
            </Stack>
          </Group>
          <Group gap="xs" wrap="nowrap">
            {s.busy && <Badge color="blue">{t("agc.busy")}</Badge>}
            <Badge color="gray" variant="light">
              {t("agc.instruction")}: {t(`agc.${instrKey}`, { code: instr })}
            </Badge>
            <Badge
              size="lg"
              color={plc.connected ? "green" : "red"}
              leftSection={
                plc.connected ? (
                  <IconPlugConnected size={14} />
                ) : (
                  <IconPlugConnectedX size={14} />
                )
              }
            >
              PLC{" "}
              {plc.connected
                ? t("agc.plcConnected")
                : plc.listening
                  ? t("agc.plcWaiting")
                  : t("agc.plcDown")}
            </Badge>
          </Group>
        </Group>
      </Card>
      {s.parts.length === 0 && <Alert color="orange">{t("agc.noParts")}</Alert>}
      {error && (
        <Alert color="red" withCloseButton onClose={() => setError(null)}>
          {t("agc.error", { message: error })}
        </Alert>
      )}
      {mutErr && <Alert color="red">{errText(mutErr)}</Alert>}

      <Box
        style={{
          display: "grid",
          gap: "var(--mantine-spacing-md)",
          gridTemplateColumns: fit ? "minmax(0, 1fr) 420px" : "minmax(0, 1fr)",
          flex: fit ? 1 : undefined,
          minHeight: 0,
        }}
      >
        {/* the 5 positions */}
        <Card
          withBorder
          padding="sm"
          style={{ minHeight: 0, overflowY: "auto" }}
        >
          <Group justify="space-between" mb="xs">
            <Text fw={700}>
              {phase
                ? t("agc.showResult", { phase: t(`agc.phase_${phase}`) })
                : t("agc.showLive")}
            </Text>
            {view && (
              <Text size="sm" c="dimmed">
                {new Date(view.ts).toLocaleTimeString()} ·{" "}
                {t(`agc.source_${view.source === "plc" ? "plc" : "ui"}`)}
              </Text>
            )}
          </Group>
          <Stack gap="sm">
            {Array.from({ length: n }, (_, i) => {
              const st = s.statuses[i] ?? null;
              const pos = positions[i];
              const src = s.part
                ? phase
                  ? agcStripUrl(i + 1, phase, view?.ts ?? "")
                  : agcStripUrl(i + 1, "live", tick)
                : null;
              return (
                <Group key={i} wrap="nowrap" gap="sm" align="center">
                  <Text fw={700} size="xl" w={28} ta="center">
                    {i + 1}
                  </Text>
                  <Box
                    style={{
                      flex: 1,
                      minWidth: 0,
                      background: "var(--mantine-color-dark-7)",
                      borderRadius: 8,
                    }}
                  >
                    {src ? (
                      <Image
                        src={src}
                        radius="sm"
                        fit="contain"
                        style={{ aspectRatio: "1701 / 109" }}
                      />
                    ) : (
                      <Box style={{ aspectRatio: "1701 / 109" }} />
                    )}
                  </Box>
                  <Stack gap={2} w={150} align="stretch">
                    <Badge
                      size="xl"
                      radius="sm"
                      fullWidth
                      color={st ? (STATUS_COLOR[st] ?? "gray") : "gray"}
                      variant={st ? "filled" : "light"}
                    >
                      {st ? t(`agc.status_${st}`) : "—"}
                    </Badge>
                    {pos?.check && (
                      <Tooltip label={t("agc.detailHelp")}>
                        <Text size="xs" c="dimmed" ta="center">
                          L {t(`agc.side_${pos.check.left.state}`)}
                          {pos.check.left.dx != null
                            ? ` ${pos.check.left.dx.toFixed(1)}`
                            : ""}{" "}
                          · R {t(`agc.side_${pos.check.right.state}`)}
                          {pos.check.right.dx != null
                            ? ` ${pos.check.right.dx.toFixed(1)}`
                            : ""}
                        </Text>
                      </Tooltip>
                    )}
                  </Stack>
                </Group>
              );
            })}
          </Stack>
        </Card>

        {/* counters, operator, buttons, tape camera */}
        <Stack gap="sm" style={{ minHeight: 0, overflowY: "auto" }}>
          <SimpleGrid cols={2} spacing="sm">
            <Card withBorder padding="xs">
              <Text size="sm" c="dimmed">
                {t("agc.lotCounts")}
              </Text>
              <Group gap="md">
                <Text size="xl" fw={700} c="green">
                  OK {c?.lot_counts.ok ?? 0}
                </Text>
                <Text size="xl" fw={700} c="red">
                  NG {c?.lot_counts.ng ?? 0}
                </Text>
              </Group>
            </Card>
            <Card withBorder padding="xs">
              <Text size="sm" c="dimmed">
                {t("agc.today")}
              </Text>
              <Group gap="md">
                <Text size="xl" fw={700} c="green">
                  OK {c?.today.ok ?? 0}
                </Text>
                <Text size="xl" fw={700} c="red">
                  NG {c?.today.ng ?? 0}
                </Text>
              </Group>
            </Card>
            <Card withBorder padding="xs">
              <Text size="sm" c="dimmed">
                {t("agc.perHour")}
              </Text>
              <Text size="xl" fw={700}>
                {(c?.per_hour ?? 0).toFixed(1)}
              </Text>
            </Card>
            <Card withBorder padding="xs">
              <Text size="sm" c="dimmed">
                {t("agc.todayTotal")}
              </Text>
              <Text size="xl" fw={700}>
                {c?.today_total ?? 0}
              </Text>
            </Card>
          </SimpleGrid>
          <Card withBorder padding="xs">
            <Stack gap={6}>
              <Text size="sm" c="dimmed">
                {t("agc.adjust")}
              </Text>
              {(
                [
                  ["OK", 1, 0],
                  ["NG", 0, 1],
                ] as const
              ).map(([label, ok, ng]) => (
                <Group key={label} gap={6} wrap="nowrap">
                  <Text w={28} fw={700} c={label === "OK" ? "green" : "red"}>
                    {label}
                  </Text>
                  {[-10, -1, 1, 10].map((k) => (
                    <Button
                      key={k}
                      size="xs"
                      variant="default"
                      disabled={!c}
                      onClick={() => adjust.mutate([ok * k, ng * k])}
                    >
                      {k > 0 ? `+${k}` : k}
                    </Button>
                  ))}
                </Group>
              ))}
              <Button
                size="xs"
                color="orange"
                variant="light"
                disabled={!c}
                onClick={() => reset.mutate()}
              >
                {t("agc.reset")}
              </Button>
            </Stack>
          </Card>
          {prod.data && <OperatorInputs prod={prod.data} noPpms />}
          <Card withBorder padding="xs">
            <Stack gap={6}>
              <Group grow>
                <Button
                  leftSection={<IconScan size={18} />}
                  disabled={!s.part || !!s.busy}
                  loading={inspect.isPending && inspect.variables === "set"}
                  onClick={() => inspect.mutate("set")}
                >
                  {t("agc.inspectSet")}
                </Button>
                <Button
                  color="teal"
                  leftSection={<IconScan size={18} />}
                  disabled={!s.part || !!s.busy}
                  loading={inspect.isPending && inspect.variables === "tape"}
                  onClick={() => inspect.mutate("tape")}
                >
                  {t("agc.inspectTape")}
                </Button>
              </Group>
              <Text size="xs" c="dimmed">
                {t("agc.inspectHint")}
              </Text>
              <Select
                label={t("agc.manual")}
                description={t("agc.manualHelp")}
                data={[
                  { value: "", label: t("agc.manualNone") },
                  ...s.parts.map((p) => ({
                    value: p.id,
                    label: localText(p.name, lang) ?? p.id,
                  })),
                ]}
                value={s.manual_part ?? ""}
                allowDeselect={false}
                onChange={(v) => manual.mutate(v ? v : null)}
              />
            </Stack>
          </Card>
          {s.tape_camera && (
            <Card withBorder padding="xs">
              <Text size="sm" c="dimmed" mb={4}>
                {t("agc.tapeCamera")}
              </Text>
              <LivePreview
                cameraId={s.tape_camera}
                fps={8}
                maxWidth={640}
                height={220}
                showFps={false}
              />
            </Card>
          )}
        </Stack>
      </Box>
    </FitScreen>
  );
}
