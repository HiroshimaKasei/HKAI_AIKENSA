// 設定 → SAM 2: the SAM 2 model of this PC (parts that outline with SAM, e.g. the 日常点検 gauge). The program
// downloads the chosen model itself (config/models/sam2.yaml: Hugging Face → Meta → ultralytics) and links it
// to every SAM slot; a failed download is shown with every source's reason and links nothing. Below: every
// part's box expansion before SAM (margin % + px of its sam_refine step), saved into the part file, with a
// プレビュー: the part's recipe on the live cameras with the values as typed (not saved), the result image
// showing the border given to SAM (dashed yellow), the mask outline and the rectangle measured (white).
import {
  Alert,
  Badge,
  Box,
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
import {
  IconArrowBackUp,
  IconCloudDownload,
  IconDeviceFloppy,
  IconEye,
  IconPlayerStop,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { localText, type Lang, uiLang } from "@/i18n";
import { Link } from "react-router-dom";
import { api, type InspectionTest, type SamPartStep, type SamSettings } from "@/api/client";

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
  const lang = uiLang(i18n.language);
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
    return m ? (localText(m.label, lang) ?? m.id) : (id ?? "");
  };
  const options = data.models.map((m) => ({
    value: m.id,
    label: `${localText(m.label, lang) ?? m.id} — ${t("sam.size", { n: m.size_mb })} · ${t(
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
  const lang = uiLang(i18n.language);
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

function ExpansionRow({ p, lang }: { p: SamPartStep; lang: Lang }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  // the positions (variants) this value applies to: the preview runs one of them
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts, staleTime: 30000 });
  const positions = p.variant
    ? [p.recipe_id]
    : (parts.data ?? [])
        .filter((r) => r.valid && (r.id === p.file_id || r.id.startsWith(`${p.file_id}/`)))
        .map((r) => r.id);
  const [pos, setPos] = useState(p.recipe_id);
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
  const reset = useMutation({
    mutationFn: () => api.resetPartInference(p.recipe_id, p.step),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["samSettings"] });
      void qc.invalidateQueries({ queryKey: ["part-inference"] });
    },
  });
  // the values as typed, not saved: the result image shows the border they give
  const preview = useMutation({
    mutationFn: () =>
      api.testPart(pos, { kind: "canvas" }, { [p.step]: { margin_px: px ?? 0, margin: (pct ?? 0) / 100 } }),
  });
  return (
    <Fragment>
      <Table.Tr style={dirty ? { background: "var(--mantine-color-orange-light)" } : undefined}>
        <Table.Td>
          <Text size="sm" fw={600}>
            {p.file_id}
          </Text>
          <Text size="xs" c="dimmed">
            {localText(p.name, lang)}
            {p.variant ? ` · ${t("sam.ownVariant", { v: p.variant })}` : ""}
          </Text>
          {p.builtin && (
            <Group gap={6} mt={2}>
              <Badge size="xs" variant={p.local ? "filled" : "light"} color={p.local ? "orange" : "gray"}>
                {p.local ? t("sam.local") : t("sam.program")}
              </Badge>
              {p.local && (
                <Text size="xs" c="dimmed">
                  {t("sam.programValue", {
                    pct: p.program_margin != null ? Math.round(p.program_margin * 1000) / 10 : "—",
                    px: p.program_margin_px ?? "—",
                  })}
                </Text>
              )}
            </Group>
          )}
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
              {p.builtin ? t("infer.savePc") : t("infer.save")}
            </Button>
            {p.builtin && p.local && (
              <Button
                size="xs"
                variant="default"
                leftSection={<IconArrowBackUp size={14} />}
                disabled={dirty}
                loading={reset.isPending}
                onClick={() => reset.mutate()}
              >
                {t("infer.toProgram")}
              </Button>
            )}
            {save.isSuccess && !dirty && (
              <Text size="xs" c="green">
                {t("sam.saved")}
              </Text>
            )}
            {(save.error ?? reset.error) && (
              <Text size="xs" c="red">
                {(save.error ?? reset.error)?.message}
              </Text>
            )}
            <Button
              size="xs"
              variant="light"
              leftSection={<IconEye size={14} />}
              disabled={px == null || pct == null}
              loading={preview.isPending}
              onClick={() => preview.mutate()}
            >
              {t("sam.preview")}
            </Button>
          </Group>
        </Table.Td>
      </Table.Tr>
      {(preview.data || preview.error || preview.isPending) && (
        <Table.Tr>
          <Table.Td colSpan={4}>
            <Stack gap={6}>
              <Group gap="sm">
                {positions.length > 1 && (
                  <Select
                    size="xs"
                    w={260}
                    data={positions.map((r) => ({ value: r, label: r }))}
                    value={pos}
                    onChange={(v) => {
                      if (!v) return;
                      setPos(v);
                      preview.reset();
                    }}
                    allowDeselect={false}
                  />
                )}
                <Text size="xs" c="dimmed">
                  {t("sam.previewHelp")}
                </Text>
                <Button
                  component={Link}
                  to={`/engineering/detection?part=${encodeURIComponent(pos)}`}
                  size="xs"
                  variant="subtle"
                >
                  {t("sam.openViewer")}
                </Button>
              </Group>
              {preview.error && (
                <Text size="sm" c="red">
                  {preview.error.message}
                </Text>
              )}
              {preview.data && <SamPreview res={preview.data} step={p.step} />}
            </Stack>
          </Table.Td>
        </Table.Tr>
      )}
    </Fragment>
  );
}

/** The result image, tall enough to see the border, scrolled to the gauge (the shared crop is very wide). */
function SamPreview({ res, step }: { res: InspectionTest; step: string }) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const box = useRef<HTMLDivElement>(null);
  const out = res.trace.find((s) => s.id === step)?.output as
    | { sam?: { prompt: number[]; used: boolean }[] }
    | null
    | undefined;
  const border = out?.sam?.[0];
  const values = (res.measurements as { values?: number[] }).values ?? [];
  const centre = () => {
    const el = box.current;
    const img = el?.querySelector("img");
    if (!el || !img || !border || !res.image_size[0]) return;
    const x = ((border.prompt[0]! + border.prompt[2]!) / 2) * (img.clientWidth / res.image_size[0]);
    el.scrollLeft = x - el.clientWidth / 2;
  };
  return (
    <Stack gap={4}>
      <Group gap="sm">
        <Badge color={res.status === "OK" ? "green" : res.status === "NG" ? "red" : "orange"}>{res.status}</Badge>
        {res.reason && <Text size="sm">{localText(res.message, lang) ?? res.reason}</Text>}
        {values.length > 0 && <Text size="sm">{values.map((v) => `${v} mm`).join(" · ")}</Text>}
        {border && !border.used && (
          <Badge color="orange" variant="light">
            {t("sam.maskNotUsed")}
          </Badge>
        )}
        {!border && (
          <Text size="sm" c="dimmed">
            {t("sam.noBorder")}
          </Text>
        )}
      </Group>
      {res.image_jpeg_b64 && (
        <Box ref={box} style={{ overflowX: "auto", background: "#111", borderRadius: 6 }}>
          <img
            src={`data:image/jpeg;base64,${res.image_jpeg_b64}`}
            alt="preview"
            onLoad={centre}
            style={{ height: 420, width: "auto", maxWidth: "none", display: "block" }}
          />
        </Box>
      )}
      <Text size="xs" c="dimmed">
        {t("sam.legend")}
      </Text>
    </Stack>
  );
}
