// 検査: the operator screen. Live merged canvas (both cameras in one image) or the result image, OK / NG verdict,
// pitch values, counters, inspector / PPMS entries and the 拘束 / 梱包 prompts. A cycle starts from the PLC button
// or the 検査 button; results arrive as events (the view then switches to the result).
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Grid,
  Group,
  Image,
  Loader,
  Modal,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconAlertTriangle, IconListDetails, IconPlayerPlay } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, lastResultUrl, type AikensaEvent, type LastResult, type Production } from "@/api/client";
import { LivePreview } from "@/components/LivePreview";
import { MergePreview } from "@/components/MergePreview";
import { playSound, useNewEvents, useProduction } from "@/hooks/useProduction";
import { useStatus } from "@/hooks/useStatus";

type Lang = "ja" | "en";
const VERDICT_COLOR: Record<string, string> = { OK: "green", NG: "red", RECHECK: "orange" };

interface PitchTable {
  labels?: string[];
  values?: (number | null)[];
  results?: boolean[];
  spec?: (number | null)[];
  tol?: number[];
}

export function InspectionPage() {
  const { t, i18n } = useTranslation();
  const lang: Lang = i18n.language.startsWith("en") ? "en" : "ja";
  const { data: prod } = useProduction();
  const [view, setView] = useState<"result" | "live">("live");
  const [prompt, setPrompt] = useState<LastResult["prompt"]>(null);
  const [notice, setNotice] = useState<{ color: string; text: string } | null>(null);
  const qc = useQueryClient();

  useNewEvents((ev: AikensaEvent) => {
    const d = ev.data as Record<string, unknown>;
    if (ev.type === "inspection.result") {
      setNotice(null);
      setView("result");
      playSound(d.sound as string | null);
      const p = d.prompt as LastResult["prompt"];
      if (p) {
        setPrompt(p);
        window.setTimeout(() => playSound(p.sound), 700);
      }
    } else if (ev.type === "production.error") {
      setNotice({ color: "red", text: t("prod.error", { message: String(d.message ?? "") }) });
    } else if (ev.type === "production.rejected") {
      setNotice({ color: "yellow", text: t(d.reason === "busy" ? "prod.rejectedBusy" : "prod.rejectedNoPart") });
    }
  });

  const inspect = useMutation({
    mutationFn: api.inspect,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["production"] }),
  });

  if (!prod) return <Loader />;
  if (!prod.part) {
    return (
      <Stack align="center" mt="xl">
        <Title order={2}>{t("prod.noPart")}</Title>
        <Button component={Link} to="/parts" size="xl" leftSection={<IconListDetails />}>
          {t("prod.goSelect")}
        </Button>
      </Stack>
    );
  }

  const last = prod.last;
  const busy = prod.state === "busy";
  return (
    <Stack gap="sm">
      <Group justify="space-between" wrap="nowrap">
        <Group gap="md" wrap="nowrap">
          <Title order={2} ff="monospace">
            {prod.part.part_number}
          </Title>
          <Text size="xl">{prod.part.name[lang] ?? prod.part.name.ja}</Text>
          {prod.part.id.includes("/") && <Badge size="lg">{prod.part.id.split("/")[1]}</Badge>}
        </Group>
        <Group gap="xs" wrap="nowrap">
          <MySqlBadge prod={prod} />
          <Button component={Link} to="/parts" variant="default" leftSection={<IconListDetails size={18} />}>
            {t("prod.changePart")}
          </Button>
        </Group>
      </Group>

      <OperatorInputs prod={prod} />
      {notice && (
        <Alert color={notice.color} icon={<IconAlertTriangle size={18} />} withCloseButton onClose={() => setNotice(null)}>
          {notice.text}
        </Alert>
      )}

      <Grid gutter="sm">
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Card withBorder padding="xs">
            <Group justify="space-between" mb={6}>
              <SegmentedControl
                value={view}
                onChange={(v) => setView(v as "result" | "live")}
                data={[
                  { value: "result", label: t("prod.viewResult") },
                  { value: "live", label: t("prod.liveMerged") },
                ]}
              />
              {last && (
                <Text size="sm" c="dimmed">
                  {last.ts.replace("T", " ")} · {t("prod.duration", { ms: Math.round(last.duration_ms) })}
                </Text>
              )}
            </Group>
            <Box pos="relative">
              {view === "live" ? (
                <LiveView profile={prod.part.profile ?? null} part={prod.part.id} />
              ) : (
                <ResultImage last={last} />
              )}
              {busy && (
                <Center pos="absolute" inset={0} bg="rgba(0,0,0,0.35)" style={{ borderRadius: 8 }}>
                  <Stack align="center" gap={4}>
                    <Loader size="xl" color="white" />
                    <Text c="white" fw={700} size="xl">
                      {t("prod.busy")}
                    </Text>
                  </Stack>
                </Center>
              )}
            </Box>
          </Card>
          <PitchStrip m={(last?.measurements ?? {}) as PitchTable} />
        </Grid.Col>

        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Stack gap="sm">
            <Verdict last={last} lang={lang} />
            <Button
              size="xl"
              h={72}
              fz={28}
              leftSection={<IconPlayerPlay size={30} />}
              loading={busy || inspect.isPending}
              onClick={() => inspect.mutate()}
            >
              {t("prod.inspect")}
            </Button>
            <CounterCard prod={prod} />
          </Stack>
        </Grid.Col>
      </Grid>

      <Modal
        opened={prompt !== null}
        onClose={() => setPrompt(null)}
        centered
        size="lg"
        withCloseButton={false}
        closeOnClickOutside={false}
      >
        {prompt && (
          <Stack align="center" gap="lg" py="lg">
            <Badge size="xl" color={prompt.kind === "pack" ? "hkRed" : "hkBlue"}>
              {t(prompt.kind === "pack" ? "prod.packTitle" : "prod.bundleTitle")}
            </Badge>
            <Text fz={36} fw={800} ta="center">
              {prompt.text?.[lang] ??
                prompt.text?.ja ??
                t(prompt.kind === "pack" ? "prod.packDefault" : "prod.bundleDefault", { n: prompt.every })}
            </Text>
            <Button size="xl" onClick={() => setPrompt(null)} data-autofocus>
              {t("prod.promptOk")}
            </Button>
          </Stack>
        )}
      </Modal>
    </Stack>
  );
}

function ResultImage({ last }: { last: LastResult | null | undefined }) {
  const { t } = useTranslation();
  if (!last) {
    return (
      <Center h={VIEW_H}>
        <Text c="dimmed" size="xl">
          {t("prod.noResult")}
        </Text>
      </Center>
    );
  }
  return <Image src={lastResultUrl(last.id)} h={VIEW_H} fit="contain" alt="kekka" />;
}

const VIEW_H = "min(56vh, 620px)";

/** Both cameras merged into one canvas (the part's calibration profile, its own adjustment applied). Stations
 * without a calibration profile fall back to the single camera images side by side. */
function LiveView({ profile, part }: { profile: string | null; part: string }) {
  if (profile) return <MergePreview profile={profile} part={part} fps={6} height={VIEW_H} />;
  return <LiveCameras />;
}

function LiveCameras() {
  const { data: status } = useStatus();
  const cams = status?.cameras ?? [];
  return (
    <SimpleGrid cols={Math.min(cams.length, 2) || 1} spacing="xs">
      {cams.map((c) => (
        <LivePreview key={c.camera_id} cameraId={c.camera_id} height={VIEW_H} maxWidth={1280} fps={8} />
      ))}
    </SimpleGrid>
  );
}

function Verdict({ last, lang }: { last: LastResult | null | undefined; lang: Lang }) {
  const { t } = useTranslation();
  const color = last ? VERDICT_COLOR[last.status] : "gray";
  return (
    <Card
      padding="md"
      bg={last ? `var(--mantine-color-${color}-filled)` : undefined}
      withBorder={!last}
      style={{ textAlign: "center" }}
    >
      <Text fz={88} fw={900} lh={1} c={last ? "white" : "dimmed"}>
        {last ? t(`prod.status.${last.status}`) : "—"}
      </Text>
      <Text fz="xl" fw={700} c={last ? "white" : "dimmed"} mt={4} mih={30}>
        {last ? (last.message[lang] ?? last.message.ja ?? last.reason ?? "") : t("prod.waiting")}
      </Text>
    </Card>
  );
}

function OperatorInputs({ prod }: { prod: Production }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [inspector, setInspector] = useState(prod.operator.inspector_id ?? "");
  const [ppms, setPpms] = useState(prod.operator.ppms ?? "");
  // follow changes made elsewhere (another window) unless the operator is typing
  useEffect(() => setInspector(prod.operator.inspector_id ?? ""), [prod.operator.inspector_id]);
  useEffect(() => setPpms(prod.operator.ppms ?? ""), [prod.operator.ppms]);
  const save = useMutation({
    mutationFn: () => api.setOperator(inspector || null, ppms || null),
    onSuccess: (data) => qc.setQueryData(["production"], data),
  });
  const dirty = inspector !== (prod.operator.inspector_id ?? "") || ppms !== (prod.operator.ppms ?? "");
  const commit = () => dirty && save.mutate();
  const status = prod.operator.input_status;
  const onKey = (e: React.KeyboardEvent) => e.key === "Enter" && commit();
  return (
    <Card withBorder padding="xs">
      <Group gap="md" align="flex-end">
        <TextInput
          label={t("prod.inspector")}
          value={inspector}
          onChange={(e) => setInspector(e.currentTarget.value)}
          onBlur={commit}
          onKeyDown={onKey}
          size="md"
          w={200}
          error={!prod.operator.inspector_id}
        />
        <TextInput
          label={t("prod.ppms")}
          value={ppms}
          onChange={(e) => setPpms(e.currentTarget.value)}
          onBlur={commit}
          onKeyDown={onKey}
          size="md"
          w={260}
          error={!prod.operator.ppms}
        />
        {status !== "complete" && (
          <Badge color="yellow" size="lg" leftSection={<IconAlertTriangle size={14} />} mb={6}>
            {t(`prod.input.${status as "missing" | "no_inspector" | "no_ppms"}`)}
          </Badge>
        )}
        {save.isPending && <Loader size="sm" mb={8} />}
        {save.error && (
          <Text c="red" size="sm" mb={8}>
            {save.error.message}
          </Text>
        )}
      </Group>
    </Card>
  );
}

function CounterCard({ prod }: { prod: Production }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [confirmReset, setConfirmReset] = useState(false);
  const done = () => void qc.invalidateQueries({ queryKey: ["production"] });
  const adjust = useMutation({
    mutationFn: ({ ok, ng }: { ok: number; ng: number }) => api.adjustCounters(ok, ng),
    onSuccess: done,
  });
  const reset = useMutation({ mutationFn: api.resetLot, onSuccess: () => (done(), setConfirmReset(false)) });
  const c = prod.counters;
  const lot = c?.lot ?? { ok: 0, ng: 0 };
  const steps = [-10, -1, 1, 10];
  const row = (kind: "ok" | "ng") => (
    <Group gap={4} wrap="nowrap" justify="center">
      {steps.map((d) => (
        <Button
          key={d}
          size="compact-sm"
          variant="default"
          disabled={adjust.isPending || (d < 0 && lot[kind] === 0)}
          onClick={() => adjust.mutate(kind === "ok" ? { ok: d, ng: 0 } : { ok: 0, ng: d })}
        >
          {d > 0 ? `+${d}` : d}
        </Button>
      ))}
    </Group>
  );
  const every = [prod.part?.bundle_every, prod.part?.pack_every].filter(Boolean);
  return (
    <Card withBorder padding="sm">
      <Group justify="space-between" mb={4}>
        <Text fw={700}>{t("prod.lot")}</Text>
        <Text size="sm" c="dimmed">
          {t("prod.today")}: OK {c?.today.ok ?? 0} / NG {c?.today.ng ?? 0}
        </Text>
      </Group>
      <SimpleGrid cols={2} spacing="xs">
        {(["ok", "ng"] as const).map((k) => (
          <Stack key={k} gap={4} align="center">
            <Text fw={700} c={k === "ok" ? "green" : "red"}>
              {k.toUpperCase()}
            </Text>
            <Text fz={56} fw={900} lh={1} ff="monospace">
              {lot[k]}
            </Text>
            {row(k)}
          </Stack>
        ))}
      </SimpleGrid>
      <Group justify="space-between" mt="sm">
        <Text size="xs" c="dimmed">
          {every.length > 0 &&
            [
              prod.part?.bundle_every && t("prod.bundleEvery", { n: prod.part.bundle_every }),
              prod.part?.pack_every && t("prod.packEvery", { n: prod.part.pack_every }),
            ]
              .filter(Boolean)
              .join(" · ")}
        </Text>
        <Button size="compact-sm" color="hkRed" variant="light" onClick={() => setConfirmReset(true)}>
          {t("prod.resetLot")}
        </Button>
      </Group>
      {(adjust.error || reset.error) && (
        <Text c="red" size="sm" mt={4}>
          {(adjust.error ?? reset.error)?.message}
        </Text>
      )}
      <Modal opened={confirmReset} onClose={() => setConfirmReset(false)} title={t("prod.resetLot")} centered>
        <Text mb="md">{t("prod.resetConfirm")}</Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setConfirmReset(false)}>
            {t("prod.cancel")}
          </Button>
          <Button color="hkRed" loading={reset.isPending} onClick={() => reset.mutate()}>
            {t("prod.resetLot")}
          </Button>
        </Group>
      </Modal>
    </Card>
  );
}

/** Pitch values of the last result, one column per pitch, under the image so they are always in view. */
function PitchStrip({ m }: { m: PitchTable }) {
  const { t } = useTranslation();
  const values = m.values ?? [];
  const fmt = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toFixed(1));
  if (values.length === 0) {
    return (
      <Card withBorder padding="xs" mt="sm">
        <Text c="dimmed" ta="center">
          {t("prod.pitchWaiting")}
        </Text>
      </Card>
    );
  }
  return (
    <Card withBorder padding="xs" mt="sm">
      <Table.ScrollContainer minWidth={values.length * 72}>
        <Table withColumnBorders withRowBorders={false} ta="center" verticalSpacing={2}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th ta="left" w={110}>
                {t("prod.pitch")}
              </Table.Th>
              {values.map((_, i) => (
                <Table.Th key={i} ta="center">
                  {m.labels?.[i] ?? `P${i + 1}`}
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            <Table.Tr>
              <Table.Td ta="left">{t("prod.measured")}</Table.Td>
              {values.map((v, i) => {
                const ok = m.results?.[i];
                return (
                  <Table.Td
                    key={i}
                    fz={22}
                    fw={800}
                    ff="monospace"
                    c={ok === undefined ? undefined : ok ? "green" : "white"}
                    bg={ok === false ? "var(--mantine-color-red-filled)" : undefined}
                  >
                    {fmt(v)}
                  </Table.Td>
                );
              })}
            </Table.Tr>
            {m.spec && (
              <Table.Tr>
                <Table.Td ta="left" c="dimmed">
                  {t("prod.spec")}
                </Table.Td>
                {values.map((_, i) => (
                  <Table.Td key={i} c="dimmed" ff="monospace" fz="sm">
                    {fmt(m.spec?.[i])}
                    {m.tol?.[i] !== undefined ? ` ±${fmt(m.tol?.[i])}` : ""}
                  </Table.Td>
                ))}
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Card>
  );
}

function MySqlBadge({ prod }: { prod: Production }) {
  const { t } = useTranslation();
  const m = prod.mysql;
  if (m.state === "disabled") return null;
  const color = m.state === "ok" && m.pending === 0 ? "green" : m.state === "ok" ? "yellow" : "red";
  return (
    <Badge color={color} variant="light" size="lg" title={m.last_error ?? undefined}>
      MySQL {t(`prod.mysql.${m.state}`)}
      {m.pending > 0 ? ` · ${t("prod.mysqlPending", { n: m.pending })}` : ""}
    </Badge>
  );
}
