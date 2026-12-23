// Settings: machine-local station settings: camera roles (which physical camera is cam1 = left, cam2 = right,
// chosen by serial number), image controls, crop regions, PLC button timing, the MySQL connection and the SAM 2
// model (downloaded by the program) with every part's box expansion before SAM.
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  Code,
  Group,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  Title,
} from "@mantine/core";
import { IconArrowsExchange, IconDeviceFloppy, IconDownload, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, snapshotUrl, type CameraSettings } from "@/api/client";
import { CameraControlsCard } from "@/components/CameraControlsCard";
import { FitScreen, fillStyle, useFitScreen } from "@/components/FitScreen";
import { FpsText } from "@/components/FpsText";
import { LivePreview } from "@/components/LivePreview";
import { AgentSettingsCard } from "@/components/AgentSettingsCard";
import { AgcSettingsCards } from "@/components/AgcSettingsCard";
import { DioSettingsCards } from "@/components/DioSettingsCard";
import { AssistantSettingsPanel } from "@/components/AssistantSettingsCard";
import { DailyRuleCard } from "@/components/DailyCheckNotice";
import { LockSettingsCard } from "@/components/EngineeringLock";
import { ImageSharePanel } from "@/components/ImageSharePanel";
import { ModelUpdatesPanel } from "@/components/ModelUpdatesPanel";
import { SamSettingsPanel } from "@/components/SamSettingsCard";
import { StateBadge } from "@/components/StateBadge";
import { ThisPcForm } from "@/components/ThisPcCard";
import {
  DisplayCard,
  ImageRetentionCard,
  MetricsCard,
  MySqlSettingsCard,
  PlcTimingCard,
  SioAddressCard,
} from "@/components/StationSettingsCards";
import { useStatus } from "@/hooks/useStatus";

function CameraRoles({ data, fit = false }: { data: CameraSettings; fit?: boolean }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { data: status } = useStatus(); // frame count and the driver's own values (was the カメラ page)
  const assignable = data.cameras.filter((c) => c.device != null);
  const initial = Object.fromEntries(assignable.map((c) => [c.id, c.device ?? ""]));
  const initialRot = Object.fromEntries(data.cameras.map((c) => [c.id, c.rotate_180]));
  const initialFps = Object.fromEntries(data.cameras.map((c) => [c.id, c.max_fps]));
  const [draft, setDraft] = useState<Record<string, string>>(initial);
  const [rot, setRot] = useState<Record<string, boolean>>(initialRot);
  const [rate, setRate] = useState<Record<string, number>>(initialFps);
  const [move, setMove] = useState(true);
  const initialKey = JSON.stringify([initial, initialRot, initialFps]);
  const revert = () => {
    const [d, r, f] = JSON.parse(initialKey) as [
      Record<string, string>,
      Record<string, boolean>,
      Record<string, number>,
    ];
    setDraft(d);
    setRot(r);
    setRate(f);
  };
  // reset the draft only when the saved assignment changes
  useEffect(revert, [initialKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify([draft, rot, rate]) !== initialKey;
  const rotChanged = data.cameras.filter((c) => rot[c.id] !== c.rotate_180).map((c) => c.id);
  const badFps = Object.values(rate).some((v) => !(v > 0 && v <= 120));
  const values = Object.values(draft);
  const duplicate = values.some((v, i) => v !== "" && values.indexOf(v) !== i);

  const save = useMutation({
    mutationFn: () =>
      api.setCameraSettings({
        cameras: draft,
        move_calibration: move,
        rotate_180: rot,
        fps: rate,
      }),
    onSuccess: (out) => {
      qc.setQueryData(["cameraSettings"], out);
      void qc.invalidateQueries({ queryKey: ["status"] });
      void qc.invalidateQueries({ queryKey: ["calibration"] });
    },
  });

  const agc = !!useStatus().data?.agc; // cam1 inspects, cam2 only looks at the tape
  const options = data.devices.map((d) => ({
    value: d.serial,
    label: `${d.serial} — ${d.model}${d.supported ? "" : ` (${t("settings.unsupported")})`}`,
    disabled: !d.supported,
  }));
  const swap = () => {
    const [a, b] = assignable;
    if (!a || !b) return;
    setDraft((d) => ({ ...d, [a.id]: d[b.id] ?? "", [b.id]: d[a.id] ?? "" }));
  };

  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t(agc ? "settings.cameraRolesAgc" : "settings.cameraRoles")}</Title>
          {dirty && <Badge color="orange">{t("calib.adjUnsaved")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t(agc ? "settings.cameraRolesHelpAgc" : "settings.cameraRolesHelp")}
        </Text>
        <SimpleGrid cols={{ base: 1, md: Math.max(1, Math.min(data.cameras.length, 3)) }}>
          {data.cameras.map((c) => {
            const known = data.devices.find((d) => d.serial === draft[c.id]);
            const live = status?.cameras.find((s) => s.camera_id === c.id);
            return (
              <Card key={c.id} withBorder padding="sm">
                <Stack gap="xs">
                  <Group justify="space-between">
                    <Group gap="xs">
                      <Title order={5}>{c.id}</Title>
                      {c.name && <Text c="dimmed">{c.name}</Text>}
                    </Group>
                    <Group gap="xs">
                      <StateBadge state={c.state} />
                      <Button
                        component="a"
                        href={snapshotUrl(c.id)}
                        download={`${c.id}_${Date.now()}.jpg`}
                        size="xs"
                        variant="light"
                        leftSection={<IconDownload size={14} />}
                      >
                        {t("camera.snapshot")}
                      </Button>
                    </Group>
                  </Group>
                  <LivePreview cameraId={c.id} height={fit ? "min(340px, 30vh)" : 340} maxWidth={1280} fps={4} />
                  <Group gap="lg">
                    <FpsText fps={c.fps} maxFps={c.max_fps} />
                    <Text size="sm">
                      {c.width && c.height ? `${c.width}×${c.height}` : "-"}
                      {c.model ? ` · ${c.model}` : ""}
                    </Text>
                  </Group>
                  {c.driver === "ic4" ? (
                    <Select
                      label={t("settings.device")}
                      data={
                        known || !draft[c.id]
                          ? options
                          : [
                              ...options,
                              {
                                value: draft[c.id] ?? "",
                                label: `${draft[c.id]} (${t("settings.notConnected")})`,
                                disabled: false,
                              },
                            ]
                      }
                      value={draft[c.id] ?? null}
                      onChange={(v) => setDraft((d) => ({ ...d, [c.id]: v ?? "" }))}
                    />
                  ) : c.driver === "opencv" ? (
                    <NumberInput
                      label={t("settings.opencvIndex")}
                      min={0}
                      value={Number(draft[c.id] ?? 0)}
                      onChange={(v) =>
                        setDraft((d) => ({
                          ...d,
                          [c.id]: String(Number(v) || 0),
                        }))
                      }
                    />
                  ) : (
                    <Text size="sm" c="dimmed">
                      {t("settings.simulated")}
                    </Text>
                  )}
                  <Group align="flex-end" gap="lg">
                    <NumberInput
                      label={t("settings.fpsRequest")}
                      description={t("settings.fpsStation", {
                        v: c.station_fps,
                      })}
                      w={300}
                      min={0.5}
                      max={120}
                      step={1}
                      decimalScale={1}
                      value={rate[c.id] ?? c.max_fps}
                      onChange={(v) => setRate((r) => ({ ...r, [c.id]: Number(v) || 0 }))}
                      error={!((rate[c.id] ?? 0) > 0 && (rate[c.id] ?? 0) <= 120) ? "0 < fps ≤ 120" : undefined}
                    />
                    <Switch
                      mb={6}
                      size="md"
                      label={t("settings.rotate180")}
                      description={
                        !c.rotate_180 || c.hw_rotation == null
                          ? undefined
                          : t(c.hw_rotation ? "settings.rotateHw" : "settings.rotateSw")
                      }
                      checked={rot[c.id] ?? false}
                      onChange={(e) => {
                        const v = e.currentTarget.checked;
                        setRot((r) => ({ ...r, [c.id]: v }));
                      }}
                    />
                  </Group>
                  {c.station_device != null && c.station_device !== c.device && (
                    <Text size="xs" c="dimmed">
                      {t("settings.stationValue", {
                        value: c.station_device,
                      })}
                    </Text>
                  )}
                  {c.last_error && (
                    <Text size="sm" c={c.state === "unsupported" ? "red" : "orange"}>
                      {c.last_error}
                    </Text>
                  )}
                  {live && (
                    <details>
                      <summary
                        style={{
                          cursor: "pointer",
                          fontSize: "var(--mantine-font-size-sm)",
                          opacity: 0.8,
                        }}
                      >
                        {t("camera.details")}
                      </summary>
                      <Text size="xs" mt={4}>
                        {t("camera.driver")}: {live.driver} · {t("camera.frames")}: {live.frames}
                      </Text>
                      <Code
                        block
                        mt={4}
                        style={{
                          fontSize: 14,
                          whiteSpace: "pre-wrap",
                          wordBreak: "break-all",
                        }}
                      >
                        {JSON.stringify(live.driver_info, null, 1)}
                      </Code>
                    </details>
                  )}
                </Stack>
              </Card>
            );
          })}
        </SimpleGrid>
        {rotChanged.length > 0 && (
          <Alert color="blue" variant="light">
            {t("settings.rotateWarning", { list: rotChanged.join(", ") })}
          </Alert>
        )}
        <Checkbox
          display={agc ? "none" : undefined} // no calibration on the AGC machine
          checked={move}
          onChange={(e) => setMove(e.currentTarget.checked)}
          label={t("settings.moveCalibration")}
          description={t("settings.moveCalibrationHelp")}
        />
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty || duplicate || badFps}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            {t("settings.saveRoles")}
          </Button>
          {assignable.length === 2 && !agc && (
            <Button variant="default" leftSection={<IconArrowsExchange size={16} />} onClick={swap}>
              {t("settings.swap", {
                a: assignable[0]?.id,
                b: assignable[1]?.id,
              })}
            </Button>
          )}
          <Button variant="default" disabled={!dirty} onClick={revert}>
            {t("calib.adjRevert")}
          </Button>
        </Group>
        {duplicate && <Alert color="red">{t("settings.duplicate")}</Alert>}
        {save.error && (
          <Alert color="red">{save.error instanceof Error ? save.error.message : String(save.error)}</Alert>
        )}
        {save.data && (
          <Alert color="green">
            {t("settings.rolesSaved")}
            {save.data.moved.length > 0 && ` ${t("settings.moved")}: ${save.data.moved.join(", ")}`}
          </Alert>
        )}
        <Text size="xs" c="dimmed">
          {data.local_file ? (
            <>
              {t("settings.localFile")} <Code>{data.local_file}</Code>
            </>
          ) : (
            t("settings.noLocalFile")
          )}
        </Text>
      </Stack>
    </Card>
  );
}

export function DevicesCard({ data }: { data: CameraSettings }) {
  const { t } = useTranslation();
  const req = data.requirements;
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Title order={4}>{t("settings.connected")}</Title>
        <Text size="sm">
          {t("settings.requirement", {
            models: req.models.join(" / "),
            w: req.resolution[0],
            h: req.resolution[1],
          })}
        </Text>
        {data.sdk_problem && data.cameras.some((c) => c.driver === "ic4") && (
          <Alert color="red">{data.sdk_problem}</Alert>
        )}
        {data.devices.length === 0 ? (
          <Text c="dimmed">{t("camera.noneFound")}</Text>
        ) : (
          <Table horizontalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("camera.model")}</Table.Th>
                <Table.Th>{t("camera.serial")}</Table.Th>
                <Table.Th>{t("settings.role")}</Table.Th>
                <Table.Th>{t("settings.support")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.devices.map((d) => (
                <Table.Tr key={d.serial}>
                  <Table.Td>{d.model}</Table.Td>
                  <Table.Td ff="monospace">{d.serial}</Table.Td>
                  <Table.Td>{d.assigned_to ?? "-"}</Table.Td>
                  <Table.Td>
                    {d.supported ? (
                      <Badge color="green" variant="light">
                        {t("settings.supported")}
                      </Badge>
                    ) : (
                      <Stack gap={2}>
                        <Badge color="red" variant="light">
                          {t("settings.unsupported")}
                        </Badge>
                        <Text size="xs" c="red">
                          {d.reason}
                        </Text>
                      </Stack>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Stack>
    </Card>
  );
}

/** Tabs of the 2-camera line: the button, the 検査 page's result time and 日常点検 rule, SAM 2 for 日常点検, and what
 * only knows its parts and inspections (sharing pictures, released models, あい-ちゃん, commands for agents). */
const NOT_ON_AGC = ["plc", "display", "share", "updates", "sam", "assistant", "agents"];
const ONLY_AGC = ["agc", "dio"];

export function SettingsPage() {
  const { t } = useTranslation();
  const { data: status } = useStatus();
  const agc = !!status?.agc; // AGC machine (branch agc): 設定 → AGC instead of the SiO / button page
  const [params] = useSearchParams(); // ?tab=… (links from セットアップ)
  const q = useQuery({
    queryKey: ["cameraSettings"],
    queryFn: api.cameraSettings,
    refetchInterval: 5000,
  });
  const [wanted, setTab] = useState<string | null>(params.get("tab") ?? "pc");
  const tab = wanted && (agc ? NOT_ON_AGC : ONLY_AGC).includes(wanted) ? "pc" : wanted; // an old link
  useEffect(() => {
    if (params.get("tab")) setTab(params.get("tab")); // a link to another tab while this page is open
  }, [params]);
  // 1920 x 1080: every tab fits the screen (long parts scroll in their own box)
  const fit = useFitScreen("75em");
  const panel = fit ? { flex: 1, minHeight: 0, overflowY: "auto" as const } : undefined;
  return (
    <FitScreen fit={fit} minHeight={640}>
      <Group justify="space-between" wrap="nowrap">
        <Group gap="md" align="baseline">
          <Title order={2}>{t("nav.settings")}</Title>
          <Text size="sm" c="dimmed">
            {t("settings.more")}
          </Text>
        </Group>
        <Button variant="default" leftSection={<IconRefresh size={16} />} onClick={() => void q.refetch()}>
          {t("common.refresh")}
        </Button>
      </Group>
      {q.error && <Alert color="red">{q.error instanceof Error ? q.error.message : String(q.error)}</Alert>}
      <Tabs value={tab} onChange={setTab} keepMounted={false} style={fit ? fillStyle() : undefined}>
        <Tabs.List mb="md">
          <Tabs.Tab value="pc">{t("settings.tabPc")}</Tabs.Tab>
          <Tabs.Tab value="cameras">{t("settings.tabCameras")}</Tabs.Tab>
          <Tabs.Tab value="image">{t("settings.tabImage")}</Tabs.Tab>
          {agc ? (
            <>
              <Tabs.Tab value="agc">{t("settings.tabAgc")}</Tabs.Tab>
              <Tabs.Tab value="dio">{t("settings.tabDio")}</Tabs.Tab>
            </>
          ) : (
            <Tabs.Tab value="plc">{t("settings.tabPlc")}</Tabs.Tab>
          )}
          {!agc && <Tabs.Tab value="display">{t("settings.tabDisplay")}</Tabs.Tab>}
          <Tabs.Tab value="metrics">{t("settings.tabMetrics")}</Tabs.Tab>
          <Tabs.Tab value="storage">{t("settings.tabStorage")}</Tabs.Tab>
          {!agc && <Tabs.Tab value="share">{t("settings.tabShare")}</Tabs.Tab>}
          <Tabs.Tab value="mysql">{t("settings.tabMysql")}</Tabs.Tab>
          {!agc && <Tabs.Tab value="updates">{t("settings.tabUpdates")}</Tabs.Tab>}
          {!agc && <Tabs.Tab value="sam">{t("settings.tabSam")}</Tabs.Tab>}
          {!agc && <Tabs.Tab value="assistant">{t("settings.tabAssistant")}</Tabs.Tab>}
          {!agc && <Tabs.Tab value="agents">{t("settings.tabAgents")}</Tabs.Tab>}
          <Tabs.Tab value="lock">{t("settings.tabLock")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="pc" style={panel}>
          <Card withBorder maw={900}>
            <Stack gap="xs">
              <Title order={4}>{t("thisPc.title")}</Title>
              <Text size="sm" c="dimmed">
                {t(agc ? "thisPc.helpAgc" : "thisPc.help")}
              </Text>
              <ThisPcForm />
            </Stack>
          </Card>
        </Tabs.Panel>
        <Tabs.Panel value="cameras" style={panel}>
          {q.data && (
            <Box
              style={{
                display: "grid",
                gap: "var(--mantine-spacing-md)",
                alignItems: "start",
                gridTemplateColumns: fit ? "minmax(0, 3fr) minmax(360px, 1fr)" : "minmax(0, 1fr)",
              }}
            >
              <CameraRoles data={q.data} fit={fit} />
              <DevicesCard data={q.data} />
            </Box>
          )}
        </Tabs.Panel>
        <Tabs.Panel value="image" style={fit ? fillStyle() : undefined}>
          {q.data && <CameraControlsCard cameraIds={q.data.cameras.map((c) => c.id)} fit={fit} />}
        </Tabs.Panel>
        <Tabs.Panel value="agc" style={panel}>
          {agc && <AgcSettingsCards />}
        </Tabs.Panel>
        <Tabs.Panel value="dio" style={panel}>
          {agc && <DioSettingsCards />}
        </Tabs.Panel>
        <Tabs.Panel value="plc" style={panel}>
          <SioAddressCard />
          <PlcTimingCard />
        </Tabs.Panel>
        <Tabs.Panel value="display" style={panel}>
          <DisplayCard />
          <DailyRuleCard />
        </Tabs.Panel>
        <Tabs.Panel value="metrics" style={panel}>
          <MetricsCard />
        </Tabs.Panel>
        <Tabs.Panel value="storage" style={panel}>
          <ImageRetentionCard />
        </Tabs.Panel>
        <Tabs.Panel value="share" style={panel}>
          <ImageSharePanel />
        </Tabs.Panel>
        <Tabs.Panel value="mysql" style={panel}>
          <MySqlSettingsCard />
        </Tabs.Panel>
        <Tabs.Panel value="updates" style={panel}>
          <ModelUpdatesPanel />
        </Tabs.Panel>
        <Tabs.Panel value="sam" style={panel}>
          <SamSettingsPanel />
        </Tabs.Panel>
        <Tabs.Panel value="assistant" style={panel}>
          <AssistantSettingsPanel />
        </Tabs.Panel>
        <Tabs.Panel value="agents" style={panel}>
          <AgentSettingsCard />
        </Tabs.Panel>
        <Tabs.Panel value="lock" style={panel}>
          <LockSettingsCard />
        </Tabs.Panel>
      </Tabs>
    </FitScreen>
  );
}
