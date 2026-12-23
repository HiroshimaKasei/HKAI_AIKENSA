// 検査結果 on an AGC machine (branch agc): every tray inspection stored on this PC (agc_runs), newest first.
// Filter by days, part, phase, from where (PLC / screen), result and text (lot / serial / inspector),
// open one tray (each position's result and its saved pictures) and download the list as CSV.
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Group,
  Image,
  Loader,
  Modal,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconDownload, IconSearch } from "@tabler/icons-react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { agcResultImageUrl, agcResultsCsvUrl, api, type AgcResultQuery, type AgcRun } from "@/api/client";
import { type AgcPosition, SideText, StatusBadge } from "@/components/AgcTray";
import { FitScreen, fillStyle, useFitScreen } from "@/components/FitScreen";
import { localText, uiLang } from "@/i18n";

const PAGE = 100;
const isoDay = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);

export function AgcResultsPage() {
  const { t } = useTranslation();
  const lang = uiLang();
  const today = isoDay(new Date());
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [part, setPart] = useState<string | null>(null);
  const [phase, setPhase] = useState<string | null>(null);
  const [trigger, setTrigger] = useState("all");
  const [verdict, setVerdict] = useState("all");
  const [text, setText] = useState("");
  const [open, setOpen] = useState<AgcRun | null>(null);
  const fit = useFitScreen();
  const st = useQuery({ queryKey: ["agcStatus"], queryFn: api.agcStatus, refetchInterval: 5000 });
  const parts = st.data?.parts ?? [];
  const partName = (id: string) => localText(parts.find((p) => p.id === id)?.name ?? { ja: id }, lang) ?? id;

  const filter: AgcResultQuery = {
    day_from: from || undefined,
    day_to: to || undefined,
    part_id: part ?? undefined,
    phase: phase ?? undefined,
    trigger: trigger === "all" ? undefined : trigger,
    verdict: verdict === "all" ? undefined : (verdict as AgcResultQuery["verdict"]),
    text: text.trim() || undefined,
  };
  const list = useInfiniteQuery({
    queryKey: ["agcResults", filter],
    queryFn: ({ pageParam }) => api.agcResults(filter, pageParam ?? undefined, PAGE),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => (last.length < PAGE ? null : (last.at(-1)?.id ?? null)),
    refetchInterval: 10_000,
  });
  const rows = list.data?.pages.flat() ?? [];
  const totals = rows.reduce((a, r) => ({ ok: a.ok + r.ok, ng: a.ng + r.ng }), { ok: 0, ng: 0 });
  const shift = (days: number) => {
    const d = new Date();
    d.setDate(d.getDate() - days);
    return isoDay(d);
  };
  const setDays = (a: string, b: string) => {
    setFrom(a);
    setTo(b);
  };

  return (
    <FitScreen fit={fit} minHeight={560}>
      <Group gap="md" align="baseline" wrap="wrap">
        <Title order={2}>{t("results.title")}</Title>
        <Text c="dimmed" size="sm">
          {t("agc.resHelp")}
        </Text>
      </Group>

      <Card withBorder>
        <Stack gap="sm">
          <Group align="end" wrap="wrap">
            <TextInput type="date" label={t("results.from")} value={from} onChange={(e) => setFrom(e.currentTarget.value)} w={160} />
            <TextInput type="date" label={t("results.to")} value={to} onChange={(e) => setTo(e.currentTarget.value)} w={160} />
            <Group gap={4}>
              <Button size="xs" variant="light" onClick={() => setDays(today, today)}>
                {t("results.today")}
              </Button>
              <Button size="xs" variant="light" onClick={() => setDays(shift(1), shift(1))}>
                {t("results.yesterday")}
              </Button>
              <Button size="xs" variant="light" onClick={() => setDays(shift(6), today)}>
                {t("results.week")}
              </Button>
              <Button size="xs" variant="light" onClick={() => setDays("", "")}>
                {t("results.all")}
              </Button>
            </Group>
          </Group>
          <Group align="end" wrap="wrap">
            <Select
              label={t("results.part")}
              placeholder={t("results.allParts")}
              data={parts.map((p) => ({ value: p.id, label: localText(p.name, lang) ?? p.id }))}
              value={part}
              onChange={setPart}
              clearable
              w={220}
            />
            <Select
              label={t("agc.resPhase")}
              placeholder={t("results.all")}
              data={(["set", "tape", "reinspection"] as const).map((p) => ({ value: p, label: t(`agc.phase_${p}`) }))}
              value={phase}
              onChange={setPhase}
              clearable
              w={180}
            />
            <SegmentedControl
              value={trigger}
              onChange={setTrigger}
              data={[
                { value: "all", label: t("results.all") },
                { value: "plc", label: t("agc.source_plc") },
                { value: "ui", label: t("agc.source_ui") },
              ]}
            />
            <SegmentedControl
              value={verdict}
              onChange={setVerdict}
              data={[
                { value: "all", label: t("results.all") },
                { value: "ok", label: "OK" },
                { value: "ng", label: "NG" },
                { value: "none", label: t("agc.status_absent") },
              ]}
            />
            <TextInput
              label={t("results.search")}
              placeholder={t("agc.resSearchHint")}
              leftSection={<IconSearch size={16} />}
              value={text}
              onChange={(e) => setText(e.currentTarget.value)}
              maxLength={64}
              w={220}
            />
            <Button component="a" href={agcResultsCsvUrl(filter)} download variant="light" leftSection={<IconDownload size={16} />}>
              {t("results.csv")}
            </Button>
          </Group>
        </Stack>
      </Card>

      <Card withBorder style={fit ? fillStyle(240) : undefined}>
        <Group justify="space-between" mb="xs">
          <Text fw={600}>
            {t("agc.resCount", { n: rows.length })} · <Text span c="green">OK {totals.ok}</Text> ·{" "}
            <Text span c="red">NG {totals.ng}</Text>
          </Text>
          {list.isFetching && <Loader size="xs" />}
        </Group>
        {list.error && <Alert color="red">{String(list.error)}</Alert>}
        <Box style={{ overflow: "auto", flex: 1, minHeight: 0 }}>
          <Table stickyHeader highlightOnHover fz="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("agc.resTime")}</Table.Th>
                <Table.Th>{t("results.part")}</Table.Th>
                <Table.Th>{t("agc.resPhase")}</Table.Th>
                <Table.Th>{t("agc.resFrom")}</Table.Th>
                <Table.Th>{t("agc.lot")}</Table.Th>
                <Table.Th>{t("agc.serial")}</Table.Th>
                <Table.Th>{t("agc.resInspector")}</Table.Th>
                <Table.Th>OK</Table.Th>
                <Table.Th>NG</Table.Th>
                <Table.Th>{t("agc.status_absent")}</Table.Th>
                <Table.Th>ms</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((r) => (
                <Table.Tr key={r.id} style={{ cursor: "pointer" }} onClick={() => setOpen(r)}>
                  <Table.Td ff="monospace">{r.ts.replace("T", " ").slice(0, 19)}</Table.Td>
                  <Table.Td>{partName(r.part_id)}</Table.Td>
                  <Table.Td>{t(`agc.phase_${r.phase}`, { defaultValue: r.phase })}</Table.Td>
                  <Table.Td>{t(`agc.source_${r.trigger}`, { defaultValue: r.trigger })}</Table.Td>
                  <Table.Td ff="monospace">{r.lotNumber ?? "—"}</Table.Td>
                  <Table.Td ff="monospace">{r.serialNumber ?? "—"}</Table.Td>
                  <Table.Td>{r.inspector ?? "—"}</Table.Td>
                  <Table.Td c="green" fw={600}>
                    {r.ok}
                  </Table.Td>
                  <Table.Td c={r.ng ? "red" : undefined} fw={600}>
                    {r.ng}
                    {r.source === "error" && (
                      <Badge ml={6} size="xs" color="red" variant="light">
                        {t("agc.source_error")}
                      </Badge>
                    )}
                  </Table.Td>
                  <Table.Td>{r.absent}</Table.Td>
                  <Table.Td>{r.duration_ms != null ? Math.round(r.duration_ms) : "—"}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          {rows.length === 0 && !list.isFetching && (
            <Text c="dimmed" ta="center" my="lg">
              {t("agc.resEmpty")}
            </Text>
          )}
          {list.hasNextPage && (
            <Group justify="center" my="sm">
              <Button variant="default" loading={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
                {t("agc.resMore")}
              </Button>
            </Group>
          )}
        </Box>
      </Card>

      <Modal opened={open !== null} onClose={() => setOpen(null)} size="90%" title={open ? `${partName(open.part_id)} · ${t(`agc.phase_${open.phase}`)} · ${open.ts.replace("T", " ").slice(0, 19)}` : ""}>
        {open && <RunDetail run={open} />}
      </Modal>
    </FitScreen>
  );
}

function RunDetail({ run }: { run: AgcRun }) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<"kekka" | "nama">("kekka");
  const detail = run.detail as {
    positions?: AgcPosition[];
    images?: Record<string, string>;
    iv4?: boolean;
    pallet_error?: number;
    error?: string;
  };
  const kindStatus = run.phase === "set" ? "set" : "tape";
  return (
    <Stack>
      <Group justify="space-between">
        <Text size="sm">
          {t("agc.lot")} <b>{run.lotNumber ?? "—"}</b> · {t("agc.serial")} <b>{run.serialNumber ?? "—"}</b> ·{" "}
          {t("agc.resInspector")} {run.inspector ?? "—"} · {t(`agc.source_${run.trigger}`, { defaultValue: run.trigger })}
          {run.pallet_error ? ` · ${t("agc.resPallet", { n: run.pallet_error })}` : ""}
        </Text>
        <SegmentedControl
          size="xs"
          value={kind}
          onChange={(v) => setKind(v as "kekka" | "nama")}
          data={[
            { value: "kekka", label: t("agc.resKekka") },
            { value: "nama", label: t("agc.resNama") },
          ]}
        />
      </Group>
      {detail.iv4 && <Alert color="blue">{t("agc.resIv4")}</Alert>}
      {detail.error && (
        <Alert color="red" title={t(run.trigger === "ui" ? "agc.resErrorUi" : "agc.resError")}>
          {detail.error}
        </Alert>
      )}
      <SimpleGrid cols={1} spacing="xs">
        {(detail.positions ?? []).map((p) => {
          const st = p.state === "absent" ? "absent" : `${kindStatus}_${p.state}`;
          const has = !!detail.images?.[String(p.index)];
          return (
            <Group key={p.index} wrap="nowrap" gap="sm">
              <Text fw={700} w={24} ta="center">
                {p.index}
              </Text>
              <Box style={{ flex: 1, minWidth: 0, background: "var(--mantine-color-dark-7)", borderRadius: 8 }}>
                {has ? (
                  <Image src={agcResultImageUrl(run.id, p.index, kind)} fit="contain" style={{ aspectRatio: "1701 / 109" }} />
                ) : (
                  <Box style={{ aspectRatio: "1701 / 109", display: "grid", placeItems: "center" }}>
                    <Text size="xs" c="dimmed">
                      {p.state === "absent" ? t("agc.resNoPicAbsent") : t("agc.resNoPic")}
                    </Text>
                  </Box>
                )}
              </Box>
              <Stack gap={2} w={140}>
                <StatusBadge st={st} size="lg" />
                <SideText pos={p} />
              </Stack>
            </Group>
          );
        })}
      </SimpleGrid>
    </Stack>
  );
}
