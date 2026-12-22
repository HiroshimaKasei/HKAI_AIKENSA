// Manual merge adjustment: nudge one camera's mapping onto the canvas (shift / scale / rotation), either for
// the whole calibration profile or for one part on top of it. The preview shows the unsaved draft.
import {
  ActionIcon,
  Loader,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Group,
  NumberInput,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconArrowBackUp,
  IconArrowDown,
  IconArrowLeft,
  IconArrowRight,
  IconArrowUp,
  IconDeviceFloppy,
  IconMinus,
  IconPlus,
  IconRotate,
  IconRotateClockwise,
  IconZoomReset,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { setLabel, setOf } from "@/cameraSets";
import { PartSelect } from "@/components/PartSelect";
import { CalibrationNotReady, type CalibTab } from "@/components/CalibrationNotReady";
import { api, type CalibrationStatus, type CanvasRect, type MergeAdjust, mergeSnapshotUrl } from "@/api/client";
import { partOptions } from "@/partLabel";

type Target = "profile" | "part";
type Step = "fine" | "coarse";

const IDENTITY: MergeAdjust = { dx: 0, dy: 0, scale: 1, rotate_deg: 0 };
// limits match domain/calibration.py MergeAdjust
const LIMITS = { dx: [-500, 500], dy: [-500, 500], scale: [0.8, 1.25], rotate_deg: [-5, 5] } as const;
const STEPS: Record<Step, MergeAdjust> = {
  fine: { dx: 1, dy: 1, scale: 0.0005, rotate_deg: 0.02 },
  coarse: { dx: 10, dy: 10, scale: 0.005, rotate_deg: 0.2 },
};
const DECIMALS: Record<keyof MergeAdjust, number> = { dx: 1, dy: 1, scale: 4, rotate_deg: 3 };

function clean(k: keyof MergeAdjust, v: number): number {
  const [lo, hi] = LIMITS[k];
  const f = 10 ** DECIMALS[k];
  return Math.round(Math.min(hi, Math.max(lo, v)) * f) / f;
}

const same = (a: MergeAdjust, b: MergeAdjust) =>
  a.dx === b.dx && a.dy === b.dy && a.scale === b.scale && a.rotate_deg === b.rotate_deg;

export const describeAdjust = (a: MergeAdjust | undefined) =>
  !a || same(a, IDENTITY)
    ? "-"
    : `dx ${a.dx} · dy ${a.dy} · ×${a.scale} · ${a.rotate_deg}°`;

interface Props {
  status: CalibrationStatus;
  profile: string;
  /** Region of the canvas to preview (full-canvas px) — put it over the seam between the cameras. */
  crop: CanvasRect;
  part: string | null;
  onPartChange: (part: string | null) => void;
  onGo?: (tab: CalibTab) => void;
}

export function MergeAdjustPanel({ status, profile, crop, part, onPartChange, onGo }: Props) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const cams = setOf(status, profile).cameras;
  const setName = setLabel(t, status.profiles.find((p) => p.name === profile) ?? { name: profile });
  const [target, setTarget] = useState<Target>(part ? "part" : "profile");
  const [camChosen, setCam] = useState(cams[0] ?? "");
  const cam = cams.includes(camChosen) ? camChosen : (cams[0] ?? ""); // another set has other cameras
  const [step, setStep] = useState<Step>("fine");
  const partFor = target === "part" ? part : null;

  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts, staleTime: 30000 });
  const partChoices = partOptions((parts.data ?? []).filter((p) => p.valid && p.profile === profile));
  const info = useQuery({
    queryKey: ["mergeAdjust", profile, part],
    queryFn: () => api.mergeAdjust(profile, part),
    retry: false,
  });
  const savedProfile = info.data?.profile_adjust[cam] ?? IDENTITY;
  const savedPart = info.data?.part_adjust[cam] ?? IDENTITY;
  const saved = target === "part" ? savedPart : savedProfile;

  const [draft, setDraft] = useState<MergeAdjust>(saved);
  const savedKey = `${target}|${cam}|${part}|${JSON.stringify(saved)}`;
  // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the saved value changes
  useEffect(() => setDraft(saved), [savedKey]);
  const dirty = !same(draft, saved);
  const blocked = target === "part" && !part;

  // debounced preview of the seam region with the draft applied
  const scale = Math.min(1, 1600 / Math.max(crop.w, 1));
  const url = useMemo(
    () =>
      mergeSnapshotUrl(profile, scale, crop, {
        part,
        draft: blocked ? null : { target, camera: cam, ...draft },
      }),
    [profile, scale, crop, part, blocked, target, cam, draft],
  );
  // fetched (not <img src>) so a refused preview shows the server's reason instead of a broken image
  const [shown, setShown] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    let blobUrl: string | null = null;
    const ctl = new AbortController();
    const id = window.setTimeout(() => {
      setLoading(true);
      fetch(url, { signal: ctl.signal })
        .then(async (res) => {
          if (!res.ok) {
            let detail = res.statusText;
            try {
              const body = (await res.json()) as { detail?: unknown };
              if (body.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
            } catch {
              /* not JSON */
            }
            throw new Error(detail || t("calib.adjPreviewError"));
          }
          blobUrl = URL.createObjectURL(await res.blob());
          setShown(blobUrl);
          setPreviewError(null);
        })
        .catch((e: unknown) => {
          if (!ctl.signal.aborted) {
            setShown(null);
            setPreviewError(e instanceof Error ? e.message : String(e));
          }
        })
        .finally(() => !ctl.signal.aborted && setLoading(false));
    }, 250);
    return () => {
      window.clearTimeout(id);
      ctl.abort();
      if (blobUrl) window.setTimeout(() => URL.revokeObjectURL(blobUrl!), 2000);
    };
  }, [url]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: () => api.setMergeAdjust(profile, cam, draft, partFor),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["mergeAdjust"] });
      void qc.invalidateQueries({ queryKey: ["mergeInfo"] });
      void qc.invalidateQueries({ queryKey: ["calibration"] });
    },
  });

  const error = save.error ?? info.error;
  const nudge = (k: keyof MergeAdjust, sign: number) =>
    setDraft((d) => ({ ...d, [k]: clean(k, d[k] + sign * STEPS[step][k]) }));
  const field = (k: keyof MergeAdjust, label: string) => (
    <NumberInput
      label={label}
      size="xs"
      value={draft[k]}
      step={STEPS[step][k]}
      decimalScale={DECIMALS[k]}
      min={LIMITS[k][0]}
      max={LIMITS[k][1]}
      onChange={(v) => setDraft((d) => ({ ...d, [k]: clean(k, Number(v) || (k === "scale" ? 1 : 0)) }))}
    />
  );
  const icon = (label: string, onClick: () => void, node: ReactNode) => (
    <Tooltip label={label}>
      <ActionIcon variant="light" size="lg" onClick={onClick} disabled={blocked} aria-label={label}>
        {node}
      </ActionIcon>
    </Tooltip>
  );

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("calib.adjTitle")}</Title>
          {dirty && <Badge color="orange">{t("calib.adjUnsaved")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t("calib.adjHelp")}
        </Text>
        <Group align="flex-end">
          <SegmentedControl
            value={target}
            onChange={(v) => setTarget(v as Target)}
            data={[
              { value: "profile", label: t("calib.adjTargetProfile", { profile: setName }) },
              { value: "part", label: t("calib.adjTargetPart") },
            ]}
          />
          {target === "part" && (
            <PartSelect
              w={360}
              placeholder={t("calib.adjPartPlaceholder")}
              nothingFoundMessage={t("calib.adjNoParts", { profile: setName })}
              data={partChoices}
              value={part}
              onChange={onPartChange}
            />
          )}
          <SegmentedControl value={cam} onChange={setCam} data={cams} />
          <SegmentedControl
            value={step}
            onChange={(v) => setStep(v as Step)}
            data={[
              { value: "fine", label: t("calib.adjFine") },
              { value: "coarse", label: t("calib.adjCoarse") },
            ]}
          />
        </Group>

        <SimpleGrid cols={{ base: 1, md: 3 }}>
          <Stack gap={4} align="center">
            <Text size="sm" fw={500}>
              {t("calib.adjShift")} ({STEPS[step].dx} px)
            </Text>
            {icon(t("calib.adjUp"), () => nudge("dy", -1), <IconArrowUp size={18} />)}
            <Group gap={4}>
              {icon(t("calib.adjLeft"), () => nudge("dx", -1), <IconArrowLeft size={18} />)}
              <Box w={34} />
              {icon(t("calib.adjRight"), () => nudge("dx", 1), <IconArrowRight size={18} />)}
            </Group>
            {icon(t("calib.adjDown"), () => nudge("dy", 1), <IconArrowDown size={18} />)}
          </Stack>
          <Stack gap="xs" align="center">
            <Text size="sm" fw={500}>
              {t("calib.adjScale")} (±{STEPS[step].scale})
            </Text>
            <Group gap={4}>
              {icon(t("calib.adjSmaller"), () => nudge("scale", -1), <IconMinus size={18} />)}
              {icon(t("calib.adjLarger"), () => nudge("scale", 1), <IconPlus size={18} />)}
            </Group>
            <Text size="sm" fw={500}>
              {t("calib.adjRotate")} (±{STEPS[step].rotate_deg}°)
            </Text>
            <Group gap={4}>
              {icon(t("calib.adjCcw"), () => nudge("rotate_deg", -1), <IconRotate size={18} />)}
              {icon(t("calib.adjCw"), () => nudge("rotate_deg", 1), <IconRotateClockwise size={18} />)}
            </Group>
          </Stack>
          <SimpleGrid cols={2} spacing="xs">
            {field("dx", "dx (px)")}
            {field("dy", "dy (px)")}
            {field("scale", t("calib.adjScale"))}
            {field("rotate_deg", `${t("calib.adjRotate")} (°)`)}
          </SimpleGrid>
        </SimpleGrid>

        <Text size="sm">
          {t("calib.adjSavedProfile", { cam })}: <b>{describeAdjust(savedProfile)}</b>
          {part && (
            <>
              {" · "}
              {t("calib.adjSavedPart", { cam, part })}: <b>{describeAdjust(savedPart)}</b>
            </>
          )}
        </Text>
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty || blocked}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            {t("calib.adjSave")}
          </Button>
          <Button variant="default" leftSection={<IconArrowBackUp size={16} />} disabled={!dirty} onClick={() => setDraft(saved)}>
            {t("calib.adjRevert")}
          </Button>
          <Button
            variant="default"
            leftSection={<IconZoomReset size={16} />}
            disabled={same(draft, IDENTITY) || blocked}
            onClick={() => setDraft(IDENTITY)}
          >
            {t("calib.adjZero")}
          </Button>
        </Group>
        {error && (
          <Alert color="red" py={6}>
            {error instanceof Error ? error.message : String(error)}
          </Alert>
        )}

        <Text size="xs" c="dimmed">
          {t("calib.adjPreview")}
        </Text>
        {previewError ? (
          <CalibrationNotReady profile={profile} message={previewError} status={status} onGo={onGo} compact />
        ) : (
          <Box bg="dark.8" style={{ borderRadius: 8, overflow: "hidden", minHeight: 80, position: "relative" }}>
            {shown && (
              <img
                src={shown}
                alt={t("calib.adjPreview")}
                style={{ width: "100%", maxHeight: 420, objectFit: "contain", display: "block" }}
              />
            )}
            {loading && (
              <Loader size="xs" color="gray" style={{ position: "absolute", top: 8, right: 8 }} />
            )}
          </Box>
        )}
      </Stack>
    </Card>
  );
}
