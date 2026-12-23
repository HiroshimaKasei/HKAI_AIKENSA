// Settings page: the SiO unit's address, PLC inspect-button timing, the 稼働時間 rule, the 検査 page result time and the central MySQL
// connection (stored on this PC only).
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  PasswordInput,
  SegmentedControl,
  SimpleGrid,
  Slider,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconDeviceFloppy, IconPlugConnected, IconRestore } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type DisplaySettings,
  type ImageSettings,
  type IoTiming,
  type MetricsSettings,
  type MySqlSettings,
} from "@/api/client";
import { useAgc } from "@/hooks/useAgc";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** 検査 page: how long a result stays on screen before the live view comes back (this PC's default), and how
 * thick the lines and boxes of the result image are. */
export function DisplayCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["displaySettings"], queryFn: api.displaySettings });
  const [hold, setHold] = useState<number>(3);
  const [line, setLine] = useState<number>(0.6);
  useEffect(() => {
    if (q.data) {
      setHold(q.data.result_hold_s);
      setLine(q.data.result_line_width);
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: (v: { hold: number; line: number } | null) =>
      v ? api.setDisplaySettings(v.hold, v.line) : api.setDisplaySettings(null, null),
    onSuccess: (d: DisplaySettings) => {
      qc.setQueryData(["displaySettings"], d);
      void qc.invalidateQueries({ queryKey: ["production"] });
      void qc.invalidateQueries({ queryKey: ["part-operator"] });
    },
  });
  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const dirty = hold !== d.result_hold_s || line !== d.result_line_width;
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("settings.displayTitle")}</Title>
          {d.local && <Badge color="orange">{t("settings.plcLocal")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t("settings.displayHelp")}
        </Text>
        <NumberInput
          maw={260}
          label={t("settings.displayHold")}
          value={hold}
          min={0}
          max={600}
          step={0.5}
          decimalScale={1}
          suffix={t("settings.seconds")}
          onChange={(v) => setHold(Math.max(0, Number(v) || 0))}
        />
        <Text size="sm" c="dimmed">
          {t("settings.displayStation", { s: d.station_result_hold_s })}
        </Text>
        <Stack gap={4} maw={520}>
          <Text size="sm" fw={500}>
            {t("settings.displayLine")}: ×{line.toFixed(1)}
          </Text>
          <Text size="xs" c="dimmed">
            {t("settings.displayLineHelp", { s: d.station_result_line_width })}
          </Text>
          <Slider
            mt={4}
            mb="lg"
            min={0.2}
            max={2}
            step={0.1}
            value={line}
            onChange={setLine}
            label={(v) => `×${v.toFixed(1)}`}
            marks={[0.2, 0.6, 1, 1.5, 2].map((v) => ({ value: v, label: `×${v}` }))}
          />
        </Stack>
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate({ hold, line })}
          >
            {t("settings.save")}
          </Button>
          <Button variant="default" leftSection={<IconRestore size={16} />} disabled={!d.local} onClick={() => save.mutate(null)}>
            {t("settings.plcReset")}
          </Button>
          {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
        </Group>
        {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      </Stack>
    </Card>
  );
}

const fmtSize = (b: number) =>
  b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} kB`;

/** Inspection images (raw + result per inspection): how many days they are kept on this PC, and the space they
 *  use. Older days are deleted by the server (at start, every few hours and right after saving); the results
 *  DB keeps its rows. */
export function ImageRetentionCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["imageSettings"], queryFn: api.imageSettings });
  const [days, setDays] = useState<number>(30);
  useEffect(() => {
    if (q.data) setDays(q.data.keep_images_days);
  }, [q.data]);
  const save = useMutation({
    mutationFn: (v: number | null) => api.setImageSettings(v),
    onSuccess: (d: ImageSettings) => {
      qc.setQueryData(["imageSettings"], d);
      // the cleanup runs in the background: show the new usage a little later
      window.setTimeout(() => void qc.invalidateQueries({ queryKey: ["imageSettings"] }), 3000);
    },
  });
  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const dirty = days !== d.keep_images_days;
  const u = d.usage;
  const last = d.last_cleanup;
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("settings.storageTitle")}</Title>
          {d.local && <Badge color="orange">{t("settings.plcLocal")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t("settings.storageHelp")}
        </Text>
        <Group align="flex-end">
          <NumberInput
            maw={260}
            label={t("settings.storageDays")}
            description={t("settings.storageForever")}
            value={days}
            min={0}
            max={3650}
            step={1}
            allowDecimal={false}
            suffix={t("settings.storageDaysSuffix")}
            onChange={(v) => setDays(Math.max(0, Math.round(Number(v) || 0)))}
          />
          {days === 0 && <Badge color="gray">{t("settings.storageKeepForever")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {d.station_keep_images_days
            ? t("settings.storageStation", { n: d.station_keep_images_days })
            : t("settings.storageStationForever")}
        </Text>
        <Stack gap={2}>
          <Text size="sm">
            {u.files
              ? t("settings.storageUsage", { files: u.files.toLocaleString(), size: fmtSize(u.bytes) })
              : t("settings.storageNone")}
            {u.oldest_day && u.newest_day && ` (${t("settings.storageRange", { from: u.oldest_day, to: u.newest_day })})`}
          </Text>
          <Text size="xs" c="dimmed" ff="monospace">
            {t("settings.storageFolder", { dir: d.images_dir })}
          </Text>
          <Text size="xs" c="dimmed">
            {!last
              ? t("settings.storageLastNotYet")
              : last.deleted_files
                ? t("settings.storageLast", {
                    ts: last.ts.replace("T", " "),
                    files: last.deleted_files,
                    size: fmtSize(last.freed_bytes),
                  })
                : t("settings.storageLastNothing", { ts: last.ts.replace("T", " ") })}
          </Text>
        </Stack>
        {dirty && days > 0 && (
          <Alert color="orange" variant="light" py="xs">
            {t("settings.storageWarn", { n: days })}
          </Alert>
        )}
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate(days)}
          >
            {t("settings.save")}
          </Button>
          <Button variant="default" leftSection={<IconRestore size={16} />} disabled={!d.local} onClick={() => save.mutate(null)}>
            {t("settings.plcReset")}
          </Button>
          {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
        </Group>
        {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      </Stack>
    </Card>
  );
}

/** 稼働時間: how long a pause between two inspections may last before the line counts as stopped. */
export function MetricsCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["metricsSettings"], queryFn: api.metricsSettings });
  const [gap, setGap] = useState<number>(10);
  useEffect(() => {
    if (q.data) setGap(q.data.idle_gap_min);
  }, [q.data]);
  const save = useMutation({
    mutationFn: (v: number | null) => api.setMetricsSettings(v),
    onSuccess: (d: MetricsSettings) => {
      qc.setQueryData(["metricsSettings"], d);
      void qc.invalidateQueries({ queryKey: ["production", "summary"] });
    },
  });
  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const dirty = gap !== d.idle_gap_min;
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("settings.metricsTitle")}</Title>
          {d.local && <Badge color="orange">{t("settings.plcLocal")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t("settings.metricsHelp")}
        </Text>
        <NumberInput
          maw={260}
          label={t("settings.metricsGap")}
          value={gap}
          min={1}
          max={240}
          step={1}
          suffix={t("settings.minutes")}
          onChange={(v) => setGap(Number(v) || 1)}
        />
        <Text size="sm" c="dimmed">
          {t("settings.metricsStation", { min: d.station_idle_gap_min })}
        </Text>
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate(gap)}
          >
            {t("settings.save")}
          </Button>
          <Button variant="default" leftSection={<IconRestore size={16} />} disabled={!d.local} onClick={() => save.mutate(null)}>
            {t("settings.plcReset")}
          </Button>
          {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
        </Group>
        {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      </Stack>
    </Card>
  );
}

export function PlcTimingCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ioTiming"], queryFn: api.ioTiming });
  const [poll, setPoll] = useState<number>(50);
  const [deb, setDeb] = useState<number>(40);
  useEffect(() => {
    if (q.data) {
      setPoll(q.data.poll_interval_ms);
      setDeb(q.data.debounce_ms);
    }
  }, [q.data?.poll_interval_ms, q.data?.debounce_ms]);
  const save = useMutation({
    mutationFn: (body: { poll_interval_ms?: number | null; debounce_ms?: number | null }) => api.setIoTiming(body),
    onSuccess: (d: IoTiming) => {
      qc.setQueryData(["ioTiming"], d);
      void qc.invalidateQueries({ queryKey: ["status"] });
    },
  });
  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const dirty = poll !== d.poll_interval_ms || deb !== d.debounce_ms;
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("settings.plcTitle")}</Title>
          <Group gap="xs">
            <Badge variant="light">{t("settings.plcInput", { bit: d.trigger_input })}</Badge>
            {d.local && <Badge color="orange">{t("settings.plcLocal")}</Badge>}
          </Group>
        </Group>
        <Text size="sm" c="dimmed">
          {t("settings.plcHelp")}
        </Text>
        <SimpleGrid cols={{ base: 1, sm: 2 }} maw={520}>
          <NumberInput
            label={t("settings.plcPoll")}
            value={poll}
            min={5}
            max={1000}
            step={5}
            onChange={(v) => setPoll(Number(v) || 5)}
          />
          <NumberInput
            label={t("settings.plcDebounce")}
            value={deb}
            min={0}
            max={2000}
            step={10}
            onChange={(v) => setDeb(Number(v) || 0)}
          />
        </SimpleGrid>
        <Text fw={700}>{t("settings.plcMinPress", { ms: poll + deb })}</Text>
        <Text size="sm" c="dimmed">
          {t("settings.plcStation", { poll: d.station_poll_interval_ms, debounce: d.station_debounce_ms })}
        </Text>
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate({ poll_interval_ms: poll, debounce_ms: deb })}
          >
            {t("settings.save")}
          </Button>
          <Button
            variant="default"
            leftSection={<IconRestore size={16} />}
            disabled={!d.local}
            onClick={() => save.mutate({})}
          >
            {t("settings.plcReset")}
          </Button>
          {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
        </Group>
        {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      </Stack>
    </Card>
  );
}

/** 設定 → PLC入力: where the SiO I/O unit is (IP address / port) on this PC; 接続テスト reads its inputs once. */
export function SioAddressCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ioTiming"], queryFn: api.ioTiming, refetchInterval: 3000 });
  const [host, setHost] = useState("");
  const [port, setPort] = useState<number>(40001);
  useEffect(() => {
    if (q.data?.host != null) setHost(q.data.host);
    if (q.data?.port != null) setPort(q.data.port);
  }, [q.data?.host, q.data?.port]);
  const test = useMutation({ mutationFn: () => api.testIoAddress({ host: host.trim(), port }) });
  const save = useMutation({
    mutationFn: (body: { host?: string | null; port?: number | null }) => api.setIoAddress(body),
    onSuccess: (d: IoTiming) => {
      qc.setQueryData(["ioTiming"], d);
      test.reset();
      void qc.invalidateQueries({ queryKey: ["status"] });
    },
  });
  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  if (d.driver !== "sio") return null;
  const valid = /^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$/.test(host.trim()) && port >= 1 && port <= 65535;
  const dirty = host.trim() !== d.host || port !== d.port;
  const r = test.data;
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("settings.sioTitle")}</Title>
          <Group gap="xs">
            <Badge color={d.connected ? "green" : "red"}>
              {d.connected ? t("settings.sioConnected") : t("settings.sioDisconnected")}
            </Badge>
            {d.address_local && <Badge color="orange">{t("settings.plcLocal")}</Badge>}
          </Group>
        </Group>
        <Text size="sm" c="dimmed">
          {t("settings.sioHelp")}
        </Text>
        {!d.connected && d.last_error && (
          <Text size="sm" c="red">
            {d.last_error}
          </Text>
        )}
        <SimpleGrid cols={{ base: 1, sm: 2 }} maw={520}>
          <TextInput
            label={t("settings.sioHost")}
            value={host}
            placeholder="192.168.0.100"
            error={host.trim() && !valid ? t("settings.sioBadHost") : undefined}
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
        <Text size="sm" c="dimmed">
          {t("settings.sioStation", { host: d.station_host ?? "—", port: d.station_port ?? "—" })}
        </Text>
        <Group>
          <Button
            variant="default"
            leftSection={<IconPlugConnected size={16} />}
            disabled={!valid}
            loading={test.isPending}
            onClick={() => test.mutate()}
          >
            {t("settings.sioTest")}
          </Button>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty || !valid}
            loading={save.isPending}
            onClick={() => save.mutate({ host: host.trim(), port })}
          >
            {t("settings.sioSave")}
          </Button>
          <Button
            variant="default"
            leftSection={<IconRestore size={16} />}
            disabled={!d.address_local}
            onClick={() => save.mutate({})}
          >
            {t("settings.plcReset")}
          </Button>
          {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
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
        {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      </Stack>
    </Card>
  );
}

type EnabledChoice = "station" | "on" | "off";

export function MySqlSettingsCard() {
  const { t } = useTranslation();
  const agc = useAgc();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["mysqlSettings"], queryFn: api.mysqlSettings, refetchInterval: 5000 });
  const [host, setHost] = useState("");
  const [port, setPort] = useState<number>(3306);
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [enabled, setEnabled] = useState<EnabledChoice>("station");
  const [machine, setMachine] = useState<number | "">("");
  const loadedKey = q.data
    ? JSON.stringify([q.data.host, q.data.port, q.data.user, q.data.enabled_override, q.data.machine_no])
    : "";
  useEffect(() => {
    if (!q.data) return;
    setHost(q.data.host ?? "");
    setPort(q.data.port);
    setUser(q.data.user ?? "");
    setEnabled(q.data.enabled_override === null ? "station" : q.data.enabled_override ? "on" : "off");
    setMachine(q.data.machine_no ?? "");
  }, [loadedKey]);

  const onSaved = (d: MySqlSettings) => {
    qc.setQueryData(["mysqlSettings"], d);
    void qc.invalidateQueries({ queryKey: ["production"] });
    setPassword("");
  };
  const save = useMutation({
    mutationFn: () =>
      api.setMysqlSettings({
        enabled: enabled === "station" ? null : enabled === "on",
        host,
        port,
        user,
        machine_no: machine === "" ? null : machine,
        ...(password ? { password } : {}),
      }),
    onSuccess: onSaved,
  });
  const clearPw = useMutation({ mutationFn: () => api.setMysqlSettings({ password: "" }), onSuccess: onSaved });
  const check = useMutation({
    mutationFn: () => api.checkMysql({ host: host || null, port, user: user || null, password: password || null }),
  });

  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const src = (k: string) => t(`settings.mysqlSource.${(d.sources[k] ?? "none") as "settings" | "env" | "none"}`);
  const dirty =
    host !== (d.host ?? "") ||
    port !== d.port ||
    user !== (d.user ?? "") ||
    password !== "" ||
    machine !== (d.machine_no ?? "") ||
    enabled !== (d.enabled_override === null ? "station" : d.enabled_override ? "on" : "off");
  const st = d.status;
  const stColor = st.state === "ok" ? (st.pending ? "yellow" : "green") : st.state === "disabled" ? "gray" : st.state === "offline" ? "orange" : "red";
  const r = check.data;
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("settings.mysqlTitle")}</Title>
          <Badge color={stColor} variant="light" size="lg" title={st.last_error ?? undefined}>
            {t("settings.mysqlState")}: {t(`prod.mysql.${st.state}`)}
            {st.pending > 0 ? ` · ${t("prod.mysqlPending", { n: st.pending })}` : ""}
          </Badge>
        </Group>
        {/* rows are sent every 5 s: one waiting right after a result is normal; an old one is stuck */}
        {st.pending > 0 && st.oldest && (
          <Text size="sm" c="dimmed">
            {t("settings.mysqlPendingSince", { time: new Date(st.oldest).toLocaleString() })}
            {st.last_error ? ` — ${st.last_error}` : ""}
          </Text>
        )}
        <Text size="sm" c="dimmed">
          {t("settings.mysqlHelp", { db: d.database, table: d.table })}
        </Text>
        {d.part_name_override && (
          <Alert color="blue" variant="light">
            {t("settings.mysqlOverride", { name: d.part_name_override })}
          </Alert>
        )}
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t("settings.mysqlEnabled")}
          </Text>
          <SegmentedControl
            w="fit-content"
            value={enabled}
            onChange={(v) => setEnabled(v as EnabledChoice)}
            data={[
              { value: "station", label: t("settings.mysqlFollowStation", { v: d.station_enabled ? "ON" : "OFF" }) },
              { value: "on", label: "ON" },
              { value: "off", label: "OFF" },
            ]}
          />
        </Stack>
        <SimpleGrid cols={{ base: 1, md: 2 }} maw={760}>
          <TextInput
            label={t("settings.mysqlHost")}
            description={src("host")}
            value={host}
            onChange={(e) => setHost(e.currentTarget.value)}
            autoComplete="off"
          />
          <NumberInput
            label={t("settings.mysqlPort")}
            description={src("port")}
            value={port}
            min={1}
            max={65535}
            onChange={(v) => setPort(Number(v) || 3306)}
          />
          <TextInput
            label={t("settings.mysqlUser")}
            description={src("user")}
            value={user}
            onChange={(e) => setUser(e.currentTarget.value)}
            autoComplete="off"
          />
          <PasswordInput
            label={t("settings.mysqlPassword")}
            description={`${src("password")} · ${d.password_set ? t("settings.mysqlPasswordSet") : t("settings.mysqlPasswordNone")}`}
            value={password}
            onChange={(e) => setPassword(e.currentTarget.value)}
            autoComplete="new-password"
          />
          <NumberInput
            display={agc ? "none" : undefined} // the AGC table has no machine number
            label={t("settings.mysqlMachine")}
            description={t("settings.mysqlMachineHelp")}
            value={machine}
            min={0}
            max={9999}
            allowDecimal={false}
            placeholder="—"
            onChange={(v) => setMachine(v === "" ? "" : Number(v))}
          />
        </SimpleGrid>
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            {t("settings.save")}
          </Button>
          <Button
            variant="default"
            leftSection={<IconPlugConnected size={16} />}
            loading={check.isPending}
            onClick={() => check.mutate()}
          >
            {t("settings.mysqlTest")}
          </Button>
          {d.sources.password === "settings" && (
            <Button variant="subtle" color="red" loading={clearPw.isPending} onClick={() => clearPw.mutate()}>
              {t("settings.mysqlClearPassword")}
            </Button>
          )}
        </Group>
        {(save.error || clearPw.error || check.error) && (
          <Alert color="red">{errText(save.error ?? clearPw.error ?? check.error)}</Alert>
        )}
        {r && (
          <Alert color={r.ok ? "green" : "red"} variant="light">
            <Stack gap={2}>
              <Text>
                {r.ok
                  ? t("settings.mysqlTestOk", { server: r.server, table: `${d.database}.${d.table}`, rows: r.row_count })
                  : t("settings.mysqlTestFail", { error: r.error })}
              </Text>
              {r.table_exists && !agc && (
                <Text size="sm">
                  {r.missing_added_columns.length
                    ? t("settings.mysqlNoMachineColumn")
                    : t("settings.mysqlMachineColumn")}
                </Text>
              )}
              {d.part_name_override && r.override_rows !== null && (
                <Text size="sm">{t("settings.mysqlOverrideRows", { name: d.part_name_override, n: r.override_rows })}</Text>
              )}
            </Stack>
          </Alert>
        )}
        {st.last_error && st.state !== "ok" && (
          <Text size="sm" c="red">
            {st.last_error}
          </Text>
        )}
      </Stack>
    </Card>
  );
}
