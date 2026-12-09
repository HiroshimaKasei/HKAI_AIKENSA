// データ収集 (data acquisition): capture images only (no inspection, no results, no MySQL) into a folder, to
// collect training images for a new part or a new model. What is saved: the raw frame of each camera, the merged
// two-camera canvas, or a part's image region (what its models see). The PLC inspect button can capture too while
// this page is open (a lease the page renews; it runs out by itself when the page closes).
import {
  Alert,
  Anchor,
  Autocomplete,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Checkbox,
  Grid,
  Group,
  Image,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import {
  IconCamera,
  IconDeviceFloppy,
  IconFolder,
  IconInfoCircle,
  IconPlayerPlay,
  IconPlayerStop,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  acquisitionImageUrl,
  api,
  partImageUrl,
  type AcquisitionSettings,
  type AikensaEvent,
} from "@/api/client";
import { LivePreview } from "@/components/LivePreview";
import { MergePreview } from "@/components/MergePreview";
import { useNewEvents } from "@/hooks/useProduction";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const ARM_RENEW_MS = 8000; // the server lease is 20 s
const PREFIXES = ["OK_", "NG_"];

export function AcquisitionPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language.startsWith("en") ? "en" : "ja";
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["acquisition"],
    queryFn: api.acquisition,
    refetchInterval: 5000,
  });
  const recent = useQuery({
    queryKey: ["acquisition-recent"],
    queryFn: () => api.acquisitionRecent(24),
  });
  const folders = useQuery({
    queryKey: ["acquisition-folders"],
    queryFn: api.acquisitionFolders,
  });
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const [draft, setDraft] = useState<AcquisitionSettings | null>(null);
  const [notice, setNotice] = useState<{ color: string; text: string } | null>(
    null,
  );
  const [plc, setPlc] = useState(false);
  const [every, setEvery] = useState<number>(2);
  const [howMany, setHowMany] = useState<number>(20);
  const [auto, setAuto] = useState<{ left: number } | null>(null);
  const autoRef = useRef<number | undefined>(undefined);

  const saved = q.data?.settings;
  useEffect(() => {
    if (saved && draft === null) setDraft(saved);
  }, [saved, draft]);
  const s = draft ?? saved;
  const dirty = !!(
    draft &&
    saved &&
    JSON.stringify(draft) !== JSON.stringify(saved)
  );
  const set = (patch: Partial<AcquisitionSettings>) =>
    setDraft((d) => ({ ...(d ?? saved!), ...patch }));

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["acquisition"] });
    void qc.invalidateQueries({ queryKey: ["acquisition-recent"] });
    void qc.invalidateQueries({ queryKey: ["acquisition-folders"] });
  };
  const save = useMutation({
    mutationFn: (body: AcquisitionSettings) => api.setAcquisition(body),
    onSuccess: (d) => {
      qc.setQueryData(["acquisition"], d);
      setDraft(d.settings);
      void qc.invalidateQueries({ queryKey: ["acquisition-recent"] });
      void qc.invalidateQueries({ queryKey: ["acquisition-folders"] });
    },
  });
  const shoot = useMutation({
    mutationFn: async () => {
      if (dirty && draft) await save.mutateAsync(draft);
      return api.acquire();
    },
    onSuccess: (r) =>
      setNotice({
        color: "green",
        text: t("acq.saved", { files: r.files.join(", "), total: r.total }),
      }),
    onError: (e) => {
      setNotice({ color: "red", text: errText(e) });
      setAuto(null);
    },
    onSettled: refresh,
  });

  // PLC button: arm while the switch is on and the page is open (lease renewed); disarm when leaving
  useEffect(() => {
    if (!plc) return;
    const renew = () =>
      void api
        .armAcquisition(true)
        .catch((e) => setNotice({ color: "red", text: errText(e) }));
    renew();
    const id = window.setInterval(renew, ARM_RENEW_MS);
    return () => {
      window.clearInterval(id);
      void api.armAcquisition(false).catch(() => undefined);
    };
  }, [plc]);

  // interval capture: the next shot is planned when the previous one has finished
  useEffect(() => {
    if (!auto || shoot.isPending) return;
    if (auto.left <= 0) {
      setAuto(null);
      return;
    }
    autoRef.current = window.setTimeout(() => {
      shoot.mutate();
      setAuto((a) => (a ? { left: a.left - 1 } : a));
    }, every * 1000);
    return () => window.clearTimeout(autoRef.current);
  }, [auto, shoot.isPending]); // eslint-disable-line react-hooks/exhaustive-deps

  useNewEvents((ev: AikensaEvent) => {
    const d = ev.data as Record<string, unknown>;
    if (ev.type === "acquisition.captured" && d.source === "io") {
      setNotice({
        color: "green",
        text: t("acq.saved", {
          files: (d.files as string[]).join(", "),
          total: d.total,
        }),
      });
      refresh();
    } else if (ev.type === "acquisition.error") {
      setNotice({ color: "red", text: String(d.message ?? "") });
    }
  });

  if (q.error) return <Alert color="red">{errText(q.error)}</Alert>;
  if (!q.data || !s) return null;
  const a = q.data;
  const validParts = (parts.data ?? []).filter((p) => p.valid);
  const partLabel = (id: string) => {
    const p = validParts.find((x) => x.id === id);
    return p ? `${p.name?.[lang] ?? p.name?.ja ?? id} (${id})` : id;
  };
  const folderOptions = (folders.data ?? []).map((f) => f.folder);
  const folderCount = Object.fromEntries(
    (folders.data ?? []).map((f) => [f.folder, f.images]),
  );

  return (
    <Stack gap="md">
      <Title order={2}>{t("acq.title")}</Title>
      <Alert icon={<IconInfoCircle />} color="blue" variant="light">
        {t("acq.explain")}
      </Alert>
      {notice && (
        <Alert
          color={notice.color}
          withCloseButton
          onClose={() => setNotice(null)}
          py={6}
        >
          {notice.text}
        </Alert>
      )}
      <Grid>
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Stack gap="md">
            <Card withBorder padding="xs">
              <Preview s={s} />
            </Card>
            <Card withBorder>
              <Group justify="space-between" mb="xs">
                <Text fw={700}>{t("acq.recent")}</Text>
                <Text size="sm" c="dimmed">
                  {t("acq.inFolder", { n: a.target_images })}
                </Text>
              </Group>
              {recent.data?.length ? (
                <SimpleGrid cols={{ base: 3, md: 4, xl: 6 }} spacing="xs">
                  {recent.data.map((f) => (
                    <Anchor
                      key={f.name}
                      href={acquisitionImageUrl(f.name, a.target, 4096)}
                      target="_blank"
                    >
                      <Image
                        src={acquisitionImageUrl(f.name, a.target)}
                        radius="sm"
                        alt={f.name}
                      />
                      <Text size="xs" c="dimmed" truncate="end">
                        {f.name}
                      </Text>
                    </Anchor>
                  ))}
                </SimpleGrid>
              ) : (
                <Text size="sm" c="dimmed">
                  {t("acq.empty")}
                </Text>
              )}
            </Card>
          </Stack>
        </Grid.Col>

        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Stack gap="md">
            <Card withBorder>
              <Stack gap="sm">
                <Button
                  size="xl"
                  leftSection={<IconCamera size={28} />}
                  loading={shoot.isPending}
                  onClick={() => shoot.mutate()}
                >
                  {t("acq.shoot")}
                </Button>
                <Group gap={6} wrap="nowrap">
                  <IconFolder size={16} />
                  <Text
                    size="sm"
                    ff="monospace"
                    style={{ wordBreak: "break-all" }}
                  >
                    {a.target}
                  </Text>
                </Group>
                <Group gap="xs">
                  <Badge variant="light">
                    {t("acq.inFolder", { n: a.target_images })}
                  </Badge>
                  <Badge variant="light" color="gray">
                    {t("acq.session", { n: a.count })}
                  </Badge>
                </Group>
                <Group align="flex-end" gap="xs" wrap="nowrap">
                  <NumberInput
                    label={t("acq.every")}
                    min={0.5}
                    max={600}
                    step={0.5}
                    decimalScale={1}
                    w={110}
                    value={every}
                    onChange={(v) => setEvery(Number(v) || 1)}
                    disabled={!!auto}
                  />
                  <NumberInput
                    label={t("acq.howMany")}
                    min={1}
                    max={10000}
                    w={110}
                    value={howMany}
                    onChange={(v) => setHowMany(Number(v) || 1)}
                    disabled={!!auto}
                  />
                  {auto ? (
                    <Button
                      color="red"
                      leftSection={<IconPlayerStop size={16} />}
                      onClick={() => setAuto(null)}
                    >
                      {t("acq.stop", { n: auto.left })}
                    </Button>
                  ) : (
                    <Button
                      variant="light"
                      leftSection={<IconPlayerPlay size={16} />}
                      onClick={() => setAuto({ left: howMany })}
                    >
                      {t("acq.start")}
                    </Button>
                  )}
                </Group>
                <Switch
                  checked={plc}
                  onChange={(e) => setPlc(e.currentTarget.checked)}
                  label={t("acq.plc")}
                  description={t("acq.plcHelp")}
                />
                {plc && (
                  <Badge color={a.armed ? "orange" : "gray"} variant="filled">
                    {a.armed ? t("acq.armed") : t("acq.arming")}
                  </Badge>
                )}
              </Stack>
            </Card>

            <Card withBorder>
              <Stack gap="sm">
                <Text fw={700}>{t("acq.what")}</Text>
                <SegmentedControl
                  fullWidth
                  value={s.source ?? "cameras"}
                  onChange={(v) =>
                    set({ source: v as AcquisitionSettings["source"] })
                  }
                  data={[
                    { value: "cameras", label: t("acq.srcCameras") },
                    { value: "merged", label: t("acq.srcMerged") },
                    { value: "part", label: t("acq.srcPart") },
                  ]}
                />
                <Text size="xs" c="dimmed">
                  {t(`acq.help_${s.source ?? "cameras"}`)}
                </Text>
                {(s.source ?? "cameras") === "cameras" && (
                  <Group gap="md">
                    {a.cameras.map((c) => {
                      const all = !s.cameras?.length;
                      const on = all || s.cameras!.includes(c);
                      return (
                        <Checkbox
                          key={c}
                          label={c}
                          checked={on}
                          onChange={(e) => {
                            const cur = all ? a.cameras : s.cameras!;
                            const next = e.currentTarget.checked
                              ? [...cur, c]
                              : cur.filter((x) => x !== c);
                            set({
                              cameras:
                                next.length === a.cameras.length ? [] : next,
                            });
                          }}
                        />
                      );
                    })}
                  </Group>
                )}
                {s.source === "merged" && (
                  <Select
                    label={t("acq.profile")}
                    data={
                      a.profiles.length ? a.profiles : [s.profile ?? "default"]
                    }
                    value={s.profile ?? "default"}
                    onChange={(v) => v && set({ profile: v })}
                  />
                )}
                {s.source === "part" && (
                  <Select
                    label={t("acq.part")}
                    searchable
                    placeholder={t("acq.choosePart")}
                    data={validParts.map((p) => ({
                      value: p.id,
                      label: partLabel(p.id),
                    }))}
                    value={s.part ?? null}
                    onChange={(v) => set({ part: v })}
                  />
                )}

                <Text fw={700} mt="xs">
                  {t("acq.where")}
                </Text>
                <TextInput
                  label={t("acq.root")}
                  description={t("acq.rootHelp")}
                  placeholder={a.default_root}
                  value={s.root ?? ""}
                  onChange={(e) => set({ root: e.currentTarget.value || null })}
                  styles={{ input: { fontFamily: "monospace" } }}
                />
                <Autocomplete
                  label={t("acq.folder")}
                  description={t("acq.folderHelp")}
                  data={folderOptions}
                  value={s.folder ?? ""}
                  onChange={(v) => set({ folder: v })}
                  renderOption={({ option }) => (
                    <Group justify="space-between" w="100%" wrap="nowrap">
                      <Text size="sm">{option.value}</Text>
                      <Text size="xs" c="dimmed">
                        {t("acq.images", { n: folderCount[option.value] ?? 0 })}
                      </Text>
                    </Group>
                  )}
                  styles={{ input: { fontFamily: "monospace" } }}
                />
                <TextInput
                  label={t("acq.prefix")}
                  description={t("acq.prefixHelp")}
                  value={s.prefix ?? ""}
                  onChange={(e) => set({ prefix: e.currentTarget.value })}
                  rightSectionWidth={96}
                  rightSection={
                    <Group gap={4}>
                      {PREFIXES.map((p) => (
                        <Badge
                          key={p}
                          size="sm"
                          variant={s.prefix === p ? "filled" : "light"}
                          style={{ cursor: "pointer" }}
                          onClick={() =>
                            set({ prefix: s.prefix === p ? "" : p })
                          }
                        >
                          {p}
                        </Badge>
                      ))}
                    </Group>
                  }
                />
                <SegmentedControl
                  value={s.format ?? "png"}
                  onChange={(v) => set({ format: v as "png" | "jpg" })}
                  data={[
                    { value: "png", label: t("acq.png") },
                    { value: "jpg", label: t("acq.jpg") },
                  ]}
                />
                <Group gap="xs">
                  <Button
                    leftSection={<IconDeviceFloppy size={16} />}
                    disabled={!dirty}
                    loading={save.isPending}
                    onClick={() => draft && save.mutate(draft)}
                  >
                    {t("common.save")}
                  </Button>
                  {dirty && (
                    <Button variant="default" onClick={() => setDraft(saved!)}>
                      {t("acq.undo")}
                    </Button>
                  )}
                </Group>
                {dirty && (
                  <Text size="xs" c="orange">
                    {t("acq.unsaved")}
                  </Text>
                )}
                {save.error && (
                  <Text size="sm" c="red">
                    {errText(save.error)}
                  </Text>
                )}
              </Stack>
            </Card>
          </Stack>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}

/** What the next capture will look like (live). */
function Preview({ s }: { s: AcquisitionSettings }) {
  const { t } = useTranslation();
  const source = s.source ?? "cameras";
  const cams = useQuery({
    queryKey: ["acquisition"],
    queryFn: api.acquisition,
    select: (d) => d.cameras,
  });
  if (source === "cameras") {
    const ids = s.cameras?.length ? s.cameras : (cams.data ?? []);
    return (
      <SimpleGrid cols={Math.min(Math.max(ids.length, 1), 2)} spacing="xs">
        {ids.map((id) => (
          <Stack key={id} gap={2}>
            <Text size="sm" fw={600}>
              {id}
            </Text>
            <LivePreview cameraId={id} fps={3} maxWidth={960} height={300} />
          </Stack>
        ))}
      </SimpleGrid>
    );
  }
  if (source === "merged")
    return (
      <MergePreview profile={s.profile ?? "default"} fps={2} height={420} />
    );
  if (!s.part) {
    return (
      <Center h={300}>
        <Text c="dimmed">{t("acq.choosePart")}</Text>
      </Center>
    );
  }
  return <PartLive id={s.part} />;
}

/** The part's image region, refreshed after each load (what the part's models see). */
function PartLive({ id }: { id: string }) {
  const { t } = useTranslation();
  const [src, setSrc] = useState(() => partImageUrl(id, 1200));
  const [err, setErr] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    setSrc(partImageUrl(id, 1200));
    return () => window.clearTimeout(timer.current);
  }, [id]);
  const next = (delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(
      () => setSrc(partImageUrl(id, 1200)),
      delay,
    );
  };
  return (
    <Box pos="relative">
      <img
        src={src}
        alt={id}
        style={{
          width: "100%",
          maxHeight: 460,
          objectFit: "contain",
          display: err ? "none" : "block",
        }}
        onLoad={() => {
          setErr(false);
          next(700);
        }}
        onError={() => {
          setErr(true);
          next(3000);
        }}
      />
      {err && (
        <Center h={260}>
          <Text c="orange" size="sm" ta="center">
            {t("acq.noPartImage")}
          </Text>
        </Center>
      )}
    </Box>
  );
}
