// Settings: crop rectangles of a part (e.g. the 型部 / katabu crop), set interactively on the live part image or a
// stored image. Width / height can be typed or copied from the other variant so LH and RH match exactly.
// A part's windows are saved in its part file (every station); the 日常点検 positions on this PC only
// (data/settings/<station>/parts/<part>.yaml).
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  FileButton,
  Group,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
} from "@mantine/core";
import { IconArrowBackUp, IconDeviceFloppy, IconPhoto, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, partImageUrl, type Rect4 } from "@/api/client";
import { SaveTargetBadge, usePartRefresh } from "@/components/PartFileNote";
import { normalizeRect, RoiEditor } from "@/components/RoiEditor";
import { partOptions } from "@/partLabel";

const same = (a: Rect4, b: Rect4) => a.every((v, i) => v === b[i]);

/** ``part`` / ``onPart``: a part selection shared with the area card (設定 → 検査領域). */
export function PartRegionsCard({
  sample = null,
  part: shared,
  onPart,
}: {
  sample?: string | null;
  part?: string | null;
  onPart?: (id: string | null) => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const [own, setOwn] = useState<string | null>(null);
  const part = shared !== undefined ? shared : own;
  const setPart = onPart ?? setOwn;
  const regions = useQuery({
    queryKey: ["part-regions", part],
    queryFn: () => api.partRegions(part ?? ""),
    enabled: part != null,
  });
  const steps = regions.data?.steps ?? [];
  const [stepId, setStepId] = useState<string | null>(null);
  useEffect(() => setStepId(null), [part]); // another part (also when chosen on the area card)
  const step = steps.find((s) => s.step === stepId) ?? steps[0];
  const size = (regions.data?.image_size ?? null) as [number, number] | null;
  const [draft, setDraft] = useState<Rect4 | null>(null);
  const [lock, setLock] = useState(false);
  const [zoom, setZoom] = useState<"zoom" | "full">("zoom");
  const [source, setSource] = useState<"live" | "file">("live");
  const [liveUrl, setLiveUrl] = useState<string | null>(null);
  const [fileUrl, setFileUrl] = useState<string | null>(null);
  const [imgError, setImgError] = useState(false);

  const saved = step ? (step.rect as Rect4) : null;
  const stepKey = `${part}|${step?.step}|${saved?.join(",")}`;
  // a new part / step / saved value resets the draft
  useEffect(() => setDraft(null), [stepKey]);
  useEffect(() => {
    if (part) {
      setImgError(false);
      setLiveUrl(partImageUrl(part, 4096, sample));
    }
  }, [part, sample]);
  useEffect(() => () => (fileUrl ? URL.revokeObjectURL(fileUrl) : undefined), [fileUrl]);

  const rect = draft ?? saved;
  const dirty = rect != null && saved != null && !same(rect, saved);
  const refresh = usePartRefresh();
  const fileMode = regions.data?.storage === "part_file";
  const save = useMutation({
    mutationFn: (r: Rect4 | null) => api.setPartRegion(part ?? "", step?.step ?? "", r),
    onSuccess: (data) => {
      qc.setQueryData(["part-regions", part], data);
      refresh(); // the part file changed: undo count, other variants
      setDraft(null);
    },
  });

  const set = (i: number, v: number | string) => {
    if (!rect || !size) return;
    const r = [...rect] as Rect4;
    r[i] = Number(v) || 0;
    setDraft(normalizeRect(r, size));
  };
  const siblings = (regions.data?.siblings ?? []).filter((s) => step && s.rects[step.step]);
  const imageUrl = source === "live" ? (imgError ? null : liveUrl) : fileUrl;

  return (
    <Card withBorder>
      <Stack>
        <div>
          <Text fw={600}>{t("settings.regions")}</Text>
          <Text size="sm" c="dimmed">
            {t("settings.regionsHelp")}
          </Text>
        </div>
        <Group align="end">
          <Select
            label={t("models.selectPart")}
            searchable
            w={380}
            value={part}
            onChange={setPart}
            data={partOptions(
              (parts.data ?? []).filter((p) => p.valid),
              t("nav.dailyCheck"),
            )}
          />
          {steps.length > 1 && (
            <SegmentedControl
              value={step?.step ?? ""}
              onChange={setStepId}
              data={steps.map((s) => ({ value: s.step, label: s.step }))}
            />
          )}
        </Group>
        {regions.error && <Alert color="red">{String(regions.error)}</Alert>}
        {part && regions.data && steps.length === 0 && <Text c="dimmed">{t("settings.regionsNone")}</Text>}
        {step && rect && size && (
          <>
            <Group justify="space-between">
              <Group gap="xs">
                <Badge variant="light">{step.step_type}</Badge>
                {step.model && <Badge variant="outline">{step.model}</Badge>}
                {fileMode ? (
                  <SaveTargetBadge storage="part_file" appliesTo={step.applies_to} local={step.local} />
                ) : step.local ? (
                  <Badge>{t("settings.regionLocal")}</Badge>
                ) : (
                  <Badge color="gray">{t("settings.regionDefault")}</Badge>
                )}
                {dirty && <Badge color="orange">{t("calib.adjUnsaved")}</Badge>}
              </Group>
              <Group gap="xs">
                <SegmentedControl
                  size="xs"
                  value={source}
                  onChange={(v) => setSource(v as "live" | "file")}
                  data={[
                    {
                      value: "live",
                      label: sample ? t("settings.regionSaved") : t("settings.regionLive"),
                    },
                    { value: "file", label: t("settings.regionFile") },
                  ]}
                />
                {source === "live" ? (
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<IconRefresh size={14} />}
                    onClick={() => {
                      setImgError(false);
                      setLiveUrl(partImageUrl(part ?? "", 4096, sample));
                    }}
                  >
                    {t("common.refresh")}
                  </Button>
                ) : (
                  <FileButton
                    accept="image/png,image/jpeg,image/bmp"
                    onChange={(f) => f && setFileUrl(URL.createObjectURL(f))}
                  >
                    {(props) => (
                      <Button size="xs" variant="default" leftSection={<IconPhoto size={14} />} {...props}>
                        {t("settings.regionPick")}
                      </Button>
                    )}
                  </FileButton>
                )}
                <SegmentedControl
                  size="xs"
                  value={zoom}
                  onChange={(v) => setZoom(v as "zoom" | "full")}
                  data={[
                    { value: "zoom", label: t("settings.regionZoom") },
                    { value: "full", label: t("settings.regionFull") },
                  ]}
                />
              </Group>
            </Group>
            {source === "live" && imgError && <Alert color="yellow">{t("settings.regionNoLive")}</Alert>}
            {/* hidden probe: tells whether the live image can be fetched (calibration / cameras ready) */}
            {source === "live" && liveUrl && !imgError && (
              <img src={liveUrl} alt="" style={{ display: "none" }} onError={() => setImgError(true)} />
            )}
            <RoiEditor
              imageUrl={imageUrl}
              size={size}
              rect={rect}
              onChange={setDraft}
              lockSize={lock}
              zoom={zoom === "zoom"}
              height={zoom === "zoom" ? 560 : 360}
              ghosts={
                same(rect, step.recipe_rect as Rect4)
                  ? []
                  : [
                      {
                        rect: step.recipe_rect as Rect4,
                        label: t("settings.regionDefault"),
                      },
                    ]
              }
            />
            <SimpleGrid cols={{ base: 2, sm: 4 }}>
              {(["X", "Y", t("settings.regionW"), t("settings.regionH")] as const).map((label, i) => (
                <NumberInput
                  key={label}
                  label={label}
                  value={rect[i]}
                  min={i < 2 ? 0 : 1}
                  max={i % 2 === 0 ? size[0] : size[1]}
                  onChange={(v) => set(i, v)}
                  disabled={lock && i >= 2}
                  suffix=" px"
                />
              ))}
            </SimpleGrid>
            <Group justify="space-between">
              <Group gap="md">
                <Checkbox
                  label={t("settings.regionLock")}
                  checked={lock}
                  onChange={(e) => setLock(e.currentTarget.checked)}
                />
                {siblings.map((s) => {
                  const o = s.rects[step.step] as Rect4;
                  return (
                    <Button
                      key={s.recipe_id}
                      size="xs"
                      variant="light"
                      onClick={() => setDraft(normalizeRect([rect[0], rect[1], o[2], o[3]], size))}
                      disabled={o[2] === rect[2] && o[3] === rect[3]}
                    >
                      {t("settings.regionCopySize", {
                        id: s.recipe_id,
                        w: o[2],
                        h: o[3],
                      })}
                    </Button>
                  );
                })}
              </Group>
              <Group gap="xs">
                <Button
                  variant="default"
                  leftSection={<IconArrowBackUp size={16} />}
                  disabled={!dirty}
                  onClick={() => setDraft(null)}
                >
                  {t("calib.adjRevert")}
                </Button>
                <Button variant="default" disabled={!step.local || save.isPending} onClick={() => save.mutate(null)}>
                  {fileMode ? t("partFile.discardOne") : t("settings.regionReset")}
                </Button>
                <Button
                  leftSection={<IconDeviceFloppy size={16} />}
                  disabled={!dirty}
                  loading={save.isPending}
                  onClick={() => save.mutate(rect)}
                >
                  {fileMode ? t("partFile.saveFile") : t("settings.regionSave")}
                </Button>
              </Group>
            </Group>
            <Text size="xs" c="dimmed">
              {t("settings.regionDefaultValue", {
                rect: (step.recipe_rect as Rect4).join(", "),
                w: size[0],
                h: size[1],
              })}
              {fileMode
                ? ` · ${t("partFile.savedIn", { file: regions.data?.part_file ?? "?" })}`
                : regions.data?.file
                  ? ` · ${regions.data.file}`
                  : ""}
            </Text>
            {save.error && <Alert color="red">{String(save.error)}</Alert>}
          </>
        )}
      </Stack>
    </Card>
  );
}
