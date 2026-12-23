// 検査: the operator screen. Live part crop (both cameras merged, only the part's area, its windows in small views)
// or the result image, OK / NG verdict, pitch values, counters, inspector / PPMS entries and the 拘束 / 梱包
// prompts. A cycle starts from the PLC button or the 検査 button; results arrive as events: the view then shows the
// result for the part's result time (Settings / part page) and goes back to the live view.
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Grid,
  Group,
  Loader,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  Title,
} from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import {
  IconAdjustmentsHorizontal,
  IconAlertTriangle,
  IconCamera,
  IconFileExport,
  IconListDetails,
  IconPlayerPlay,
} from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { localText, type Lang, uiLang } from "@/i18n";
import { Link } from "react-router-dom";
import { api, lastResultUrl, type AikensaEvent, type LastResult } from "@/api/client";
import { CameraAdjustModal } from "@/components/CameraAdjustModal";
import { FitScreen, fillStyle, useFitScreen } from "@/components/FitScreen";
import { ImageExportModal } from "@/components/ImageExportModal";
import { CounterCard, MySqlBadge, type PitchTable, PitchStrip, PromptModal, VERDICT_COLOR } from "@/components/InspectionPieces";
import { LayoutInspection } from "@/components/LayoutInspection";
import { LivePreview } from "@/components/LivePreview";
import { OperatorInputs, rejectedKey } from "@/components/OperatorInputs";
import { PartLiveView } from "@/components/PartLiveView";
import { PartTimerBar } from "@/components/PartTimerBar";
import { DailyCheckNotice } from "@/components/DailyCheckNotice";
import { PartRateLine, useRefreshOnResult } from "@/components/ProductionMetrics";
import { useEngineering } from "@/hooks/useEngineering";
import { playSound, useNewEvents, useProduction, useProductionSummary } from "@/hooks/useProduction";
import { useStatus } from "@/hooks/useStatus";
import { SIDE_COLOR, type Side, sideOf, variantOf } from "@/parts";
import { partNumber, usePartInfo } from "@/partLabel";

export function InspectionPage() {
  const { data: prod } = useProduction();
  // several parts with one press (検査レイアウト) have a screen of their own
  return prod?.layout ? <LayoutInspection key={prod.layout.id} prod={prod} layout={prod.layout} /> : <PartInspection />;
}

function PartInspection() {
  const { t, i18n } = useTranslation();
  const lang: Lang = uiLang(i18n.language);
  const { unlocked } = useEngineering(); // カメラ補正 and the recipe shortcut are an engineer's
  // wide enough for the three columns under the image: the page fits the window, the image takes the free height
  const fit = useFitScreen("75em");
  const wide = !!useMediaQuery("(min-width: 106em)", undefined, { getInitialValueInEffect: false });
  const { data: prod, dataUpdatedAt } = useProduction();
  const partInfo = usePartInfo();
  const [view, setViewState] = useState<"result" | "live">("live");
  // after a result: back to the live view after the part's result time (0 = stay until switched)
  const holdRef = useRef<number | null>(null);
  const backTimer = useRef<number | undefined>(undefined);
  holdRef.current = prod?.part?.result_hold_s ?? null;
  const setView = (v: "result" | "live", auto = false) => {
    window.clearTimeout(backTimer.current);
    setViewState(v);
    const hold = holdRef.current;
    if (v === "result" && auto && hold) {
      backTimer.current = window.setTimeout(() => setViewState("live"), hold * 1000);
    }
  };
  useEffect(() => () => window.clearTimeout(backTimer.current), []);
  // the part area + windows over the live view (remembered on this PC)
  const [areas, setAreas] = useState(() => localStorage.getItem(AREAS_KEY) !== "0");
  const [prompt, setPrompt] = useState<LastResult["prompt"]>(null);
  const [notice, setNotice] = useState<{ color: string; text: string } | null>(null);
  const [adjusting, setAdjusting] = useState(false); // カメラ補正 window
  const [exporting, setExporting] = useState(false); // 画像を書き出す window
  const qc = useQueryClient();
  const promptOf = useRef<number | null>(null); // the result the open (or last confirmed) prompt belongs to
  const openPrompt = (p: LastResult["prompt"], resultId: number) => {
    promptOf.current = resultId;
    setPrompt(p);
  };
  const closePrompt = () => {
    setPrompt(null);
    // the part timer and the PLC's "waits for confirmation" output wait for this
    if (promptOf.current !== null) {
      void api
        .promptDone(promptOf.current)
        .catch(() => undefined)
        .then(() => qc.invalidateQueries({ queryKey: ["production"] }));
    }
  };
  // a prompt that waits and that this page does not show (reload, back from another page): show it again
  const held = prod?.prompt_open != null && prod.last?.id === prod.prompt_open ? prod.last : null;
  useEffect(() => {
    if (held?.prompt && promptOf.current !== held.id) openPrompt(held.prompt, held.id);
  }, [held]);

  useNewEvents((ev: AikensaEvent) => {
    const d = ev.data as Record<string, unknown>;
    if (ev.type === "inspection.result") {
      setNotice(null);
      setExporting(false); // never in front of a verdict (a running download goes on)
      setView("result", true);
      playSound(d.sound as string | null);
      const p = d.prompt as LastResult["prompt"];
      if (p) {
        openPrompt(p, d.id as number);
        window.setTimeout(() => playSound(p.sound), 700);
      }
    } else if (ev.type === "production.prompt_done") {
      // confirmed on another screen, by the PLC or by an agent: close the window, the server already knows
      if (d.result_id === promptOf.current) setPrompt(null);
    } else if (ev.type === "production.error") {
      setNotice({
        color: "red",
        text: t("prod.error", { message: String(d.message ?? "") }),
      });
    } else if (ev.type === "production.rejected") {
      setNotice({
        color: "yellow",
        text: t(rejectedKey(d.reason)),
      });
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
    <FitScreen fit={fit}>
      <DailyCheckNotice small />
      <Group justify="space-between" wrap="nowrap">
        <Group gap="md" wrap="nowrap">
          <Title order={2} ff="monospace">
            {partNumber(partInfo(prod.part.id) ?? prod.part)}
          </Title>
          {partInfo(prod.part.id)?.vehicle_code && (
            <Badge size="xl" variant="light" color="gray">
              {partInfo(prod.part.id)?.vehicle_code}
            </Badge>
          )}
          <Text size="xl">{localText(prod.part.name, lang)}</Text>
          <SideBadges partId={prod.part.id} side={prod.part.side} />
        </Group>
        <Group gap="xs" wrap="nowrap">
          <MySqlBadge prod={prod} />
          {/* カメラ補正: the calibration page's 手動補正 for this part, without leaving 検査 */}
          {unlocked && prod.part.profile && (
            <Button variant="default" leftSection={<IconCamera size={18} />} onClick={() => setAdjusting(true)}>
              {t("prod.cameraAdjust")}
            </Button>
          )}
          {/* the saved images of this part; only an icon where the row is short of space */}
          {wide ? (
            <Button variant="default" leftSection={<IconFileExport size={18} />} onClick={() => setExporting(true)}>
              {t("imageExport.title")}
            </Button>
          ) : (
            <ActionIcon
              variant="default"
              size={36}
              title={t("imageExport.title")}
              aria-label={t("imageExport.title")}
              onClick={() => setExporting(true)}
            >
              <IconFileExport size={18} />
            </ActionIcon>
          )}
          {/* shortcut to this part on 品番・レシピ管理 (crop, windows, pitches, detection settings) */}
          {unlocked && (
            <Button
              component={Link}
              to={`/engineering/parts?part=${encodeURIComponent(prod.part.id)}`}
              variant="default"
              leftSection={<IconAdjustmentsHorizontal size={18} />}
            >
              {t("prod.editRecipe")}
            </Button>
          )}
          <Button component={Link} to="/parts" variant="default" leftSection={<IconListDetails size={18} />}>
            {t("prod.changePart")}
          </Button>
        </Group>
      </Group>

      {notice && (
        <Alert
          color={notice.color}
          icon={<IconAlertTriangle size={18} />}
          withCloseButton
          onClose={() => setNotice(null)}
        >
          {notice.text}
        </Alert>
      )}

      {/* the image takes the free height; the pitch table and the operator row stay under it */}
      {/* never smaller than its content (window views stay whole): on a short window the page scrolls instead */}
      {/* data-keep-clear: あい-ちゃん never stays on it nor flies over it */}
      <Card data-keep-clear withBorder padding="xs" style={fit ? { ...fillStyle(), minHeight: "auto", overflow: "visible" } : undefined}>
          <Group justify="space-between" mb={6} style={{ flex: "none" }}>
            <Group gap="sm">
              <SegmentedControl
                size="md"
                value={view}
                onChange={(v) => setView(v as "result" | "live")}
                data={[
                  { value: "result", label: t("prod.viewResult") },
                  { value: "live", label: t("prod.liveMerged") },
                ]}
              />
              {view === "live" && (
                <Switch
                  size="md"
                  label={t("prod.showAreas")}
                  checked={areas}
                  onChange={(e) => {
                    const v = e.currentTarget.checked;
                    setAreas(v);
                    localStorage.setItem(AREAS_KEY, v ? "1" : "0");
                  }}
                />
              )}
            </Group>
            {last && (
              <Text size="md" c="dimmed">
                {last.ts.replace("T", " ")} · {t("prod.duration", { ms: Math.round(last.duration_ms) })}
              </Text>
            )}
          </Group>
          {prod.timer && <PartTimerBar timer={prod.timer} at={dataUpdatedAt} />}
          <Box pos="relative" style={fit ? fillStyle() : undefined}>
            {view === "live" ? (
              <LiveView profile={prod.part.profile ?? null} part={prod.part.id} areas={areas} fill={fit} />
            ) : (
              <ResultImage last={last} fill={fit} />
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
      <PitchStrip spec={prod.part.pitch} m={(last?.measurements ?? {}) as PitchTable} />

      {/* under the image (it gets the full width): verdict + inspect button, counters, output + operator */}
      <Grid gutter="sm" data-keep-clear>
        <Grid.Col span={{ base: 12, md: 6, lg: 4 }}>
          <Stack gap="sm">
            <Verdict last={last} lang={lang} />
            <Button
              size="xl"
              h={64}
              fz={28}
              leftSection={<IconPlayerPlay size={30} />}
              loading={busy || inspect.isPending}
              onClick={() => inspect.mutate()}
            >
              {t("prod.inspect")}
            </Button>
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 6, lg: 4 }}>
          <CounterCard part={prod.part} counters={prod.counters} />
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Stack gap="sm">
            <PartRate partId={prod.part.id} />
            <OperatorInputs prod={prod} />
          </Stack>
        </Grid.Col>
      </Grid>

      <PromptModal prompt={prompt} lang={lang} onClose={closePrompt} />
      <ImageExportModal opened={exporting} onClose={() => setExporting(false)} part={prod.part.id} />
      {unlocked && prod.part.profile && (
        <CameraAdjustModal
          opened={adjusting}
          onClose={() => setAdjusting(false)}
          part={prod.part.id}
          profile={prod.part.profile}
        />
      )}
    </FitScreen>
  );
}

function ResultImage({ last, fill }: { last: LastResult | null | undefined; fill: boolean }) {
  const { t } = useTranslation();
  if (!last) {
    return (
      <Center h={fill ? undefined : VIEW_H} style={fill ? { flex: 1 } : undefined}>
        <Text c="dimmed" size="xl">
          {t("prod.noResult")}
        </Text>
      </Center>
    );
  }
  const img = (
    <img
      src={lastResultUrl(last.id)}
      alt="kekka"
      style={
        fill
          ? { position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain" }
          : { display: "block", width: "100%", maxHeight: VIEW_H, objectFit: "contain" }
      }
    />
  );
  return fill ? <Box style={{ flex: 1, minHeight: 80, position: "relative" }}>{img}</Box> : img;
}

const VIEW_H = "min(56vh, 620px)";
const AREAS_KEY = "aikensa.inspection.showAreas";

/** The part's crop of both cameras merged (its calibration profile, its own adjustment applied) and its windows.
 * Without a calibration profile, or while the merge is not possible (e.g. not calibrated yet), the single camera
 * images are shown side by side. */
function LiveView({
  profile,
  part,
  areas,
  fill,
}: {
  profile: string | null;
  part: string;
  areas: boolean;
  /** Take the free height of the view card (the page fits the window). */
  fill: boolean;
}) {
  const { t } = useTranslation();
  if (!profile) return <LiveCameras fill={fill} />;
  return (
    <PartLiveView
      part={part}
      areas={areas}
      maxHeight={VIEW_H}
      fill={fill}
      fallback={(error) => (
        <Stack gap={6} style={fill ? { flex: 1, minHeight: 0 } : undefined}>
          <Alert color="yellow" variant="light" py={6} icon={<IconAlertTriangle size={18} />} style={{ flex: "none" }}>
            <Text size="sm" fw={600}>
              {t("prod.mergeUnavailable")}
            </Text>
            <Text size="xs" c="dimmed">
              {error}
            </Text>
          </Alert>
          <LiveCameras height={`calc(${VIEW_H} - 70px)`} fill={fill} />
        </Stack>
      )}
    />
  );
}

function LiveCameras({ height = VIEW_H, fill }: { height?: string; fill: boolean }) {
  const { data: status } = useStatus();
  const cams = status?.cameras ?? [];
  return (
    <SimpleGrid
      cols={Math.min(cams.length, 2) || 1}
      spacing="xs"
      style={fill ? { flex: 1, minHeight: 80, gridTemplateRows: "minmax(0, 1fr)" } : undefined}
    >
      {cams.map((c) => (
        <LivePreview
          key={c.camera_id}
          cameraId={c.camera_id}
          height={fill ? "100%" : height}
          maxWidth={1280}
          fps={8}
        />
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
      <Text fz={76} fw={900} lh={1} c={last ? "white" : "dimmed"}>
        {last ? t(`prod.status.${last.status}`) : "—"}
      </Text>
      <Text fz="xl" fw={700} c={last ? "white" : "dimmed"} mt={4} mih={30}>
        {last ? (localText(last.message, lang) ?? last.reason ?? "") : t("prod.waiting")}
      </Text>
    </Card>
  );
}

/** 出来高 of this part today (parts per hour of 稼働時間), refreshed after every result. */
function PartRate({ partId }: { partId: string }) {
  const { data } = useProductionSummary();
  useRefreshOnResult();
  return <PartRateLine rate={data?.parts.find((p) => p.recipe_id === partId)} />;
}

/** LH / RH (recipe side, else the variant name) in its colour, plus the variant name when it says more. */
function SideBadges({ partId, side }: { partId: string; side?: Side | null }) {
  const { t } = useTranslation();
  const variant = variantOf(partId);
  const s = side ?? sideOf(variant);
  return (
    <>
      {s && (
        <Badge size="xl" color={SIDE_COLOR[s]}>
          {t(`parts.side.${s}`)}
        </Badge>
      )}
      {variant && sideOf(variant) !== s && (
        <Badge size="xl" variant="light" color="gray">
          {variant}
        </Badge>
      )}
    </>
  );
}
