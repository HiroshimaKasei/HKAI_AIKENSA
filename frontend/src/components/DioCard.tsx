// 設定 → PLC入力: how this PC talks to the PLC (SiO unit, Modbus TCP, SLMP) and what every input does and every output
// tells (backend domain/dio.py). Saved on this PC; the connection is made again at once. 接続テスト only reads.
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconDeviceFloppy, IconPlugConnected, IconPlus, IconRestore, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type DioFunctions, type DioInput, type DioIo, type DioOutput, type DioSettings } from "@/api/client";
import { PartSelect } from "@/components/PartSelect";
import { useStatus } from "@/hooks/useStatus";
import { uiLang } from "@/i18n";
import { layoutOptions, useLayouts } from "@/layouts";
import { partOptions } from "@/partLabel";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const HOST = /^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$/;
const DEVICE = /^([MLD][0-9]{1,6}|[BW][0-9A-F]{1,5})$/;
const HOLD_MIN = 500;

type Driver = DioIo["driver"];
const DRIVERS: Driver[] = ["sio", "modbus", "slmp", "sim"];
const INPUTS: DioInput["function"][] = [
  "inspect", "inspect_enable", "result_ack", "ok_plus", "ok_minus", "ng_plus", "ng_minus", "ng_to_ok", "ok_to_ng",
  "lot_reset", "prompt_confirm", "part_select", "part_bit", "part_set", "part_next", "part_prev", "position_present", "capture",
]; // prettier-ignore
const OUTPUTS: DioOutput["function"][] = [
  "ready", "busy", "done", "ok", "ng", "recheck", "error", "prompt", "refused", "part_bit",
  "position_signal", "position_ok", "position_ng", "position_wait", "heartbeat", "fault",
]; // prettier-ignore
const POSITION_OUTPUTS = new Set<string>(["position_signal", "position_ok", "position_ng", "position_wait"]);
// counts belong to a part: with an inspection layout of several parts the input has to say which one
const COUNTS = new Set<string>(["ok_plus", "ok_minus", "ng_plus", "ng_minus", "ng_to_ok", "ok_to_ng", "lot_reset"]);
const MAX_POSITIONS = 16;
const PULSE = new Set<string>(["ok", "ng", "recheck", "done", "error", "refused"]);

/** The connection part of a protocol; what the protocols share (host) is taken over from ``old``. */
function fresh(driver: Driver, old: DioIo): DioIo {
  const host = "host" in old ? old.host : "";
  switch (driver) {
    case "sio":
      return { driver, host, port: 40001 } as DioIo;
    case "modbus":
      return {
        driver, host, port: 502, unit_id: 1,
        input_range: { area: "discrete_input", address: 0, count: 16 }, output_range: null,
      } as DioIo; // prettier-ignore
    case "slmp":
      return {
        driver, host, port: 5000, network_no: 0, station_no: 255,
        input_range: { start: "M100", count: 16 }, output_range: null,
      } as DioIo; // prettier-ignore
    default:
      return { driver: "sim" } as DioIo;
  }
}

const counts = (io: DioIo): [number, number] => {
  if (io.driver === "modbus" || io.driver === "slmp") return [io.input_range?.count ?? 16, io.output_range?.count ?? 0];
  if (io.driver === "sim") return [io.input_count ?? 16, io.output_count ?? 16];
  return [16, 16];
};

/** Lowest number without a row, else the last one (the row is then marked). */
const freeBit = (rows: { bit: number }[], n: number) => {
  for (let i = 0; i < n; i++) if (!rows.some((r) => r.bit === i)) return i;
  return Math.max(0, n - 1);
};
const twice = (values: (number | null | undefined)[]) => values.some((v, i) => v != null && values.indexOf(v) !== i);

export function DioCard() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const layouts = useLayouts();
  const q = useQuery({ queryKey: ["dio"], queryFn: api.dio });
  const { data: status } = useStatus();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts, staleTime: 30_000 });
  const [io, setIo] = useState<DioIo | null>(null);
  const [fn, setFn] = useState<DioFunctions | null>(null);
  const [confirm, setConfirm] = useState(false);
  const saved = q.data ? JSON.stringify([q.data.io, q.data.functions]) : "";
  const revert = () => {
    if (!saved) return;
    const [a, b] = JSON.parse(saved) as [DioIo, DioFunctions];
    setIo(a);
    setFn(b);
  };
  useEffect(revert, [saved]); // eslint-disable-line react-hooks/exhaustive-deps
  const body = () => ({ ...io!, functions: fn! }) as DioIo;
  const test = useMutation({ mutationFn: () => api.testDio({ ...io!, functions: null } as DioIo) });
  const save = useMutation({
    mutationFn: (reset: boolean) => api.setDio(reset ? null : body()),
    onSuccess: (d: DioSettings) => {
      qc.setQueryData(["dio"], d);
      test.reset();
      setConfirm(false);
      void qc.invalidateQueries({ queryKey: ["status"] });
      void qc.invalidateQueries({ queryKey: ["ioTiming"] });
    },
  });
  const d = q.data;
  if (!d || !io || !fn) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;

  const dirty = JSON.stringify([io, fn]) !== saved;
  const connDirty = JSON.stringify(io) !== JSON.stringify(d.io);
  const connected = status?.io?.connected ?? d.connected;
  const lastError = status?.io?.last_error ?? d.last_error;
  const [nIn, nOut] = counts(io);
  const change = (v: Record<string, unknown>) => {
    setIo({ ...io, ...v } as DioIo);
    test.reset();
  };
  const setInput = (i: number, v: Partial<DioInput>) =>
    setFn({ ...fn, inputs: fn.inputs.map((r, k) => (k === i ? { ...r, ...v } : r)) });
  const setOutput = (i: number, v: Partial<DioOutput>) =>
    setFn({ ...fn, outputs: fn.outputs.map((r, k) => (k === i ? { ...r, ...v } : r)) });
  const onlyParts = partOptions((parts.data ?? []).filter((p) => p.valid));
  // what can be selected: a part, or an inspection layout (several parts with one press)
  const partData = [...layoutOptions(layouts.data?.layouts, t, uiLang(i18n.language)), ...onlyParts];
  const freePosition = (rows: { function: string; position?: number | null }[], f: string) => {
    const used = rows.filter((r) => r.function === f).map((r) => r.position);
    return Array.from({ length: MAX_POSITIONS }, (_, i) => i + 1).find((n) => !used.includes(n)) ?? 1;
  };
  const positionNo = (value: number | null | undefined, onChange: (v: number) => void) => (
    <Select
      w={150}
      allowDeselect={false}
      data={Array.from({ length: MAX_POSITIONS }, (_, i) => ({ value: String(i + 1), label: t("dio.position", { n: i + 1 }) }))}
      value={String(value ?? 1)}
      onChange={(v) => onChange(Number(v))}
    />
  );
  const has = (f: string) => fn.inputs.some((r) => r.function === f);
  const usesCodes = has("part_set") || has("part_bit") || has("part_next") || has("part_prev") ||
    fn.outputs.some((r) => r.function === "part_bit"); // prettier-ignore

  // what the server would refuse, in words
  const problems: string[] = [];
  const hostOk = !("host" in io) || HOST.test(io.host.trim());
  if (!hostOk) problems.push(t("settings.sioBadHost"));
  if (io.driver === "slmp" && ![io.input_range.start, io.output_range?.start].every((s) => s == null || DEVICE.test(s)))
    problems.push(t("dio.bad.device"));
  const connOk = problems.length === 0;
  if (twice(fn.inputs.map((r) => r.bit))) problems.push(t("dio.bad.inTwice"));
  if (twice(fn.outputs.map((r) => r.bit))) problems.push(t("dio.bad.outTwice"));
  if (fn.inputs.some((r) => r.bit >= nIn)) problems.push(t("dio.bad.inRange", { n: nIn - 1 }));
  if (fn.outputs.some((r) => r.bit >= nOut))
    problems.push(nOut ? t("dio.bad.outRange", { n: nOut - 1 }) : t("dio.bad.noOutputs"));
  if (fn.inputs.some((r) => r.function === "part_select" && !r.part)) problems.push(t("dio.bad.part"));
  if (fn.inputs.some((r) => r.function === "lot_reset" && (r.hold_ms ?? 0) < HOLD_MIN))
    problems.push(t("dio.bad.hold", { ms: HOLD_MIN }));
  if (has("part_bit") !== has("part_set")) problems.push(t("dio.bad.codeInputs"));
  const bitsOf = (rows: { function: string; index?: number | null }[]) =>
    rows.filter((r) => r.function === "part_bit").map((r) => r.index);
  if (twice(bitsOf(fn.inputs)) || twice(bitsOf(fn.outputs))) problems.push(t("dio.bad.codeBitTwice"));
  if ((has("part_set") || has("part_next") || has("part_prev")) && fn.part_codes.length === 0)
    problems.push(t("dio.bad.codes"));
  if (twice(fn.part_codes.map((c) => c.code))) problems.push(t("dio.bad.codeTwice"));
  if (fn.part_codes.some((c) => !c.part)) problems.push(t("dio.bad.codePart"));
  if (twice(fn.inputs.filter((r) => r.function === "position_present").map((r) => r.position)))
    problems.push(t("dio.bad.positionTwice"));
  const most = bitsOf(fn.inputs).reduce<number>((s, i) => s | (1 << (i ?? 0)), 0);
  if (has("part_set") && fn.part_codes.some((c) => (c.code & ~most) !== 0)) problems.push(t("dio.bad.codeBits"));

  const lamp = (bits: boolean[] | undefined, bit: number) => (
    <Badge color={!connDirty && connected && bits?.[bit] ? "green" : "gray"} variant={!connDirty && bits?.[bit] ? "filled" : "outline"}>
      {!connDirty && bits?.[bit] ? "ON" : "OFF"}
    </Badge>
  );
  const bitInput = (value: number, max: number, onChange: (v: number) => void) => (
    <NumberInput value={value} min={0} max={Math.max(0, max - 1)} allowDecimal={false} w={80} onChange={(v) => onChange(Number(v) || 0)} />
  );
  const codeBit = (value: number | null | undefined, onChange: (v: number) => void) => (
    <Select
      w={150}
      allowDeselect={false}
      data={Array.from({ length: 10 }, (_, i) => ({ value: String(i), label: t("dio.codeValue", { v: 1 << i }) }))}
      value={String(value ?? 0)}
      onChange={(v) => onChange(Number(v))}
    />
  );
  const remove = (onClick: () => void) => (
    <ActionIcon variant="subtle" color="red" aria-label={t("dio.remove")} title={t("dio.remove")} onClick={onClick}>
      <IconTrash size={16} />
    </ActionIcon>
  );
  const table = (head: string[], rows: ReactNode) => (
    <Table.ScrollContainer minWidth={640}>
      <Table verticalSpacing={6}>
        <Table.Thead>
          <Table.Tr>
            {head.map((h, i) => (
              <Table.Th key={i}>{h}</Table.Th>
            ))}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>{rows}</Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
  const num = (label: string, value: number, min: number, max: number, set: (v: number) => void, w?: number) => (
    <NumberInput
      label={label}
      value={value}
      min={min}
      max={max}
      allowDecimal={false}
      w={w}
      onChange={(v) => set(Number(v) || min)}
    />
  );
  const r = test.data;

  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("dio.title")}</Title>
          <Group gap="xs">
            <Badge color={connected ? "green" : "red"}>
              {connected ? t("settings.sioConnected") : t("settings.sioDisconnected")}
            </Badge>
            {d.local && <Badge color="orange">{t("settings.plcLocal")}</Badge>}
            {dirty && <Badge color="yellow">{t("calib.adjUnsaved")}</Badge>}
          </Group>
        </Group>
        <Text size="sm" c="dimmed">
          {t("dio.help")}
        </Text>
        {!connected && lastError && (
          <Text size="sm" c="red">
            {lastError}
          </Text>
        )}

        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
          <Select
            label={t("dio.protocol")}
            allowDeselect={false}
            data={DRIVERS.map((v) => ({ value: v, label: t(`dio.driver.${v}`) }))}
            value={io.driver}
            onChange={(v) => {
              if (!v || v === io.driver) return;
              setIo(v === d.io.driver ? d.io : fresh(v as Driver, io));
              test.reset();
            }}
          />
          {"host" in io && (
            <TextInput
              label={t("settings.sioHost")}
              value={io.host}
              placeholder="192.168.0.100"
              error={!hostOk}
              onChange={(e) => change({ host: e.currentTarget.value.trim() })}
            />
          )}
          {"port" in io && num(t("settings.sioPort"), io.port ?? 1, 1, 65535, (v) => change({ port: v }))}
          {io.driver === "modbus" && num(t("dio.unitId"), io.unit_id ?? 1, 0, 255, (v) => change({ unit_id: v }))}
          {io.driver === "slmp" && (
            <>
              {num(t("dio.networkNo"), io.network_no ?? 0, 0, 255, (v) => change({ network_no: v }))}
              {num(t("dio.stationNo"), io.station_no ?? 255, 0, 255, (v) => change({ station_no: v }))}
            </>
          )}
        </SimpleGrid>
        {io.driver === "sim" && (
          <Text size="sm" c="orange">
            {t("dio.simHelp")}
          </Text>
        )}

        {(io.driver === "modbus" || io.driver === "slmp") && (
          <Stack gap="xs">
            <Text size="sm" c="dimmed">
              {t(`dio.rangeHelp.${io.driver}`)}
            </Text>
            <SimpleGrid cols={{ base: 1, md: 2 }}>
              {(["input_range", "output_range"] as const).map((key) => {
                const out = key === "output_range";
                const range = io[key];
                const set = (v: Record<string, unknown>) => change({ [key]: { ...range, ...v } });
                return (
                  <Card key={key} withBorder padding="sm">
                    <Stack gap="xs">
                      {out ? (
                        <Switch
                          label={t("dio.writeOutputs")}
                          description={t("dio.writeOutputsHelp")}
                          checked={range != null}
                          onChange={(e) =>
                            change({
                              output_range: !e.currentTarget.checked
                                ? null
                                : io.driver === "modbus"
                                  ? { area: "coil", address: 0, count: 16 }
                                  : { start: "M200", count: 16 },
                            })
                          }
                        />
                      ) : (
                        <Text fw={600}>{t("dio.readInputs")}</Text>
                      )}
                      {range && (
                        <Group align="flex-end" wrap="nowrap">
                          {"area" in range ? (
                            <>
                              <Select
                                label={t("dio.area")}
                                allowDeselect={false}
                                data={(out
                                  ? (["coil", "holding_register"] as const)
                                  : (["discrete_input", "coil", "input_register", "holding_register"] as const)
                                ).map((a) => ({ value: a, label: t(`dio.areas.${a}`) }))}
                                value={range.area}
                                onChange={(v) => v && set({ area: v })}
                                style={{ flex: 1 }}
                              />
                              {num(t("dio.address"), range.address ?? 0, 0, 65535, (v) => set({ address: v }), 120)}
                            </>
                          ) : (
                            <TextInput
                              label={t("dio.device")}
                              value={"start" in range ? range.start : ""}
                              placeholder="M100"
                              error={"start" in range && !DEVICE.test(range.start)}
                              onChange={(e) => set({ start: e.currentTarget.value.trim().toUpperCase() })}
                              style={{ flex: 1 }}
                            />
                          )}
                          {num(t("dio.count"), range.count ?? 16, 1, 32, (v) => set({ count: v }), 100)}
                        </Group>
                      )}
                    </Stack>
                  </Card>
                );
              })}
            </SimpleGrid>
          </Stack>
        )}

        <Title order={5}>{t("dio.inputs")}</Title>
        <Text size="sm" c="dimmed">
          {t("dio.inputsHelp", { ms: d.min_press_ms })}
        </Text>
        {table(
          [t("dio.bit"), t("dio.now"), t("dio.function"), t("dio.setting"), ""],
          fn.inputs.map((row, i) => (
            <Table.Tr key={i}>
              <Table.Td>{bitInput(row.bit, nIn, (v) => setInput(i, { bit: v }))}</Table.Td>
              <Table.Td>{lamp(status?.io?.inputs, row.bit)}</Table.Td>
              <Table.Td>
                <Select
                  w={330}
                  allowDeselect={false}
                  searchable
                  maxDropdownHeight={420}
                  data={INPUTS.map((f) => ({ value: f, label: t(`dio.in.${f}`) }))}
                  value={row.function}
                  onChange={(v) =>
                    v &&
                    setInput(i, {
                      function: v as DioInput["function"],
                      hold_ms: v === "lot_reset" ? 1000 : 0,
                      part: null,
                      index: v === "part_bit" ? bitsOf(fn.inputs).length : null,
                      position: v === "position_present" ? freePosition(fn.inputs, v) : null,
                    })
                  }
                />
              </Table.Td>
              <Table.Td>
                {row.function === "part_select" && (
                  <PartSelect w={360} data={partData} value={row.part ?? null}
                    error={row.part && d.unknown_parts.includes(row.part) ? t("dio.unknownPart", { part: row.part }) : undefined}
                    onChange={(v) => setInput(i, { part: v })} />
                )}
                {row.function === "part_bit" && codeBit(row.index, (v) => setInput(i, { index: v }))}
                {row.function === "position_present" && positionNo(row.position, (v) => setInput(i, { position: v }))}
                {!["part_select", "part_bit", "inspect_enable", "position_present"].includes(row.function) && (
                  <Group gap="xs" wrap="nowrap">
                    {COUNTS.has(row.function) && (layouts.data?.layouts.length ?? 0) > 0 && (
                      <PartSelect w={300} data={onlyParts} value={row.part ?? null} clearable
                        placeholder={t("dio.countPart")} title={t("dio.countPartHelp")}
                        error={row.part && d.unknown_parts.includes(row.part) ? t("dio.unknownPart", { part: row.part }) : undefined}
                        onChange={(v) => setInput(i, { part: v })} />
                    )}
                    <Text size="sm">{t("dio.hold")}</Text>
                    <NumberInput
                      w={120}
                      value={row.hold_ms ?? 0}
                      min={0}
                      max={10000}
                      step={100}
                      suffix=" ms"
                      onChange={(v) => setInput(i, { hold_ms: Number(v) || 0 })}
                    />
                  </Group>
                )}
              </Table.Td>
              <Table.Td>{remove(() => setFn({ ...fn, inputs: fn.inputs.filter((_, k) => k !== i) }))}</Table.Td>
            </Table.Tr>
          )),
        )}
        <Group>
          <Button
            variant="light"
            leftSection={<IconPlus size={16} />}
            disabled={fn.inputs.length >= nIn}
            onClick={() => {
              const f = INPUTS.find((x) => !has(x)) ?? "inspect";
              const row = { bit: freeBit(fn.inputs, nIn), function: f, hold_ms: f === "lot_reset" ? 1000 : 0 };
              const extra = f === "part_bit" ? { index: 0 } : f === "position_present" ? { position: 1 } : {};
              setFn({ ...fn, inputs: [...fn.inputs, { ...row, ...extra }] });
            }}
          >
            {t("dio.addInput")}
          </Button>
        </Group>

        <Title order={5}>{t("dio.outputs")}</Title>
        <Text size="sm" c="dimmed">
          {t("dio.outputsHelp")}
        </Text>
        {fn.outputs.length > 0 &&
          table(
            [t("dio.bit"), t("dio.now"), t("dio.function"), t("dio.setting"), ""],
            fn.outputs.map((row, i) => (
              <Table.Tr key={i}>
                <Table.Td>{bitInput(row.bit, nOut, (v) => setOutput(i, { bit: v }))}</Table.Td>
                <Table.Td>{lamp(status?.io?.outputs, row.bit)}</Table.Td>
                <Table.Td>
                  <Select
                    w={330}
                    allowDeselect={false}
                    maxDropdownHeight={420}
                    data={OUTPUTS.map((f) => ({ value: f, label: t(`dio.out.${f}`) }))}
                    value={row.function}
                    onChange={(v) =>
                      v &&
                      setOutput(i, {
                        function: v as DioOutput["function"],
                        pulse_ms: null,
                        index: v === "part_bit" ? bitsOf(fn.outputs).length : null,
                        position: POSITION_OUTPUTS.has(v) ? freePosition(fn.outputs, v) : null,
                      })
                    }
                  />
                </Table.Td>
                <Table.Td>
                  {row.function === "part_bit" && codeBit(row.index, (v) => setOutput(i, { index: v }))}
                  {POSITION_OUTPUTS.has(row.function) && positionNo(row.position, (v) => setOutput(i, { position: v }))}
                  {PULSE.has(row.function) && (
                    <Group gap="xs" wrap="nowrap">
                      <Text size="sm">{t("dio.pulse")}</Text>
                      <NumberInput
                        w={150}
                        value={row.pulse_ms ?? ""}
                        placeholder={t(row.function === "refused" ? "dio.pulseRefused" : "dio.pulseNone")}
                        min={50}
                        max={10000}
                        step={50}
                        suffix=" ms"
                        onChange={(v) => setOutput(i, { pulse_ms: v === "" ? null : Number(v) })}
                      />
                    </Group>
                  )}
                  {row.function === "heartbeat" && (
                    <Group gap="xs" wrap="nowrap">
                      <Text size="sm">{t("dio.heartbeatEvery")}</Text>
                      <NumberInput
                        w={110}
                        value={fn.heartbeat_s ?? 1}
                        min={0.2}
                        max={60}
                        step={0.5}
                        decimalScale={1}
                        suffix=" s"
                        onChange={(v) => setFn({ ...fn, heartbeat_s: Number(v) || 1 })}
                      />
                    </Group>
                  )}
                </Table.Td>
                <Table.Td>{remove(() => setFn({ ...fn, outputs: fn.outputs.filter((_, k) => k !== i) }))}</Table.Td>
              </Table.Tr>
            )),
          )}
        <Group>
          <Button
            variant="light"
            leftSection={<IconPlus size={16} />}
            disabled={fn.outputs.length >= nOut}
            onClick={() => {
              const f = OUTPUTS.find((x) => !fn.outputs.some((o) => o.function === x)) ?? "ok";
              const row = { bit: freeBit(fn.outputs, nOut), function: f };
              const extra = f === "part_bit" ? { index: 0 } : POSITION_OUTPUTS.has(f) ? { position: 1 } : {};
              setFn({ ...fn, outputs: [...fn.outputs, { ...row, ...extra }] });
            }}
          >
            {t("dio.addOutput")}
          </Button>
          {nOut === 0 && (
            <Text size="sm" c="dimmed">
              {t("dio.outputsOff")}
            </Text>
          )}
        </Group>

        {(usesCodes || fn.part_codes.length > 0) && (
          <>
            <Title order={5}>{t("dio.codes")}</Title>
            <Text size="sm" c="dimmed">
              {t("dio.codesHelp")}
            </Text>
            {fn.part_codes.map((c, i) => {
              const set = (v: Partial<typeof c>) =>
                setFn({ ...fn, part_codes: fn.part_codes.map((x, k) => (k === i ? { ...x, ...v } : x)) });
              return (
                <Group key={i} wrap="nowrap">
                  <NumberInput w={100} value={c.code} min={1} max={1023} allowDecimal={false} onChange={(v) => set({ code: Number(v) || 1 })} />
                  <PartSelect
                    w={480}
                    data={partData}
                    value={c.part || null}
                    error={c.part && d.unknown_parts.includes(c.part) ? t("dio.unknownPart", { part: c.part }) : undefined}
                    onChange={(v) => set({ part: v ?? "" })}
                  />
                  {remove(() => setFn({ ...fn, part_codes: fn.part_codes.filter((_, k) => k !== i) }))}
                </Group>
              );
            })}
            <Group>
              <Button
                variant="light"
                leftSection={<IconPlus size={16} />}
                onClick={() =>
                  setFn({
                    ...fn,
                    part_codes: [...fn.part_codes, { code: Math.max(0, ...fn.part_codes.map((c) => c.code)) + 1, part: "" }],
                  })
                }
              >
                {t("dio.addCode")}
              </Button>
            </Group>
          </>
        )}

        {dirty && problems.length > 0 && (
          <Alert color="orange" variant="light" py={6}>
            {problems.map((p) => (
              <Text key={p} size="sm">
                {p}
              </Text>
            ))}
          </Alert>
        )}
        <Group>
          <Button
            variant="default"
            leftSection={<IconPlugConnected size={16} />}
            disabled={!connOk || io.driver === "sim"}
            loading={test.isPending}
            onClick={() => test.mutate()}
          >
            {t("settings.sioTest")}
          </Button>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty || problems.length > 0}
            loading={save.isPending && !save.variables}
            onClick={() => (fn.outputs.length > 0 && io.driver !== "sim" ? setConfirm(true) : save.mutate(false))}
          >
            {t("settings.sioSave")}
          </Button>
          <Button variant="default" disabled={!dirty} onClick={revert}>
            {t("dio.revert")}
          </Button>
          <Button
            variant="default"
            leftSection={<IconRestore size={16} />}
            disabled={!d.local}
            loading={save.isPending && save.variables}
            onClick={() => save.mutate(true)}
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
                ? t("dio.testOk", { bits: (r.inputs ?? []).join("") })
                : t("settings.sioTestFail", { error: r.error ?? "" })}
          </Alert>
        )}
        {(save.error ?? test.error) && <Alert color="red">{errText(save.error ?? test.error)}</Alert>}
      </Stack>
      <Modal opened={confirm} onClose={() => setConfirm(false)} title={t("dio.confirmTitle")}>
        <Stack>
          <Text size="sm">{t("dio.confirm")}</Text>
          <Text size="sm">
            {[...fn.outputs]
              .sort((a, b) => a.bit - b.bit)
              .map((o) => `${o.bit}: ${t(`dio.out.${o.function}`)}`)
              .join(" / ")}
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setConfirm(false)}>
              {t("common.cancel")}
            </Button>
            <Button loading={save.isPending} onClick={() => save.mutate(false)}>
              {t("settings.sioSave")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Card>
  );
}
