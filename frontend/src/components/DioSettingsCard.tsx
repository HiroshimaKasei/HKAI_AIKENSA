// 設定 → DIO (branch agc, AGC station): the digital I/O unit (SiO) of this PC: used or not, its address with a
// connection test, the live inputs / outputs, and which output bit means OK / NG / busy / error.
import { Alert, Badge, Button, Card, Group, NumberInput, SegmentedControl, SimpleGrid, Stack, Text, TextInput, Title } from "@mantine/core";
import { IconDeviceFloppy, IconPlugConnected, IconRestore } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type IoTiming, type Schemas } from "@/api/client";
import { IoBits } from "@/components/IoBits";
import { useStatus } from "@/hooks/useStatus";

type Bits = Schemas["IoOutputsBits"];
const KINDS = ["ok", "ng", "busy", "error"] as const;
const HOST = /^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$/;

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function DioSettingsCards() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { data: status } = useStatus();
  const q = useQuery({ queryKey: ["ioTiming"], queryFn: api.ioTiming, refetchInterval: 3000 });
  const d = q.data;
  const [use, setUse] = useState<"on" | "off">("off");
  const [host, setHost] = useState("");
  const [port, setPort] = useState(40001);
  const [bits, setBits] = useState<Bits>({});
  useEffect(() => {
    if (!d) return;
    setUse(d.dio ? "on" : "off");
    setHost(d.host ?? d.station_host ?? "");
    setPort(d.port ?? d.station_port ?? 40001);
  }, [d?.dio, d?.host, d?.port]);
  useEffect(() => {
    if (d) setBits(d.outputs ?? {});
  }, [d?.outputs]);

  const done = (out: IoTiming) => {
    qc.setQueryData(["ioTiming"], out);
    void qc.invalidateQueries({ queryKey: ["status"] });
  };
  const saveDio = useMutation({ mutationFn: (body: Schemas["DioIn"]) => api.setDio(body), onSuccess: done });
  const saveBits = useMutation({ mutationFn: (b: Bits | null) => api.setIoOutputs(b), onSuccess: done });
  const test = useMutation({ mutationFn: () => api.testIoAddress({ host: host.trim(), port }) });
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;

  const valid = HOST.test(host.trim()) && port >= 1 && port <= 65535;
  const dioDirty = (use === "on") !== d.dio || (use === "on" && (host.trim() !== (d.host ?? "") || port !== d.port));
  const bitsDirty = KINDS.some((k) => (bits[k] ?? null) !== (d.outputs?.[k] ?? null));
  const used = KINDS.map((k) => bits[k]).filter((b): b is number => b != null);
  const clash = used.length !== new Set(used).size;
  const io = status?.io;
  const r = test.data;

  return (
    <Stack>
      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("dio.title")}</Title>
            <Group gap="xs">
              {d.dio ? (
                <Badge color={d.connected ? "green" : "red"}>
                  {d.connected ? t("settings.sioConnected") : t("settings.sioDisconnected")}
                </Badge>
              ) : (
                <Badge color="gray">{t("dio.off")}</Badge>
              )}
              {d.dio_local && <Badge color="orange">{t("agc.setLocal")}</Badge>}
            </Group>
          </Group>
          <Text size="sm" c="dimmed">
            {t("dio.help")}
          </Text>
          {d.dio && !d.connected && d.last_error && (
            <Text size="sm" c="red">
              {d.last_error}
            </Text>
          )}
          <SegmentedControl
            w={260}
            value={use}
            onChange={(v) => setUse(v as "on" | "off")}
            data={[
              { value: "off", label: t("dio.useOff") },
              { value: "on", label: t("dio.useOn") },
            ]}
          />
          {use === "on" && (
            <SimpleGrid cols={{ base: 1, sm: 2 }} maw={520}>
              <TextInput
                label={t("settings.sioHost")}
                value={host}
                placeholder="192.168.0.100"
                error={host.trim() && !HOST.test(host.trim()) ? t("settings.sioBadHost") : undefined}
                onChange={(e) => {
                  setHost(e.currentTarget.value);
                  test.reset();
                }}
              />
              <NumberInput
                label={t("settings.sioPort")}
                value={port}
                min={1}
                max={65535}
                allowDecimal={false}
                onChange={(v) => {
                  setPort(Number(v) || 40001);
                  test.reset();
                }}
              />
            </SimpleGrid>
          )}
          <Text size="sm" c="dimmed">
            {t("dio.station", {
              value: d.station_dio ? `${d.station_host}:${d.station_port}` : t("dio.off"),
            })}
          </Text>
          <Group>
            {use === "on" && (
              <Button
                variant="default"
                leftSection={<IconPlugConnected size={16} />}
                disabled={!valid}
                loading={test.isPending}
                onClick={() => test.mutate()}
              >
                {t("settings.sioTest")}
              </Button>
            )}
            <Button
              leftSection={<IconDeviceFloppy size={16} />}
              disabled={!dioDirty || (use === "on" && !valid)}
              loading={saveDio.isPending}
              onClick={() =>
                saveDio.mutate(use === "on" ? { enabled: true, host: host.trim(), port } : { enabled: false })
              }
            >
              {t("dio.save")}
            </Button>
            <Button
              variant="default"
              leftSection={<IconRestore size={16} />}
              disabled={!d.dio_local && !d.address_local}
              onClick={() => saveDio.mutate({})}
            >
              {t("agc.setBack")}
            </Button>
            {saveDio.isSuccess && !dioDirty && <Text c="green">{t("settings.saved")}</Text>}
          </Group>
          {r && (
            <Alert color={r.ok ? "green" : "red"} variant="light" py={6}>
              {r.in_use
                ? r.ok
                  ? t("settings.sioInUseOk")
                  : t("settings.sioInUseFail", { error: r.error ?? "" })
                : r.ok
                  ? t("settings.sioTestOk", { bits: (r.inputs ?? []).join("") })
                  : t("settings.sioTestFail", { error: r.error ?? "" })}
            </Alert>
          )}
          {test.error && <Alert color="red">{errText(test.error)}</Alert>}
          {saveDio.error && <Alert color="red">{errText(saveDio.error)}</Alert>}
          {io && (
            <Stack gap={6}>
              <Text fw={600}>{t("io.inputs")}</Text>
              <IoBits bits={io.inputs} prefix="IN" />
              <Text fw={600}>{t("io.outputs")}</Text>
              <IoBits bits={io.outputs} prefix="OUT" />
              <Text size="xs" c="dimmed">
                {t("dio.inputsNote")}
              </Text>
            </Stack>
          )}
        </Stack>
      </Card>

      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("dio.outTitle")}</Title>
            {d.outputs_local && <Badge color="orange">{t("agc.setLocal")}</Badge>}
          </Group>
          <Text size="sm" c="dimmed">
            {t("dio.outHelp")}
          </Text>
          <SimpleGrid cols={{ base: 2, sm: 4 }} maw={720}>
            {KINDS.map((k) => (
              <NumberInput
                key={k}
                label={t(`dio.out_${k}`)}
                placeholder={t("dio.unused")}
                value={bits[k] ?? ""}
                min={0}
                max={d.output_count - 1}
                allowDecimal={false}
                onChange={(v) => setBits({ ...bits, [k]: v === "" ? null : Number(v) })}
              />
            ))}
          </SimpleGrid>
          {clash && (
            <Text size="sm" c="red">
              {t("dio.clash")}
            </Text>
          )}
          <Group>
            <Button
              leftSection={<IconDeviceFloppy size={16} />}
              disabled={!bitsDirty || clash}
              loading={saveBits.isPending}
              onClick={() => saveBits.mutate(bits)}
            >
              {t("agc.setSave")}
            </Button>
            <Button
              variant="default"
              leftSection={<IconRestore size={16} />}
              disabled={!d.outputs_local}
              onClick={() => saveBits.mutate(null)}
            >
              {t("agc.setBack")}
            </Button>
            {saveBits.isSuccess && !bitsDirty && <Text c="green">{t("settings.saved")}</Text>}
          </Group>
          {saveBits.error && <Alert color="red">{errText(saveBits.error)}</Alert>}
        </Stack>
      </Card>
    </Stack>
  );
}
