// 品番・レシピ管理 → アセット管理: part settings on the model repository. Every PC sees which of its parts are the
// same as on the server, older, changed here or missing, and takes a version by hand (also an earlier one). The
// publishing PC sends its parts from here. Nothing is installed by itself. The 日常点検 gauge comes with the
// program: only its position on this PC (crop, rotation, windows, mm/px) and its camera offsets travel.
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Loader,
  Menu,
  Switch,
  Modal,
  SegmentedControl,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import {
  IconArchive,
  IconChevronDown,
  IconCloudDownload,
  IconCloudUpload,
  IconDots,
  IconRefresh,
  IconRestore,
  IconSearch,
  IconTrash,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type PartTake, type PartUpdateRow, type PartUpdates } from "@/api/client";
import { useEngineering } from "@/hooks/useEngineering";
import { UpdateError } from "@/components/ModelUpdateParts";
import { matches } from "@/components/PartSelect";
import { localText } from "@/i18n";

const STATE_COLOR: Record<PartUpdateRow["state"], string> = {
  same: "green",
  update: "blue",
  new: "blue",
  changed: "orange",
  only_here: "gray",
  archived: "gray",
};
const when = (at: string) => at.slice(0, 16).replace("T", " ");
const slot = (alias: string) => alias.split("@")[0];
const kb = (b: number) => (b < 1e6 ? `${Math.ceil(b / 1e3)} KB` : `${(b / 1e6).toFixed(1)} MB`);

export const partRowLabel = (r: PartUpdateRow) =>
  [r.vehicle, r.numbers.join(" / "), localText(r.name)].filter(Boolean).join(" · ");

export function usePartUpdates(publishing = false) {
  return useQuery({
    queryKey: ["partUpdates", publishing],
    queryFn: () => api.partUpdates({ publishing }),
    refetchInterval: 60_000,
  });
}

export function PartAssetsPanel() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const models = useQuery({
    queryKey: ["modelUpdates"],
    queryFn: api.modelUpdates,
  });
  const publishing = models.data?.publisher != null;
  const q = usePartUpdates(publishing);
  const set = (d: PartUpdates) => qc.setQueryData(["partUpdates", publishing], d);
  const check = useMutation({
    mutationFn: () => api.partUpdates({ check: true, publishing }),
    onSuccess: set,
  });
  const [search, setSearch] = useState("");
  const [show, setShow] = useState<"all" | "waiting" | "here" | "archived">("all");
  const [take, setTake] = useState<PartTake | null>(null);
  const fetch = useMutation({
    mutationFn: (v: { file: string; number?: number }) => api.takePart(v.file, v.number),
    onSuccess: setTake,
  });
  const [chosen, setChosen] = useState<string[]>([]);
  const manage = useMutation({
    mutationFn: (v: { kind: "archive" | "restore" | "delete"; file: string }) =>
      v.kind === "archive"
        ? api.archiveParts([v.file])
        : v.kind === "restore"
          ? api.restoreParts([v.file])
          : api.deleteParts([v.file]),
    onSuccess: (out) => set(out.state),
  });
  const [note, setNote] = useState("");
  const publish = useMutation({
    mutationFn: () => api.publishParts(chosen, note),
    onSuccess: (out) => {
      set(out.state);
      setChosen([]);
      setNote("");
    },
  });

  const d = q.data;
  const configured = d?.configured;
  useEffect(() => {
    if (configured) check.mutate(); // read the newest list when the page opens (one small file)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [configured]);
  if (q.isLoading || models.isLoading) return <Loader size="sm" />;
  if (!d) return <UpdateError error={q.error} />;
  if (!d.configured)
    return (
      <Alert color="blue" variant="light" maw={900}>
        <Stack gap="xs" align="flex-start">
          <Text size="sm">{t("assets.notSet")}</Text>
          <Button size="compact-sm" component={Link} to="/settings?tab=updates">
            {t("modelUpdates.openSettings")}
          </Button>
        </Stack>
      </Alert>
    );
  const sendable = (r: PartUpdateRow) => r.publishable && !r.problem;
  // a version can be taken: newer / missing here, or this PC's crop / camera offsets differ from the server's
  const takable = (r: PartUpdateRow) =>
    r.state === "update" ||
    r.state === "new" ||
    r.state === "changed" ||
    (r.state === "same" && (r.crop_same === false || (r.server_offsets && r.offsets_same === false)));
  const rows = d.rows.filter(
    (r) =>
      matches(search, r.file_id, partRowLabel(r)) &&
      (show === "all" ||
        (show === "waiting" && (r.state === "update" || r.state === "new")) ||
        (show === "here" && (r.state === "only_here" || r.state === "changed")) ||
        (show === "archived" && r.state === "archived")),
  );
  const waiting = d.rows.filter((r) => r.state === "update" || r.state === "new").length;
  const usable = rows.filter(sendable).map((r) => r.file_id);
  const rel = d.release;

  return (
    <Stack maw={1400}>
      <Card withBorder>
        <Stack gap="xs">
          <Group justify="space-between" align="flex-start">
            <div>
              <Title order={4}>{t("assets.title")}</Title>
              <Text size="sm" c="dimmed" maw={900}>
                {t("assets.help")}
              </Text>
            </div>
            <Button
              variant="default"
              leftSection={<IconRefresh size={16} />}
              loading={check.isPending}
              onClick={() => check.mutate()}
            >
              {t("modelUpdates.checkNow")}
            </Button>
          </Group>
          <Text size="sm">
            {rel
              ? t("assets.release", {
                  n: rel.number,
                  at: when(rel.created_at),
                  by: rel.publisher,
                  where: d.source,
                })
              : t("assets.noRelease", { where: d.source })}
            {d.checked_at && ` ・ ${t("assets.checked", { at: when(d.checked_at) })}`}
          </Text>
          {rel?.note && <Text size="sm">{rel.note}</Text>}
          <UpdateError error={check.error ?? d.problem} />
        </Stack>
      </Card>

      <Group>
        <TextInput
          leftSection={<IconSearch size={16} />}
          placeholder={t("parts.search")}
          w={360}
          value={search}
          onChange={(e) => setSearch(e.currentTarget.value)}
        />
        <SegmentedControl
          value={show}
          onChange={(v) => setShow(v as typeof show)}
          data={[
            { value: "all", label: t("assets.showAll", { n: d.rows.length }) },
            {
              value: "waiting",
              label: t("assets.showWaiting", { n: waiting }),
            },
            { value: "here", label: t("assets.showHere") },
            ...(publishing ? [{ value: "archived", label: t("assets.showArchived") }] : []),
          ]}
        />
      </Group>

      <Table withTableBorder verticalSpacing={6} fz="sm">
        <Table.Thead>
          <Table.Tr>
            {publishing && (
              <Table.Th w={36}>
                <Checkbox
                  aria-label={t("modelUpdates.selectAll")}
                  disabled={usable.length === 0}
                  checked={usable.length > 0 && usable.every((f) => chosen.includes(f))}
                  onChange={(e) => setChosen(e.currentTarget.checked ? usable : [])}
                />
              </Table.Th>
            )}
            <Table.Th>{t("assets.part")}</Table.Th>
            <Table.Th>{t("assets.here")}</Table.Th>
            <Table.Th>{t("assets.server")}</Table.Th>
            <Table.Th>{t("assets.state")}</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((r) => {
            const newest = r.versions[0];
            const older = r.versions.filter((v) => v.number !== r.here_number && v !== newest);
            return (
              <Table.Tr key={r.file_id}>
                {publishing && (
                  <Table.Td>
                    <Checkbox
                      aria-label={r.file_id}
                      disabled={!sendable(r)}
                      checked={chosen.includes(r.file_id)}
                      onChange={(e) =>
                        setChosen(
                          e.currentTarget.checked ? [...chosen, r.file_id] : chosen.filter((f) => f !== r.file_id),
                        )
                      }
                    />
                  </Table.Td>
                )}
                <Table.Td>
                  <Text size="sm">{partRowLabel(r) || r.file_id}</Text>
                  <Text size="xs" c="dimmed" ff="monospace">
                    {r.file_id}
                  </Text>
                  {r.builtin && (
                    <Text size="xs" c="dimmed">
                      {t("assets.gaugeRow")}
                    </Text>
                  )}
                  {publishing && r.models_unpublished.length > 0 && (
                    <Text size="xs" c="orange">
                      {t("assets.modelsUnpublished", {
                        list: r.models_unpublished.map((a) => a.split("@")[0]).join(", "),
                      })}
                    </Text>
                  )}
                  {r.problem && (
                    <Text size="xs" c="orange">
                      {t(`assets.problem.${r.problem.code}`, {
                        defaultValue: r.problem.message,
                      })}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td fz="xs">
                  {r.state === "new"
                    ? "—"
                    : r.here_number != null
                      ? t("assets.version", { n: r.here_number })
                      : r.builtin
                        ? t("assets.ownValues")
                        : t(r.draft ? "assets.draft" : "assets.ownVersion")}
                  {r.builtin && r.here_number == null && r.taken != null && (
                    <Text size="xs" c="dimmed">
                      {t("assets.takenVersion", { n: r.taken })}
                    </Text>
                  )}
                  {r.crop_same === false && !r.builtin && (
                    <Text size="xs" c="dimmed">
                      {t("assets.ownCrop")}
                    </Text>
                  )}
                  {r.offsets_same === false && (
                    <Text size="xs" c="dimmed">
                      {t("assets.ownOffsets")}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td fz="xs">
                  {newest ? (
                    <>
                      <Text size="xs">
                        {t("assets.version", { n: newest.number })} ・ {when(newest.created_at)} ・ {newest.publisher}
                      </Text>
                      {newest.note && (
                        <Text size="xs" c="dimmed">
                          {newest.note}
                        </Text>
                      )}
                      {r.server_offsets && (
                        <Text size="xs" c="dimmed">
                          {t("assets.withOffsets")}
                        </Text>
                      )}
                    </>
                  ) : (
                    "—"
                  )}
                </Table.Td>
                <Table.Td>
                  <Badge color={STATE_COLOR[r.state]} variant="light" tt="none">
                    {t(`assets.st.${r.state}`)}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  {newest && (
                    <Group gap={4} wrap="nowrap">
                      {takable(r) && (
                        <Button
                          size="compact-sm"
                          leftSection={<IconCloudDownload size={14} />}
                          loading={fetch.isPending && fetch.variables?.file === r.file_id && !fetch.variables.number}
                          onClick={() => fetch.mutate({ file: r.file_id })}
                        >
                          {t("assets.take", { n: newest.number })}
                        </Button>
                      )}
                      {older.length > 0 && (
                        <Menu position="bottom-end" withinPortal>
                          <Menu.Target>
                            <Button size="compact-sm" variant="default" rightSection={<IconChevronDown size={14} />}>
                              {t("assets.earlier")}
                            </Button>
                          </Menu.Target>
                          <Menu.Dropdown>
                            {older.map((v) => (
                              <Menu.Item
                                key={v.number}
                                onClick={() =>
                                  fetch.mutate({
                                    file: r.file_id,
                                    number: v.number,
                                  })
                                }
                              >
                                <Text size="sm">
                                  {t("assets.takeVersion", { n: v.number })} ・ {when(v.created_at)}
                                </Text>
                                {v.note && (
                                  <Text size="xs" c="dimmed">
                                    {v.note}
                                  </Text>
                                )}
                              </Menu.Item>
                            ))}
                          </Menu.Dropdown>
                        </Menu>
                      )}
                      {publishing && (
                        <Menu position="bottom-end" withinPortal>
                          <Menu.Target>
                            <Button
                              size="compact-sm"
                              variant="subtle"
                              color="gray"
                              aria-label={t("assets.manage")}
                              px={6}
                            >
                              <IconDots size={16} />
                            </Button>
                          </Menu.Target>
                          <Menu.Dropdown>
                            {r.state === "archived" ? (
                              <Menu.Item
                                leftSection={<IconRestore size={14} />}
                                onClick={() => manage.mutate({ kind: "restore", file: r.file_id })}
                              >
                                {t("assets.restore")}
                              </Menu.Item>
                            ) : (
                              <Menu.Item
                                leftSection={<IconArchive size={14} />}
                                onClick={() => manage.mutate({ kind: "archive", file: r.file_id })}
                              >
                                {t("assets.archive")}
                              </Menu.Item>
                            )}
                            <Menu.Item
                              color="red"
                              leftSection={<IconTrash size={14} />}
                              onClick={() => {
                                if (window.confirm(t("assets.deleteConfirm", { file: r.file_id, where: d.source })))
                                  manage.mutate({ kind: "delete", file: r.file_id });
                              }}
                            >
                              {t("assets.delete")}
                            </Menu.Item>
                          </Menu.Dropdown>
                        </Menu>
                      )}
                    </Group>
                  )}
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
      {rows.length === 0 && <Text size="sm">{t("parts.searchNone")}</Text>}
      <UpdateError error={fetch.error ?? manage.error} />
      {manage.data && (
        <Alert color="green" py={6}>
          {t(`assets.done.${manage.variables?.kind}`, { list: manage.data.done.join(", ") })}
        </Alert>
      )}

      {publishing && (
        <Card withBorder>
          <Stack gap="xs">
            <Title order={5}>{t("assets.publishTitle", { name: d.publisher })}</Title>
            <Text size="sm" c="dimmed">
              {t("assets.publishHelp")}
            </Text>
            <Group align="flex-end">
              <TextInput
                label={t("modelUpdates.note")}
                placeholder={t("assets.notePlaceholder")}
                style={{ flex: 1 }}
                maxLength={500}
                value={note}
                onChange={(e) => setNote(e.currentTarget.value)}
              />
              <Button
                leftSection={<IconCloudUpload size={16} />}
                disabled={chosen.length === 0}
                loading={publish.isPending}
                onClick={() => {
                  if (
                    window.confirm(
                      t("assets.publishConfirm", {
                        n: chosen.length,
                        where: d.source,
                      }),
                    )
                  )
                    publish.mutate();
                }}
              >
                {t("modelUpdates.publish", { n: chosen.length })}
              </Button>
            </Group>
            <UpdateError error={publish.error} />
            {publish.data && (
              <Alert color="green">{t("assets.published", { list: publish.data.done.join(", ") })}</Alert>
            )}
          </Stack>
        </Card>
      )}

      <TakeModal
        take={take}
        row={d.rows.find((r) => r.file_id === take?.plan.parts[0]?.file_id)}
        onClose={() => setTake(null)}
        onDone={(s) => {
          set(s);
          void qc.invalidateQueries({ queryKey: ["parts"] });
        }}
      />
    </Stack>
  );
}

/** What taking the downloaded version would change, then 取り込む or やめる. */
function TakeModal({
  take,
  row,
  onClose,
  onDone,
}: {
  take: PartTake | null;
  row: PartUpdateRow | undefined;
  onClose: () => void;
  onDone: (s: PartUpdates) => void;
}) {
  const { t } = useTranslation();
  const p0 = take?.plan.parts[0];
  const [crop, setCrop] = useState(true);
  const [offsets, setOffsets] = useState(false);
  useEffect(() => {
    setCrop(true); // the server's crop; off keeps this PC's
    setOffsets(p0?.offsets === "new"); // a PC with its own offsets keeps them unless asked
  }, [p0]);
  const apply = useMutation({
    mutationFn: () => api.applyPartTake(take!.token, { crop, offsets }),
    onSuccess: (out) => onDone(out.state),
  });
  const close = () => {
    if (take && !apply.data) void api.discardPackage(take.token);
    apply.reset();
    onClose();
  };
  const p = take?.plan.parts[0];
  const v = row?.versions.find((x) => x.number === take?.number);
  const extras = take ? [...take.plan.reasons, ...take.plan.sounds].filter((x) => x.status === "new") : [];
  const done = apply.data?.result;
  const coming = p?.builtin ? [] : (p?.models_missing ?? []).filter((a) => !take?.models_unreleased.includes(a));
  return (
    <Modal
      opened={take != null}
      onClose={close}
      title={t("assets.takeTitle", { file: p?.file_id, n: take?.number })}
      size="lg"
    >
      {take && p && (
        <Stack gap="xs">
          {row && <Text size="sm">{partRowLabel(row)}</Text>}
          {v && (
            <Text size="sm">
              {t("assets.version", { n: v.number })} ・ {when(v.created_at)} ・ {v.publisher} ・ {kb(v.size)}
              {v.note && ` ・ ${v.note}`}
            </Text>
          )}
          {!done && (
            <>
              {p.builtin ? (
                <Alert color="blue" variant="light" py={6}>
                  {t("assets.gaugeTake")}
                </Alert>
              ) : (
                <Badge color={p.status === "new" ? "green" : p.status === "same" ? "gray" : "orange"} tt="none">
                  {t(`transfer.status.${p.status}`)}
                </Badge>
              )}
              {p.error && <Alert color="red">{p.error}</Alert>}
              {p.changed_files.length > 0 && (
                <Text size="sm">
                  {t("transfer.changedFiles", {
                    list: p.changed_files.join(", "),
                  })}
                </Text>
              )}
              {row?.state === "changed" && !p.builtin && <Alert color="orange">{t("assets.overwritesHere")}</Alert>}
              {p.crop === "changed" &&
                (p.builtin ? (
                  <Switch
                    checked={crop}
                    onChange={(e) => setCrop(e.currentTarget.checked)}
                    label={t("assets.takeGauge")}
                    description={t(crop ? "assets.takeGaugeOn" : "assets.takeGaugeOff")}
                  />
                ) : (
                  <Switch
                    checked={crop}
                    onChange={(e) => setCrop(e.currentTarget.checked)}
                    label={t("assets.takeCrop")}
                    description={t(crop ? "assets.takeCropOn" : "assets.takeCropOff")}
                  />
                ))}
              {p.builtin && p.crop === "same" && !p.offsets && <Text size="sm">{t("assets.gaugeSame")}</Text>}
              {p.offsets && (
                <Switch
                  checked={offsets}
                  onChange={(e) => setOffsets(e.currentTarget.checked)}
                  label={t("assets.takeOffsets")}
                  description={t(p.offsets === "changed" ? "transfer.startReplaces" : "transfer.startHelp")}
                />
              )}
              {coming.length > 0 && (
                <Text size="sm" c="dimmed">
                  {t("assets.modelsComing", { list: coming.map(slot).join(", ") })}
                </Text>
              )}
              {take.models_unreleased.length > 0 && (
                <Alert color="orange">
                  {t("assets.modelsUnreleased", { list: take.models_unreleased.map(slot).join(", ") })}
                </Alert>
              )}
              {extras.length > 0 && (
                <Text size="xs" c="dimmed">
                  {t("assets.extras", {
                    list: extras.map((x) => x.name).join(", "),
                  })}
                </Text>
              )}
              {p.not_enabled.length > 0 && (
                <Text size="xs" c="yellow">
                  {t("transfer.notEnabled", { list: p.not_enabled.join(", ") })}
                </Text>
              )}
              {!p.builtin && (
                <Text size="xs" c="dimmed">
                  {t("assets.backupNote")}
                </Text>
              )}
              <Group justify="flex-end">
                <Button variant="default" onClick={close}>
                  {t("assets.cancel")}
                </Button>
                <Button
                  leftSection={<IconCloudDownload size={16} />}
                  disabled={!p.valid}
                  loading={apply.isPending}
                  onClick={() => apply.mutate()}
                >
                  {t("assets.apply")}
                </Button>
              </Group>
              <UpdateError error={apply.error} />
            </>
          )}
          {done && (
            <>
              <Alert color={done.imported.length ? "green" : "orange"}>
                {done.imported.length
                  ? t("assets.taken", { file: p.file_id, n: take.number })
                  : Object.values(done.skipped).join(" ")}
              </Alert>
              {done.backup && (
                <Text size="xs" c="dimmed">
                  {t("transfer.backup", { dir: done.backup })}
                </Text>
              )}
              <Group justify="flex-end">
                <Button onClick={close}>{t("modelUpdates.close")}</Button>
              </Group>
            </>
          )}
        </Stack>
      )}
    </Modal>
  );
}

/** Dashboard: the server has newer part settings for this PC (taken only by hand, on アセット管理). */
export function PartUpdateNotice() {
  const { t } = useTranslation();
  const { data } = usePartUpdates();
  const { unlocked } = useEngineering();
  // only newer versions of parts this PC has: a part it does not inspect would stay here for ever
  const waiting = (data?.rows ?? []).filter((r) => r.state === "update");
  if (!data?.configured || !data.release || waiting.length === 0) return null;
  const names = waiting.map((r) => r.numbers[0] ?? r.file_id);
  return (
    <Alert color="blue" py={6} icon={<IconCloudDownload size={18} />}>
      <Group justify="space-between">
        <Text size="sm">
          {t("assets.notice", {
            list: names.slice(0, 5).join(", ") + (names.length > 5 ? ` … (${names.length})` : ""),
          })}
        </Text>
        {unlocked && (
          <Button size="compact-sm" variant="default" component={Link} to="/engineering/parts?tab=assets">
            {t("assets.open")}
          </Button>
        )}
      </Group>
    </Alert>
  );
}
