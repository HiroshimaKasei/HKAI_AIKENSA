// Settings → エージェント: the MCP server of this PC. Everything is off until someone switches it on here.
import {
  Accordion,
  Alert,
  Badge,
  Box,
  Card,
  Code,
  CopyButton,
  Button,
  Group,
  ScrollArea,
  Stack,
  Switch,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconCheck, IconCopy } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";

import { api, type AgentLogRow, type AgentSettings, type AgentSettingsIn } from "@/api/client";
import { useNewEvents } from "@/hooks/useProduction";

const KIND_COLOR: Record<string, string> = { R: "blue", T: "violet", O: "orange" };
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function AgentSettingsCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["assistant", "settings"], queryFn: api.assistantSettings });
  const save = useMutation({
    mutationFn: api.setAssistantSettings,
    onSuccess: (d) => {
      qc.setQueryData(["assistant", "settings"], d);
      void qc.invalidateQueries({ queryKey: ["assistant", "log"] });
    },
  });
  const d = q.data;
  if (!d) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;

  const set = (change: Partial<AgentSettingsIn>) =>
    save.mutate({
      enabled: d.enabled,
      test: d.test,
      operate: d.operate,
      areas_off: d.areas.filter((a) => !a.on).map((a) => a.id),
      ...change,
    });
  const setArea = (id: AgentSettings["areas"][number]["id"], on: boolean) =>
    set({ areas_off: d.areas.filter((a) => (a.id === id ? !on : !a.on)).map((a) => a.id) });
  const locked = !d.here || save.isPending;
  const usable = (kind: string) => d.enabled && (kind === "R" || (kind === "T" ? d.test : d.operate));

  return (
    <Box style={{ display: "grid", gap: "var(--mantine-spacing-md)", gridTemplateColumns: "repeat(auto-fit, minmax(520px, 1fr))", alignItems: "start" }}>
      <Stack>
        <Card withBorder>
          <Stack>
            <Group justify="space-between">
              <Title order={4}>{t("agents.title")}</Title>
              <Badge color={d.enabled ? "green" : "gray"}>{t(d.enabled ? "agents.on" : "agents.off")}</Badge>
            </Group>
            <Text size="sm" c="dimmed">
              {t("agents.help")}
            </Text>
            {!d.here && <Alert color="yellow">{t("agents.onlyHere")}</Alert>}
            <Switch
              size="md"
              label={t("agents.server")}
              description={t("agents.serverHelp")}
              checked={d.enabled}
              disabled={locked}
              onChange={(e) => set({ enabled: e.currentTarget.checked })}
            />
            <Switch
              size="md"
              label={t("agents.test")}
              description={t("agents.testHelp")}
              checked={d.test}
              disabled={locked || !d.enabled}
              onChange={(e) => set({ test: e.currentTarget.checked })}
            />
            <Switch
              size="md"
              color="orange"
              label={t("agents.operate")}
              description={t("agents.operateHelp", { s: d.confirm_s })}
              checked={d.operate}
              disabled={locked || !d.enabled}
              onChange={(e) => set({ operate: e.currentTarget.checked })}
            />
            <Text size="sm" c="dimmed">
              {t("agents.never")}
            </Text>
            {save.error && <Alert color="red">{errText(save.error)}</Alert>}
          </Stack>
        </Card>
        {d.enabled && (
          <Card withBorder>
            <Stack gap="xs">
              <Title order={4}>{t("agents.connect")}</Title>
              <Text size="sm" c="dimmed">
                {t("agents.connectHelp")}
              </Text>
              <CopyLine label="Claude Code" text={`claude mcp add --transport http aikensa ${d.url}`} />
              <CopyLine label={t("agents.connectHttp")} text={d.url} />
              <CopyLine label={t("agents.connectStdio")} text={d.connect} />
              <Text size="sm" c="dimmed">
                {t("agents.connectRead", { url: `${d.url}?access=read` })}
              </Text>
            </Stack>
          </Card>
        )}
        <AgentLog />
      </Stack>
      <Card withBorder>
        <Stack gap="xs">
          <Title order={4}>{t("agents.areas")}</Title>
          <Text size="sm" c="dimmed">
            {t("agents.areasHelp")}
          </Text>
          <Group gap="xs">
            {["R", "T", "O"].map((k) => (
              <Badge key={k} color={KIND_COLOR[k]} variant="light">
                {k} = {t(`agents.kind${k}`)}
              </Badge>
            ))}
          </Group>
          <Accordion variant="contained" chevronPosition="left">
            {d.areas.map((a) => (
              <Accordion.Item key={a.id} value={a.id}>
                <Group wrap="nowrap" gap={0} pr="sm">
                  <Accordion.Control>
                    <Group gap="xs">
                      <Text>{t(`agents.area.${a.id}`)}</Text>
                      <Text size="xs" c="dimmed">
                        {t("agents.count", {
                          on: a.on ? a.commands.filter((c) => usable(c.kind)).length : 0,
                          n: a.commands.length,
                        })}
                      </Text>
                    </Group>
                  </Accordion.Control>
                  <Switch
                    aria-label={t(`agents.area.${a.id}`)}
                    checked={a.on}
                    disabled={locked || !d.enabled}
                    onChange={(e) => setArea(a.id, e.currentTarget.checked)}
                  />
                </Group>
                <Accordion.Panel>
                  <Stack gap={6}>
                    {a.commands.map((c) => (
                      <Box key={c.name} style={{ opacity: a.on && usable(c.kind) ? 1 : 0.5 }}>
                        <Group gap={6}>
                          <Badge size="sm" color={KIND_COLOR[c.kind]} variant="light">
                            {c.kind}
                          </Badge>
                          <Text size="sm" ff="monospace" fw={600}>
                            {c.name}
                          </Text>
                        </Group>
                        <Text size="xs" c="dimmed">
                          {c.description}
                        </Text>
                      </Box>
                    ))}
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>
            ))}
          </Accordion>
        </Stack>
      </Card>
    </Box>
  );
}

function CopyLine({ label, text }: { label: string; text: string }) {
  const { t } = useTranslation();
  return (
    <Box>
      <Text size="sm" fw={600}>
        {label}
      </Text>
      <Group gap="xs" wrap="nowrap">
        <Code block style={{ flex: 1, minWidth: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
          {text}
        </Code>
        <CopyButton value={text}>
          {({ copied, copy }) => (
            <Button
              variant="default"
              size="xs"
              style={{ flexShrink: 0 }}
              leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
              onClick={copy}
            >
              {t(copied ? "agents.copied" : "agents.copy")}
            </Button>
          )}
        </CopyButton>
      </Group>
    </Box>
  );
}

function AgentLog() {
  const { t, i18n } = useTranslation();
  const q = useQuery({ queryKey: ["assistant", "log"], queryFn: api.assistantLog, refetchInterval: 5000 });
  useNewEvents((ev) => {
    if (ev.type.startsWith("assistant.")) void q.refetch();
  });
  useEffect(() => void q.refetch(), []); // eslint-disable-line react-hooks/exhaustive-deps
  const result = (r: AgentLogRow) => {
    const key = `agents.result.${r.result}`;
    return i18n.exists(key) ? t(key) : r.result;
  };
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Title order={4}>{t("agents.log")}</Title>
        <Text size="sm" c="dimmed">
          {t("agents.logHelp")}
        </Text>
        {!q.data?.length ? (
          <Text size="sm">{t("agents.logNone")}</Text>
        ) : (
          <ScrollArea.Autosize mah={320}>
            <Table fz="sm" horizontalSpacing={6} verticalSpacing={4}>
              <Table.Tbody>
                {q.data.map((r, i) => (
                  <Table.Tr key={`${r.ts}-${i}`}>
                    <Table.Td style={{ whiteSpace: "nowrap" }}>{r.ts.slice(5, 19).replace("T", " ")}</Table.Td>
                    <Table.Td style={{ overflowWrap: "anywhere" }}>{r.agent}</Table.Td>
                    <Table.Td ff="monospace" style={{ overflowWrap: "anywhere" }}>
                      {r.command}
                      {(r.old ?? r.new) != null && (
                        <Text size="xs" c="dimmed">
                          {r.old ?? "—"} → {r.new ?? "—"}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm" c={r.result === "done" ? "green" : "orange"} title={r.message ?? undefined}>
                        {result(r)}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </ScrollArea.Autosize>
        )}
      </Stack>
    </Card>
  );
}
