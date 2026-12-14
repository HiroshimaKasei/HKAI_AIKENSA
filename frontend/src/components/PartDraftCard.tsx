// 下書き (a new part being set up, docs/WORKFLOW_DESIGN.md §3.4): its checklist, a test on the images データ収集
// saved (OK_ must give OK, NG_ must give NG), 公開 (then it is on 品番選択) and removing the draft.
import { Alert, Badge, Button, Card, Group, Stack, Table, Text, ThemeIcon, Title } from "@mantine/core";
import {
  IconAlertTriangle,
  IconCheck,
  IconCircleDashed,
  IconPlayerPlay,
  IconRocket,
  IconTrash,
  IconX,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { localText, uiLang } from "@/i18n";
import { Link } from "react-router-dom";
import { api, type PartDraft, type PartDraftItem } from "@/api/client";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const ICON = {
  ok: { color: "teal", icon: <IconCheck size={14} /> },
  warn: { color: "yellow", icon: <IconAlertTriangle size={14} /> },
  todo: { color: "red", icon: <IconX size={14} /> },
  info: { color: "gray", icon: <IconCircleDashed size={14} /> },
} as const;
/** Where each item is set (a link on the row). */
const LINK: Partial<Record<PartDraftItem["key"], string>> = {
  images: "/engineering/acquisition",
  crop: "/engineering/parts?ptab=area",
  scale: "/engineering/parts?ptab=clips",
  clips: "/engineering/parts?ptab=clips",
  models: "/engineering/models",
};

export function PartDraftCard({
  fileId,
  onRemoved,
  onPublished,
}: {
  fileId: string;
  onRemoved: () => void;
  onPublished: () => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["part-draft", fileId], queryFn: () => api.partDraft(fileId) });
  const reasons = useQuery({ queryKey: ["reasons"], queryFn: api.reasons });
  const reasonText = (code: string | null | undefined) => {
    if (!code) return "";
    const r = reasons.data?.[code];
    return String((localText(r, lang) ?? "") || code);
  };
  const [confirm, setConfirm] = useState<"publish" | "remove" | null>(null);
  const done = (d: PartDraft) => {
    qc.setQueryData(["part-draft", fileId], d);
    void qc.invalidateQueries({ queryKey: ["parts"] });
    void qc.invalidateQueries({ queryKey: ["part-status"] });
    void qc.invalidateQueries({ queryKey: ["part-variants", fileId] });
  };
  const test = useMutation({ mutationFn: () => api.testPartDraft(fileId), onSuccess: done });
  const publish = useMutation({
    mutationFn: () => api.publishPart(fileId),
    onSuccess: (d) => {
      setConfirm(null);
      done(d);
      onPublished();
    },
  });
  const remove = useMutation({
    mutationFn: () => api.removeDraft(fileId),
    onSuccess: async () => {
      setConfirm(null);
      await qc.invalidateQueries({ queryKey: ["parts"] });
      onRemoved();
    },
  });
  const d = q.data;
  if (q.error) return <Alert color="red">{errText(q.error)}</Alert>;
  if (!d) return null;

  const text = (it: PartDraftItem): string => {
    const k = `draft.item.${it.key}`;
    if (it.key === "identity") return it.detail ?? "";
    if (it.key === "images")
      return it.status === "ok" ? t(`${k}.ok`, { ok: d.images.ok, ng: d.images.ng, other: d.images.other }) : t(`${k}.warn`);
    if (it.key === "models") return it.status === "ok" ? t(`${k}.ok`) : t(`${k}.todo`, { detail: it.detail ?? "" });
    if (it.key === "test") {
      if (!d.test) return t(`${k}.none`);
      const s = t(`${k}.result`, { passed: d.test.passed, total: d.test.total, at: d.test.at.replace("T", " ") });
      return d.test.stale ? `${s} ${t(`${k}.stale`)}` : s;
    }
    return t(`draft.state.${it.status}`);
  };
  const open = d.items.filter((it) => it.status === "warn").map((it) => t(`draft.item.${it.key}.label`));
  const from = d.created
    ? d.created.source
      ? t("draft.fromCopy", { source: d.created.source, at: (d.created.at ?? "").replace("T", " ") })
      : t("draft.fromTemplate", { template: d.created.template ?? "", at: (d.created.at ?? "").replace("T", " ") })
    : null;

  if (!d.draft) return null;

  return (
    <Card withBorder>
      <Stack>
        <Group gap="md" align="baseline" wrap="nowrap">
          <Title order={4} style={{ whiteSpace: "nowrap" }}>
            {t("draft.title")}
          </Title>
          <Badge color="orange" variant="filled">
            {t("newPart.draft")}
          </Badge>
          <Text size="sm" c="dimmed">
            {t("draft.help")}
          </Text>
        </Group>
        {from && (
          <Text size="xs" c="dimmed">
            {from}
          </Text>
        )}
        <Table verticalSpacing={6}>
          <Table.Tbody>
            {d.items.map((it) => (
              <Table.Tr key={it.key}>
                <Table.Td w={36}>
                  <ThemeIcon size="sm" radius="xl" color={ICON[it.status].color}>
                    {ICON[it.status].icon}
                  </ThemeIcon>
                </Table.Td>
                <Table.Td w={260}>
                  <Text size="sm" fw={600}>
                    {t(`draft.item.${it.key}.label`)}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm" c={it.status === "todo" ? "red" : undefined}>
                    {text(it)}
                  </Text>
                </Table.Td>
                <Table.Td w={150} ta="right">
                  {it.key === "test" ? (
                    <Button
                      size="xs"
                      variant="light"
                      leftSection={<IconPlayerPlay size={14} />}
                      loading={test.isPending}
                      disabled={d.images.ok + d.images.ng === 0}
                      onClick={() => test.mutate()}
                    >
                      {t("draft.runTest")}
                    </Button>
                  ) : LINK[it.key] ? (
                    <Button size="xs" variant="subtle" component={Link} to={LINK[it.key]!}>
                      {t("draft.open")}
                    </Button>
                  ) : null}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {test.isPending && (
          <Text size="sm" c="dimmed">
            {t("draft.testing")}
          </Text>
        )}
        {test.error && <Alert color="red">{errText(test.error)}</Alert>}
        {d.test && d.test.rows.length > 0 && (
          <Table striped withTableBorder fz="xs" verticalSpacing={2}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("draft.col.file")}</Table.Th>
                <Table.Th>{t("draft.col.expected")}</Table.Th>
                <Table.Th>{t("draft.col.got")}</Table.Th>
                <Table.Th w={40} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {d.test.rows.map((r) => (
                <Table.Tr key={r.file}>
                  <Table.Td>{r.file}</Table.Td>
                  <Table.Td>{r.expected}</Table.Td>
                  <Table.Td>
                    {r.error ? (
                      <Text span c="red" size="xs">
                        {r.error}
                      </Text>
                    ) : (
                      `${r.status ?? ""}${r.reason ? ` · ${reasonText(r.reason)}` : ""}`
                    )}
                  </Table.Td>
                  <Table.Td>
                    {r.passed ? <IconCheck size={14} color="teal" /> : <IconX size={14} color="red" />}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
        {!d.publishable && (
          <Alert color="red" variant="light" py="xs">
            {t("draft.blocked", { list: d.blockers.map((b) => t(`draft.blocker.${b}`)).join("、") })}
          </Alert>
        )}
        {confirm === "publish" && (
          <Alert color={open.length ? "yellow" : "teal"} title={t("draft.publishTitle")}>
            <Stack gap="xs">
              <Text size="sm">{open.length ? t("draft.publishOpen", { list: open.join("、") }) : t("draft.publishHelp")}</Text>
              {publish.error && <Text c="red" size="sm">{errText(publish.error)}</Text>}
              <Group>
                <Button size="xs" leftSection={<IconRocket size={14} />} loading={publish.isPending} onClick={() => publish.mutate()}>
                  {t("draft.publishNow")}
                </Button>
                <Button size="xs" variant="default" onClick={() => setConfirm(null)}>
                  {t("common.cancel")}
                </Button>
              </Group>
            </Stack>
          </Alert>
        )}
        {confirm === "remove" && (
          <Alert color="red" title={t("draft.removeTitle", { file: fileId })}>
            <Stack gap="xs">
              <Text size="sm">{t("draft.removeHelp")}</Text>
              {remove.error && <Text c="red" size="sm">{errText(remove.error)}</Text>}
              <Group>
                <Button size="xs" color="red" leftSection={<IconTrash size={14} />} loading={remove.isPending} onClick={() => remove.mutate()}>
                  {t("draft.remove")}
                </Button>
                <Button size="xs" variant="default" onClick={() => setConfirm(null)}>
                  {t("common.cancel")}
                </Button>
              </Group>
            </Stack>
          </Alert>
        )}
        <Group justify="space-between">
          <Button
            leftSection={<IconRocket size={16} />}
            disabled={!d.publishable || confirm !== null}
            onClick={() => setConfirm("publish")}
          >
            {t("draft.publish")}
          </Button>
          <Button
            color="red"
            variant="subtle"
            leftSection={<IconTrash size={16} />}
            disabled={confirm !== null}
            onClick={() => setConfirm("remove")}
          >
            {t("draft.remove")}
          </Button>
        </Group>
      </Stack>
    </Card>
  );
}
