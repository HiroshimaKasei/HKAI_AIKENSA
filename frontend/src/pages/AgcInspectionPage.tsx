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
  Modal,
  SimpleGrid,
  Stack,
  Text,
  Title,
} from "@mantine/core";
import {
  IconPlugConnected,
  IconPlugConnectedX,
  IconScan,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type AgcPhase } from "@/api/client";
import { AgcTrayCard } from "@/components/AgcTray";
import { FitScreen, useFitScreen } from "@/components/FitScreen";
import { LivePreview } from "@/components/LivePreview";
import { OperatorInputs } from "@/components/OperatorInputs";
import { useNewEvents, useProduction } from "@/hooks/useProduction";
import { localText, uiLang } from "@/i18n";

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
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
  const [confirmReset, setConfirmReset] = useState(false);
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

  const s = q.data;
  if (!s) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const c = s.counters;
  const plc = s.server;
  const mutErr = inspect.error ?? adjust.error ?? reset.error;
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
        <AgcTrayCard s={s} tick={tick} />

        {/* counters, operator, buttons, tape camera: every card keeps its height, the column scrolls */}
        <Stack gap="sm" style={{ minHeight: 0, overflowY: "auto" }}>
          <SimpleGrid cols={2} spacing="sm" style={{ flex: "none" }}>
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
          <Card withBorder padding="xs" style={{ flex: "none" }}>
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
                onClick={() => setConfirmReset(true)}
              >
                {t("agc.reset")}
              </Button>
            </Stack>
          </Card>
          <Modal opened={confirmReset} onClose={() => setConfirmReset(false)} title={t("agc.reset")} centered>
            <Text mb="md">{t("agc.resetConfirm")}</Text>
            <Group justify="flex-end">
              <Button variant="default" onClick={() => setConfirmReset(false)}>
                {t("prod.cancel")}
              </Button>
              <Button
                color="orange"
                onClick={() => {
                  reset.mutate();
                  setConfirmReset(false);
                }}
              >
                {t("agc.reset")}
              </Button>
            </Group>
          </Modal>
          {prod.data && (
            <Box style={{ flex: "none" }}>
              <OperatorInputs prod={prod.data} noPpms />
            </Box>
          )}
          <Card withBorder padding="xs" style={{ flex: "none" }}>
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
            </Stack>
          </Card>
          {s.tape_camera && (
            <Card withBorder padding="xs" style={{ flex: "none" }}>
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
