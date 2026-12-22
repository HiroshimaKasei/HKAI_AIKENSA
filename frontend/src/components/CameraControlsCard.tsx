// Settings: image controls of every camera (exposure, gain, white balance, hue, ...) with the live views side by
// side, so that the cameras can be compared and matched. Every change goes to the camera at once (on its capture
// thread); "save" stores the values of that one camera so they are applied again at every start
// (data/settings/<station>/camera_controls.yaml). Matching: a box over the same white on each camera, first the
// white balance, then the gain until the box has the wanted brightness (one value for all cameras).
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Divider,
  Group,
  NumberInput,
  SimpleGrid,
  Slider,
  Stack,
  Switch,
  Text,
  Title,
} from "@mantine/core";
import { IconArrowBackUp, IconBrightnessUp, IconColorPicker, IconDeviceFloppy, IconMarquee2, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, type CameraControl, type CameraControlsIn, type CameraControlsInfo } from "@/api/client";
import { type Box as AreaBox, BoxSelect } from "@/components/BoxSelect";
import { LivePreview } from "@/components/LivePreview";

type Values = Record<string, number | boolean>;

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
const NEAR = 4; // shown green: as near as the backend accepts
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

/** `fit`: fill the height it is given (Settings page at 1920 x 1080): the live views stay in place and the controls
 * below each of them scroll. */
export function CameraControlsCard({ cameraIds, fit = false }: { cameraIds: string[]; fit?: boolean }) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState<number | null>(null); // null = the value kept for this PC
  const first = cameraIds[0] ?? "cam1";
  const q = useQuery({ queryKey: ["camera-controls", first], queryFn: () => api.cameraControls(first) });
  const target = typed ?? q.data?.target ?? null;
  return (
    <Card withBorder style={fit ? { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" } : undefined}>
      <Stack gap="sm" style={fit ? { flex: 1, minHeight: 0 } : undefined}>
        <Group justify="space-between" align="flex-end" wrap="nowrap">
          <div>
            <Title order={4}>{t("settings.imageTitle")}</Title>
            <Text size="sm" c="dimmed">
              {t("settings.imageHelp")}
            </Text>
          </div>
          <NumberInput
            label={t("settings.gainTarget")}
            w={320}
            style={{ flexShrink: 0 }}
            min={TARGET_MIN}
            max={TARGET_MAX}
            clampBehavior="blur"
            allowDecimal={false}
            value={target ?? ""}
            onChange={(v) => setTyped(typeof v === "number" ? v : null)}
          />
        </Group>
        <div
          style={{
            display: "grid",
            gap: "var(--mantine-spacing-lg)",
            gridTemplateColumns: `repeat(auto-fit, minmax(min(100%, ${fit ? 0 : 480}px), 1fr))`,
            ...(fit
              ? {
                  flex: 1,
                  minHeight: 0,
                  gridTemplateColumns: `repeat(${cameraIds.length}, minmax(0, 1fr))`,
                  gridTemplateRows: "minmax(0, 1fr)",
                }
              : {}),
          }}
        >
          {cameraIds.map((id) => (
            <CameraPanel key={id} camera={id} target={target} fit={fit} />
          ))}
        </div>
      </Stack>
    </Card>
  );
}

function CameraPanel({ camera, target, fit }: { camera: string; target: number | null; fit: boolean }) {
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

  // a box over something white on the live view: its colour and brightness, white balance and gain from it
  const [picking, setPicking] = useState(false);
  const [area, setArea] = useState<AreaBox | null>(null);
  const matched = (data: CameraControlsInfo) => {
    qc.setQueryData(key, data);
    setLocal({});
    setSnapshot(null); // taken again from the new values
    void level.refetch();
  };
  const wb = useMutation({
    mutationFn: (box: AreaBox) => api.whiteBalanceArea(camera, box),
    onSuccess: (data) => matched(data.controls),
  });
  const gain = useMutation({
    mutationFn: ({ box, to }: { box: AreaBox; to: number }) => api.matchGainArea(camera, box, to),
    onSuccess: (data) => matched(data.controls),
  });
  const matching = wb.isPending || gain.isPending;
  const level = useQuery({
    queryKey: ["camera-area", camera, area],
    queryFn: () => api.cameraArea(camera, area as AreaBox),
    enabled: area != null,
    refetchInterval: 700,
    placeholderData: (previous) => previous,
    retry: false,
  });
  const forget = () => {
    wb.reset();
    gain.reset();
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
  const hasGain = !!byName.gain_db?.available;

  const dirty = Object.keys(local).length > 0;
  const savedKeys = Object.keys(q.data?.saved ?? {});
  const targetOk = target != null && target >= TARGET_MIN && target <= TARGET_MAX;
  const now = area ? level.data : undefined;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, minWidth: 0, minHeight: 0 }} data-camera-panel={camera}>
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
        <LivePreview cameraId={camera} height={fit ? "100%" : "min(46vh, 480px)"} maxWidth={1280} fps={6} overlay={overlay} />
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
                disabled={!area || picking || dirty || gain.isPending}
                loading={wb.isPending}
                onClick={() => {
                  forget();
                  if (area) wb.mutate(area);
                }}
              >
                {t("settings.wbAreaApply")}
              </Button>
            )}
            {hasGain && (
              <Button
                size="xs"
                leftSection={<IconBrightnessUp size={16} />}
                disabled={!area || picking || dirty || !targetOk || wb.isPending}
                loading={gain.isPending}
                onClick={() => {
                  forget();
                  if (area && target != null) gain.mutate({ box: area, to: target });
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
            <Alert color={wb.data.neutral ? "green" : "orange"} py="xs">
              {t(wb.data.neutral ? "settings.wbAreaDone" : "settings.wbAreaNear", {
                rgBefore: wb.data.before.r_g.toFixed(2),
                bgBefore: wb.data.before.b_g.toFixed(2),
                rg: wb.data.after.r_g.toFixed(2),
                bg: wb.data.after.b_g.toFixed(2),
              })}
            </Alert>
          )}
          {gain.data && (
            <Alert color={gain.data.reached ? "green" : "orange"} py="xs">
              {t(gain.data.reached ? "settings.gainDone" : `settings.gainNot.${gain.data.limit ?? "unstable"}`, {
                before: gain.data.before.level.toFixed(0),
                after: gain.data.after.level.toFixed(0),
                target: gain.data.target,
                dbBefore: gain.data.gain_before.toFixed(1),
                db: gain.data.gain_db.toFixed(1),
              })}
            </Alert>
          )}
          {(wb.error || gain.error) && <Alert color="red" py="xs">{problem(wb.error ?? gain.error)}</Alert>}

          {q.data && !q.data.error && controls.length === 0 && (
            <Alert color="gray">{t("settings.imageNone", { driver: q.data.driver })}</Alert>
          )}
          {GROUPS.map((g) => {
            const items = g.items.map((n) => byName[n]).filter((c): c is CameraControl => !!c?.available);
            if (items.length === 0) return null;
            return (
              <Stack key={g.key} gap="xs">
                <Divider label={t(`settings.ctlGroup.${g.key}`)} labelPosition="left" />
                <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="lg" verticalSpacing="xs">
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
