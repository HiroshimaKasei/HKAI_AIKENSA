// 検出ビューア: run a part's recipe on one image and look at what every step found (detections with class and
// confidence, measured pitches, checks, classifier results) and the annotated image - without inspecting:
// nothing goes to the results, counters, PLC or MySQL. Image: the live cameras, a saved merged canvas
// (データ収集 / 合成のデータ保存) or a file (a part image or a whole canvas).
import {
  Alert,
  Badge,
  Button,
  Card,
  FileInput,
  Grid,
  Group,
  Image,
  Loader,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconFocus2, IconPhoto } from "@tabler/icons-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { PartSelect } from "@/components/PartSelect";
import { localText, uiLang } from "@/i18n";
import { useSearchParams } from "react-router-dom";
import { api, type InferenceValues, type InspectionTest, type TestSource } from "@/api/client";
import { InferenceSettingsCard } from "@/components/InferenceSettingsCard";
import { partOptions } from "@/partLabel";

type Kind = TestSource["kind"];
type Out = Record<string, unknown> & { type?: string };
type Det = { box: number[]; cls: number; name: string; conf: number; center: number[] };
type Item = { index: number; label: string | null; conf: number | null; outcome?: string | null };

const VERDICT_COLOR: Record<string, string> = { OK: "green", NG: "red", RECHECK: "orange" };
const fmt = (v: unknown) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : String(v));

/** One line about a step's output (the table shows the details). */
function summary(o: Out | null | undefined, t: (k: string, o?: Record<string, unknown>) => string): string {
  if (!o) return "—";
  switch (o.type) {
    case "detections":
      return t("detect.found", { n: o.count as number });
    case "check":
      return o.ok ? "OK" : "NG";
    case "presence":
      return o.present ? t("detect.present") : t("detect.absent");
    case "scalar":
      return o.value == null ? "—" : fmt(o.value);
    case "measurements":
      return ((o.values as unknown[]) ?? []).map((v) => (v == null ? "—" : fmt(v))).join(" · ");
    case "classified":
      return ((o.items as Item[]) ?? []).map((i) => i.label ?? "?").join(" · ") || "—";
    case "point": {
      const p = o.point as { x?: number; y?: number } | null;
      return p ? `(${fmt(p.x)}, ${fmt(p.y)})` : t("detect.absent");
    }
    default:
      return o.type ?? "—";
  }
}

export function DetectionPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const part = params.get("part");
  const setPart = (v: string | null) => setParams(v ? { part: v } : {}, { replace: true });
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const info = parts.data?.find((p) => p.id === part);
  const [kind, setKind] = useState<Kind>("canvas");
  const [sample, setSample] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileIs, setFileIs] = useState<"part" | "canvas">("part");
  // unsaved model settings: 検出する runs with them, 保存 writes them into the part file
  const [draft, setDraft] = useState<InferenceValues>({});
  const samples = useQuery({
    queryKey: ["merge-samples", info?.profile],
    queryFn: () => api.mergeSamples(info?.profile ?? ""),
    enabled: kind === "sample" && !!info?.profile,
  });
  const run = useMutation({
    mutationFn: () => {
      const src: TestSource =
        kind === "sample"
          ? { kind, sample: sample ?? "" }
          : kind === "upload"
            ? { kind, file: file!, is: fileIs }
            : { kind: "canvas" };
      return api.testPart(part ?? "", src, draft).then((r) => ({ r, trial: Object.keys(draft).length > 0 }));
    },
  });
  const ready = !!part && (kind === "canvas" || (kind === "sample" && !!sample) || (kind === "upload" && !!file));

  return (
    <Stack>
      <Title order={2}>{t("nav.detection")}</Title>
      <Text c="dimmed" size="sm">
        {t("detect.help")}
      </Text>
      <Card withBorder>
        <Group align="flex-end" wrap="wrap">
          <PartSelect
            label={t("detect.part")}
            w={420}
            value={part}
            onChange={(v) => {
              setPart(v);
              setSample(null);
              setDraft({});
              run.reset();
            }}
            data={partOptions(
              (parts.data ?? []).filter((p) => p.valid),
              t("nav.dailyCheck"),
            )}
          />
          <Stack gap={4}>
            <Text size="sm" fw={500}>
              {t("detect.source")}
            </Text>
            <SegmentedControl
              value={kind}
              onChange={(v) => setKind(v as Kind)}
              data={[
                { value: "canvas", label: t("detect.srcLive") },
                { value: "sample", label: t("detect.srcSample") },
                { value: "upload", label: t("detect.srcFile") },
              ]}
            />
          </Stack>
          {kind === "sample" && (
            <Select
              label={t("detect.sample")}
              w={280}
              value={sample}
              onChange={setSample}
              disabled={!info}
              placeholder={samples.data?.length === 0 ? t("detect.noSamples") : undefined}
              data={(samples.data ?? []).map((s) => ({
                value: s.name,
                label: s.saved_at.replace("T", " ").slice(0, 19),
              }))}
            />
          )}
          {kind === "upload" && (
            <>
              <FileInput
                label={t("detect.file")}
                w={260}
                accept="image/png,image/jpeg,image/bmp"
                leftSection={<IconPhoto size={16} />}
                value={file}
                onChange={setFile}
                clearable
              />
              <Stack gap={4}>
                <Text size="sm" fw={500}>
                  {t("detect.fileIs")}
                </Text>
                <SegmentedControl
                  value={fileIs}
                  onChange={(v) => setFileIs(v as "part" | "canvas")}
                  data={[
                    { value: "part", label: t("detect.isPart") },
                    { value: "canvas", label: t("detect.isCanvas") },
                  ]}
                />
              </Stack>
            </>
          )}
          <Button
            leftSection={<IconFocus2 size={18} />}
            disabled={!ready}
            loading={run.isPending}
            onClick={() => run.mutate()}
          >
            {t("detect.run")}
          </Button>
        </Group>
        <Text size="xs" c="dimmed" mt="xs">
          {t("detect.sandbox")}
        </Text>
      </Card>
      {part && <InferenceSettingsCard recipeId={part} draft={draft} onDraft={setDraft} tryHint />}
      {run.error && <Alert color="red">{run.error.message}</Alert>}
      {run.isPending && <Loader />}
      {run.data?.trial && (
        <Alert color="orange" variant="light" py={6}>
          {t("infer.ranWithDraft")}
        </Alert>
      )}
      {run.data && <TestResult r={run.data.r} />}
    </Stack>
  );
}

function TestResult({ r }: { r: InspectionTest }) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  return (
    <Stack>
      <Card withBorder>
        <Group gap="md">
          <Badge size="xl" color={VERDICT_COLOR[r.status] ?? "gray"}>
            {r.status}
          </Badge>
          {r.reason && (
            <Text fw={600}>
              {localText(r.message, lang) ?? r.reason}{" "}
              <Text span c="dimmed" ff="monospace" size="sm">
                ({r.reason})
              </Text>
            </Text>
          )}
          <Text c="dimmed" size="sm">
            {t("prod.duration", { ms: Math.round(r.duration_ms) })} · {r.image_size.join("×")} px
          </Text>
        </Group>
        <Text size="xs" c="dimmed" mt={4} ff="monospace">
          {Object.entries(r.models)
            .map(([n, sha]) => `${n} ${sha.slice(0, 10)}`)
            .join(" · ")}
        </Text>
      </Card>
      {r.image_jpeg_b64 && (
        <Card withBorder padding="xs">
          <Image src={`data:image/jpeg;base64,${r.image_jpeg_b64}`} alt="result" fit="contain" mah="60vh" />
        </Card>
      )}
      <Grid>
        <Grid.Col span={{ base: 12, xl: 5 }}>
          <Card withBorder>
            <Text fw={600} mb="xs">
              {t("detect.steps")}
            </Text>
            <Table fz="sm" verticalSpacing={4} striped>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("detect.step")}</Table.Th>
                  <Table.Th>{t("detect.type")}</Table.Th>
                  <Table.Th>{t("detect.output")}</Table.Th>
                  <Table.Th ta="right">ms</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {r.trace.map((s) => (
                  <Table.Tr key={s.id} c={s.enabled ? undefined : "dimmed"}>
                    <Table.Td ff="monospace">{s.id}</Table.Td>
                    <Table.Td ff="monospace" fz="xs">
                      {s.step}
                    </Table.Td>
                    <Table.Td>
                      {s.error ? (
                        <Text c="red" fz="xs">
                          {s.error}
                        </Text>
                      ) : s.enabled ? (
                        summary(s.output as Out | null, t)
                      ) : (
                        t("detect.disabled")
                      )}
                    </Table.Td>
                    <Table.Td ta="right">{s.ms}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Card>
        </Grid.Col>
        <Grid.Col span={{ base: 12, xl: 7 }}>
          <Stack>
            {r.trace
              .filter((s) => (s.output as Out | null)?.type === "detections")
              .map((s) => (
                <Detections key={s.id} step={s.id} items={((s.output as Out).items as Det[]) ?? []} />
              ))}
            {r.trace
              .filter((s) => (s.output as Out | null)?.type === "classified")
              .map((s) => (
                <Classified key={s.id} step={s.id} items={((s.output as Out).items as Item[]) ?? []} />
              ))}
          </Stack>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}

function Detections({ step, items }: { step: string; items: Det[] }) {
  const { t } = useTranslation();
  return (
    <Card withBorder padding="sm">
      <Text fw={600} ff="monospace" mb={4}>
        {step} · {t("detect.found", { n: items.length })}
      </Text>
      {items.length > 0 && (
        <Table fz="xs" verticalSpacing={2} striped>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>#</Table.Th>
              <Table.Th>{t("detect.class")}</Table.Th>
              <Table.Th ta="right">{t("detect.conf")}</Table.Th>
              <Table.Th ta="right">{t("detect.center")}</Table.Th>
              <Table.Th ta="right">{t("detect.size")}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {items.map((d, i) => (
              <Table.Tr key={i}>
                <Table.Td>{i + 1}</Table.Td>
                <Table.Td ff="monospace">
                  {d.cls} {d.name}
                </Table.Td>
                <Table.Td ta="right" c={d.conf < 0.5 ? "orange" : undefined}>
                  {d.conf.toFixed(3)}
                </Table.Td>
                <Table.Td ta="right" ff="monospace">
                  {d.center.map((v) => v.toFixed(0)).join(", ")}
                </Table.Td>
                <Table.Td ta="right" ff="monospace">
                  {(d.box[2]! - d.box[0]!).toFixed(0)}×{(d.box[3]! - d.box[1]!).toFixed(0)}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Card>
  );
}

function Classified({ step, items }: { step: string; items: Item[] }) {
  const { t } = useTranslation();
  return (
    <Card withBorder padding="sm">
      <Text fw={600} ff="monospace" mb={4}>
        {step}
      </Text>
      <Table fz="xs" verticalSpacing={2} striped>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>#</Table.Th>
            <Table.Th>{t("detect.class")}</Table.Th>
            <Table.Th ta="right">{t("detect.conf")}</Table.Th>
            <Table.Th>{t("detect.outcome")}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {items.map((c) => (
            <Table.Tr key={c.index}>
              <Table.Td>{c.index + 1}</Table.Td>
              <Table.Td ff="monospace">{c.label ?? "—"}</Table.Td>
              <Table.Td ta="right">{c.conf == null ? "—" : c.conf.toFixed(3)}</Table.Td>
              <Table.Td>{c.outcome ?? "—"}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}
