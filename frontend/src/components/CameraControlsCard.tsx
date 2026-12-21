// Settings: camera image controls (exposure, gain, white balance, hue, ...) next to a large live view.
// Every change goes to the camera at once (on its capture thread); "save" stores the values for this station so
// they are applied again at every start (data/settings/<station>/camera_controls.yaml).
import {
  Alert,
  Badge,
  Button,
  Card,
  Divider,
  Grid,
  Group,
  NumberInput,
  SegmentedControl,
  Slider,
  Stack,
  Switch,
  Text,
  Title,
} from "@mantine/core";
import { IconArrowBackUp, IconColorPicker, IconDeviceFloppy } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, type CameraControl, type CameraControlsIn } from "@/api/client";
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

/** `fit`: fill the height it is given (Settings page at 1920 x 1080): the live view takes the free space and the
 * controls scroll in their own column. */
export function CameraControlsCard({ cameraIds, fit = false }: { cameraIds: string[]; fit?: boolean }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [camera, setCamera] = useState<string>(cameraIds[0] ?? "cam1");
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

  // a new camera: forget local edits, remember its values for "revert"
  useEffect(() => {
    setLocal({});
    setSnapshot(null);
    pending.current = {};
  }, [camera]);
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

  // white balance from an area: draw a box over something white / grey on the live view
  const [picking, setPicking] = useState(false);
  const [area, setArea] = useState<AreaBox | null>(null);
  useEffect(() => {
    setPicking(false);
    setArea(null);
  }, [camera]);
  const wb = useMutation({
    mutationFn: (box: AreaBox) => api.whiteBalanceArea(camera, box),
    onSuccess: (data) => {
      qc.setQueryData(key, data.controls);
      setLocal({});
      setPicking(false);
    },
  });
  const wbProblem = (e: unknown) =>
    e instanceof ApiError && e.code
      ? t(`settings.wbErr.${e.code}`, { defaultValue: e.message })
      : e instanceof Error
        ? e.message
        : String(e);
  const overlay =
    picking || area
      ? (w: number, h: number) => <BoxSelect width={w} height={h} box={area} active={picking} onChange={setArea} />
      : undefined;
  const hasWb = !!controls.find((c) => c.name === "wb_red" && c.available);

  const dirty = Object.keys(local).length > 0;
  const savedKeys = Object.keys(q.data?.saved ?? {});
  const byName = Object.fromEntries(controls.map((c) => [c.name, c]));

  return (
    <Card withBorder style={fit ? { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" } : undefined}>
      <Stack style={fit ? { flex: 1, minHeight: 0 } : undefined}>
        <Group justify="space-between">
          <div>
            <Title order={4}>{t("settings.imageTitle")}</Title>
            <Text size="sm" c="dimmed">
              {t("settings.imageHelp")}
            </Text>
          </div>
          {cameraIds.length > 1 && (
            <SegmentedControl value={camera} onChange={setCamera} data={cameraIds.map((id) => ({ value: id, label: id }))} />
          )}
        </Group>
        <Columns
          fit={fit}
          left={
            fit ? (
              <div style={{ position: "absolute", inset: 0 }}>
                <LivePreview cameraId={camera} height="100%" maxWidth={1920} fps={8} overlay={overlay} />
              </div>
            ) : (
              <LivePreview cameraId={camera} height="min(66vh, 720px)" maxWidth={1920} fps={8} overlay={overlay} />
            )
          }
        >
            {q.error && <Alert color="red">{String(q.error)}</Alert>}
            {q.data?.error && <Alert color="orange">{q.data.error}</Alert>}
            {q.data && !q.data.error && controls.length === 0 && (
              <Alert color="gray">{t("settings.imageNone", { driver: q.data.driver })}</Alert>
            )}
            {available.length > 0 && (
              <Stack gap="sm">
                <Group gap="xs">
                  {dirty ? (
                    <Badge color="orange">{t("calib.adjUnsaved")}</Badge>
                  ) : savedKeys.length > 0 ? (
                    <Badge>{t("settings.imageSavedBadge")}</Badge>
                  ) : (
                    <Badge color="gray">{t("settings.imageCameraDefault")}</Badge>
                  )}
                  {apply.isPending && <Badge variant="light">{t("settings.imageApplying")}</Badge>}
                </Group>
                {GROUPS.map((g) => {
                  const items = g.items.map((n) => byName[n]).filter((c): c is CameraControl => !!c?.available);
                  if (items.length === 0) return null;
                  return (
                    <Stack key={g.key} gap="xs">
                      <Divider label={t(`settings.ctlGroup.${g.key}`)} labelPosition="left" />
                      {items.map((c) => {
                        const v = values[c.name];
                        if (c.kind === "bool") {
                          return (
                            <Switch
                              key={c.name}
                              label={t(`settings.ctl.${c.name}`, c.name)}
                              checked={Boolean(v)}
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
                            disabled={auto != null && Boolean(values[auto])}
                            onChange={(n) => change(c.name, n)}
                          />
                        );
                      })}
                    </Stack>
                  );
                })}
                {hasWb && (
                  <Stack gap="xs">
                    <Divider label={t("settings.wbAreaTitle")} labelPosition="left" />
                    <Text size="sm" c="dimmed">
                      {t(picking ? (area ? "settings.wbAreaReady" : "settings.wbAreaDraw") : "settings.wbAreaHelp")}
                    </Text>
                    <Group gap="xs">
                      {!picking ? (
                        <Button
                          variant="default"
                          leftSection={<IconColorPicker size={16} />}
                          disabled={dirty}
                          onClick={() => {
                            wb.reset();
                            setPicking(true);
                          }}
                        >
                          {t(area ? "settings.wbAreaAgain" : "settings.wbAreaPick")}
                        </Button>
                      ) : (
                        <>
                          <Button
                            leftSection={<IconColorPicker size={16} />}
                            disabled={!area}
                            loading={wb.isPending}
                            onClick={() => area && wb.mutate(area)}
                          >
                            {t("settings.wbAreaApply")}
                          </Button>
                          <Button
                            variant="default"
                            disabled={wb.isPending}
                            onClick={() => {
                              setPicking(false);
                              setArea(null);
                            }}
                          >
                            {t("common.cancel")}
                          </Button>
                        </>
                      )}
                    </Group>
                    {dirty && !picking && (
                      <Text size="xs" c="dimmed">
                        {t("settings.wbAreaSaveFirst")}
                      </Text>
                    )}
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
                    {wb.error && <Alert color="red" py="xs">{wbProblem(wb.error)}</Alert>}
                  </Stack>
                )}
                <Group justify="flex-end" mt="sm">
                  <Button variant="default" leftSection={<IconArrowBackUp size={16} />} disabled={!dirty || !snapshot} onClick={revert}>
                    {t("calib.adjRevert")}
                  </Button>
                  <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={apply.isPending} onClick={save}>
                    {t("settings.imageSave")}
                  </Button>
                </Group>
                {apply.data && apply.data.failed.length > 0 && (
                  <Alert color="orange">
                    {t("settings.imageFailed", { names: apply.data.failed.map((n) => t(`settings.ctl.${n}`, n)).join(", ") })}
                  </Alert>
                )}
                {apply.error && <Alert color="red">{String(apply.error)}</Alert>}
              </Stack>
            )}
        </Columns>
      </Stack>
    </Card>
  );
}

/** Live view left (8/12), controls right (4/12). `fit`: one row exactly as high as the free space, the controls
 * scroll in their own column. */
function Columns({ fit, left, children }: { fit: boolean; left: ReactNode; children: ReactNode }) {
  if (!fit) {
    return (
      <Grid>
        <Grid.Col span={{ base: 12, lg: 8 }}>{left}</Grid.Col>
        <Grid.Col span={{ base: 12, lg: 4 }}>{children}</Grid.Col>
      </Grid>
    );
  }
  return (
    <div
      style={{
        flex: 1,
        minHeight: 0,
        display: "grid",
        gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)",
        gridTemplateRows: "minmax(0, 1fr)",
        gap: "var(--mantine-spacing-md)",
      }}
    >
      <div style={{ position: "relative", minHeight: 0 }}>{left}</div>
      <div style={{ minHeight: 0, overflowY: "auto", paddingRight: 4 }}>{children}</div>
    </div>
  );
}
