// 設定 → AGC (branch agc): every AGC value of this PC: the Modbus TCP server the PLC connects to, the cameras,
// the cycle (instruction 5, pause before the results) and the MySQL database / table of the AGC results.
// Login and on / off of MySQL stay on 設定 → MySQL (the same login drives the AGC sender).
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconDatabaseCog, IconDeviceFloppy, IconRestore } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type AgcSettings, type AgcSettingsIn } from "@/api/client";

type Values = AgcSettings["values"];

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

const HOST = /^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$/;

export function AgcSettingsCards() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["agcSettings"],
    queryFn: api.agcSettings,
    refetchInterval: 3000,
  });
  const [v, setV] = useState<Values | null>(null);
  const d = q.data;
  useEffect(() => {
    if (d) setV(d.values);
  }, [d?.values]);
  const save = useMutation({
    mutationFn: (body: AgcSettingsIn) => api.setAgcSettings(body),
    onSuccess: (out) => {
      qc.setQueryData(["agcSettings"], out);
      setV(out.values);
      void qc.invalidateQueries({ queryKey: ["status"] });
      void qc.invalidateQueries({ queryKey: ["agcStatus"] });
    },
  });
  const prepare = useMutation({
    mutationFn: api.agcMysqlPrepare,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["agcSettings"] }),
  });
  if (!d || !v)
    return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;

  const changed = (keys: (keyof Values)[]) =>
    keys.some((k) => v[k] !== d.values[k]);
  const local = (keys: (keyof Values)[]) =>
    keys.some((k) => d.local.includes(k));
  /** The changed fields of a card; tape_camera null is sent as "" (= no tape camera on this PC). */
  const body = (keys: (keyof Values)[]): AgcSettingsIn => {
    const out: Record<string, unknown> = {};
    for (const k of keys)
      if (v[k] !== d.values[k])
        out[k] = k === "tape_camera" && v[k] === null ? "" : v[k];
    return out as AgcSettingsIn;
  };
  const back = (keys: (keyof Values)[]): AgcSettingsIn =>
    Object.fromEntries(
      keys.filter((k) => d.local.includes(k)).map((k) => [k, null]),
    ) as AgcSettingsIn;
  const station = (k: keyof Values) => {
    const x = d.station[k];
    return x === null
      ? t("agc.setNone")
      : typeof x === "boolean"
        ? x
          ? "ON"
          : "OFF"
        : String(x);
  };

  // plain render helpers (not components: a component made inside render is a new one on every refresh)
  const buttons = (keys: (keyof Values)[], valid = true) => {
    const dirty = changed(keys);
    return (
      <Group>
        <Button
          leftSection={<IconDeviceFloppy size={16} />}
          disabled={!dirty || !valid}
          loading={save.isPending}
          onClick={() => save.mutate(body(keys))}
        >
          {t("agc.setSave")}
        </Button>
        <Button
          variant="default"
          leftSection={<IconRestore size={16} />}
          disabled={!local(keys)}
          onClick={() => save.mutate(back(keys))}
        >
          {t("agc.setBack")}
        </Button>
        {save.isSuccess && !dirty && (
          <Text c="green">{t("settings.saved")}</Text>
        )}
      </Group>
    );
  };
  const localBadge = (keys: (keyof Values)[]) =>
    local(keys) ? <Badge color="orange">{t("agc.setLocal")}</Badge> : null;

  const hostOk = HOST.test(v.plc_host.trim());
  const cams = d.cameras.map((c) => ({
    value: c.id,
    label: `${c.id} (${c.driver})`,
  }));
  const srv = d.server;
  const plcKeys: (keyof Values)[] = ["plc_host", "plc_port"];
  const camKeys: (keyof Values)[] = ["camera", "tape_camera"];
  const cycleKeys: (keyof Values)[] = ["allow_shutdown", "pause_ms", "no_part_wait_ms"];
  const dbKeys: (keyof Values)[] = ["mysql_database", "mysql_table"];

  return (
    <Stack>
      {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("agc.setPlcTitle")}</Title>
            <Group gap="xs">
              <Badge color={srv.listening ? "green" : "red"}>
                {srv.listening
                  ? t("agc.setListening")
                  : t("agc.setNotListening")}
              </Badge>
              <Badge color={srv.connected ? "green" : "gray"}>
                {t("agc.setClients", { n: srv.clients })}
              </Badge>
              {localBadge(plcKeys)}
            </Group>
          </Group>
          <Text size="sm" c="dimmed">
            {t("agc.setPlcHelp")}
          </Text>
          {srv.error && (
            <Text size="sm" c="red">
              {srv.error}
            </Text>
          )}
          <SimpleGrid cols={{ base: 1, sm: 2 }} maw={520}>
            <TextInput
              label={t("agc.setHost")}
              description={t("agc.setHostHelp")}
              value={v.plc_host}
              error={!hostOk ? t("settings.sioBadHost") : undefined}
              onChange={(e) => setV({ ...v, plc_host: e.currentTarget.value })}
            />
            <NumberInput
              label={t("agc.setPort")}
              description={t("agc.setPortHelp")}
              value={v.plc_port}
              min={1}
              max={65535}
              allowDecimal={false}
              onChange={(x) => setV({ ...v, plc_port: Number(x) || 502 })}
            />
          </SimpleGrid>
          <Text size="sm" c="dimmed">
            {t("agc.setStation", {
              value: `${station("plc_host")}:${station("plc_port")}`,
            })}
          </Text>
          {buttons(plcKeys, hostOk)}
        </Stack>
      </Card>

      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("agc.setCamTitle")}</Title>
            {localBadge(camKeys)}
          </Group>
          <Text size="sm" c="dimmed">
            {t("agc.setCamHelp")}
          </Text>
          <SimpleGrid cols={{ base: 1, sm: 2 }} maw={520}>
            <Select
              label={t("agc.setCamera")}
              data={cams}
              value={v.camera}
              allowDeselect={false}
              onChange={(x) => x && setV({ ...v, camera: x })}
            />
            <Select
              label={t("agc.setTapeCamera")}
              data={[{ value: "", label: t("agc.setNone") }, ...cams]}
              value={v.tape_camera ?? ""}
              allowDeselect={false}
              onChange={(x) => setV({ ...v, tape_camera: x ? x : null })}
            />
          </SimpleGrid>
          {v.camera === v.tape_camera && (
            <Text size="sm" c="red">
              {t("agc.setSameCamera")}
            </Text>
          )}
          <Text size="sm" c="dimmed">
            {t("agc.setStation", {
              value: `${station("camera")} / ${station("tape_camera")}`,
            })}
          </Text>
          {buttons(camKeys, v.camera !== v.tape_camera)}
        </Stack>
      </Card>

      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("agc.setCycleTitle")}</Title>
            {localBadge(cycleKeys)}
          </Group>
          <Switch
            label={t("agc.setShutdown")}
            description={t("agc.setShutdownHelp")}
            checked={v.allow_shutdown}
            onChange={(e) =>
              setV({ ...v, allow_shutdown: e.currentTarget.checked })
            }
          />
          <NumberInput
            maw={260}
            label={t("agc.setPause")}
            description={t("agc.setPauseHelp")}
            value={v.pause_ms}
            min={0}
            max={2000}
            step={10}
            allowDecimal={false}
            onChange={(x) => setV({ ...v, pause_ms: Number(x) || 0 })}
          />
          <NumberInput
            maw={260}
            label={t("agc.setNoPartWait")}
            description={t("agc.setNoPartWaitHelp")}
            value={v.no_part_wait_ms}
            min={0}
            max={30000}
            step={500}
            allowDecimal={false}
            onChange={(x) => setV({ ...v, no_part_wait_ms: Number(x) || 0 })}
          />
          <Text size="sm" c="dimmed">
            {t("agc.setStation", {
              value: `${station("allow_shutdown")}, ${station("pause_ms")} ms, ${station("no_part_wait_ms")} ms`,
            })}
          </Text>
          {buttons(cycleKeys)}
        </Stack>
      </Card>

      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("agc.setDbTitle")}</Title>
            <Group gap="xs">
              <Badge
                color={
                  d.mysql.state === "ok"
                    ? "green"
                    : d.mysql.state === "disabled"
                      ? "gray"
                      : "orange"
                }
              >
                MySQL: {t(`prod.mysql.${d.mysql.state}`)}
              </Badge>
              <Badge color={d.mysql.pending ? "orange" : "gray"}>
                {t("agc.setPending", { n: d.mysql.pending })}
              </Badge>
              {localBadge(dbKeys)}
            </Group>
          </Group>
          <Text size="sm" c="dimmed">
            {t("agc.setDbHelp")}
          </Text>
          {d.mysql.last_error && (
            <Text size="sm" c="red">
              {d.mysql.last_error}
            </Text>
          )}
          <SimpleGrid cols={{ base: 1, sm: 2 }} maw={520}>
            <TextInput
              label={t("agc.setDatabase")}
              value={v.mysql_database}
              onChange={(e) =>
                setV({ ...v, mysql_database: e.currentTarget.value })
              }
            />
            <TextInput
              label={t("agc.setTable")}
              value={v.mysql_table}
              onChange={(e) =>
                setV({ ...v, mysql_table: e.currentTarget.value })
              }
            />
          </SimpleGrid>
          <Text size="sm" c="dimmed">
            {t("agc.setStation", {
              value: `${station("mysql_database")}.${station("mysql_table")}`,
            })}
          </Text>
          {buttons(dbKeys, !!v.mysql_database.trim() && !!v.mysql_table.trim())}
          <Group>
            <Button
              variant="default"
              leftSection={<IconDatabaseCog size={16} />}
              loading={prepare.isPending}
              disabled={changed(dbKeys)}
              onClick={() =>
                window.confirm(
                  t("agc.setPrepareConfirm", { table: `${d.values.mysql_database}.${d.values.mysql_table}` }),
                ) && prepare.mutate()
              }
            >
              {t("agc.setPrepare")}
            </Button>
            <Text size="sm" c="dimmed" maw={520}>
              {t("agc.setPrepareHelp")}
            </Text>
          </Group>
          {prepare.data && (
            <Alert color={prepare.data.ok ? "green" : "red"}>
              {prepare.data.ok
                ? prepare.data.done.length
                  ? prepare.data.done.join(" · ")
                  : t("agc.setPrepareNothing")
                : prepare.data.error}
            </Alert>
          )}
          {prepare.error && <Alert color="red">{errText(prepare.error)}</Alert>}
        </Stack>
      </Card>
    </Stack>
  );
}
