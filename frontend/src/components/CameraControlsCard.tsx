// Settings: image controls of every camera (exposure, gain, white balance, hue, ...) with the live views side by
// side, so that the cameras can be compared and matched. Every change goes to the camera at once (on its capture
// thread); "save" stores the values of that one camera so they are applied again at every start
// (data/settings/<station>/camera_controls.yaml). Matching: a box over the same white on each camera, first the
// white balance (neutral or a set R/G, B/G), then the gain or the exposure time until the box has the wanted
// brightness. The targets are one set for all cameras, kept on the PC when a camera is matched.
// With more than two cameras, choose which ones stand side by side (a camera set at once, or one by one; at most
// SIDE_BY_SIDE, so that each picture stays large enough for a box). A camera that is hidden keeps its box and what
// was changed but not saved.
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Chip,
  Divider,
  Group,
  NumberInput,
  SegmentedControl,
  SimpleGrid,
  Slider,
  Stack,
  Switch,
  Text,
  Title,
} from "@mantine/core";
import { IconArrowBackUp, IconBrightnessUp, IconColorPicker, IconDeviceFloppy, IconMarquee2, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, type CameraControl, type CameraControlsIn, type CameraControlsInfo } from "@/api/client";
import { setLabel } from "@/cameraSets";
import { type Box as AreaBox, BoxSelect } from "@/components/BoxSelect";
import { LivePreview } from "@/components/LivePreview";

type Values = Record<string, number | boolean>;
/** What white gets on every camera; null = typed something that is not a number. */
interface Targets {
  level: number | null;
  by: "gain" | "exposure";
  rg: number | null;
  bg: number | null;
}

// manual value -> the auto mode that controls it while on
const AUTO_OF: Record<string, string> = {
  exposure_us: "exposure_auto",
  gain_db: "gain_auto",
  wb_red: "wb_auto",
  wb_green: "wb_auto",
  wb_blue: "wb_auto",
};
const GROUPS: { key: string; items: string[] }[] = [
  { key: "exposure", items: ["exposure_auto", "exposure_us"] },
  { key: "gain", items: ["gain_auto", "gain_db"] },
  { key: "wb", items: ["wb_auto", "wb_red", "wb_green", "wb_blue"] },
  { key: "image", items: ["hue", "saturation", "gamma", "black_level", "sharpness", "contrast", "denoise"] },
];
const LOG_SCALE = new Set(["exposure_us"]); // 20 µs .. 60 s: a linear slider is useless
const TARGET_MIN = 50; // brightness of the white area, 0-255 (limits of the API)
const TARGET_MAX = 240;
const WHITE_MIN = 0.5; // R/G and B/G of white (limits of the API)
const WHITE_MAX = 1.5;
const NEAR = 4; // shown green: as near as the backend accepts
const SIDE_BY_SIDE = 4; // live views next to each other
const EXPOSURE_SLIDER_MAX_US = 1_000_000; // the slider stops at 1 s; longer values can be typed

function decimals(c: CameraControl): number {
  if (c.integer) return 0;
  const span = (c.max ?? 1) - (c.min ?? 0);
  return span <= 10 ? 2 : 1;
}

function NumberControl({
  c,
  value,
  disabled,
  onChange,
}: {
  c: CameraControl;
  value: number;
  disabled: boolean;
  onChange: (v: number) => void;
}) {
  const { t } = useTranslation();
  const lo = c.min ?? 0;
  const hi = c.max ?? 100;
  const dec = decimals(c);
  const log = LOG_SCALE.has(c.name);
  const sliderHi = log ? Math.min(hi, EXPOSURE_SLIDER_MAX_US) : hi;
  const toSlider = (v: number) => (log ? Math.log10(Math.max(v, lo)) : v);
  const fromSlider = (s: number) => (log ? Math.round(10 ** s) : Number(s.toFixed(dec)));
  const unit = c.unit === "us" ? " µs" : c.unit === "deg" ? "°" : c.unit ? ` ${c.unit}` : "";
  return (
    <Stack gap={4}>
      <Group justify="space-between" wrap="nowrap">
        <Text size="sm">{t(`settings.ctl.${c.name}`, c.name)}</Text>
        <NumberInput
          size="xs"
          w={140}
          value={value}
          min={lo}
          max={hi}
          step={c.integer ? (c.step ?? 1) : 10 ** -dec}
          decimalScale={dec}
          suffix={unit}
          disabled={disabled}
          onChange={(v) => {
            const n = Number(v);
            if (Number.isFinite(n) && n >= lo && n <= hi) onChange(n);
          }}
        />
      </Group>
      <Slider
        min={toSlider(lo)}
        max={toSlider(sliderHi)}
        step={log ? 0.01 : c.integer ? (c.step ?? 1) : 10 ** -dec}
        value={toSlider(Math.min(value, sliderHi))}
        label={(s) => `${fromSlider(s)}${unit}`}
        disabled={disabled}
        onChange={(s) => onChange(fromSlider(s))}
      />
    </Stack>
  );
}

/** Which cameras are next to each other: a camera set with one click, single cameras by their chips. */
function CameraChooser({
  cameras,
  shown,
  unsaved,
  onChange,
}: {
  cameras: { id: string; name?: string | null }[];
  shown: string[];
  unsaved: Set<string>;
  onChange: (ids: string[]) => void;
}) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["stationCameras"], queryFn: api.stationCameras });
  const order = cameras.map((c) => c.id);
  const own = q.data?.sets ?? [];
  const main = { name: "default", label: null, cameras: q.data?.default_cameras ?? order };
  const sets = (own.length === 0 ? [] : own.some((s) => s.name === "default") ? own : [main, ...own])
    .map((s) => ({ ...s, cameras: s.cameras.filter((c) => order.includes(c)) }))
    .filter((s) => s.cameras.length > 0);
  const full = shown.length >= SIDE_BY_SIDE;
  return (
    <Group gap="xs" data-camera-chooser>
      <Text size="sm" fw={500}>
        {t("settings.imageShow")}
      </Text>
      {sets.map((s) => (
        <Button key={s.name} size="compact-sm" variant="default" onClick={() => onChange(s.cameras.slice(0, SIDE_BY_SIDE))}>
          {setLabel(t, s)}
        </Button>
      ))}
      <Chip.Group multiple value={shown} onChange={(v) => v.length > 0 && onChange(order.filter((c) => v.includes(c)))}>
        <Group gap={6}>
          {cameras.map((c) => (
            <Chip key={c.id} value={c.id} size="xs" disabled={full && !shown.includes(c.id)}>
              {c.name ? `${c.id} · ${c.name}` : c.id}
              {unsaved.has(c.id) && (
                <Text span inherit c="orange" fw={700}>
                  {` · ${t("calib.adjUnsaved")}`}
                </Text>
              )}
            </Chip>
          ))}
        </Group>
      </Chip.Group>
      <Text size="xs" c="dimmed">
        {t("settings.imageShowMax", { n: SIDE_BY_SIDE })}
      </Text>
    </Group>
  );
}

/** `fit`: fill the height it is given (Settings page at 1920 x 1080): the live views stay in place and the controls
 * below each of them scroll. */
export function CameraControlsCard({ cameras, fit = false }: { cameras: { id: string; name?: string | null }[]; fit?: boolean }) {
  const { t } = useTranslation();
  const cameraIds = cameras.map((c) => c.id);
  const [chosen, setChosen] = useState<string[]>([]);
  const kept = chosen.filter((c) => cameraIds.includes(c));
  const shown = kept.length > 0 ? kept : cameraIds.slice(0, 2); // nothing chosen (any more): the first two
  // a camera shown once stays here (hidden), with its box and its changes that are not saved
  const [opened, setOpened] = useState<string[]>([]);
  const panels = cameraIds.filter((c) => shown.includes(c) || opened.includes(c));
  const show = (ids: string[]) => {
    setOpened(panels);
    setChosen(ids);
  };
  const [unsaved, setUnsaved] = useState<Set<string>>(new Set());
  const onDirty = useCallback((id: string, dirty: boolean) => {
    setUnsaved((old) => {
      if (old.has(id) === dirty) return old;
      const next = new Set(old);
      if (dirty) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);
  const [typed, setTyped] = useState<Partial<Targets>>({}); // over the values kept for this PC
  const first = cameraIds[0] ?? "cam1";
  const q = useQuery({ queryKey: ["camera-controls", first], queryFn: () => api.cameraControls(first) });
  const targets: Targets = {
    level: q.data?.target ?? null,
    by: q.data?.match_by ?? "gain",
    rg: q.data?.white.r_g ?? null,
    bg: q.data?.white.b_g ?? null,
    ...typed,
  };
  const number = (v: number | string) => (typeof v === "number" ? v : null);
  return (
    <Card withBorder style={fit ? { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" } : undefined}>
      <Stack gap="sm" style={fit ? { flex: 1, minHeight: 0 } : undefined}>
        <Group justify="space-between" align="flex-end" gap="md">
          <div style={{ flex: "1 1 420px", minWidth: 0 }}>
            <Title order={4}>{t("settings.imageTitle")}</Title>
            <Text size="sm" c="dimmed">
              {t("settings.imageHelp")}
            </Text>
          </div>
          <Group gap="md" align="flex-end">
            <Stack gap={2}>
              <Text size="sm" fw={500}>
                {t("settings.whiteTarget")}
              </Text>
              <Group gap="xs" wrap="nowrap">
                {(["rg", "bg"] as const).map((k) => (
                  <NumberInput
                    key={k}
                    aria-label={`${t("settings.whiteTarget")} ${k === "rg" ? "R/G" : "B/G"}`}
                    leftSection={<Text size="xs">{k === "rg" ? "R/G" : "B/G"}</Text>}
                    leftSectionWidth={44}
                    w={130}
                    min={WHITE_MIN}
                    max={WHITE_MAX}
                    step={0.01}
                    decimalScale={2}
                    fixedDecimalScale
                    clampBehavior="blur"
                    value={targets[k] ?? ""}
                    onChange={(v) => setTyped((o) => ({ ...o, [k]: number(v) }))}
                  />
                ))}
              </Group>
            </Stack>
            <NumberInput
              label={t("settings.gainTarget")}
              w={190}
              min={TARGET_MIN}
              max={TARGET_MAX}
              clampBehavior="blur"
              allowDecimal={false}
              value={targets.level ?? ""}
              onChange={(v) => setTyped((o) => ({ ...o, level: number(v) }))}
            />
            <Stack gap={2}>
              <Text size="sm" fw={500}>
                {t("settings.matchBy")}
              </Text>
              <SegmentedControl
                aria-label={t("settings.matchBy")}
                value={targets.by}
                onChange={(v) => setTyped((o) => ({ ...o, by: v as Targets["by"] }))}
                data={[
                  { value: "gain", label: t("settings.ctl.gain_db") },
                  { value: "exposure", label: t("settings.ctl.exposure_us") },
                ]}
              />
            </Stack>
          </Group>
        </Group>
        {cameraIds.length > 2 && <CameraChooser cameras={cameras} shown={shown} unsaved={unsaved} onChange={show} />}
        <div
          style={{
            display: "grid",
            gap: "var(--mantine-spacing-lg)",
            gridTemplateColumns: `repeat(auto-fit, minmax(min(100%, ${fit ? 0 : 480}px), 1fr))`,
            ...(fit
              ? {
                  flex: 1,
                  minHeight: 0,
                  gridTemplateColumns: `repeat(${shown.length}, minmax(min(100%, 320px), 1fr))`,
                  overflowX: "auto",
                  gridTemplateRows: "minmax(0, 1fr)",
                }
              : {}),
          }}
        >
          {panels.map((id) => (
            <CameraPanel
              key={id}
              camera={id}
              targets={targets}
              fit={fit}
              hidden={!shown.includes(id)}
              narrow={shown.length > 2}
              onDirty={onDirty}
            />
          ))}
        </div>
      </Stack>
    </Card>
  );
}

function CameraPanel({
  camera,
  targets,
  fit,
  hidden,
  narrow,
  onDirty,
}: {
  camera: string;
  targets: Targets;
  fit: boolean;
  hidden: boolean;
  narrow: boolean;
  onDirty: (camera: string, dirty: boolean) => void;
}) {
  const target = targets.level;
  const { t } = useTranslation();
  const qc = useQueryClient();
  const key = ["camera-controls", camera];
  const q = useQuery({ queryKey: key, queryFn: () => api.cameraControls(camera) });
  const [local, setLocal] = useState<Values>({}); // values changed here since the last load / save
  const [snapshot, setSnapshot] = useState<Values | null>(null); // what the camera had when opened
  const pending = useRef<Values>({});
  const timer = useRef<number | undefined>(undefined);

  const controls = q.data?.controls ?? [];
  const available = controls.filter((c) => c.available && c.value != null);
  const server: Values = Object.fromEntries(available.map((c) => [c.name, c.value as number | boolean]));
  const values: Values = { ...server, ...local };

  // remember the values the camera had, for "revert"
  useEffect(() => {
    if (snapshot == null && available.length > 0) setSnapshot(server);
  }, [snapshot, available.length, server]);

  const apply = useMutation({
    mutationFn: (body: CameraControlsIn) => api.setCameraControls(camera, body),
    onSuccess: (data) => qc.setQueryData(key, data),
  });

  const change = (name: string, v: number | boolean) => {
    setLocal((l) => ({ ...l, [name]: v }));
    pending.current[name] = v;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      const values = pending.current;
      pending.current = {};
      apply.mutate({ values, save: false }); // live only
    }, 200);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const save = () => {
    window.clearTimeout(timer.current);
    pending.current = {};
    apply.mutate(
      { values: values, save: true },
      {
        onSuccess: (data) => {
          setLocal({});
          setSnapshot(Object.fromEntries(data.controls.filter((c) => c.available && c.value != null).map((c) => [c.name, c.value as number | boolean])));
        },
      },
    );
  };
  const revert = () => {
    if (!snapshot) return;
    window.clearTimeout(timer.current);
    pending.current = {};
    apply.mutate({ values: snapshot, save: false }, { onSuccess: () => setLocal({}) });
  };

  // a box over something white on the live view: its colour and brightness, and the camera matched to the targets
  const [picking, setPicking] = useState(false);
  const [area, setArea] = useState<AreaBox | null>(null);
  const matched = (data: CameraControlsInfo) => {
    qc.setQueryData(key, data);
    setLocal({});
    setSnapshot(null); // taken again from the new values
    void level.refetch();
  };
  const wb = useMutation({
    mutationFn: ({ box, rg, bg }: { box: AreaBox; rg: number; bg: number }) => api.whiteBalanceArea(camera, box, { r_g: rg, b_g: bg }),
    onSuccess: (data) => matched(data.controls),
  });
  const bright = useMutation({
    mutationFn: ({ box, to }: { box: AreaBox; to: number }) => api.matchBrightnessArea(camera, box, to, targets.by),
    onSuccess: (data) => matched(data.controls),
  });
  const matching = wb.isPending || bright.isPending;
  const level = useQuery({
    queryKey: ["camera-area", camera, area],
    queryFn: () => api.cameraArea(camera, area as AreaBox),
    enabled: area != null && !hidden,
    refetchInterval: 700,
    placeholderData: (previous) => previous,
    retry: false,
  });
  const forget = () => {
    wb.reset();
    bright.reset();
  };
  const choose = (box: AreaBox) => {
    forget();
    setArea(box);
    setPicking(false);
  };
  const problem = (e: unknown) =>
    e instanceof ApiError && e.code
      ? t(`settings.wbErr.${e.code}`, { defaultValue: e.message })
      : e instanceof Error
        ? e.message
        : String(e);
  const overlay =
    picking || area
      ? (w: number, h: number) => <BoxSelect width={w} height={h} box={area} active={picking} onChange={choose} />
      : undefined;
  const byName = Object.fromEntries(controls.map((c) => [c.name, c]));
  const hasWb = !!byName.wb_red?.available;
  const canMatch = !!byName[targets.by === "gain" ? "gain_db" : "exposure_us"]?.available;
  const { rg, bg } = targets;
  const whiteOk = [rg, bg].every((v) => v != null && v >= WHITE_MIN && v <= WHITE_MAX);

  const dirty = Object.keys(local).length > 0;
  useEffect(() => onDirty(camera, dirty), [camera, dirty, onDirty]);
  const size = (v: number) => (bright.data?.by === "exposure" ? `${v.toFixed(0)} µs` : `${v.toFixed(1)} dB`);
  const savedKeys = Object.keys(q.data?.saved ?? {});
  const targetOk = target != null && target >= TARGET_MIN && target <= TARGET_MAX;
  const now = area ? level.data : undefined;

  return (
    <div
      style={{ display: hidden ? "none" : "flex", flexDirection: "column", gap: 8, minWidth: 0, minHeight: 0 }}
      data-camera-panel={hidden ? undefined : camera}
    >
      <Group justify="space-between" gap="xs">
        <Group gap="xs" wrap="nowrap">
          <Text fw={700}>{camera}</Text>
          {available.length > 0 &&
            (dirty ? (
              <Badge color="orange">{t("calib.adjUnsaved")}</Badge>
            ) : savedKeys.length > 0 ? (
              <Badge>{t("settings.imageSavedBadge")}</Badge>
            ) : (
              <Badge color="gray">{t("settings.imageCameraDefault")}</Badge>
            ))}
          {apply.isPending && <Badge variant="light">{t("settings.imageApplying")}</Badge>}
        </Group>
        {available.length > 0 && (
          <Group gap="xs" wrap="nowrap">
            <Button size="xs" variant="default" leftSection={<IconArrowBackUp size={16} />} disabled={!dirty || !snapshot || matching} onClick={revert}>
              {t("calib.adjRevert")}
            </Button>
            <Button size="xs" leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty || matching} loading={apply.isPending} onClick={save}>
              {t("settings.imageSave", { camera })}
            </Button>
          </Group>
        )}
      </Group>
      <div style={{ flex: fit ? "0 0 50%" : undefined, minHeight: 0 }}>
        {!hidden && (
          <LivePreview cameraId={camera} height={fit ? "100%" : "min(46vh, 480px)"} maxWidth={1280} fps={6} overlay={overlay} />
        )}
      </div>
      <div style={fit ? { flex: 1, minHeight: 0, overflowY: "auto", paddingRight: 4 } : undefined}>
        <Stack gap="sm">
          {q.error && <Alert color="red">{String(q.error)}</Alert>}
          {q.data?.error && <Alert color="orange">{q.data.error}</Alert>}
          {apply.data && apply.data.failed.length > 0 && (
            <Alert color="orange">
              {t("settings.imageFailed", { names: apply.data.failed.map((n) => t(`settings.ctl.${n}`, n)).join(", ") })}
            </Alert>
          )}
          {apply.error && <Alert color="red">{String(apply.error)}</Alert>}

          <Group gap="xs">
            <Button
              size="xs"
              variant={picking ? "filled" : "default"}
              leftSection={<IconMarquee2 size={16} />}
              disabled={matching}
              onClick={() => setPicking((p) => !p)}
            >
              {t(picking ? "common.cancel" : area ? "settings.wbAreaAgain" : "settings.wbAreaPick")}
            </Button>
            {hasWb && (
              <Button
                size="xs"
                leftSection={<IconColorPicker size={16} />}
                disabled={!area || picking || dirty || !whiteOk || bright.isPending}
                loading={wb.isPending}
                onClick={() => {
                  forget();
                  if (area && rg != null && bg != null) wb.mutate({ box: area, rg, bg });
                }}
              >
                {t("settings.wbAreaApply")}
              </Button>
            )}
            {canMatch && (
              <Button
                size="xs"
                leftSection={<IconBrightnessUp size={16} />}
                disabled={!area || picking || dirty || !targetOk || wb.isPending}
                loading={bright.isPending}
                onClick={() => {
                  forget();
                  if (area && target != null) bright.mutate({ box: area, to: target });
                }}
              >
                {t("settings.gainApply", { target: target ?? "" })}
              </Button>
            )}
          </Group>
          {now ? (
            <Group gap="lg" data-area-level={now.level}>
              <Text fw={700} c={targetOk && Math.abs(now.level - (target ?? 0)) <= NEAR ? "green" : undefined}>
                {t("settings.areaLevel", { level: now.level.toFixed(0) })}
              </Text>
              <Text size="sm">{`R ${now.r.toFixed(0)} · G ${now.g.toFixed(0)} · B ${now.b.toFixed(0)}`}</Text>
              {now.g > 1 && <Text size="sm">{`R/G ${(now.r / now.g).toFixed(2)} · B/G ${(now.b / now.g).toFixed(2)}`}</Text>}
              {now.clipped > 0.02 && (
                <Text size="sm" c="orange">
                  {t("settings.areaClipped", { percent: (now.clipped * 100).toFixed(0) })}
                </Text>
              )}
              <ActionIcon
                variant="subtle"
                color="gray"
                aria-label={t("settings.areaClear")}
                title={t("settings.areaClear")}
                disabled={matching}
                onClick={() => {
                  forget();
                  setArea(null);
                }}
              >
                <IconX size={16} />
              </ActionIcon>
            </Group>
          ) : (
            <Text size="sm" c="dimmed">
              {t(picking ? "settings.wbAreaDraw" : "settings.wbAreaHelp")}
            </Text>
          )}
          {dirty && area && (
            <Text size="xs" c="dimmed">
              {t("settings.wbAreaSaveFirst")}
            </Text>
          )}
          {level.error && area && <Alert color="red" py="xs">{problem(level.error)}</Alert>}
          {wb.data && (
            <Alert color={wb.data.reached ? "green" : "orange"} py="xs">
              {t(wb.data.reached ? "settings.wbAreaDone" : "settings.wbAreaNear", {
                rgBefore: wb.data.before.r_g.toFixed(2),
                bgBefore: wb.data.before.b_g.toFixed(2),
                rg: wb.data.after.r_g.toFixed(2),
                bg: wb.data.after.b_g.toFixed(2),
                rgTarget: wb.data.target.r_g.toFixed(2),
                bgTarget: wb.data.target.b_g.toFixed(2),
              })}
            </Alert>
          )}
          {bright.data && (
            <Alert color={bright.data.reached ? "green" : "orange"} py="xs">
              {t(
                bright.data.reached
                  ? "settings.gainDone"
                  : bright.data.limit
                    ? `settings.gainNot.${bright.data.by}_${bright.data.limit}`
                    : "settings.gainNot.unstable",
                {
                  before: bright.data.before.level.toFixed(0),
                  after: bright.data.after.level.toFixed(0),
                  target: bright.data.target,
                  what: t(bright.data.by === "gain" ? "settings.ctl.gain_db" : "settings.ctl.exposure_us"),
                  from: size(bright.data.value_before),
                  to: size(bright.data.value),
                },
              )}
            </Alert>
          )}
          {(wb.error || bright.error) && <Alert color="red" py="xs">{problem(wb.error ?? bright.error)}</Alert>}

          {q.data && !q.data.error && controls.length === 0 && (
            <Alert color="gray">{t("settings.imageNone", { driver: q.data.driver })}</Alert>
          )}
          {GROUPS.map((g) => {
            const items = g.items.map((n) => byName[n]).filter((c): c is CameraControl => !!c?.available);
            if (items.length === 0) return null;
            return (
              <Stack key={g.key} gap="xs">
                <Divider label={t(`settings.ctlGroup.${g.key}`)} labelPosition="left" />
                <SimpleGrid cols={narrow ? 1 : { base: 1, lg: 2 }} spacing="lg" verticalSpacing="xs">
                  {items.map((c) => {
                    const v = values[c.name];
                    if (c.kind === "bool") {
                      return (
                        <Switch
                          key={c.name}
                          label={t(`settings.ctl.${c.name}`, c.name)}
                          checked={Boolean(v)}
                          disabled={matching}
                          onChange={(e) => change(c.name, e.currentTarget.checked)}
                        />
                      );
                    }
                    const auto = AUTO_OF[c.name];
                    return (
                      <NumberControl
                        key={c.name}
                        c={c}
                        value={Number(v ?? 0)}
                        disabled={matching || (auto != null && Boolean(values[auto]))}
                        onChange={(n) => change(c.name, n)}
                      />
                    );
                  })}
                </SimpleGrid>
              </Stack>
            );
          })}
        </Stack>
      </div>
    </div>
  );
}
