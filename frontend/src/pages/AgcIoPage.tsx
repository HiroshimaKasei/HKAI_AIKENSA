// I/O on an AGC machine (branch agc): the PLC's Modbus registers as the PLC wrote them and what they mean, the
// words AIKENSA answers with (bit per position), the DIO, and on a development station a virtual PLC.
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Group,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconPlugConnected, IconPlugConnectedX, IconSend } from "@tabler/icons-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type AgcPlcFields } from "@/api/client";
import { EventList } from "@/components/EventList";
import { IoBits } from "@/components/IoBits";
import { useStatus } from "@/hooks/useStatus";
import { localText, uiLang } from "@/i18n";

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** A position word as 5 boxes (bit 0 = position 1). */
function PositionBits({ word, n = 5, color }: { word: number; n?: number; color: string }) {
  return (
    <Group gap={4} wrap="nowrap">
      {Array.from({ length: n }, (_, i) => (
        <Badge key={i} size="sm" radius="sm" variant={(word >> i) & 1 ? "filled" : "outline"} color={(word >> i) & 1 ? color : "gray"}>
          {i + 1}
        </Badge>
      ))}
    </Group>
  );
}

const WRITE_COLOR: Record<string, string> = {
  set_partexist: "orange",
  tape_partexist: "orange",
  set_ok: "green",
  tape_ok: "green",
  set_ng: "red",
  tape_ng: "red",
};

export function AgcIoPage() {
  const { t } = useTranslation();
  const lang = uiLang();
  const { data: status } = useStatus();
  const regs = useQuery({ queryKey: ["agcRegisters"], queryFn: api.agcRegisters, refetchInterval: 500 });
  const st = useQuery({ queryKey: ["agcStatus"], queryFn: api.agcStatus, refetchInterval: 1000 });
  const [lot, setLot] = useState("ISSKG,0000000001");
  const [serial, setSerial] = useState("0000000001");
  const [partNo, setPartNo] = useState<string | null>(null);
  const [iv4, setIv4] = useState<[number, number]>([0, 0]);
  const send = useMutation({ mutationFn: (f: AgcPlcFields) => api.agcPlcFields(f) });
  const r = regs.data;
  const s = st.data;
  if (!r || !s) return regs.error ? <Alert color="red">{errText(regs.error)}</Alert> : null;
  const d = r.decoded as { part_number: number; lot: string; serial: string; instruction: number; iv4_lot: boolean };
  const srv = s.server;
  const instrName = (code: number) =>
    t(`agc.${["instr0", "instr1", "instr2", "instr3", "instr4", "instr5"][code] ?? "instrOther"}`, { code });
  const map = r.map as { read: Record<string, number | [number, number] | null>; write: Record<string, number> };

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>{t("nav.io")}</Title>
        <Badge
          size="lg"
          color={srv.connected ? "green" : "red"}
          leftSection={srv.connected ? <IconPlugConnected size={14} /> : <IconPlugConnectedX size={14} />}
        >
          Modbus {srv.host}:{srv.port} · {srv.connected ? t("agc.plcConnected") : srv.listening ? t("agc.plcWaiting") : t("agc.plcDown")}
        </Badge>
      </Group>
      {srv.error && <Alert color="red">{srv.error}</Alert>}

      <SimpleGrid cols={{ base: 1, lg: 2 }}>
        <Card withBorder>
          <Title order={4} mb="xs">
            {t("agc.ioFromPlc")}
          </Title>
          <Table fz="sm" verticalSpacing={4}>
            <Table.Tbody>
              <Table.Tr>
                <Table.Td>{t("agc.ioPartNumber")}</Table.Td>
                <Table.Td ff="monospace">{d.part_number}</Table.Td>
                <Table.Td>{localText(s.parts.find((p) => p.plc_code === d.part_number)?.name ?? { ja: "—" }, lang)}</Table.Td>
              </Table.Tr>
              <Table.Tr>
                <Table.Td>{t("agc.lot")}</Table.Td>
                <Table.Td ff="monospace" colSpan={2}>
                  {d.lot}
                  {d.iv4_lot && (
                    <Badge ml="xs" size="sm">
                      IV4
                    </Badge>
                  )}
                </Table.Td>
              </Table.Tr>
              <Table.Tr>
                <Table.Td>{t("agc.serial")}</Table.Td>
                <Table.Td ff="monospace" colSpan={2}>
                  {d.serial}
                </Table.Td>
              </Table.Tr>
              <Table.Tr>
                <Table.Td>{t("agc.instruction")}</Table.Td>
                <Table.Td ff="monospace">{d.instruction}</Table.Td>
                <Table.Td>{instrName(d.instruction)}</Table.Td>
              </Table.Tr>
            </Table.Tbody>
          </Table>
          <Text size="sm" fw={600} mt="sm" mb={4}>
            {t("agc.ioRaw")}
          </Text>
          <Table fz="xs" verticalSpacing={1}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("agc.ioName")}</Table.Th>
                <Table.Th>{t("agc.ioAddress")}</Table.Th>
                <Table.Th>{t("agc.ioValue")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {Object.entries(r.read).map(([name, v]) => {
                const a = map.read[name];
                return (
                  <Table.Tr key={name}>
                    <Table.Td>{name}</Table.Td>
                    <Table.Td ff="monospace">{Array.isArray(a) ? `${a[0]}–${a[0] + a[1] - 1}` : a}</Table.Td>
                    <Table.Td ff="monospace">{Array.isArray(v) ? v.join(" ") : v}</Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </Card>

        <Card withBorder>
          <Title order={4} mb="xs">
            {t("agc.ioToPlc")}
          </Title>
          <Table fz="sm" verticalSpacing={4}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("agc.ioName")}</Table.Th>
                <Table.Th>{t("agc.ioAddress")}</Table.Th>
                <Table.Th>{t("agc.ioValue")}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {Object.entries(r.write).map(([name, v]) => (
                <Table.Tr key={name}>
                  <Table.Td>{t(`agc.w_${name}`, { defaultValue: name })}</Table.Td>
                  <Table.Td ff="monospace">{map.write[name]}</Table.Td>
                  <Table.Td ff="monospace">{v}</Table.Td>
                  <Table.Td>
                    {WRITE_COLOR[name] ? (
                      <PositionBits word={v} color={WRITE_COLOR[name]} />
                    ) : name === "state" ? (
                      t(`agc.state${v}`, { defaultValue: String(v) })
                    ) : null}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Text size="xs" c="dimmed" mt="xs">
            {t("agc.ioBitsHelp")}
          </Text>
        </Card>
      </SimpleGrid>

      {s.virtual_plc && (
        <Card withBorder>
          <Stack>
            <Group justify="space-between">
              <Title order={4}>{t("agc.vplcTitle")}</Title>
              <Badge color="grape">{t("agc.vplcBadge")}</Badge>
            </Group>
            <Text size="sm" c="dimmed">
              {t("agc.vplcHelp")}
            </Text>
            <Group align="end" wrap="wrap">
              <Select
                label={t("agc.ioPartNumber")}
                w={240}
                data={s.parts.map((p) => ({ value: String(p.plc_code), label: `${p.plc_code}: ${localText(p.name, lang) ?? p.id}` }))}
                value={partNo}
                onChange={setPartNo}
              />
              <TextInput label={t("agc.lot")} w={220} value={lot} onChange={(e) => setLot(e.currentTarget.value)} />
              <TextInput label={t("agc.serial")} w={160} value={serial} onChange={(e) => setSerial(e.currentTarget.value)} />
              <NumberInput label="IV4 OK" w={90} min={0} max={31} value={iv4[0]} onChange={(v) => setIv4([Number(v) || 0, iv4[1]])} />
              <NumberInput label="IV4 NG" w={90} min={0} max={31} value={iv4[1]} onChange={(v) => setIv4([iv4[0], Number(v) || 0])} />
              <Button
                leftSection={<IconSend size={16} />}
                onClick={() =>
                  send.mutate({
                    part_number: partNo ? Number(partNo) : undefined,
                    lot,
                    serial,
                    iv4_ok: iv4[0],
                    iv4_ng: iv4[1],
                  })
                }
              >
                {t("agc.vplcWrite")}
              </Button>
            </Group>
            <Group>
              <Text size="sm" fw={600}>
                {t("agc.instruction")}:
              </Text>
              {[0, 1, 2, 3, 5].map((code) => (
                <Button
                  key={code}
                  size="sm"
                  variant={d.instruction === code ? "filled" : "default"}
                  color={code === 5 ? "red" : undefined}
                  onClick={() => send.mutate({ instruction: code })}
                >
                  {instrName(code)}
                </Button>
              ))}
            </Group>
            {send.error && <Alert color="red">{errText(send.error)}</Alert>}
          </Stack>
        </Card>
      )}

      {status?.io && (
        <Card withBorder>
          <Group justify="space-between" mb="xs">
            <Title order={4}>DIO</Title>
            <Text size="sm" c="dimmed">
              {status.io.driver === "sio" ? "SiO" : t("dio.off")}
            </Text>
          </Group>
          <Stack gap={6}>
            <IoBits bits={status.io.inputs} prefix="IN" />
            <IoBits bits={status.io.outputs} prefix="OUT" />
          </Stack>
        </Card>
      )}

      <Card withBorder>
        <Text fw={600} mb="sm">
          {t("io.eventLog")}
        </Text>
        <Box>
          <EventList filter={(type) => type.startsWith("agc.") || type.startsWith("io.")} height={320} />
        </Box>
      </Card>
    </Stack>
  );
}
