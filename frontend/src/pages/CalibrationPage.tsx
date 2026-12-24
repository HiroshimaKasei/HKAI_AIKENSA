// Calibration wizard: 1) lens per camera (intrinsic board), 2) homography per profile (template board),
// 3) merged canvas preview, full-resolution capture and crop test.
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Code,
  Group,
  NumberInput,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Tabs,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconAlertTriangle,
  IconCamera,
  IconCheck,
  IconDeviceFloppy,
  IconFocus2,
  IconMathFunction,
  IconPhotoPlus,
  IconPlayerPlay,
  IconPrinter,
  IconTrash,
  IconX,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  api,
  boardPdfUrl,
  type BoardKind,
  type CalibrationLayout,
  type CalibrationStatus,
  type CanvasRect,
  type Detection,
  mergeSnapshotUrl,
} from "@/api/client";
import { PointsOverlay, PolygonsOverlay } from "@/components/ImageOverlay";
import { DetectedBoardOverlay, OrientationNotice } from "@/components/BoardOrientation";
import { cameraColor, setOf, setOptions } from "@/cameraSets";
import { BoardOutlineOverlay, TemplateGuideCard } from "@/components/TemplateGuide";
import type { CalibTab } from "@/components/CalibrationNotReady";
import { LensQualityCard } from "@/components/LensQualityCard";
import { LivePreview } from "@/components/LivePreview";
import { MergeAdjustPanel } from "@/components/MergeAdjustPanel";
import { MergePreview } from "@/components/MergePreview";

const fmt = (v: number | null | undefined, d = 3) => (v == null ? "-" : v.toFixed(d));

function useCalibration() {
  return useQuery({ queryKey: ["calibration"], queryFn: api.calibration, refetchInterval: 10000 });
}

function ErrorText({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <Alert color="red" icon={<IconAlertTriangle size={16} />} py={6}>
      {error instanceof Error ? error.message : String(error)}
    </Alert>
  );
}

/** Live camera view; "detect board" freezes the frame it ran on with the detected corners drawn on top. */
function DetectPreview({
  cameraId,
  board,
  profile,
  overlay,
  onDetected,
}: {
  cameraId: string;
  board: BoardKind;
  profile?: string;
  overlay?: ReactNode;
  onDetected?: (d: Detection | null) => void;
}) {
  const { t } = useTranslation();
  const [det, setDetState] = useState<Detection | null>(null);
  const setDet = (d: Detection | null) => {
    setDetState(d);
    onDetected?.(d);
  };
  const detect = useMutation({ mutationFn: () => api.detect(cameraId, board, profile), onSuccess: setDet });
  useEffect(() => setDet(null), [cameraId, board, profile]); // eslint-disable-line react-hooks/exhaustive-deps
  const ok = det ? det.corners >= det.min_corners : false;

  return (
    <Stack gap="xs">
      {det ? (
        <Box h={420} bg="dark.8" style={{ borderRadius: 8, overflow: "hidden", position: "relative" }}>
          <img
            src={`data:image/jpeg;base64,${det.image_jpeg_b64}`}
            alt={cameraId}
            style={{ width: "100%", height: "100%", objectFit: "contain" }}
          />
          {overlay}
          <DetectedBoardOverlay det={det} />
          <PointsOverlay width={det.image_width} height={det.image_height} points={det.points} />
          <Badge pos="absolute" top={8} left={8} color="gray" variant="filled">
            {t("calib.frozen")}
          </Badge>
        </Box>
      ) : (
        <LivePreview cameraId={cameraId} height={420} maxWidth={1280} fps={5} overlay={overlay} />
      )}
      <Group>
        <Button
          variant="default"
          leftSection={<IconFocus2 size={16} />}
          loading={detect.isPending}
          onClick={() => detect.mutate()}
        >
          {t("calib.detect")}
        </Button>
        {det && (
          <Button variant="subtle" leftSection={<IconPlayerPlay size={16} />} onClick={() => setDet(null)}>
            {t("calib.backToLive")}
          </Button>
        )}
        {det && (
          <Badge color={ok ? "green" : "red"} size="lg" variant="light">
            {t("calib.cornersFound", { n: det.corners, total: det.total_corners })} · {t("calib.markers")}{" "}
            {det.markers}
          </Badge>
        )}
      </Group>
      <ErrorText error={detect.error} />
    </Stack>
  );
}

function CoverageGrid({ grid }: { grid: number[][] }) {
  const max = Math.max(1, ...grid.flat());
  if (grid.length === 0) return null;
  return (
    <div style={{ display: "grid", gridTemplateColumns: `repeat(${grid[0]?.length ?? 1}, 1fr)`, gap: 2, maxWidth: 300 }}>
      {grid.flat().map((n, i) => (
        <div
          key={i}
          title={String(n)}
          style={{
            aspectRatio: "3 / 2",
            borderRadius: 3,
            background: n === 0 ? "rgba(250,82,82,0.35)" : `rgba(64,192,87,${0.25 + (0.75 * n) / max})`,
            fontSize: 14,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          {n}
        </div>
      ))}
    </div>
  );
}

// -------------------------------------------------------------------------------------------------
function IntrinsicsTab({ status }: { status: CalibrationStatus }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const cams = status.cameras.map((c) => c.camera_id);
  const [cam, setCam] = useState(cams[0] ?? "");
  const views = useQuery({ queryKey: ["views", cam], queryFn: () => api.views(cam) });
  const [lastAdd, setLastAdd] = useState<{ ok: boolean; text: string } | null>(null);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["views", cam] });
    void qc.invalidateQueries({ queryKey: ["calibration"] });
    void qc.invalidateQueries({ queryKey: ["lens-quality", cam] });
  };
  const add = useMutation({
    mutationFn: () => api.addView(cam),
    onSuccess: (r) => {
      setLastAdd({
        ok: r.accepted,
        text: r.accepted ? t("calib.viewAccepted", { n: r.detected }) : t("calib.viewRejected", { reason: r.reason }),
      });
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: (i: number) => api.removeView(cam, i), onSuccess: refresh });
  const clear = useMutation({ mutationFn: () => api.clearViews(cam), onSuccess: refresh });
  const solve = useMutation({ mutationFn: (save: boolean) => api.solveIntrinsics(cam, save), onSuccess: refresh });
  useEffect(() => {
    setLastAdd(null);
    solve.reset();
  }, [cam]); // eslint-disable-line react-hooks/exhaustive-deps

  const current = status.cameras.find((c) => c.camera_id === cam);
  const v = views.data;
  const rec = solve.data?.record;

  return (
    <Stack>
      <Group justify="space-between">
        <SegmentedControl value={cam} onChange={setCam} data={cams} />
        <Text size="sm" c="dimmed">
          {t("calib.intrinsicHelp", {
            squares: status.intrinsic_board.squares.join("×"),
            dict: status.intrinsic_board.dictionary,
          })}
        </Text>
      </Group>
      <SimpleGrid cols={{ base: 1, lg: 2 }}>
        <DetectPreview cameraId={cam} board="intrinsic" />
        <Stack>
          <Card withBorder>
            <Group justify="space-between" mb="xs">
              <Text fw={600}>
                {t("calib.views")}: {v?.count ?? 0} / {v?.min_views ?? "-"}
              </Text>
              <Group gap="xs">
                <Button leftSection={<IconPhotoPlus size={16} />} loading={add.isPending} onClick={() => add.mutate()}>
                  {t("calib.addView")}
                </Button>
                <Button
                  variant="default"
                  color="red"
                  leftSection={<IconTrash size={16} />}
                  disabled={!v?.count}
                  onClick={() => clear.mutate()}
                >
                  {t("calib.clearViews")}
                </Button>
              </Group>
            </Group>
            {lastAdd && (
              <Alert color={lastAdd.ok ? "green" : "yellow"} py={6} mb="xs" icon={lastAdd.ok ? <IconCheck /> : <IconX />}>
                {lastAdd.text}
              </Alert>
            )}
            <ErrorText error={add.error} />
            <Group gap={6} mb="sm">
              {v?.corners.map((n, i) => (
                <Badge
                  key={i}
                  variant="light"
                  rightSection={
                    <ActionIcon size="xs" variant="transparent" onClick={() => remove.mutate(i)}>
                      <IconX size={10} />
                    </ActionIcon>
                  }
                >
                  #{i + 1}: {n}
                </Badge>
              ))}
            </Group>
            <Text size="sm" c="dimmed" mb={4}>
              {t("calib.coverage")}
            </Text>
            <CoverageGrid grid={v?.coverage ?? []} />
          </Card>

          <Card withBorder>
            <Group mb="xs">
              <Button
                leftSection={<IconMathFunction size={16} />}
                variant="light"
                disabled={(v?.count ?? 0) < (v?.min_views ?? 1)}
                loading={solve.isPending && !solve.variables}
                onClick={() => solve.mutate(false)}
              >
                {t("calib.solve")}
              </Button>
              <Button
                leftSection={<IconDeviceFloppy size={16} />}
                disabled={!rec || solve.data?.saved}
                loading={solve.isPending && solve.variables}
                onClick={() => solve.mutate(true)}
              >
                {t("calib.save")}
              </Button>
              {solve.data?.saved && <Badge color="green">{t("calib.saved")}</Badge>}
              {solve.data?.poor && <Badge color="red">{t("calib.poor")}</Badge>}
            </Group>
            <ErrorText error={solve.error} />
            {rec && (
              <Table withRowBorders={false} fz="sm">
                <Table.Tbody>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("calib.rms")}</Table.Td>
                    <Table.Td>{fmt(rec.rms_px)} px</Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">fx / fy</Table.Td>
                    <Table.Td>
                      {fmt(rec.camera_matrix[0]?.[0], 1)} / {fmt(rec.camera_matrix[1]?.[1], 1)}
                      {rec.std_fx_fy_cx_cy && ` (±${fmt(rec.std_fx_fy_cx_cy[0], 1)})`}
                    </Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">cx / cy</Table.Td>
                    <Table.Td>
                      {fmt(rec.camera_matrix[0]?.[2], 1)} / {fmt(rec.camera_matrix[1]?.[2], 1)}
                    </Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("calib.distortion")}</Table.Td>
                    <Table.Td ff="monospace">{rec.dist_coeffs.map((d) => d.toFixed(4)).join(", ")}</Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("calib.perView")}</Table.Td>
                    <Table.Td>{rec.per_view_rms_px?.map((e) => e.toFixed(2)).join(" · ")}</Table.Td>
                  </Table.Tr>
                </Table.Tbody>
              </Table>
            )}
          </Card>

          <Card withBorder>
            <Text fw={600} mb="xs">
              {t("calib.currentLens")}
            </Text>
            {current?.intrinsics ? (
              <Text size="sm">
                {new Date(current.intrinsics.created_at).toLocaleString()} · {current.intrinsics.source} · RMS{" "}
                {fmt(current.intrinsics.rms_px)} px · fx {fmt(current.intrinsics.fx, 1)} ·{" "}
                {current.intrinsics.image_size.join("×")}
              </Text>
            ) : (
              <Text size="sm" c="dimmed">
                {t("calib.noLens")}
              </Text>
            )}
            {current?.intrinsics_problem && (
              <Text size="sm" c="red">
                {current.intrinsics_problem}
              </Text>
            )}
          </Card>
        </Stack>
      </SimpleGrid>
      {current?.intrinsics && <LensQualityCard key={`${cam}-${current.intrinsics.id}`} cameraId={cam} />}
    </Stack>
  );
}

// -------------------------------------------------------------------------------------------------
function ProfileTable({ status, profile }: { status: CalibrationStatus; profile: string }) {
  const { t } = useTranslation();
  const p = status.profiles.find((x) => x.name === profile);
  if (!p) return null;
  return (
    <Table fz="sm">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>{t("calib.camera")}</Table.Th>
          <Table.Th>{t("calib.state")}</Table.Th>
          <Table.Th>{t("calib.corners")}</Table.Th>
          <Table.Th>{t("calib.rms")}</Table.Th>
          <Table.Th>{t("calib.lensUsed")}</Table.Th>
          <Table.Th>{t("calib.updated")}</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {p.cameras.map((c) => (
          <Table.Tr key={c.camera_id}>
            <Table.Td>{c.camera_id}</Table.Td>
            <Table.Td>
              {!c.present ? (
                <Badge color="gray">{t("calib.missing")}</Badge>
              ) : c.problem ? (
                <Tooltip label={c.problem}>
                  <Badge color="red">{t("calib.stale")}</Badge>
                </Tooltip>
              ) : (
                <Badge color="green">OK</Badge>
              )}
            </Table.Td>
            <Table.Td>{c.present ? `${c.n_inliers} / ${c.n_corners}` : "-"}</Table.Td>
            <Table.Td>{c.present ? `${fmt(c.rms_px)} px` : "-"}</Table.Td>
            <Table.Td>{c.present ? (c.undistorted ? t("calib.yes") : t("calib.no")) : "-"}</Table.Td>
            <Table.Td>{c.created_at ? new Date(c.created_at).toLocaleString() : "-"}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function HomographyCard({
  profile,
  cameraId,
  camera,
  overlay,
  onDetected,
}: {
  profile: string;
  cameraId: string;
  camera?: CalibrationLayout["cameras"][number];
  overlay?: ReactNode;
  onDetected?: (d: Detection | null) => void;
}) {
  const { t } = useTranslation();
  const [det, setDet] = useState<Detection | null>(null);
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: (save: boolean) => api.homography(profile, cameraId, save),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["calibration"] }),
  });
  useEffect(() => run.reset(), [profile, cameraId]); // eslint-disable-line react-hooks/exhaustive-deps
  const r = run.data;
  return (
    <Card withBorder>
      <Title order={4} mb="xs">
        {cameraId}
      </Title>
      <DetectPreview
        cameraId={cameraId}
        board="template"
        profile={profile}
        overlay={overlay}
        onDetected={(d) => {
          setDet(d);
          onDetected?.(d);
        }}
      />
      <OrientationNotice det={det} camera={camera} />
      <Group mt="sm">
        <Button variant="light" leftSection={<IconMathFunction size={16} />} loading={run.isPending && !run.variables} onClick={() => run.mutate(false)}>
          {t("calib.compute")}
        </Button>
        <Button leftSection={<IconDeviceFloppy size={16} />} loading={run.isPending && run.variables} onClick={() => run.mutate(true)}>
          {t("calib.computeSave")}
        </Button>
        {r?.saved && <Badge color="green">{t("calib.saved")}</Badge>}
        {r?.poor && <Badge color="red">{t("calib.poor")}</Badge>}
      </Group>
      <ErrorText error={run.error} />
      {r && (
        <Text size="sm" mt="xs">
          {t("calib.corners")} {r.record.n_inliers}/{r.record.n_corners} · RMS {fmt(r.record.rms_px)} px · max{" "}
          {fmt(r.record.max_px)} px · {r.undistorted ? t("calib.undistorted") : t("calib.rawPixels")}
        </Text>
      )}
    </Card>
  );
}

/** Which camera set (カメラ構成) is calibrated / shown; nothing to choose on a PC with one. */
function SetPicker({ status, value, onChange }: { status: CalibrationStatus; value: string; onChange: (v: string) => void }) {
  const { t } = useTranslation();
  if (status.profiles.length < 2) return <span />;
  return (
    <Group gap="xs">
      <Text size="sm" fw={600}>
        {t("camSet.choose")}
      </Text>
      <SegmentedControl value={value} onChange={onChange} data={setOptions(t, status)} />
    </Group>
  );
}

/** How wide the cameras of a set see together once all are calibrated, and a gap between two of them. */
function CoverageNote({ status, profile }: { status: CalibrationStatus; profile: string }) {
  const { t } = useTranslation();
  const c = status.profiles.find((p) => p.name === profile)?.coverage;
  if (!c) return null;
  const len = (px: number, mm: number | null | undefined) => (mm == null ? `${Math.round(px)} px` : `${Math.round(mm)} mm`);
  const gaps = c.neighbours.filter((o) => o.px < 0);
  const least = [...c.neighbours].sort((a, b) => a.px - b.px)[0];
  return (
    <Stack gap="xs">
      <Text size="sm">
        {t("calib.rowSeen", { w: len(c.width_px, c.width_mm) })}
        {least &&
          least.px >= 0 &&
          ` ${t("calib.rowOverlap", { o: len(least.px, least.mm), a: least.cameras[0], b: least.cameras[1] })}`}
      </Text>
      {gaps.map((o) => (
        <Alert key={o.cameras.join()} color="orange" py="xs">
          {t("calib.rowGap", { g: len(-o.px, o.mm == null ? null : -o.mm), a: o.cameras[0], b: o.cameras[1] })}
        </Alert>
      ))}
    </Stack>
  );
}

function HomographyTab({ status }: { status: CalibrationStatus }) {
  const { t } = useTranslation();
  const [profile, setProfile] = useState(status.profiles[0]?.name ?? "default");
  const layout = useQuery({ queryKey: ["calibration", "layout", profile], queryFn: () => api.calibrationLayout(profile) });
  const [dets, setDets] = useState<Record<string, Detection | null>>({});
  useEffect(() => setDets({}), [profile]);
  const set = status.profiles.find((p) => p.name === profile);
  const board = set?.template_board ?? status.template_board;
  return (
    <Stack>
      <Group justify="space-between">
        <SetPicker status={status} value={profile} onChange={setProfile} />
        <Group gap="md">
          <Text size="sm" c="dimmed">
            {t("calib.templateHelp", {
              squares: `${set?.board_columns ?? board.squares[0]}×${board.squares[1]}`,
              dict: board.dictionary,
            })}
          </Text>
          {set?.board && (
            <Button
              component="a"
              href={boardPdfUrl(set.board, set.cameras.length)}
              download
              size="xs"
              variant="default"
              leftSection={<IconPrinter size={14} />}
            >
              {t("calib.printBoard")}
            </Button>
          )}
        </Group>
      </Group>
      {layout.data && <TemplateGuideCard layout={layout.data} detections={dets} />}
      <CoverageNote status={status} profile={profile} />
      <ProfileTable status={status} profile={profile} />
      <SimpleGrid cols={{ base: 1, lg: 2 }}>
        {setOf(status, profile).cameras.map((c, i) => {
          const cam = layout.data?.cameras.find((x) => x.camera_id === c);
          return (
            <HomographyCard
              key={c}
              profile={profile}
              cameraId={c}
              camera={cam}
              overlay={cam ? <BoardOutlineOverlay camera={cam} color={cameraColor(i)} /> : undefined}
              onDetected={(d) => setDets((s) => ({ ...s, [c]: d }))}
            />
          );
        })}
      </SimpleGrid>
    </Stack>
  );
}

// -------------------------------------------------------------------------------------------------
function MergeTab({ status, onGo }: { status: CalibrationStatus; onGo: (tab: CalibTab) => void }) {
  const { t } = useTranslation();
  const readyProfiles = status.profiles.filter((p) => p.cameras.some((c) => c.present));
  const [profile, setProfile] = useState(readyProfiles[0]?.name ?? status.profiles[0]?.name ?? "default");
  const [part, setPart] = useState<string | null>(null);
  const info = useQuery({
    queryKey: ["mergeInfo", profile, part],
    queryFn: () => api.mergeInfo(profile, part),
    retry: false,
  });
  const capture = useMutation({ mutationFn: () => api.mergeCapture(profile) });
  const { width: cw, height: ch } = setOf(status, profile).canvas ?? status.canvas;
  const mmPerPx = status.profiles.find((p) => p.name === profile)?.mm_per_canvas_px;
  const band = (): CanvasRect => ({ x: 0, y: Math.round(ch * 0.45), w: cw, h: Math.round(ch * 0.12) });
  const [crop, setCrop] = useState<CanvasRect>(band);
  useEffect(() => setCrop(band()), [cw, ch]); // eslint-disable-line react-hooks/exhaustive-deps -- another set, another canvas
  const [cropUrl, setCropUrl] = useState<string | null>(null);

  const polygons = Object.entries(info.data?.footprints ?? {}).map(([cam, pts], i) => ({
    key: cam,
    points: pts,
    color: cameraColor(i),
  }));
  polygons.push({
    key: t("calib.crop"),
    points: [
      [crop.x, crop.y],
      [crop.x + crop.w, crop.y],
      [crop.x + crop.w, crop.y + crop.h],
      [crop.x, crop.y + crop.h],
    ],
    color: "#fcc419",
  });
  const num = (k: keyof CanvasRect, max: number) => (
    <NumberInput
      label={k}
      w={110}
      min={0}
      max={max}
      value={crop[k]}
      onChange={(v) => setCrop((c) => ({ ...c, [k]: Number(v) || 0 }))}
    />
  );

  return (
    <Stack>
      <Group justify="space-between">
        <SetPicker
          status={status}
          value={profile}
          onChange={(v) => {
            setProfile(v);
            setPart(null);
          }}
        />
        <Text size="sm" c="dimmed">
          {t("calib.canvasInfo", { w: cw, h: ch })}
          {mmPerPx ? ` · ${mmPerPx.toFixed(6)} mm/px` : ""}
        </Text>
      </Group>
      <CoverageNote status={status} profile={profile} />
      {part && (
        <Text size="sm">
          {t("calib.previewWithPart")} <Code>{part}</Code>
        </Text>
      )}
      <MergePreview
        onGo={onGo}
        profile={profile}
        part={part}
        height={460}
        overlay={<PolygonsOverlay width={cw} height={ch} polygons={polygons} />}
      />
      <Card withBorder>
        <Group align="flex-end">
          {num("x", cw)}
          {num("y", ch)}
          {num("w", cw)}
          {num("h", ch)}
          <Button variant="light" onClick={() => setCropUrl(mergeSnapshotUrl(profile, 1, crop, { part }))}>
            {t("calib.showCrop")}
          </Button>
          <Button leftSection={<IconCamera size={16} />} loading={capture.isPending} onClick={() => capture.mutate()}>
            {t("calib.captureFull")}
          </Button>
        </Group>
        <ErrorText error={capture.error} />
        {capture.data && (
          <Text size="sm" mt="xs">
            {t("calib.capturedTo")} <Code>{capture.data.path}</Code> ({capture.data.width}×{capture.data.height})
          </Text>
        )}
        {cropUrl && (
          <img
            src={cropUrl}
            alt="crop"
            style={{ marginTop: 12, width: "100%", maxHeight: 400, objectFit: "contain", background: "#111" }}
          />
        )}
      </Card>
      <MergeAdjustPanel status={status} profile={profile} crop={crop} part={part} onPartChange={setPart} onGo={onGo} />
    </Stack>
  );
}

export function CalibrationPage() {
  const { t } = useTranslation();
  const { data: status, error } = useCalibration();
  const [params] = useSearchParams(); // ?tab=intrinsics | homography | merge (links from セットアップ)
  const [tab, setTab] = useState<string>(params.get("tab") ?? "intrinsics");
  return (
    <Stack>
      <Title order={2}>{t("nav.calibration")}</Title>
      <ErrorText error={error} />
      {status && (
        <Tabs value={tab} onChange={(v) => setTab(v ?? "intrinsics")} keepMounted={false}>
          <Tabs.List mb="md">
            <Tabs.Tab value="intrinsics">1. {t("calib.tabLens")}</Tabs.Tab>
            <Tabs.Tab value="homography">2. {t("calib.tabHomography")}</Tabs.Tab>
            <Tabs.Tab value="merge">3. {t("calib.tabMerge")}</Tabs.Tab>
          </Tabs.List>
          <Tabs.Panel value="intrinsics">
            <IntrinsicsTab status={status} />
          </Tabs.Panel>
          <Tabs.Panel value="homography">
            <HomographyTab status={status} />
          </Tabs.Panel>
          <Tabs.Panel value="merge">
            <MergeTab status={status} onGo={(x) => setTab(x)} />
          </Tabs.Panel>
        </Tabs>
      )}
    </Stack>
  );
}
