// What an agent (MCP server, 設定 → エージェント) does on this screen: the はい / いいえ question, opening a page,
// starting a download, the language. Only on the station PC itself, and only while the server is switched on. The
// questions of あい-ちゃん (設定 → アシスタント → 操作) use the same card in her chat or bubble (AssistantFloat.tsx).
import { Button, Card, Group, Portal, Progress, Stack, Text } from "@mantine/core";
import { IconRobot } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type CSSProperties, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router-dom";

import { api, type AgentCard as Question, type AikensaEvent } from "@/api/client";
import { useNewEvents } from "@/hooks/useProduction";
import { type Lang, localText, setLanguage, uiLang } from "@/i18n";

/** The open question, null = none. */
export function usePendingQuestion(on: boolean) {
  return useQuery({
    queryKey: ["assistant", "pending"],
    queryFn: api.assistantPending,
    enabled: on,
    refetchInterval: 5000, // the events are faster; this is for a lost connection
  }).data;
}

export function AgentScreen({ aiOperates }: { aiOperates: boolean }) {
  const { i18n } = useTranslation();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const { data: s } = useQuery({ queryKey: ["assistant", "settings"], queryFn: api.assistantSettings });
  const mcp = Boolean(s?.enabled && s.here);
  const on = mcp || Boolean(aiOperates && s?.here);
  const pending = usePendingQuestion(on);

  // what get_screen_context answers
  const lang = uiLang(i18n.language);
  useEffect(() => {
    if (mcp) void api.assistantScreen({ path: pathname, query: search, language: lang }).catch(() => undefined);
  }, [mcp, pathname, search, lang]);

  useNewEvents((ev: AikensaEvent) => {
    if (!ev.type.startsWith("assistant.")) return;
    const d = ev.data as Record<string, unknown>;
    if (ev.type === "assistant.settings") void qc.invalidateQueries({ queryKey: ["assistant"] });
    if (!on) return;
    if (ev.type.startsWith("assistant.confirm")) void qc.invalidateQueries({ queryKey: ["assistant", "pending"] });
    else if (ev.type === "assistant.show_page") void navigate(String(d.path));
    else if (ev.type === "assistant.language") setLanguage(d.language as Lang);
    else if (ev.type === "assistant.download") {
      const a = document.createElement("a");
      a.href = String(d.path);
      a.download = "";
      a.click();
    }
  });

  if (!on || !pending || pending.own) return null;
  // bottom left, over the menu: it never covers the page and nothing moves when it appears
  return (
    <Portal>
      <AgentQuestion
        key={pending.id}
        q={pending}
        style={{ position: "fixed", left: 8, bottom: 8, width: 264, zIndex: 400 }} // also above an open window (Mantine modal: 200)
      />
    </Portal>
  );
}

export function AgentQuestion({ q, style }: { q: Question; style?: CSSProperties }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const [end] = useState(() => Date.now() + q.left_s * 1000);
  const [left, setLeft] = useState(q.left_s);
  useEffect(() => {
    const id = window.setInterval(() => setLeft(Math.max(0, (end - Date.now()) / 1000)), 200);
    return () => window.clearInterval(id);
  }, [end]);
  const answer = useMutation({
    mutationFn: (yes: boolean) => api.assistantAnswer(q.id, yes),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["assistant", "pending"] }),
  });
  const off = answer.isPending || answer.isSuccess || left <= 0;
  return (
      <Card
        withBorder
        shadow="xl"
        padding="sm"
        role="alertdialog"
        aria-label={t("agents.question")}
        style={{ flexShrink: 0, borderColor: "var(--mantine-color-orange-6)", borderWidth: 3, ...style }}
      >
        <Stack gap="xs">
          <Group gap={6} wrap="nowrap">
            <IconRobot size={22} style={{ flexShrink: 0 }} />
            <Text size="xs" c="dimmed" truncate title={q.agent}>
              {t("agents.asks", { agent: q.own ? t("chat.title") : q.agent })}
            </Text>
          </Group>
          <Text fw={700} style={{ overflowWrap: "anywhere" }}>
            {localText(q.text, uiLang(i18n.language))}
          </Text>
          <Text size="sm">{t("agents.ok")}</Text>
          <Group grow gap="xs">
            <Button size="lg" px="xs" color="green" disabled={off} onClick={() => answer.mutate(true)}>
              {t("agents.yes")}
            </Button>
            <Button size="lg" px="xs" variant="default" disabled={off} onClick={() => answer.mutate(false)}>
              {t("agents.no")}
            </Button>
          </Group>
          <Progress value={(left / q.total_s) * 100} color="orange" size="sm" transitionDuration={200} />
          <Text size="xs" c="dimmed">
            {t("agents.left", { s: Math.ceil(left) })}
          </Text>
        </Stack>
      </Card>
  );
}
