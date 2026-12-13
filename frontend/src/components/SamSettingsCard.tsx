// 設定 → SAM 2: the SAM 2 model of this PC (parts that outline with SAM, e.g. the 日常点検 gauge). The program
// downloads the chosen model itself (config/models/sam2.yaml: Hugging Face → Meta → ultralytics) and links it
// to every SAM slot; a failed download is shown with every source's reason and links nothing. Below: every
// part's box expansion before SAM (margin % + px of its sam_refine step), saved into the part file.
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  Progress,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconCloudDownload, IconDeviceFloppy, IconPlayerStop } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type SamPartStep, type SamSettings } from "@/api/client";

const MB = 1024 * 1024;

export function SamSettingsPanel() {
  const q = useQuery({
    queryKey: ["samSettings"],
    queryFn: api.samSettings,
    refetchInterval: (query) => (query.state.data?.job.state === "running" ? 1000 : 10000),
  });
  if (q.error) return <Alert color="red">{q.error.message}</Alert>;
  if (!q.data) return null;
  return (
    <Stack maw={1100}>
      <SamModelCard data={q.data} />
      <SamExpansionCard parts={q.data.parts} />
    </Stack>
  );
}

function SamModelCard({ data }: { data: SamSettings }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const lang = i18n.language.startsWith("en") ? "en" : "ja";
  const [model, setModel] = useState(data.model);
  const [auto, setAuto] = useState(data.auto_download);
  useEffect(() => setModel(data.model), [data.model]);
  useEffect(() => setAuto(data.auto_download), [data.auto_download]);
  const set = (out: SamSettings) => qc.setQueryData(["samSettings"], out);
  const save = useMutation({ mutationFn: () => api.setSamSettings(model, auto), onSuccess: set });
  const apply = useMutation({
    mutationFn: async () => {
      if (model !== data.model || auto !== data.auto_download) await api.setSamSettings(model, auto);
      return api.applySam(model);
    },
    onSuccess: set,
  });
  const cancel = useMutation({ mutationFn: api.cancelSam, onSuccess: set });
  const job = data.job;
  const running = job.state === "running";
  const dirty = model !== data.model || auto !== data.auto_download;
  const label = (id: string | null | undefined) => {
    const m = data.models.find((x) => x.id === id);
    return m ? (m.label[lang] ?? m.id) : (id ?? "");
  };
  const options = data.models.map((m) => ({
    value: m.id,
    label: `${m.label[lang] ?? m.id} — ${t("sam.size", { n: m.size_mb })} · ${t(
      m.downloaded ? "sam.downloaded" : "sam.notDownloaded",
    )}`,
  }));
  const host = (url: string | null | undefined) => {
    try {
      return url ? new URL(url).host || url : "";
    } catch {
      return url ?? "";
    }
  };
  const err = save.error ?? apply.error ?? cancel.error;

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("sam.title")}</Title>
          {dirty && <Badge color="orange">{t("calib.adjUnsaved")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t("sam.help")}
        </Text>
        <Group align="flex-end" gap="lg">
          <Select
            label={t("sam.model")}
            w={460}
            data={options}
            value={model}
            allowDeselect={false}
            disabled={running}
            onChange={(v) => v && setModel(v)}
          />
          <Switch
            mb={6}
            label={t("sam.auto")}
            description={t("sam.autoHelp")}
            maw={420}
            checked={auto}
            disabled={running}
            onChange={(e) => setAuto(e.currentTarget.checked)}
          />
        </Group>
        <Group>
          <Button
            leftSection={<IconCloudDownload size={16} />}
            loading={apply.isPending}
            disabled={running}
            onClick={() => apply.mutate()}
          >
            {t("sam.apply")}
          </Button>
          <Button
            variant="default"
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty || running}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            {t("sam.save")}
          </Button>
          {running && (
            <Button
              variant="default"
              color="red"
              leftSection={<IconPlayerStop size={16} />}
              loading={cancel.isPending}
              onClick={() => cancel.mutate()}
            >
              {t("sam.cancel")}
            </Button>
          )}
        </Group>
        <Text size="xs" c="dimmed">
          {t("sam.applyHelp")}
        </Text>
        {running && (
          <Stack gap={4}>
            <Text size="sm">
              {t("sam.running", {
                model: label(job.model),
                got: (job.bytes / MB).toFixed(1),
                total: job.total ? (job.total / MB).toFixed(1) : "?",
              })}
            </Text>
            <Progress value={job.total ? (100 * job.bytes) / job.total : 0} animated />
            {job.url && (
              <Text size="xs" c="dimmed">
                {t("sam.verifying", { model: label(job.model), host: host(job.url) })}
              </Text>
            )}
          </Stack>
        )}
        {job.state === "done" && (
          <Alert color="green">
            {job.linked.length
              ? t("sam.done", { model: label(job.model), list: job.linked.join(", ") })
              : t("sam.doneNone", { model: label(job.model) })}
          </Alert>
        )}
        {job.state === "error" && (
          <Alert color="red" style={{ whiteSpace: "pre-wrap" }}>
            {t("sam.error", { error: job.error ?? "" })}
          </Alert>
        )}
        {job.state === "cancelled" && <Alert color="gray">{t("sam.cancelled")}</Alert>}
        {err && <Alert color="red">{err.message}</Alert>}

        <Title order={5} mt="xs">
          {t("sam.slots")}
        </Title>
        {data.slots.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t("sam.noSlots")}
          </Text>
        ) : (
          <Table verticalSpacing={4}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("sam.alias")}</Table.Th>
                <Table.Th>{t("sam.part")}</Table.Th>
                <Table.Th>{t("sam.linked")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.slots.map((s) => (
                <Table.Tr key={s.alias}>
                  <Table.Td ff="monospace">{s.alias}</Table.Td>
                  <Table.Td>
                    <Text size="sm">{s.recipes.join(", ")}</Text>
                  </Table.Td>
                  <Table.Td>
                    {!s.sha256 ? (
                      <Badge color="red" variant="light">
                        {t("sam.none")}
                      </Badge>
                    ) : s.model ? (
                      <Badge color="green" variant="light" tt="none">
                        {label(s.model)}
                      </Badge>
                    ) : (
                      <Text size="sm" title={s.file ?? undefined}>
                        {t("sam.otherModel")} ({s.file?.split("/").pop()})
                      </Text>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Stack>
    </Card>
  );
}

function SamExpansionCard({ parts }: { parts: SamPartStep[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language.startsWith("en") ? "en" : "ja";
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Title order={4}>{t("sam.parts")}</Title>
        <Text size="sm" c="dimmed">
          {t("sam.partsHelp")}
        </Text>
        {parts.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t("sam.noSlots")}
          </Text>
        ) : (
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("sam.part")}</Table.Th>
                <Table.Th>{t("sam.step")}</Table.Th>
                <Table.Th>{t("infer.expand")}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {parts.map((p) => (
                <ExpansionRow key={`${p.file_id}/${p.step}/${p.variant ?? ""}`} p={p} lang={lang} />
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Stack>
    </Card>
  );
}

function ExpansionRow({ p, lang }: { p: SamPartStep; lang: "ja" | "en" }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const pct0 = p.margin != null ? Math.round(p.margin * 1000) / 10 : null;
  const [px, setPx] = useState<number | null>(p.margin_px ?? null);
  const [pct, setPct] = useState<number | null>(pct0);
  useEffect(() => setPx(p.margin_px ?? null), [p.margin_px]);
  useEffect(() => setPct(pct0), [pct0]);
  const dirty = px !== (p.margin_px ?? null) || pct !== pct0;
  const save = useMutation({
    mutationFn: () =>
      api.setPartInference(p.recipe_id, p.step, {
        ...(px != null && px !== p.margin_px ? { margin_px: px } : {}),
        ...(pct != null && pct !== pct0 ? { margin: pct / 100 } : {}),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["samSettings"] });
      void qc.invalidateQueries({ queryKey: ["part-inference"] });
    },
  });
  return (
    <Table.Tr style={dirty ? { background: "var(--mantine-color-orange-light)" } : undefined}>
      <Table.Td>
        <Text size="sm" fw={600}>
          {p.file_id}
        </Text>
        <Text size="xs" c="dimmed">
          {p.name[lang] ?? p.name.ja}
          {p.variant ? ` · ${t("sam.ownVariant", { v: p.variant })}` : ""}
        </Text>
      </Table.Td>
      <Table.Td ff="monospace">{p.step}</Table.Td>
      <Table.Td>
        <Group gap="xs" wrap="nowrap">
          <NumberInput
            size="xs"
            w={90}
            min={0}
            max={200}
            step={1}
            decimalScale={1}
            suffix=" %"
            value={pct ?? ""}
            onChange={(v) => setPct(v === "" ? null : Number(v))}
          />
          <Text size="sm">+</Text>
          <NumberInput
            size="xs"
            w={90}
            min={0}
            max={500}
            step={2}
            allowDecimal={false}
            suffix=" px"
            value={px ?? ""}
            onChange={(v) => setPx(v === "" ? null : Number(v))}
          />
        </Group>
      </Table.Td>
      <Table.Td>
        <Group gap="xs">
          <Button
            size="xs"
            color="orange"
            leftSection={<IconDeviceFloppy size={14} />}
            disabled={!dirty || px == null || pct == null}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            {t("infer.save")}
          </Button>
          {save.isSuccess && !dirty && (
            <Text size="xs" c="green">
              {t("sam.saved")}
            </Text>
          )}
          {save.error && (
            <Text size="xs" c="red">
              {save.error.message}
            </Text>
          )}
        </Group>
      </Table.Td>
    </Table.Tr>
  );
}
