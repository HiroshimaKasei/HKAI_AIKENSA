// 設定 → モデル更新: where this PC gets released AI models from, 自動更新, what is waiting or kept, and what another
// PC needs (connection code). The access key is typed here once; the server never sends it back.
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Code,
  CopyButton,
  Group,
  PasswordInput,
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
  IconCopy,
  IconDeviceFloppy,
  IconPlugConnected,
  IconRefresh,
} from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type ModelUpdates, type ModelUpdateSlot } from "@/api/client";
import { UpdateError, UpdateJob, useModelUpdates, useProblemText, useSetUpdates } from "@/components/ModelUpdateParts";

const STATE_COLOR: Record<string, string> = {
  same: "green",
  update: "blue",
  new: "blue",
  kept: "yellow",
  local: "yellow",
  unpublished: "gray",
};
const when = (s: string | null | undefined) => s?.slice(0, 16).replace("T", " ") ?? "—";

/** Hugging Face's form for a new key, filled in for this repository (read only, or write on a publishing PC). */
const keyLink = (repo: string, write: boolean) =>
  "https://huggingface.co/settings/tokens/new?tokenType=fineGrained" +
  `&displayName=${write ? "aikensa-publish" : "aikensa-station"}` +
  `&repos=model:${repo}` + // owner/name, checked by the server: only letters, digits, - _ .
  `&repoPermissions=${write ? "repo.write" : "repo.content.read"}`;

export function ModelUpdatesPanel() {
  const q = useModelUpdates();
  if (q.error) return <Alert color="red">{q.error.message}</Alert>;
  if (!q.data) return null;
  return (
    <Stack maw={1200}>
      <ConnectionCard data={q.data} />
      {q.data.configured && <StatusCard data={q.data} />}
      <PublisherCard data={q.data} />
    </Stack>
  );
}

function ConnectionCard({ data }: { data: ModelUpdates }) {
  const { t } = useTranslation();
  const set = useSetUpdates();
  const [source, setSource] = useState(data.source ?? "");
  const [auto, setAuto] = useState(data.auto_update);
  const [token, setToken] = useState("");
  const [code, setCode] = useState("");
  useEffect(() => setSource(data.source ?? ""), [data.source]);
  useEffect(() => setAuto(data.auto_update), [data.auto_update]);
  const save = useMutation({
    mutationFn: () => api.setModelUpdates({ source: source || null, auto_update: auto, token: token || null }),
    onSuccess: (out) => {
      setToken("");
      set(out);
    },
  });
  const connect = useMutation({
    mutationFn: () => api.connectModelUpdates(code),
    onSuccess: (out) => {
      setCode("");
      set(out);
    },
  });
  const test = useMutation({ mutationFn: api.testModelUpdates });
  const dirty = source !== (data.source ?? "") || auto !== data.auto_update || token !== "";
  const repo = data.kind === "hf" && source === data.source ? data.source : null;
  const write = data.publisher != null;
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("modelUpdates.title")}</Title>
          {dirty && <Badge color="orange">{t("calib.adjUnsaved")}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {t("modelUpdates.help")}
        </Text>
        {!data.configured && (
          <Group align="flex-end">
            <TextInput
              label={t("modelUpdates.enterCode")}
              description={t("modelUpdates.enterCodeHelp")}
              placeholder="aikensa-models;…"
              value={code}
              onChange={(e) => setCode(e.currentTarget.value)}
              style={{ flex: 1 }}
            />
            <Button
              leftSection={<IconPlugConnected size={16} />}
              disabled={!code.trim()}
              loading={connect.isPending}
              onClick={() => connect.mutate()}
            >
              {t("modelUpdates.connect")}
            </Button>
          </Group>
        )}
        <Group align="flex-start" grow>
          <TextInput
            label={t("modelUpdates.source")}
            description={t("modelUpdates.sourceHelp")}
            placeholder="owner/name"
            value={source}
            onChange={(e) => setSource(e.currentTarget.value)}
          />
          <PasswordInput
            label={t("modelUpdates.token")}
            description={t(data.has_token ? "modelUpdates.tokenSaved" : "modelUpdates.tokenHelp")}
            placeholder={data.has_token ? "••••••••" : "hf_…"}
            autoComplete="off"
            value={token}
            onChange={(e) => setToken(e.currentTarget.value)}
          />
        </Group>
        {repo && !data.has_token && (
          <Text size="sm">
            <Anchor href={keyLink(repo, write)} target="_blank" rel="noreferrer">
              {t(write ? "modelUpdates.makeWriteKey" : "modelUpdates.makeReadKey")}
            </Anchor>
          </Text>
        )}
        <Switch
          label={t("modelUpdates.auto")}
          description={t("modelUpdates.autoHelp")}
          checked={auto}
          onChange={(e) => setAuto(e.currentTarget.checked)}
        />
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            {t("modelUpdates.save")}
          </Button>
          <Button
            variant="default"
            leftSection={<IconPlugConnected size={16} />}
            disabled={dirty || !data.configured}
            loading={test.isPending}
            onClick={() => test.mutate()}
          >
            {t("modelUpdates.test")}
          </Button>
        </Group>
        <UpdateError error={connect.error ?? save.error ?? test.error} />
        {test.data && !dirty && (
          <Alert color="green">
            {t(test.data.number == null ? "modelUpdates.testEmpty" : "modelUpdates.testOk", { n: test.data.number })}
            {test.data.can_publish && ` ${t("modelUpdates.testWrite")}`}
          </Alert>
        )}
        {data.source && !data.configured && <Alert color="yellow">{t("modelUpdates.needCode")}</Alert>}
        {data.connection_code && (
          <Stack gap={4}>
            <Text size="sm" fw={600}>
              {t("modelUpdates.code")}
            </Text>
            <Text size="xs" c="dimmed">
              {t("modelUpdates.codeHelp")}
            </Text>
            <Group wrap="nowrap">
              <Code style={{ wordBreak: "break-all" }}>{data.connection_code}</Code>
              <CopyButton value={data.connection_code}>
                {({ copied, copy }) => (
                  <Button size="compact-sm" variant="default" leftSection={<IconCopy size={14} />} onClick={copy}>
                    {t(copied ? "modelUpdates.copied" : "modelUpdates.copy")}
                  </Button>
                )}
              </CopyButton>
            </Group>
          </Stack>
        )}
      </Stack>
    </Card>
  );
}

function StatusCard({ data }: { data: ModelUpdates }) {
  const { t } = useTranslation();
  const set = useSetUpdates();
  const check = useMutation({ mutationFn: api.checkModelUpdates, onSuccess: set });
  const install = useMutation({ mutationFn: (a: string[]) => api.installModelUpdates(a), onSuccess: set });
  const back = useMutation({ mutationFn: (a: string[]) => api.modelGoBack(a), onSuccess: set });
  const running = data.job.state === "running";
  const waiting = data.slots.filter((s) => s.state === "new" || s.state === "update").length;
  const r = data.release;
  // what needs a look first, then the parts in their order
  const rank = (s: ModelUpdateSlot) => (s.problem ? 0 : s.state === "same" ? 2 : s.state === "unpublished" ? 3 : 1);
  const rows = [...data.slots].sort((a, b) => rank(a) - rank(b));
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Title order={4}>{t("modelUpdates.statusTitle")}</Title>
        <Text size="sm">
          {r
            ? t("modelUpdates.release", { n: r.number, at: when(r.created_at), by: r.publisher })
            : t("modelUpdates.noRelease")}
          {r?.note ? ` — ${r.note}` : ""}
        </Text>
        <Text size="xs" c="dimmed">
          {t("modelUpdates.times", { checked: when(data.checked_at), updated: when(data.updated_at) })}
        </Text>
        <Group>
          <Button
            variant="default"
            leftSection={<IconRefresh size={16} />}
            disabled={running}
            loading={check.isPending}
            onClick={() => check.mutate()}
          >
            {t("modelUpdates.checkNow")}
          </Button>
          {waiting > 0 && (
            <Button
              leftSection={<IconCloudDownload size={16} />}
              disabled={running}
              loading={install.isPending}
              onClick={() => install.mutate([])}
            >
              {t("modelUpdates.installN", { n: waiting })}
            </Button>
          )}
        </Group>
        <UpdateJob data={data} />
        <UpdateError error={check.error ?? install.error ?? back.error ?? (running ? null : data.problem)} />
        <Table fz="sm" verticalSpacing={4}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t("modelUpdates.part")}</Table.Th>
              <Table.Th>{t("modelUpdates.here")}</Table.Th>
              <Table.Th>{t("modelUpdates.state")}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((s) => (
              <SlotRow
                key={s.alias}
                s={s}
                disabled={running || install.isPending || back.isPending}
                onTake={() => install.mutate([s.alias])}
                onBack={() => back.mutate([s.alias])}
              />
            ))}
          </Table.Tbody>
        </Table>
      </Stack>
    </Card>
  );
}

function SlotRow({
  s,
  disabled,
  onTake,
  onBack,
}: {
  s: ModelUpdateSlot;
  disabled: boolean;
  onTake: () => void;
  onBack: () => void;
}) {
  const { t } = useTranslation();
  const text = useProblemText();
  return (
    <Table.Tr>
      <Table.Td>
        <Text fz="sm" ff="monospace">
          {s.alias.split("@")[0]}
        </Text>
      </Table.Td>
      <Table.Td fz="xs" miw={170} style={{ wordBreak: "break-all" }}>
        {s.local_name ?? "—"}
        {s.state === "same" && ` (${t("modelUpdates.inRelease", { n: s.number })})`}
        {s.released_name && s.state !== "same" && (
          <Text fz="xs" c="dimmed">
            {t("modelUpdates.released")}: {s.released_name} ({t("modelUpdates.inRelease", { n: s.number })})
            {s.note && ` ${s.note}`}
          </Text>
        )}
      </Table.Td>
      <Table.Td miw={150}>
        <Badge variant="light" tt="none" color={s.problem ? "orange" : STATE_COLOR[s.state]}>
          {t(`modelUpdates.st.${s.state}`)}
        </Badge>
        {s.problem && (
          <Text fz="xs" c="orange">
            {text(s.problem)}
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        {(s.state === "local" || s.state === "kept") && s.released_name && (
          <Button size="compact-xs" variant="light" disabled={disabled} onClick={onTake}>
            {t("modelUpdates.take")}
          </Button>
        )}
        {s.can_go_back && (
          <Button
            size="compact-xs"
            variant="default"
            disabled={disabled}
            leftSection={<IconArrowBackUp size={12} />}
            onClick={() => {
              if (window.confirm(t("modelUpdates.backConfirm", { files: s.files.join(", ") }))) onBack();
            }}
          >
            {t("modelUpdates.back")}
          </Button>
        )}
      </Table.Td>
    </Table.Tr>
  );
}

function PublisherCard({ data }: { data: ModelUpdates }) {
  const { t } = useTranslation();
  const set = useSetUpdates();
  const [name, setName] = useState("");
  const make = useMutation({ mutationFn: () => api.becomePublisher(name), onSuccess: set });
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Title order={4}>{t("modelUpdates.publisherTitle")}</Title>
        <Text size="sm" c="dimmed">
          {t("modelUpdates.publisherHelp")}
        </Text>
        {data.publisher != null ? (
          <Group>
            <Badge color="green" tt="none">
              {t("modelUpdates.isPublisher", { name: data.publisher })}
            </Badge>
            <Button size="compact-sm" variant="light" component={Link} to="/engineering/models?tab=publish">
              {t("modelUpdates.openPublish")}
            </Button>
          </Group>
        ) : (
          <Group align="flex-end">
            <TextInput
              label={t("modelUpdates.publisherName")}
              w={320}
              maxLength={80}
              value={name}
              onChange={(e) => setName(e.currentTarget.value)}
            />
            <Button variant="default" disabled={!name.trim()} loading={make.isPending} onClick={() => make.mutate()}>
              {t("modelUpdates.becomePublisher")}
            </Button>
          </Group>
        )}
        <UpdateError error={make.error} />
      </Stack>
    </Card>
  );
}
