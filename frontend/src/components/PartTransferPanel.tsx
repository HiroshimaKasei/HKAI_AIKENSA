// Export parts (with pictures, models, reasons, sounds and this station's settings) as one .zip, and import such a
// package from another machine: upload -> see what would change -> import the chosen parts (backups are kept).
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  FileButton,
  Group,
  Loader,
  Progress,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconDownload, IconFileImport, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, exportPackageUrl, type ImportResult, type ImportUpload } from "@/api/client";
import { useModelUpdates } from "@/components/ModelUpdateParts";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const mb = (b: number) => `${(b / 1e6).toFixed(b < 1e7 ? 1 : 0)} MB`;
const STATUS_COLOR: Record<string, string> = { new: "green", same: "gray", changed: "orange", different: "orange" };

export function PartTransferPanel() {
  return (
    <SimpleGrid cols={{ base: 1, xl: 2 }} spacing="md">
      <ExportCard />
      <ImportCard />
    </SimpleGrid>
  );
}

function ExportCard() {
  const { t } = useTranslation();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const files = useMemo(() => [...new Set((parts.data ?? []).map((p) => p.id.split("/")[0]!))], [parts.data]);
  const [chosen, setChosen] = useState<string[] | null>(null);
  const [models, setModels] = useState(true);
  const [settings, setSettings] = useState(true);
  const sel = chosen ?? files;
  const query = { parts: sel.length === files.length ? [] : sel, models, settings };
  const contents = useQuery({
    queryKey: ["transfer-contents", query],
    queryFn: () => api.transferContents(query),
    enabled: sel.length > 0,
  });
  const c = contents.data;
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Title order={4}>{t("transfer.exportTitle")}</Title>
        <Text size="sm" c="dimmed">
          {t("transfer.exportHelp")}
        </Text>
        <Group gap="xs">
          <Button size="compact-xs" variant="default" onClick={() => setChosen(files)}>
            {t("transfer.all")}
          </Button>
          <Button size="compact-xs" variant="default" onClick={() => setChosen([])}>
            {t("transfer.none")}
          </Button>
        </Group>
        <Checkbox.Group value={sel} onChange={setChosen}>
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing={4}>
            {files.map((f) => (
              <Checkbox key={f} value={f} label={f} />
            ))}
          </SimpleGrid>
        </Checkbox.Group>
        <Switch checked={models} onChange={(e) => setModels(e.currentTarget.checked)} label={t("transfer.withModels")} />
        <Switch
          checked={settings}
          onChange={(e) => setSettings(e.currentTarget.checked)}
          label={t("transfer.withSettings")}
        />
        {contents.isFetching && <Loader size="sm" />}
        {contents.error && <Alert color="red">{errText(contents.error)}</Alert>}
        {c && sel.length > 0 && (
          <Text size="sm">
            {t("transfer.summary", {
              parts: c.parts.length,
              models: c.models.length,
              size: mb(c.total_bytes),
              settings: c.parts.filter((p) => p.settings).length,
              offsets: c.parts.reduce((n, p) => n + (p.offsets ?? 0), 0),
              pictures: c.parts.reduce((n, p) => n + p.pictures, 0),
            })}
          </Text>
        )}
        {c?.model_repo && sel.length > 0 && (
          <Text size="sm">
            {t("transfer.repoIncluded", { repo: c.model_repo })}
            {!models && ` ${t("transfer.repoInstead")}`}
          </Text>
        )}
        {c?.warnings.length ? (
          <Alert color="yellow" variant="light" title={t("transfer.warnings")}>
            <Stack gap={2}>
              {c.warnings.map((w) => (
                <Text key={w} size="xs">
                  {w}
                </Text>
              ))}
            </Stack>
          </Alert>
        ) : null}
        <Group>
          <Button
            component="a"
            href={exportPackageUrl(query)}
            download={c?.file_name}
            leftSection={<IconDownload size={16} />}
            disabled={sel.length === 0}
          >
            {t("transfer.export")}
          </Button>
          <Text size="xs" c="dimmed">
            {t("transfer.exportWait")}
          </Text>
        </Group>
      </Stack>
    </Card>
  );
}

function ImportCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [upload, setUpload] = useState<ImportUpload | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [overwrite, setOverwrite] = useState(false);
  const [settings, setSettings] = useState(false);
  const [offsets, setOffsets] = useState(false);
  const [crop, setCrop] = useState(true);
  const [repo, setRepo] = useState(false);
  const [sent, setSent] = useState(0);
  const send = useMutation({
    mutationFn: (f: File) => {
      setSent(0);
      return api.uploadPackage(f, setSent);
    },
    onSuccess: (u) => {
      setUpload(u);
      setResult(null);
    },
  });
  const plan = upload?.plan;
  const connected = useModelUpdates().data?.configured ?? false;
  useEffect(() => {
    if (plan) {
      // values this PC does not have yet are its start (ON); its own ones are only replaced on request
      const start = (k: "offsets" | "settings") =>
        plan.parts.some((p) => p[k] === "new") && !plan.parts.some((p) => p[k] === "changed");
      setOffsets(start("offsets"));
      setCrop(true);
      setSettings(start("settings"));
      setChosen(
        plan.parts
          .filter((p) => p.valid && (p.status !== "same" || p.offsets === "new" || p.settings === "new"))
          .map((p) => p.file_id),
      );
      setRepo(plan.model_repo_status === "new"); // a new PC takes it; another repository is kept unless asked
    }
  }, [plan]);
  const apply = useMutation({
    mutationFn: () => api.applyPackage(upload!.token, { parts: chosen, overwrite, settings, offsets, crop, model_repo: repo }),
    onSuccess: (r) => {
      setResult(r);
      setUpload(null);
      void qc.invalidateQueries();
    },
  });
  const discard = () => {
    if (upload) void api.discardPackage(upload.token);
    setUpload(null);
  };
  const startHelp = (k: "offsets" | "settings") =>
    t(plan?.parts.some((p) => p[k] === "changed") ? "transfer.startReplaces" : "transfer.startHelp");
  const changedChosen = plan?.parts.some((p) => chosen.includes(p.file_id) && p.status === "changed");

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Title order={4}>{t("transfer.importTitle")}</Title>
        <Text size="sm" c="dimmed">
          {t("transfer.importHelp")}
        </Text>
        {!plan && (
          <FileButton onChange={(f) => f && send.mutate(f)} accept=".zip,application/zip">
            {(props) => (
              <Button {...props} leftSection={<IconFileImport size={16} />} loading={send.isPending} w="fit-content">
                {t("transfer.choose")}
              </Button>
            )}
          </FileButton>
        )}
        {send.isPending &&
          (sent < 1 ? (
            <Stack gap={4} maw={420}>
              <Text size="xs">{t("transfer.sending", { pct: Math.floor(sent * 100) })}</Text>
              <Progress value={sent * 100} size="sm" />
            </Stack>
          ) : (
            <Text size="xs">{t("transfer.checking")}</Text>
          ))}
        {send.error && <Alert color="red">{errText(send.error)}</Alert>}

        {plan && upload && (
          <Stack gap="xs">
            <Text size="sm">
              {t("transfer.from", { file: upload.file_name, station: plan.station ?? "?", at: plan.created_at })}
            </Text>
            <Table withTableBorder verticalSpacing={4} fz="sm">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th w={36} />
                  <Table.Th>{t("transfer.part")}</Table.Th>
                  <Table.Th>{t("transfer.state")}</Table.Th>
                  <Table.Th>{t("transfer.notes")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {plan.parts.map((p) => {
                  const online = repo || connected;
                  const ok = p.valid && (p.models_missing.length === 0 || online || p.builtin);
                  return (
                    <Table.Tr key={p.file_id}>
                      <Table.Td>
                        <Checkbox
                          disabled={!ok}
                          checked={chosen.includes(p.file_id)}
                          onChange={(e) =>
                            setChosen(
                              e.currentTarget.checked ? [...chosen, p.file_id] : chosen.filter((x) => x !== p.file_id),
                            )
                          }
                        />
                      </Table.Td>
                      <Table.Td ff="monospace">{p.file_id}</Table.Td>
                      <Table.Td>
                        <Badge color={STATUS_COLOR[p.status]}>{t(`transfer.status.${p.status}`)}</Badge>
                      </Table.Td>
                      <Table.Td>
                        <Stack gap={0}>
                          {p.error && <Text size="xs" c="red">{p.error}</Text>}
                          {p.models_missing.length > 0 && (
                            <Text size="xs" c={online ? "dimmed" : "red"}>
                              {t(online ? "transfer.modelsOnline" : "transfer.modelsMissing", {
                                list: p.models_missing.join(", "),
                              })}
                            </Text>
                          )}
                          {p.changed_files.length > 0 && (
                            <Text size="xs">{t("transfer.changedFiles", { list: p.changed_files.join(", ") })}</Text>
                          )}
                          {p.settings && (
                            <Text size="xs" c="dimmed">
                              {t("transfer.settingsState", { s: t(`transfer.status.${p.settings}`) })}
                            </Text>
                          )}
                          {p.offsets && (
                            <Text size="xs" c="dimmed">
                              {t("transfer.offsetsState", { s: t(`transfer.status.${p.offsets}`) })}
                            </Text>
                          )}
                          {p.not_enabled.length > 0 && (
                            <Text size="xs" c="yellow">
                              {t("transfer.notEnabled", { list: p.not_enabled.join(", ") })}
                            </Text>
                          )}
                        </Stack>
                      </Table.Td>
                    </Table.Tr>
                  );
                })}
              </Table.Tbody>
            </Table>
            <Text size="sm">
              {t("transfer.modelsLine", {
                n: plan.models.length,
                fresh: plan.models.filter((m) => !m.present).length,
                size: mb(plan.models.filter((m) => !m.present).reduce((s, m) => s + m.size, 0)),
              })}
            </Text>
            {plan.aliases.some((a) => a.status === "changed") && (
              <Alert color="yellow" variant="light" py={6}>
                {t("transfer.aliasesChanged", {
                  list: plan.aliases.filter((a) => a.status === "changed").map((a) => a.alias).join(", "),
                })}
              </Alert>
            )}
            {[...plan.reasons, ...plan.sounds].some((r) => r.status !== "same") && (
              <Text size="xs" c="dimmed">
                {t("transfer.extras", {
                  fresh: [...plan.reasons, ...plan.sounds].filter((r) => r.status === "new").map((r) => r.name).join(", ") || "—",
                  kept: [...plan.reasons, ...plan.sounds].filter((r) => r.status === "different").map((r) => r.name).join(", ") || "—",
                })}
              </Text>
            )}
            {plan.warnings.map((w) => (
              <Text key={w} size="xs" c="yellow">
                {w}
              </Text>
            ))}
            {plan.model_repo && plan.model_repo_status !== "same" && (
              <Switch
                checked={repo}
                onChange={(e) => setRepo(e.currentTarget.checked)}
                label={t("transfer.useRepo", { repo: plan.model_repo })}
                description={t(plan.model_repo_status === "changed" ? "transfer.useRepoOther" : "transfer.useRepoHelp")}
              />
            )}
            <Switch checked={overwrite} onChange={(e) => setOverwrite(e.currentTarget.checked)} label={t("transfer.overwrite")} />
            {plan.parts.some((p) => p.crop === "changed" && !p.builtin) && (
              <Switch
                checked={crop}
                onChange={(e) => setCrop(e.currentTarget.checked)}
                label={t("transfer.importCrop")}
                description={t(crop ? "transfer.importCropOn" : "assets.takeCropOff")}
              />
            )}
            {plan.parts.some((p) => p.offsets) && (
              <Switch
                checked={offsets}
                onChange={(e) => setOffsets(e.currentTarget.checked)}
                label={t("transfer.importOffsets")}
                description={startHelp("offsets")}
              />
            )}
            {plan.parts.some((p) => p.settings) && (
              <Switch
                checked={settings}
                onChange={(e) => setSettings(e.currentTarget.checked)}
                label={t("transfer.importSettings")}
                description={startHelp("settings")}
              />
            )}
            {changedChosen && !overwrite && (
              <Text size="xs" c="orange">
                {t("transfer.needOverwrite")}
              </Text>
            )}
            <Group>
              <Button
                leftSection={<IconFileImport size={16} />}
                disabled={chosen.length === 0}
                loading={apply.isPending}
                onClick={() => apply.mutate()}
              >
                {t("transfer.apply", { n: chosen.length })}
              </Button>
              <Button variant="default" leftSection={<IconX size={16} />} onClick={discard} disabled={apply.isPending}>
                {t("transfer.discard")}
              </Button>
            </Group>
            {apply.error && <Alert color="red">{errText(apply.error)}</Alert>}
          </Stack>
        )}

        {result && (
          <Alert color={result.imported.length ? "green" : "yellow"} title={t("transfer.done")}>
            <Stack gap={2}>
              <Text size="sm">{t("transfer.imported", { list: result.imported.join(", ") || "—" })}</Text>
              {Object.entries(result.skipped).map(([f, why]) => (
                <Text key={f} size="xs" c="orange">
                  {f}: {why}
                </Text>
              ))}
              {result.models_added.length > 0 && (
                <Text size="xs">{t("transfer.modelsAdded", { list: result.models_added.join(", ") })}</Text>
              )}
              {(result.models_online ?? []).length > 0 && (
                <Text size="xs">{t("transfer.modelsComing", { list: result.models_online!.join(", ") })}</Text>
              )}
              {result.model_repo && (
                <Text size="xs">
                  {t("transfer.repoSet", { repo: result.model_repo })}{" "}
                  <Link to="/settings?tab=updates">{t("settings.tabUpdates")}</Link>
                </Text>
              )}
              {result.settings_written.length > 0 && (
                <Text size="xs">{t("transfer.settingsWritten", { list: result.settings_written.join(", ") })}</Text>
              )}
              {(result.crops_kept ?? []).length > 0 && (
                <Text size="xs">{t("transfer.cropsKept", { list: result.crops_kept!.join(", ") })}</Text>
              )}
              {(result.offsets_written ?? []).length > 0 && (
                <Text size="xs">{t("transfer.offsetsWritten", { list: result.offsets_written!.join(", ") })}</Text>
              )}
              {result.backup && <Text size="xs" c="dimmed">{t("transfer.backup", { dir: result.backup })}</Text>}
            </Stack>
          </Alert>
        )}
      </Stack>
    </Card>
  );
}
