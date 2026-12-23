// モデル管理 → 公開: send tested models of this PC to every station. Only models that differ from the newest release
// are offered; the server checks each one against this PC's parts first.
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Loader,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconCloudUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { UpdateError, UpdateJob, useModelUpdates, useProblemText, useSetUpdates } from "@/components/ModelUpdateParts";

export function ModelPublishPanel() {
  const { t } = useTranslation();
  const text = useProblemText();
  const set = useSetUpdates();
  const d = useModelUpdates().data;
  const ready = d != null && d.publisher != null && d.configured;
  const rows = useQuery({ queryKey: ["publishable"], queryFn: api.publishableModels, enabled: ready });
  const [chosen, setChosen] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [all, setAll] = useState(false);
  const qc = useQueryClient();
  // parts that miss a class in the new model keep the earlier one on a slot of their own
  const apart = useMutation({
    mutationFn: async (r: { alias: string; keep_earlier: string[] }) => {
      const own: string[] = [];
      for (const f of r.keep_earlier) own.push((await api.ownModelSlot({ file_id: f, alias: r.alias })).alias);
      return [r.alias, ...own];
    },
    onSuccess: (aliases) => setChosen((now) => [...new Set([...now, ...aliases])]),
    onSettled: () => {
      for (const k of ["publishable", "part-models", "alias", "assign-check", "checkpoints", "models"])
        void qc.invalidateQueries({ queryKey: [k] });
    },
  });
  const publish = useMutation({
    mutationFn: () => api.publishModels(chosen, note),
    onSuccess: (out) => {
      setChosen([]);
      setNote("");
      apart.reset(); // its hint is done
      set(out);
    },
  });
  if (!d) return null;
  if (!ready)
    return (
      <Alert color="blue" variant="light" maw={900}>
        <Stack gap="xs" align="flex-start">
          <Text size="sm">{t("modelUpdates.publishSetup")}</Text>
          <Button size="compact-sm" component={Link} to="/settings?tab=updates">
            {t("modelUpdates.openSettings")}
          </Button>
        </Stack>
      </Alert>
    );
  const changed = (rows.data ?? []).filter((r) => r.changed);
  const shown = all ? (rows.data ?? []) : changed;
  const usable = changed.filter((r) => !r.problem).map((r) => r.alias);
  const running = d.job.state === "running";
  const r0 = d.release;
  return (
    <Card withBorder maw={1200}>
      <Stack gap="sm">
        <Title order={4}>{t("modelUpdates.publishTitle")}</Title>
        <Text size="sm" c="dimmed">
          {t("modelUpdates.publishHelp")}
        </Text>
        <Text size="sm">
          {r0
            ? t("modelUpdates.release", {
                n: r0.number,
                at: r0.created_at.slice(0, 16).replace("T", " "),
                by: r0.publisher,
              })
            : t("modelUpdates.noRelease")}
        </Text>
        <Switch label={t("modelUpdates.showAll")} checked={all} onChange={(e) => setAll(e.currentTarget.checked)} />
        {rows.isLoading && <Loader size="sm" />}
        <UpdateError error={rows.error} />
        {rows.data && changed.length === 0 && <Text size="sm">{t("modelUpdates.nothingNew")}</Text>}
        {shown.length > 0 && (
          <Table fz="sm" verticalSpacing={4}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={36}>
                  <Checkbox
                    aria-label={t("modelUpdates.selectAll")}
                    disabled={usable.length === 0}
                    checked={usable.length > 0 && chosen.length === usable.length}
                    indeterminate={chosen.length > 0 && chosen.length < usable.length}
                    onChange={(e) => setChosen(e.currentTarget.checked ? usable : [])}
                  />
                </Table.Th>
                <Table.Th>{t("modelUpdates.part")}</Table.Th>
                <Table.Th>{t("modelUpdates.here")}</Table.Th>
                <Table.Th>{t("modelUpdates.released")}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {shown.map((r) => (
                <Table.Tr key={r.alias}>
                  <Table.Td>
                    <Checkbox
                      aria-label={r.alias}
                      disabled={!r.changed || r.problem != null}
                      checked={chosen.includes(r.alias)}
                      onChange={(e) =>
                        setChosen(e.currentTarget.checked ? [...chosen, r.alias] : chosen.filter((a) => a !== r.alias))
                      }
                    />
                  </Table.Td>
                  <Table.Td ff="monospace">{r.alias.split("@")[0]}</Table.Td>
                  <Table.Td fz="xs" style={{ wordBreak: "break-all" }}>
                    {r.local_name ?? "—"}
                  </Table.Td>
                  <Table.Td fz="xs" miw={90} style={{ wordBreak: "break-all" }}>
                    {r.released_name ? `${r.released_name} (${t("modelUpdates.inRelease", { n: r.number })})` : "—"}
                  </Table.Td>
                  <Table.Td>
                    {!r.changed ? (
                      <Badge color="green" variant="light" tt="none">
                        {t("modelUpdates.st.same")}
                      </Badge>
                    ) : r.problem ? (
                      <Stack gap={4} align="flex-start">
                        <Text fz="xs" c="orange">
                          {text(r.problem)} {r.problem.message}
                        </Text>
                        {r.keep_earlier.length > 0 && (
                          <>
                            <Button size="compact-xs" loading={apart.isPending} onClick={() => apart.mutate(r)}>
                              {t("modelUpdates.keepEarlier", { files: r.keep_earlier.join(", ") })}
                            </Button>
                            <Text fz="xs" c="dimmed">
                              {t("modelUpdates.keepEarlierHelp")}
                            </Text>
                          </>
                        )}
                      </Stack>
                    ) : (
                      <Badge variant="light" tt="none">
                        {t(r.released_sha256 ? "modelUpdates.differs" : "modelUpdates.first")}
                      </Badge>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
        <UpdateError error={apart.error} />
        {apart.data && (
          <Alert color="blue" variant="light" p="xs">
            {t("modelUpdates.keptEarlier", { files: (apart.variables?.keep_earlier ?? []).join(", ") })}
          </Alert>
        )}
        <Group align="flex-end">
          <TextInput
            label={t("modelUpdates.note")}
            placeholder={t("modelUpdates.notePlaceholder")}
            style={{ flex: 1 }}
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.currentTarget.value)}
          />
          <Button
            leftSection={<IconCloudUpload size={16} />}
            disabled={chosen.length === 0 || running}
            loading={publish.isPending}
            onClick={() => {
              if (window.confirm(t("modelUpdates.publishConfirm", { n: chosen.length, where: d.source })))
                publish.mutate();
            }}
          >
            {t("modelUpdates.publish", { n: chosen.length })}
          </Button>
        </Group>
        <UpdateJob data={d} />
        <UpdateError error={publish.error ?? (running ? null : d.problem)} />
        {d.job.kind === "publish" && d.job.state === "done" && (
          <Alert color="green">
            {t("modelUpdates.published", { n: r0?.number, list: (d.job.done ?? []).join(", ") })}
          </Alert>
        )}
      </Stack>
    </Card>
  );
}
