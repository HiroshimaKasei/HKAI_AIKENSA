// 切り出しツール: the windows ("sub-crops") of a part. A step can look at only part of the part image, e.g. the
// 型部 (katabu) detector of 828387YA6A sees a 480 × 240 px window near the katabu clip (legacy part registry
// `katabu_crop`; recipe `roi: { rect: [x, y, w, h] }`). Here the engineer sees every window on the part image,
// moves / resizes one, runs the recipe up to that step on the window being tried and sees what the model
// finds in it, then saves it for this PC or copies the recipe text for the part file.
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  CopyButton,
  Group,
  Image,
  Loader,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import {
  IconArrowBackUp,
  IconCheck,
  IconCopy,
  IconDeviceFloppy,
  IconPlayerPlay,
  IconRefresh,
} from "@tabler/icons-react";

import { api, partImageUrl, type RegionTest, type WindowStep } from "@/api/client";
import { CanvasSourcePicker } from "@/components/CanvasSourcePicker";
import { SaveTargetBadge, usePartRefresh } from "@/components/PartFileNote";
import { partOptions } from "@/partLabel";

type Rect4 = [number, number, number, number];
const COLORS = ["#22b8cf", "#fab005", "#40c057", "#e64980", "#7950f2", "#fd7e14"];
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function CropToolPage() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const valid = (parts.data ?? []).filter((p) => p.valid && p.kind !== "daily_check");
  const [part, setPart] = useState<string | null>(null);
  const [sample, setSample] = useState<string | null>(null);
  const [stamp, setStamp] = useState(0);
  const regions = useQuery({
    queryKey: ["part-regions", part],
    queryFn: () => api.partRegions(part ?? ""),
    enabled: part != null,
  });
  const data = regions.data;
  const windows = data?.windows ?? [];
  const [stepId, setStepId] = useState<string | null>(null);
  useEffect(() => {
    // the first window step (else the first model step) of a newly chosen part
    const w = data?.windows ?? [];
    setStepId((cur) =>
      cur && w.some((x) => x.step === cur) ? cur : ((w.find((x) => x.kind === "rect") ?? w[0])?.step ?? null),
    );
  }, [data?.recipe_id]);
  const sel = windows.find((w) => w.step === stepId) ?? null;
  const fileRect = (data?.steps.find((s) => s.step === stepId)?.recipe_rect ?? null) as Rect4 | null;
  const local = data?.steps.find((s) => s.step === stepId)?.local ?? false;
  const appliesTo = data?.steps.find((s) => s.step === stepId)?.applies_to ?? [];
  const fileMode = data?.storage === "part_file";
  const refresh = usePartRefresh();

  const [draft, setDraft] = useState<Rect4 | null>(null);
  useEffect(() => setDraft(null), [part, stepId, sel?.rect?.join(",")]);
  const rect = draft ?? ((sel?.rect ?? null) as Rect4 | null);
  const dirty = draft != null && sel?.rect != null && draft.join(",") !== sel.rect.join(",");
  const [iw, ih] = (data?.image_size ?? [1, 1]) as [number, number];

  const imgUrl = useMemo(() => (part ? partImageUrl(part, 2400, sample) : null), [part, sample, stamp]);
  const [imgError, setImgError] = useState(false);
  useEffect(() => setImgError(false), [imgUrl]);

  const [result, setResult] = useState<RegionTest | null>(null);
  useEffect(() => setResult(null), [part, stepId, sample]);
  const test = useMutation({
    mutationFn: () => api.testRegion(part ?? "", stepId ?? "", dirty ? rect : null, sample),
    onSuccess: setResult,
  });
  const save = useMutation({
    mutationFn: (r: Rect4 | null) => api.setPartRegion(part ?? "", stepId ?? "", r),
    onSuccess: (d) => {
      qc.setQueryData(["part-regions", part], d);
      refresh();
      setDraft(null);
    },
  });

  const clamp = (r: Rect4): Rect4 => {
    const w = Math.max(8, Math.min(Math.round(r[2]), iw));
    const h = Math.max(8, Math.min(Math.round(r[3]), ih));
    return [Math.max(0, Math.min(Math.round(r[0]), iw - w)), Math.max(0, Math.min(Math.round(r[1]), ih - h)), w, h];
  };
  const set = (i: number, v: number | string) => {
    if (!rect) return;
    const r = [...rect] as Rect4;
    r[i] = Number(v) || 0;
    setDraft(clamp(r));
  };
  const moveTo = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!rect || sel?.kind !== "rect") return;
    const box = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - box.left) / box.width) * iw;
    const y = ((e.clientY - box.top) / box.height) * ih;
    setDraft(clamp([x - rect[2] / 2, y - rect[3] / 2, rect[2], rect[3]]));
  };

  const variant = part?.includes("/") ? part.split("/")[1] : null;
  const r = rect ?? [0, 0, 0, 0];
  const snippetAll = `- { id: ${stepId}, ..., roi: { rect: [${r.join(", ")}] } }`;
  const snippetVariant = `variants:\n  ${variant}:\n    steps:\n      ${stepId}: { roi: { rect: [${r.join(", ")}] } }`;

  const u = Math.max(iw, ih) / 120; // drawing unit in part-image px
  const area = (w: WindowStep): Rect4 | null => {
    if (w.kind === "rect") return (w.step === stepId ? rect : (w.rect as Rect4 | null)) ?? null;
    if (w.kind === "strip" && w.px)
      return w.strip === "left" ? [0, 0, Math.min(w.px, iw), ih] : [Math.max(0, iw - w.px), 0, Math.min(w.px, iw), ih];
    return null;
  };

  // Windows that start at about the same place (e.g. several steps on the same end strip) would draw their
  // frames on the same line and their names on top of each other: each gets a slot, its frame is inset by
  // the slot and its name is stacked below the earlier ones.
  const drawn = windows.flatMap((w, i) => {
    const a = area(w);
    return a ? [{ w, i, a }] : [];
  });
  const slots = drawn.map(
    ({ a }, k) =>
      drawn.slice(0, k).filter(({ a: b }) => Math.abs(b[0] - a[0]) < iw * 0.06 && Math.abs(b[1] - a[1]) < ih * 0.2)
        .length,
  );
  const colorOf = (step: string, i: number) => (step === stepId && dirty ? "#fab005" : COLORS[i % COLORS.length]);

  return (
    <Stack>
      <div>
        <Title order={2}>{t("crop.title")}</Title>
        <Text c="dimmed" size="sm">
          {t("crop.help")}
        </Text>
      </div>
      <Card withBorder>
        <Group align="end" wrap="wrap">
          <Select
            label={t("crop.part")}
            searchable
            w={480}
            value={part}
            onChange={setPart}
            data={partOptions(valid)}
            nothingFoundMessage="—"
          />
          <CanvasSourcePicker value={sample} onChange={setSample} />
          <Button
            variant="subtle"
            leftSection={<IconRefresh size={16} />}
            onClick={() => setStamp((s) => s + 1)}
            disabled={!part}
          >
            {t("crop.reload")}
          </Button>
        </Group>
      </Card>

      {regions.isLoading && <Loader size="sm" />}
      {regions.error && <Alert color="red">{errText(regions.error)}</Alert>}
      {data && windows.length === 0 && <Alert color="gray">{t("crop.noWindows")}</Alert>}

      {data && windows.length > 0 && (
        <>
          <Card withBorder>
            <Stack gap="xs">
              <Text fw={600}>{t("crop.imageTitle", { w: iw, h: ih })}</Text>
              <div
                style={{
                  position: "relative",
                  width: "100%",
                  aspectRatio: `${iw} / ${ih}`,
                  background: "#111",
                  borderRadius: 4,
                }}
              >
                {imgUrl && !imgError && (
                  <img
                    src={imgUrl}
                    alt=""
                    onError={() => setImgError(true)}
                    style={{
                      position: "absolute",
                      inset: 0,
                      width: "100%",
                      height: "100%",
                      objectFit: "fill",
                    }}
                  />
                )}
                {imgError && (
                  <Text c="dimmed" size="sm" style={{ position: "absolute", top: 8, left: 12 }}>
                    {t("crop.noImage")}
                  </Text>
                )}
                <svg
                  viewBox={`0 0 ${iw} ${ih}`}
                  preserveAspectRatio="none"
                  onClick={moveTo}
                  style={{
                    position: "absolute",
                    inset: 0,
                    width: "100%",
                    height: "100%",
                    cursor: sel?.kind === "rect" ? "crosshair" : "default",
                  }}
                >
                  {drawn.map(({ w, i, a: a0 }, k) => {
                    const on = w.step === stepId;
                    const color = colorOf(w.step, i);
                    const d = Math.min((slots[k] ?? 0) * u * 0.45, a0[2] / 4, a0[3] / 4); // inset: nested frames
                    const a: Rect4 = [a0[0] + d, a0[1] + d, a0[2] - 2 * d, a0[3] - 2 * d];
                    return (
                      <g
                        key={w.step}
                        onClick={(e) => {
                          if (!on) {
                            e.stopPropagation();
                            setStepId(w.step);
                          }
                        }}
                        style={{ cursor: on ? undefined : "pointer" }}
                      >
                        <rect
                          x={a[0]}
                          y={a[1]}
                          width={a[2]}
                          height={a[3]}
                          fill={on ? "rgba(255,255,255,0.10)" : "rgba(0,0,0,0.0001)"}
                          stroke={color}
                          strokeWidth={on ? u * 0.5 : u * 0.25}
                          strokeDasharray={w.kind === "strip" ? `${u} ${u * 0.6}` : undefined}
                        />
                      </g>
                    );
                  })}
                  {sel?.kind === "rect" && fileRect && rect && fileRect.join(",") !== rect.join(",") && (
                    <rect
                      x={fileRect[0]}
                      y={fileRect[1]}
                      width={fileRect[2]}
                      height={fileRect[3]}
                      fill="none"
                      stroke="#adb5bd"
                      strokeWidth={u * 0.2}
                      strokeDasharray={`${u} ${u * 0.6}`}
                    />
                  )}
                </svg>
                {/* step names: small tags in screen px (not scaled with the very wide image), stacked per corner */}
                {drawn.map(({ w, i, a }, k) => (
                  <div
                    key={`label-${w.step}`}
                    onClick={() => setStepId(w.step)}
                    title={w.step}
                    style={{
                      position: "absolute",
                      left: `calc(${(a[0] / iw) * 100}% + 4px)`,
                      top: `calc(${(a[1] / ih) * 100}% + ${4 + (slots[k] ?? 0) * 20}px)`,
                      background: colorOf(w.step, i),
                      color: "#fff",
                      fontSize: 11,
                      fontWeight: 700,
                      lineHeight: "16px",
                      padding: "0 5px",
                      borderRadius: 3,
                      whiteSpace: "nowrap",
                      cursor: "pointer",
                      outline: w.step === stepId ? "2px solid #fff" : undefined,
                      textShadow: "0 0 2px #000",
                      zIndex: 1,
                    }}
                  >
                    {w.step}
                  </div>
                ))}
              </div>
              <Text size="xs" c="dimmed">
                {t("crop.imageHelp")}
              </Text>
            </Stack>
          </Card>

          <SimpleGrid cols={{ base: 1, lg: 2 }}>
            <Card withBorder>
              <Stack gap="xs">
                <Text fw={600}>{t("crop.windows")}</Text>
                <Table highlightOnHover verticalSpacing={4}>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>{t("crop.step")}</Table.Th>
                      <Table.Th>{t("crop.model")}</Table.Th>
                      <Table.Th>{t("crop.area")}</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {windows.map((w, i) => (
                      <Table.Tr
                        key={w.step}
                        onClick={() => setStepId(w.step)}
                        style={{ cursor: "pointer" }}
                        bg={w.step === stepId ? "var(--mantine-color-default-hover)" : undefined}
                      >
                        <Table.Td>
                          <Group gap={6} wrap="nowrap">
                            <span
                              style={{
                                width: 10,
                                height: 10,
                                borderRadius: 2,
                                background: COLORS[i % COLORS.length],
                                display: "inline-block",
                              }}
                            />
                            <Text size="sm" fw={w.step === stepId ? 700 : 400}>
                              {w.step}
                            </Text>
                            <Text size="xs" c="dimmed">
                              {w.step_type}
                            </Text>
                            {!w.enabled && (
                              <Badge size="xs" color="gray">
                                {t("crop.disabled")}
                              </Badge>
                            )}
                          </Group>
                        </Table.Td>
                        <Table.Td>
                          <Text size="sm">{w.model ?? "—"}</Text>
                        </Table.Td>
                        <Table.Td>
                          <Text size="sm">
                            {w.kind === "rect"
                              ? `[${(w.rect ?? []).join(", ")}]`
                              : w.kind === "strip"
                                ? t("crop.strip", {
                                    side: t(`crop.side.${w.strip ?? "left"}`),
                                    px: w.px,
                                  })
                                : w.kind === "around"
                                  ? t("crop.around", {
                                      source: w.source ?? "?",
                                      px: w.px ?? "?",
                                    })
                                  : t("crop.full")}
                          </Text>
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>

                {sel?.kind === "rect" && rect && (
                  <>
                    <SimpleGrid cols={4} spacing="xs">
                      {(["x", "y", "w", "h"] as const).map((n, i) => (
                        <NumberInput
                          key={n}
                          label={n}
                          value={rect[i]}
                          min={0}
                          step={i < 2 ? 10 : 20}
                          onChange={(v) => set(i, v)}
                        />
                      ))}
                    </SimpleGrid>
                    <Group gap="xs">
                      <Button
                        leftSection={<IconDeviceFloppy size={16} />}
                        disabled={!dirty}
                        loading={save.isPending}
                        onClick={() => save.mutate(rect)}
                      >
                        {fileMode ? t("crop.saveFile") : t("crop.savePc")}
                      </Button>
                      {dirty && (
                        <Button variant="default" onClick={() => setDraft(null)}>
                          {t("parts.discard")}
                        </Button>
                      )}
                      {local && (
                        <Button
                          variant="light"
                          leftSection={<IconArrowBackUp size={16} />}
                          loading={save.isPending}
                          onClick={() => save.mutate(null)}
                        >
                          {fileMode ? t("partFile.discardOne") : t("crop.backToFile")}
                        </Button>
                      )}
                      {fileMode ? (
                        <SaveTargetBadge storage="part_file" appliesTo={appliesTo} local={local} />
                      ) : (
                        <Badge variant="light" color={local ? "blue" : "gray"}>
                          {local ? t("crop.localValue") : t("crop.fileValue")}
                        </Badge>
                      )}
                      {fileRect && (
                        <Text size="xs" c="dimmed">
                          {t("crop.fileRect")}: [{fileRect.join(", ")}]
                        </Text>
                      )}
                    </Group>
                    {save.error && <Alert color="red">{errText(save.error)}</Alert>}
                    <Text size="sm" fw={500} mt="xs">
                      {t("crop.recipeTitle")}
                    </Text>
                    <Text size="xs" c="dimmed">
                      {t("crop.recipeHelp")}
                    </Text>
                    {[snippetAll, ...(variant ? [snippetVariant] : [])].map((s, i) => (
                      <Group key={i} gap="xs" align="start" wrap="nowrap">
                        <Code block style={{ flex: 1 }}>
                          {(i === 0 ? `# ${t("crop.recipeAll")}\n` : `# ${t("crop.recipeVariant", { v: variant })}\n`) +
                            s}
                        </Code>
                        <CopyButton value={s}>
                          {({ copied, copy }) => (
                            <Button
                              size="xs"
                              variant="subtle"
                              onClick={copy}
                              leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                            >
                              {copied ? t("crop.copied") : t("crop.copy")}
                            </Button>
                          )}
                        </CopyButton>
                      </Group>
                    ))}
                  </>
                )}
                {sel && sel.kind !== "rect" && (
                  <Text size="sm" c="dimmed">
                    {sel.kind === "strip"
                      ? t("crop.stripHelp")
                      : sel.kind === "around"
                        ? t("crop.aroundHelp")
                        : t("crop.fullHelp")}
                  </Text>
                )}
              </Stack>
            </Card>

            <Card withBorder>
              <Stack gap="xs">
                <Group justify="space-between">
                  <Text fw={600}>{t("crop.testTitle")}</Text>
                  <Button
                    leftSection={<IconPlayerPlay size={16} />}
                    loading={test.isPending}
                    disabled={!sel}
                    onClick={() => test.mutate()}
                  >
                    {dirty ? t("crop.testDraft") : t("crop.test")}
                  </Button>
                </Group>
                <Text size="xs" c="dimmed">
                  {t("crop.testHelp")}
                </Text>
                {test.error && <Alert color="red">{errText(test.error)}</Alert>}
                {result && (
                  <>
                    {result.error && (
                      <Alert color="orange" title={t("crop.testError")}>
                        {result.error}
                      </Alert>
                    )}
                    <Image
                      src={`data:image/jpeg;base64,${result.image_jpeg_b64}`}
                      alt=""
                      radius="sm"
                      style={{
                        maxHeight: 420,
                        objectFit: "contain",
                        objectPosition: "left",
                        imageRendering: "auto",
                      }}
                    />
                    <Text size="xs" c="dimmed">
                      {t("crop.testWindow", {
                        r: result.region.join(", "),
                        ms: Math.round(result.ms),
                      })}
                    </Text>
                    {result.detections.length === 0 ? (
                      <Text size="sm">{t("crop.nothing")}</Text>
                    ) : (
                      <Table verticalSpacing={2}>
                        <Table.Thead>
                          <Table.Tr>
                            <Table.Th>{t("crop.found")}</Table.Th>
                            <Table.Th>{t("crop.conf")}</Table.Th>
                            <Table.Th>{t("crop.where")}</Table.Th>
                          </Table.Tr>
                        </Table.Thead>
                        <Table.Tbody>
                          {result.detections.map((d, i) => (
                            <Table.Tr key={i}>
                              <Table.Td>{d.label ? `${d.label} (${d.name})` : d.name}</Table.Td>
                              <Table.Td>{d.conf == null ? "—" : d.conf.toFixed(2)}</Table.Td>
                              <Table.Td>
                                {d.box
                                  ? `[${d.box.map((v) => Math.round(v)).join(", ")}]`
                                  : d.point
                                    ? `(${d.point.map((v) => Math.round(v)).join(", ")})`
                                    : "—"}
                              </Table.Td>
                            </Table.Tr>
                          ))}
                        </Table.Tbody>
                      </Table>
                    )}
                  </>
                )}
              </Stack>
            </Card>
          </SimpleGrid>
        </>
      )}
    </Stack>
  );
}
