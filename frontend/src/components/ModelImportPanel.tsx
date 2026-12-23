// Models page: import a trained checkpoint and link it to a part's model slot (detection / segmentation /
// classification / keypoints). Linking moves the slot's alias; the previous checkpoint stays in the history and
// can be restored with one click. The recipe file is not edited.
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Checkbox,
  Code,
  FileButton,
  Grid,
  Group,
  Radio,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconArrowBackUp, IconLink, IconUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { type ClassEdits, doubleNames, ModelClasses } from "@/components/ModelClasses";
import { ModelCompare } from "@/components/ModelCompare";
import { PartSelect } from "@/components/PartSelect";
import { api, type ModelDetail } from "@/api/client";
import { partOptions } from "@/partLabel";

const short = (sha?: string | null) => (sha ? sha.slice(0, 12) : "—");

function Classes({ names }: { names: Record<string, string> }) {
  return (
    <Text ff="monospace" fz="xs">
      {Object.entries(names)
        .sort(([a], [b]) => Number(a) - Number(b))
        .map(([i, n]) => `${i} ${n}`)
        .join(" · ")}
    </Text>
  );
}

/** ``initialPart`` / ``initialSlot``: opened from a part's check (?part=&slot= on the Models page). */
export function ModelImportPanel({
  initialPart = null,
  initialSlot = null,
}: { initialPart?: string | null; initialSlot?: string | null } = {}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const all = useQuery({ queryKey: ["checkpoints"], queryFn: api.allCheckpoints });
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const [sha, setSha] = useState<string | null>(null);
  const [part, setPart] = useState<string | null>(initialPart);
  const [slot, setSlot] = useState<string | null>(initialSlot);
  const [note, setNote] = useState("");
  const [force, setForce] = useState(false);
  const [keep, setKeep] = useState(true); // parts that need a class the model lacks keep the one they have
  // other names for classes of the model, for this model on this slot only
  const target = `${part}|${slot}|${sha}`;
  const [edited, setEdited] = useState<{ target: string; classes: ClassEdits }>({ target, classes: {} });
  const classes = edited.target === target ? edited.classes : {};
  const changed = Object.keys(classes).length > 0;

  const upload = useMutation({
    mutationFn: (f: File) => api.importModel(f),
    onSuccess: (m) => {
      void qc.invalidateQueries({ queryKey: ["checkpoints"] });
      setSha(m.sha256);
    },
  });
  const slots = useQuery({
    queryKey: ["part-models", part],
    queryFn: () => api.partModels(part ?? ""),
    enabled: part != null,
  });
  const slotInfo = slots.data?.models.find((m) => m.name === slot);
  const dryRun = (names: ClassEdits | null) =>
    api.assignModel({ recipe_id: part ?? "", model: slot ?? "", sha256: sha ?? "", dry_run: true, force: false, classes: names, keep_others: keep });
  const asIs = useQuery({
    queryKey: ["assign-check", part, slot, sha, keep],
    queryFn: () => dryRun(null),
    enabled: part != null && slot != null && sha != null,
  });
  const twice = asIs.data ? doubleNames(asIs.data, classes).length > 0 : false;
  const withNames = useQuery({
    queryKey: ["assign-check", part, slot, sha, keep, classes],
    queryFn: () => dryRun(classes),
    enabled: asIs.data != null && changed && !twice,
  });
  const check = changed ? withNames : asIs;
  const alias = slotInfo?.alias ?? null;
  const history = useQuery({
    queryKey: ["alias", alias],
    queryFn: () => api.aliasDetail(alias ?? ""),
    enabled: alias != null && slotInfo?.status !== "not_registered",
    retry: false,
  });
  const refresh = () => {
    for (const k of ["part-models", "alias", "assign-check", "checkpoints", "models", "model-detail"]) {
      void qc.invalidateQueries({ queryKey: [k] });
    }
  };
  const link = useMutation({
    mutationFn: (target: { sha: string; note: string; force: boolean; classes?: ClassEdits; keep?: boolean }) =>
      api.assignModel({
        recipe_id: part ?? "",
        model: slot ?? "",
        sha256: target.sha,
        note: target.note || null,
        force: target.force,
        dry_run: false,
        classes: target.classes ?? null,
        keep_others: target.keep ?? false,
      }),
    onSuccess: (done, asked) => {
      if (asked.classes) setSha(done.new_sha256); // the copy with these names
      setNote("");
      setForce(false);
      refresh();
    },
  });

  const chosen: ModelDetail | undefined = all.data?.find((m) => m.sha256 === sha);
  const c = check.data;
  const same = c != null && c.current_sha256 === c.new_sha256 && !changed;

  return (
    <Stack>
      <Text c="dimmed" fz="sm">
        {t("models.importHelp")}
      </Text>
      <Grid>
        <Grid.Col span={{ base: 12, lg: 5 }}>
          <Card withBorder h="100%">
            <Stack>
              <Title order={5}>1. {t("models.importStep")}</Title>
              <FileButton accept=".pt" onChange={(f) => f && upload.mutate(f)}>
                {(props) => (
                  <Button leftSection={<IconUpload size={16} />} loading={upload.isPending} {...props}>
                    {t("models.importButton")}
                  </Button>
                )}
              </FileButton>
              {upload.error && <Alert color="red">{String(upload.error.message)}</Alert>}
              <Select
                label={t("models.storedCheckpoint")}
                searchable
                value={sha}
                onChange={setSha}
                data={(all.data ?? []).map((m) => ({
                  value: m.sha256,
                  label: `${m.file.split("/").pop()} · ${m.info?.task ?? "?"}${m.aliases.length ? "" : ` · ${t("models.unlinked")}`}`,
                }))}
              />
              {chosen && (
                <Stack gap={4}>
                  <Group gap="xs">
                    <Badge variant="light">{chosen.info?.task ?? "?"}</Badge>
                    <Code>{short(chosen.sha256)}</Code>
                    <Text fz="xs" c="dimmed">
                      {chosen.added_at.slice(0, 16).replace("T", " ")}
                    </Text>
                  </Group>
                  {chosen.info && <Classes names={chosen.info.names} />}
                  {chosen.aliases.length > 0 && (
                    <Text fz="xs" c="dimmed">
                      {t("models.usedAs")}: {chosen.aliases.join(", ")}
                    </Text>
                  )}
                  {chosen.error && <Alert color="red">{chosen.error}</Alert>}
                </Stack>
              )}
            </Stack>
          </Card>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 7 }}>
          <Card withBorder h="100%">
            <Stack>
              <Title order={5}>2. {t("models.linkStep")}</Title>
              <PartSelect
                label={t("models.selectPart")}
                value={part}
                onChange={(v) => {
                  setPart(v);
                  setSlot(null);
                }}
                data={partOptions((parts.data ?? []).filter((p) => p.valid))}
              />
              {slots.data && (
                <Radio.Group value={slot} onChange={setSlot} label={t("models.slot")}>
                  <Table fz="sm" mt={4}>
                    <Table.Tbody>
                      {slots.data.models.map((m) => (
                        <Table.Tr key={m.name}>
                          <Table.Td w={30}>
                            <Radio value={m.name} disabled={!m.alias} />
                          </Table.Td>
                          <Table.Td ff="monospace">
                            {m.name}
                            {m.off && (
                              <Badge ml={8} size="sm" color="gray" variant="light">
                                {t("models.slotOff")}
                              </Badge>
                            )}
                          </Table.Td>
                          <Table.Td>
                            <Badge variant="outline" size="sm">
                              {m.task}
                            </Badge>
                          </Table.Td>
                          <Table.Td ff="monospace" fz="xs">
                            {m.alias ?? m.file}
                          </Table.Td>
                          <Table.Td fz="xs" c={m.status === "ok" ? undefined : "dimmed"}>
                            {m.status === "not_registered" ? t("models.emptySlot") : short(m.sha256)}
                          </Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Radio.Group>
              )}
              {slotInfo?.off && (
                <Alert color="blue" p="xs">
                  {t("models.slotOffHelp", { slot: slotInfo.name })}{" "}
                  <Anchor component={Link} to={`/engineering/parts?part=${encodeURIComponent(part ?? "")}`}>
                    {t("models.slotOffOpen")}
                  </Anchor>
                </Alert>
              )}
              {check.error && <Alert color="red">{String(check.error.message)}</Alert>}
              {asIs.data && (
                <ModelClasses
                  check={asIs.data}
                  edits={classes}
                  onChange={(next) => {
                    setEdited({ target, classes: next });
                    setForce(false);
                  }}
                />
              )}
              {c && (
                <Stack gap="xs">
                  <Group gap="xs">
                    <Text fz="sm">{t("models.task")}:</Text>
                    <Badge color={c.task_found === c.task_expected ? "green" : "red"} variant="light">
                      {c.task_found ?? "?"} → {c.task_expected}
                    </Badge>
                    <Text fz="xs" c="dimmed">
                      {short(c.current_sha256)} → {short(c.new_sha256)}
                    </Text>
                  </Group>
                  <ModelCompare check={c} />
                  {c.comparison?.some((r) => r.used && r.status === "missing") && (
                    <Text fz="sm">
                      {t("models.useAs.notThere")}{" "}
                      <Anchor component={Link} to={`/engineering/parts?part=${encodeURIComponent(part ?? "")}`} fz="sm">
                        {t("models.slotOffOpen")}
                      </Anchor>
                    </Text>
                  )}
                  {c.classes.length > 0 && (
                    <Table fz="xs" striped withTableBorder>
                      <Table.Tbody>
                        {c.classes.map((k, i) => (
                          <Table.Tr key={`${k.step}-${k.field}-${String(k.key)}-${i}`}>
                            <Table.Td ff="monospace">{k.step}</Table.Td>
                            <Table.Td ff="monospace">{k.field}</Table.Td>
                            <Table.Td ff="monospace">{String(k.key)}</Table.Td>
                            <Table.Td ff="monospace">{k.label ?? "—"}</Table.Td>
                            <Table.Td>
                              <Badge size="xs" color={k.status === "ok" ? "green" : "red"} variant="light">
                                {t(`models.${k.status}`, k.status)}
                              </Badge>
                            </Table.Td>
                          </Table.Tr>
                        ))}
                      </Table.Tbody>
                    </Table>
                  )}
                  {c.blocking.map((b) => (
                    <Alert key={b} color="red">
                      {b}
                    </Alert>
                  ))}
                  {c.warnings.map((w) => (
                    <Alert key={w} color="yellow">
                      {w}
                    </Alert>
                  ))}
                  {c.apart.length > 0 && !same && (
                    <Checkbox
                      label={t("models.keepOthers", { parts: c.apart.join(", ") })}
                      description={t("models.keepOthersHelp")}
                      checked={keep}
                      onChange={(e) => {
                        setKeep(e.currentTarget.checked);
                        setForce(false);
                      }}
                    />
                  )}
                  {c.blocking.length === 0 && c.warnings.length > 0 && (
                    <Checkbox label={t("models.forceLink")} checked={force} onChange={(e) => setForce(e.currentTarget.checked)} />
                  )}
                  <Group align="end">
                    <TextInput
                      label={t("models.note")}
                      placeholder={t("models.notePlaceholder")}
                      value={note}
                      onChange={(e) => setNote(e.currentTarget.value)}
                      style={{ flex: 1 }}
                      maxLength={200}
                    />
                    <Button
                      leftSection={<IconLink size={16} />}
                      disabled={same || c.blocking.length > 0 || (c.warnings.length > 0 && !force)}
                      loading={link.isPending}
                      onClick={() => link.mutate({ sha: c.new_sha256, note, force, classes: changed ? classes : undefined, keep })}
                    >
                      {same ? t("models.alreadyLinked") : t("models.linkButton")}
                    </Button>
                  </Group>
                  {link.error && <Alert color="red">{String(link.error.message)}</Alert>}
                  {link.data?.applied && (
                    <Alert color="green">
                      {t("models.linked", { alias: link.data.alias })}
                      {link.variables?.keep && link.data.apart.length > 0 && (
                        <Text fz="sm">{t("models.keptOthers", { parts: link.data.apart.join(", ") })}</Text>
                      )}
                    </Alert>
                  )}
                </Stack>
              )}
            </Stack>
          </Card>
        </Grid.Col>
      </Grid>
      {history.data && (
        <Card withBorder>
          <Title order={5} mb="xs">
            3. {t("models.historyStep")}: <Code>{history.data.alias}</Code>
          </Title>
          <Text fz="xs" c="dimmed" mb="xs">
            {t("models.usedBy")}: {history.data.used_by.join(", ") || "—"}
          </Text>
          <Table fz="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("models.file")}</Table.Th>
                <Table.Th>{t("models.period")}</Table.Th>
                <Table.Th>{t("models.note")}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              <Table.Tr>
                <Table.Td ff="monospace" fz="xs">
                  {history.data.file?.split("/").pop()} <Badge size="xs">{t("models.current")}</Badge>
                </Table.Td>
                <Table.Td fz="xs">{history.data.since?.replace("T", " ") ?? "—"} →</Table.Td>
                <Table.Td fz="xs">{history.data.note ?? ""}</Table.Td>
                <Table.Td />
              </Table.Tr>
              {history.data.history.map((h, i) => (
                <Table.Tr key={`${h.sha256}-${i}`}>
                  <Table.Td ff="monospace" fz="xs">
                    {h.file?.split("/").pop() ?? short(h.sha256)}
                  </Table.Td>
                  <Table.Td fz="xs">
                    {h.since?.replace("T", " ") ?? "—"} → {h.until?.replace("T", " ")}
                  </Table.Td>
                  <Table.Td fz="xs">{h.note ?? ""}</Table.Td>
                  <Table.Td>
                    <Button
                      size="xs"
                      variant="default"
                      leftSection={<IconArrowBackUp size={14} />}
                      disabled={h.sha256 === history.data.sha256 || link.isPending}
                      onClick={() => {
                        if (window.confirm(t("models.rollbackConfirm", { file: h.file ?? h.sha256 }))) {
                          link.mutate({ sha: h.sha256, note: t("models.rollbackNote"), force: true });
                        }
                      }}
                    >
                      {t("models.rollback")}
                    </Button>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Card>
      )}
    </Stack>
  );
}
