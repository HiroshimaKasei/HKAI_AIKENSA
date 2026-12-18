// 設定 → アシスタント: the AI assistant of this PC (off by default) and its models: the tested list, Hugging Face, an
// own file. A model is used only after its self-test on this PC; 元に戻す goes back to the one before.
import {
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  FileButton,
  Group,
  Progress,
  ScrollArea,
  Select,
  Slider,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import {
  IconArrowBackUp,
  IconCloudDownload,
  IconFile,
  IconPlayerStop,
  IconRefresh,
  IconSearch,
  IconTestPipe,
  IconTrash,
 IconVolume } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { api, speakLocalAi, sendInPieces, type LocalAi, type LocalAiIn, type LocalAiInstall, type LocalAiModel } from "@/api/client";
import { playVoice, wakeSpeaker } from "@/hooks/voicePlayer";
import { localText, uiLang } from "@/i18n";
import { AiChanLookCard } from "@/components/AiChanLookCard";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const gb = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;
const STATE_COLOR = { off: "gray", starting: "blue", ready: "green", error: "red" } as const;
const FIT_COLOR: Record<string, string> = { yes: "green", tight: "yellow", no: "red" };

type Run = (fn: () => Promise<LocalAi>) => void;

interface CardProps {
  d: LocalAi;
  locked: boolean;
  run: Run;
}

export function AssistantSettingsPanel() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["localAi", "settings"],
    queryFn: api.localAi,
    refetchInterval: (query) => (query.state.data?.job.state === "running" ? 1000 : 5000),
  });
  const act = useMutation({
    mutationFn: (fn: () => Promise<LocalAi>) => fn(),
    onSuccess: (d) => {
      qc.setQueryData(["localAi", "settings"], d);
      void qc.invalidateQueries({ queryKey: ["localAi", "status"] });
    },
  });
  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const props: CardProps = { d, locked: !d.here || act.isPending, run: (fn) => act.mutate(fn) };
  return (
    <Stack>
      {!d.here && <Alert color="yellow">{t("assistant.onlyHere")}</Alert>}
      {act.error && (
        <Alert color="red" withCloseButton onClose={() => act.reset()}>
          {errText(act.error)}
        </Alert>
      )}
      <Box
        style={{
          display: "grid",
          gap: "var(--mantine-spacing-md)",
          gridTemplateColumns: "repeat(auto-fit, minmax(520px, 1fr))",
          alignItems: "start",
        }}
      >
        <Stack>
          <SwitchCard {...props} />
          <VoiceCard {...props} />
          <InstalledCard {...props} />
        </Stack>
        <Stack>
          <GetModelCard {...props} />
          <AiChanLookCard />
        </Stack>
      </Box>
    </Stack>
  );
}

const setter = (s: LocalAi["settings"], run: Run) => (change: Partial<LocalAiIn>) => {
  const { enabled, context, think_why, operate, voice, speaker, voice_volume, ears } = s;
  run(() => api.setLocalAi({ enabled, context, think_why, operate, voice, speaker, voice_volume, ears, ...change }));
};

/** How loud she speaks on this PC (every sentence is evened out first; the OK / NG sounds stay as they are). */
function VoiceVolume(props: { value: number; range: [number, number]; disabled: boolean; onSave: (v: number) => void }) {
  const { t } = useTranslation();
  const [lo, hi] = props.range;
  const [shown, setShown] = useState(props.value); // follows the hand; the saved value when that one changes
  useEffect(() => setShown(props.value), [props.value]);
  return (
    <Stack gap={4} maw={520}>
      <Text size="sm" fw={500}>
        {t("assistant.voice.volume")}: {shown} %
      </Text>
      <Text size="xs" c="dimmed">
        {t("assistant.voice.volumeHelp")}
      </Text>
      <Slider
        min={lo}
        max={hi}
        step={25}
        disabled={props.disabled}
        value={shown}
        onChange={setShown}
        onChangeEnd={(x) => x !== props.value && props.onSave(x)}
        label={(x) => `${x} %`}
        marks={[lo, 100, hi].map((x) => ({ value: x, label: `${x} %` }))}
        mb="lg"
        aria-label={t("assistant.voice.volume")}
      />
    </Stack>
  );
}

/** One sentence through the speaker: is it connected and loud enough? */
function TryVoice({ ready }: { ready: boolean }) {
  const { t, i18n } = useTranslation();
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");
  const play = async () => {
    setState("busy");
    try {
      void wakeSpeaker();
      const wav = await speakLocalAi(t("assistant.voice.trySentence"), uiLang(i18n.language));
      await playVoice(wav);
      setState("idle");
    } catch {
      setState("failed");
    }
  };
  return (
    <Stack gap={4}>
      <Group>
        <Button
          variant="default"
          leftSection={<IconVolume size={16} />}
          disabled={!ready}
          loading={state === "busy"}
          onClick={() => void play()}
        >
          {t("assistant.voice.try")}
        </Button>
        <Text size="xs" c="dimmed">
          {t(ready ? "assistant.voice.tryHelp" : "assistant.voice.tryOff")}
        </Text>
      </Group>
      {state === "failed" && (
        <Text size="sm" c="red">
          {t("assistant.voice.tryFailed")}
        </Text>
      )}
    </Stack>
  );
}

/** Talking mode: the voice pack (Whisper and the voices), its switch, her voice. */
function VoiceCard({ d, locked, run }: CardProps) {
  const { t, i18n } = useTranslation();
  const { settings: s, voice: v, status } = d;
  const set = setter(s, run);
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("assistant.voice.title")}</Title>
          {v.installed && <Badge color={STATE_COLOR[status.voice]}>{t(`assistant.state.${status.voice}`)}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t("assistant.voice.help")}
        </Text>
        {v.installed ? (
          <>
            <Switch
              size="md"
              label={t("assistant.voice.enable")}
              description={t("assistant.voice.enableHelp")}
              checked={s.voice}
              disabled={locked}
              onChange={(e) => set({ voice: e.currentTarget.checked })}
            />
            {v.error && (
              <Alert color="red">
                <Text size="sm">{v.error}</Text>
              </Alert>
            )}
            {v.on_cpu && <Text size="sm">{t("assistant.voice.onCpu")}</Text>}
            <Select
              label={t("assistant.voice.speaker")}
              description={t("assistant.voice.speakerHelp")}
              maw={520}
              allowDeselect={false}
              disabled={locked}
              value={v.speaker}
              data={v.speakers.map((x) => ({ value: x.id, label: localText(x.label, uiLang(i18n.language)) ?? x.id }))}
              onChange={(x) => x && set({ speaker: x })}
            />
            <VoiceVolume
              value={s.voice_volume}
              range={v.volume_range}
              disabled={locked}
              onSave={(x) => set({ voice_volume: x })}
            />
            <TryVoice ready={status.voice === "ready"} />
            <EarsList d={d} locked={locked} run={run} />
          </>
        ) : (
          <Button
            style={{ alignSelf: "flex-start" }}
            leftSection={<IconCloudDownload size={16} />}
            disabled={locked || d.job.state === "running"}
            onClick={() => run(api.installLocalAiVoice)}
          >
            {t("assistant.voice.install", { size: gb(v.size) })}
          </Button>
        )}
        <Text size="xs" c="dimmed">
          {t("assistant.voice.credit", { who: v.speakers.find((x) => x.id === v.speaker)?.credit })}
        </Text>
      </Stack>
    </Card>
  );
}

/** Speech recognition: the sizes of Whisper, one in use. */
function EarsList({ d, locked, run }: CardProps) {
  const { t, i18n } = useTranslation();
  const set = setter(d.settings, run);
  const lang = uiLang(i18n.language);
  return (
    <Stack gap="xs">
      <div>
        <Text size="sm" fw={500}>
          {t("assistant.voice.ears")}
        </Text>
        <Text size="xs" c="dimmed">
          {t("assistant.voice.earsHelp")}
        </Text>
      </div>
      {d.voice.ears_models.map((m) => (
        <Group key={m.id} justify="space-between" wrap="nowrap" align="flex-start">
          <div>
            <Text size="sm">{localText(m.label, lang) ?? m.id}</Text>
            <Text size="xs" c="dimmed">
              {localText(m.note, lang)} {t("assistant.voice.earsSize", { size: gb(m.size), gpu: m.gpu_gb })}
            </Text>
          </div>
          {m.id === d.voice.ears ? (
            <Badge color="green" style={{ flexShrink: 0 }}>
              {t("assistant.voice.earsInUse")}
            </Badge>
          ) : (
            <Button
              size="xs"
              variant="default"
              style={{ flexShrink: 0 }}
              leftSection={m.installed ? undefined : <IconCloudDownload size={14} />}
              disabled={locked || d.job.state === "running"}
              onClick={() => (m.installed ? set({ ears: m.id }) : run(() => api.installLocalAiEars(m.id)))}
            >
              {t(m.installed ? "assistant.voice.earsUse" : "assistant.voice.earsGet")}
            </Button>
          )}
        </Group>
      ))}
    </Stack>
  );
}

function SwitchCard({ d, locked, run }: CardProps) {
  const { t } = useTranslation();
  const { settings: s, status, gpu } = d;
  const set = setter(s, run);
  const used = gpu.total_gb != null && gpu.free_gb != null ? gpu.total_gb - gpu.free_gb : null;
  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Title order={4}>{t("assistant.title")}</Title>
          <Badge color={STATE_COLOR[status.state]}>{t(`assistant.state.${status.state}`)}</Badge>
        </Group>
        <Text size="sm" c="dimmed">
          {t("assistant.help")}
        </Text>
        <Switch
          size="md"
          label={t("assistant.enable")}
          description={t(s.model ? "assistant.enableHelp" : "assistant.needModel")}
          checked={s.enabled}
          disabled={locked || (!s.enabled && !s.model)}
          onChange={(e) => set({ enabled: e.currentTarget.checked })}
        />
        {status.error && (
          <Alert color="red" title={t(`assistant.error.${status.error.code}`, { defaultValue: t("assistant.error.failed") })}>
            <Text size="sm">{status.error.message}</Text>
            <Button
              mt="xs"
              size="xs"
              variant="light"
              leftSection={<IconRefresh size={14} />}
              disabled={locked}
              onClick={() => run(() => api.startLocalAi().then(api.localAi))}
            >
              {t("assistant.again")}
            </Button>
          </Alert>
        )}
        <Switch
          size="md"
          label={t("assistant.thinkWhy")}
          description={t("assistant.thinkWhyHelp")}
          checked={s.think_why}
          disabled={locked}
          onChange={(e) => set({ think_why: e.currentTarget.checked })}
        />
        <Switch
          size="md"
          label={t("assistant.operate")}
          description={t("assistant.operateHelp")}
          checked={s.operate}
          disabled={locked}
          onChange={(e) => set({ operate: e.currentTarget.checked })}
        />
        <Select
          label={t("assistant.context")}
          description={t("assistant.contextHelp")}
          maw={520}
          allowDeselect={false}
          disabled={locked}
          value={String(s.context)}
          data={[
            { value: "auto", label: t("assistant.contextAuto") },
            ...d.contexts.map((c) => ({ value: String(c), label: `${Math.round(c / 1024)}k` })),
          ]}
          onChange={(v) => v && set({ context: v === "auto" ? "auto" : Number(v) })}
        />
        {gpu.name && (
          <Box>
            <Text size="sm">
              {t("assistant.gpu", {
                name: gpu.name,
                used: used?.toFixed(1) ?? "-",
                total: gpu.total_gb?.toFixed(1) ?? "-",
              })}
            </Text>
            <Progress mt={4} value={used != null && gpu.total_gb ? (used / gpu.total_gb) * 100 : 0} />
            {d.running && (
              <Text size="sm" c="dimmed" mt={4}>
                {t("assistant.running", {
                  name: d.running.name,
                  gb: d.running.memory_gb?.toFixed(1) ?? "-",
                  k: Math.round(d.running.context / 1024),
                })}
              </Text>
            )}
          </Box>
        )}
        {!gpu.usable && <Alert color="orange">{t("assistant.noGpu")}</Alert>}
      </Stack>
    </Card>
  );
}

function InstalledCard({ d, locked, run }: CardProps) {
  const { t } = useTranslation();
  const busy = d.job.state === "running";
  if (!d.installed.length) return null;
  const back = d.installed.find((m) => m.id === d.settings.previous);
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Group justify="space-between">
          <Title order={4}>{t("assistant.installed")}</Title>
          {back && (
            <Button
              size="xs"
              variant="default"
              leftSection={<IconArrowBackUp size={14} />}
              disabled={locked || busy}
              onClick={() => run(api.undoLocalAi)}
            >
              {t("assistant.undo", { name: back.name })}
            </Button>
          )}
        </Group>
        {d.installed.map((m) => (
          <Card key={m.id} withBorder padding="sm">
            <Stack gap={6}>
              <Group justify="space-between">
                <Text fw={600} style={{ overflowWrap: "anywhere" }}>
                  {m.name}
                </Text>
                {m.id === d.settings.model ? (
                  <Badge color="green">{t("assistant.inUse")}</Badge>
                ) : (
                  <Button size="xs" disabled={locked || busy || !m.test?.ok} onClick={() => run(() => api.useLocalAi(m.id))}>
                    {t("assistant.use")}
                  </Button>
                )}
              </Group>
              <Text size="xs" c="dimmed" style={{ overflowWrap: "anywhere" }}>
                {gb(m.size + (m.mmproj_size ?? 0))} · {t(`assistant.source.${m.source}`)} ·{" "}
                {t("assistant.license", { name: m.license ?? t("assistant.licenseNone") })}
              </Text>
              <TestResult m={m} />
              <Group gap="xs">
                <Button
                  size="xs"
                  variant="default"
                  leftSection={<IconTestPipe size={14} />}
                  disabled={locked || busy}
                  onClick={() => run(() => api.testLocalAi(m.id))}
                >
                  {t("assistant.test")}
                </Button>
                <Button
                  size="xs"
                  variant="default"
                  leftSection={<IconTrash size={14} />}
                  disabled={locked || busy || (m.id === d.settings.model && d.settings.enabled)}
                  onClick={() => {
                    if (window.confirm(t("assistant.removeConfirm", { name: m.name }))) run(() => api.removeLocalAi(m.id));
                  }}
                >
                  {t("assistant.remove")}
                </Button>
              </Group>
            </Stack>
          </Card>
        ))}
      </Stack>
    </Card>
  );
}

/** What the self-test on this PC found. */
function TestResult({ m }: { m: LocalAiModel }) {
  const { t } = useTranslation();
  const r = m.test;
  if (!r) return <Badge color="orange">{t("assistant.notTested")}</Badge>;
  if (!r.ok)
    return (
      <Text size="xs" c="red">
        {t("assistant.testFailed", { why: r.error })}
      </Text>
    );
  const can = { japanese: r.japanese, tools: r.tools, picture: r.picture };
  return (
    <>
      <Group gap={6}>
        {Object.entries(can).map(([k, ok]) => (
          <Badge key={k} variant="light" color={ok ? "green" : "gray"}>
            {t(`assistant.can.${k}`)}: {t(ok ? "assistant.yes" : "assistant.no")}
          </Badge>
        ))}
      </Group>
      <Text size="xs" c="dimmed">
        {t("assistant.measured", {
          gb: r.memory_gb?.toFixed(1) ?? "-",
          speed: r.tokens_per_s != null ? Math.round(r.tokens_per_s) : "-",
          s: r.load_s ?? "-",
        })}
      </Text>
      {!r.tools && (
        <Text size="xs" c="orange">
          {t("assistant.noTools")}
        </Text>
      )}
    </>
  );
}

function FitBadge({ fits }: { fits?: string | null }) {
  const { t } = useTranslation();
  return fits ? (
    <Badge variant="light" color={FIT_COLOR[fits]}>
      {t(`assistant.fits.${fits}`)}
    </Badge>
  ) : null;
}

function JobView({ d, locked, run }: CardProps) {
  const { t } = useTranslation();
  const { job } = d;
  if (job.state === "idle") return null;
  if (job.state !== "running") {
    const color = { done: "green", error: "red", cancelled: "gray" }[job.state];
    return (
      <Alert color={color}>
        {t(`assistant.job.${job.state}`, { name: job.label })}
        {job.error && <Text size="sm">{job.error}</Text>}
      </Alert>
    );
  }
  const loading = job.step === "download" && !!job.total;
  return (
    <Card withBorder padding="sm">
      <Group justify="space-between" mb={6}>
        <Text size="sm">
          {job.label}: {t(`assistant.step.${job.step}`)}
          {loading ? ` ${gb(job.bytes ?? 0)} / ${gb(job.total ?? 0)}` : ""}
        </Text>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconPlayerStop size={14} />}
          disabled={locked}
          onClick={() => run(api.cancelLocalAiJob)}
        >
          {t("common.cancel")}
        </Button>
      </Group>
      <Progress value={loading ? ((job.bytes ?? 0) / (job.total ?? 1)) * 100 : 100} animated />
      <Text size="xs" c="dimmed" mt={4}>
        {t("assistant.jobHelp")}
      </Text>
    </Card>
  );
}

function GetModelCard(props: CardProps) {
  const { d, locked, run } = props;
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const off = locked || d.job.state === "running" || !d.gpu.usable;
  const install = (body: LocalAiInstall) => run(() => api.installLocalAi(body));
  return (
    <Card withBorder>
      <Stack>
        <Title order={4}>{t("assistant.get")}</Title>
        <Text size="sm" c="dimmed">
          {t("assistant.getHelp", { gb: gb(d.disk_free) })}
          {!d.runtime.installed && d.runtime.size ? ` ${t("assistant.runtime", { gb: gb(d.runtime.size) })}` : ""}
        </Text>
        <JobView {...props} />
        <Section title={t("assistant.recommended")}>
          {d.recommended.map((m) => (
            <Group key={m.id} justify="space-between" wrap="nowrap" align="flex-start">
              <Box style={{ minWidth: 0 }}>
                <Group gap={6}>
                  <Text fw={600}>{localText(m.label, lang)}</Text>
                  <FitBadge fits={m.fits} />
                </Group>
                <Text size="sm" c="dimmed">
                  {localText(m.note, lang)} {gb(m.size)} · {t("assistant.license", { name: m.license })}
                </Text>
              </Box>
              {m.installed ? (
                <Badge color="gray">{t("assistant.have")}</Badge>
              ) : (
                <Button
                  size="xs"
                  style={{ flexShrink: 0 }}
                  leftSection={<IconCloudDownload size={14} />}
                  disabled={off || m.fits === "no"}
                  onClick={() => install({ recommended: m.id })}
                >
                  {t("assistant.download")}
                </Button>
              )}
            </Group>
          ))}
        </Section>
        <HuggingFace off={off} install={install} />
        <OwnFile off={off} run={run} />
      </Stack>
    </Card>
  );
}

function Section({ title, help, children }: { title: string; help?: string; children: ReactNode }) {
  return (
    <Stack gap="xs" pt="sm" style={{ borderTop: "1px solid var(--mantine-color-default-border)" }}>
      <Title order={5}>{title}</Title>
      {help && (
        <Text size="sm" c="dimmed">
          {help}
        </Text>
      )}
      {children}
    </Stack>
  );
}

function HuggingFace({ off, install }: { off: boolean; install: (body: LocalAiInstall) => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const [known, setKnown] = useState(false); // "I checked the publisher and the licence"
  const search = useMutation({ mutationFn: api.searchHf });
  const files = useMutation({ mutationFn: api.hfFiles });
  const show = (repo: string) => {
    setKnown(false);
    files.mutate(repo);
  };
  const go = () => {
    files.reset();
    search.mutate(text.trim(), { onSuccess: (r) => r.length === 1 && r[0] && show(r[0].repo) });
  };
  const f = files.data;
  const error = files.error ?? search.error;
  return (
    <Section title="Hugging Face" help={t("assistant.hfHelp")}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!off && text.trim().length > 1) go();
        }}
      >
        <Group gap="xs" wrap="nowrap">
          <TextInput
            style={{ flex: 1 }}
            value={text}
            onChange={(e) => setText(e.currentTarget.value)}
            placeholder="unsloth/Qwen3.5-4B-GGUF"
            aria-label={t("assistant.hfSearch")}
          />
          <Button
            type="submit"
            variant="default"
            leftSection={<IconSearch size={14} />}
            loading={search.isPending || files.isPending}
            disabled={off || text.trim().length < 2}
          >
            {t("assistant.hfSearch")}
          </Button>
        </Group>
      </form>
      {error && <Alert color="red">{errText(error)}</Alert>}
      {search.data?.length === 0 && <Text size="sm">{t("assistant.hfNone")}</Text>}
      {!f && (search.data?.length ?? 0) > 0 && (
        <ScrollArea.Autosize mah={300}>
          <Table fz="sm" verticalSpacing={4}>
            <Table.Tbody>
              {search.data?.map((r) => (
                <Table.Tr key={r.repo}>
                  <Table.Td style={{ overflowWrap: "anywhere" }}>
                    {r.login ? (
                      <Text size="sm" c="dimmed">
                        {r.repo} ({t("assistant.hfLogin")})
                      </Text>
                    ) : (
                      <Anchor component="button" size="sm" ta="left" onClick={() => show(r.repo)}>
                        {r.repo}
                      </Anchor>
                    )}
                  </Table.Td>
                  <Table.Td>{r.license ?? t("assistant.licenseNone")}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea.Autosize>
      )}
      {f && (
        <Stack gap="xs">
          <Text size="sm" fw={600} style={{ overflowWrap: "anywhere" }}>
            {f.repo} · {t("assistant.license", { name: f.license ?? t("assistant.licenseNone") })}
          </Text>
          <Alert color="yellow">
            {t("assistant.unknown")}
            {!f.free_license && ` ${t("assistant.licenseWarn")}`}
            <Checkbox
              mt="xs"
              checked={known}
              onChange={(e) => setKnown(e.currentTarget.checked)}
              label={t("assistant.known")}
            />
          </Alert>
          {!f.files.length && <Text size="sm">{t("assistant.hfNoFile")}</Text>}
          <ScrollArea.Autosize mah={320}>
            <Table fz="sm" verticalSpacing={4}>
              <Table.Tbody>
                {f.files.map((x) => (
                  <Table.Tr key={x.path}>
                    <Table.Td style={{ overflowWrap: "anywhere" }}>{x.path}</Table.Td>
                    <Table.Td style={{ whiteSpace: "nowrap" }}>{gb(x.size)}</Table.Td>
                    <Table.Td>
                      <FitBadge fits={x.fits} />
                    </Table.Td>
                    <Table.Td>
                      <Button
                        size="xs"
                        variant="light"
                        disabled={off || !known || x.fits === "no" || f.login}
                        onClick={() => install({ repo: f.repo, path: x.path })}
                      >
                        {t("assistant.download")}
                      </Button>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </ScrollArea.Autosize>
          {f.mmproj && (
            <Text size="xs" c="dimmed">
              {t("assistant.withPicture", { file: f.mmproj.path, gb: gb(f.mmproj.size) })}
            </Text>
          )}
        </Stack>
      )}
    </Section>
  );
}

function OwnFile({ off, run }: { off: boolean; run: Run }) {
  const { t } = useTranslation();
  const [model, setModel] = useState<File | null>(null);
  const [pic, setPic] = useState<File | null>(null);
  const [sent, setSent] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const locked = off || sent != null;
  const send = async () => {
    if (!model) return;
    setError(null);
    setSent(0);
    try {
      const all = model.size + (pic?.size ?? 0);
      const upload = await sendInPieces(model, (x) => setSent((x * model.size) / all));
      const mmproj_upload = pic ? await sendInPieces(pic, (x) => setSent((model.size + x * pic.size) / all)) : null;
      run(() => api.installLocalAi({ upload, filename: model.name, mmproj_upload }));
      setModel(null);
      setPic(null);
    } catch (e) {
      setError(errText(e));
    } finally {
      setSent(null);
    }
  };
  return (
    <Section title={t("assistant.own")} help={t("assistant.ownHelp")}>
      <Group gap="xs">
        <FileButton accept=".gguf" onChange={setModel}>
          {(p) => (
            <Button {...p} variant="default" size="xs" leftSection={<IconFile size={14} />} disabled={locked}>
              {model?.name ?? t("assistant.ownModel")}
            </Button>
          )}
        </FileButton>
        <FileButton accept=".gguf" onChange={setPic}>
          {(p) => (
            <Button {...p} variant="default" size="xs" leftSection={<IconFile size={14} />} disabled={locked || !model}>
              {pic?.name ?? t("assistant.ownPicture")}
            </Button>
          )}
        </FileButton>
        <Button size="xs" disabled={locked || !model} onClick={() => void send()}>
          {t("assistant.ownTake")}
        </Button>
      </Group>
      {sent != null && <Progress value={sent * 100} animated />}
      {error && <Alert color="red">{error}</Alert>}
    </Section>
  );
}
