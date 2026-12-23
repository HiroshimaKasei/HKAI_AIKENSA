// Models: which parts have working AI models (状態 tab: every part at a glance), what each registered checkpoint
// was trained with (class ID -> name, task, image size), and for a part recipe, every class ID / name the recipe
// uses checked against its models - so a recipe can be edited safely.
import {
  Alert,
  Badge,
  Button,
  Card,
  CloseButton,
  Code,
  Grid,
  Group,
  Loader,
  NavLink,
  ScrollArea,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconAlertTriangle, IconCheck, IconRefresh, IconSearch } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { matches, PartSelect } from "@/components/PartSelect";
import { localText, uiLang } from "@/i18n";
import { useSearchParams } from "react-router-dom";
import { api, type ModelInfo, type ModelUpdateSlot, type PartStatus } from "@/api/client";
import { ModelImportPanel } from "@/components/ModelImportPanel";
import { ModelPublishPanel } from "@/components/ModelPublishPanel";
import { ModelUpdateBar, STATE_COLOR, useModelUpdates } from "@/components/ModelUpdateParts";
import { useStatus } from "@/hooks/useStatus";
import { partOptions } from "@/partLabel";

const STATUS_COLOR: Record<string, string> = {
  ok: "green",
  unknown_class: "red",
  error: "red",
  model_unavailable: "gray",
  not_registered: "gray",
  no_model: "yellow",
};

/** Every word of the search is somewhere in the texts (part number, model name, file name …). */
function SearchBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useTranslation();
  return (
    <TextInput
      value={value}
      onChange={(e) => onChange(e.currentTarget.value)}
      placeholder={t("models.search")}
      aria-label={t("models.search")}
      leftSection={<IconSearch size={16} />}
      rightSection={value && <CloseButton size="sm" onClick={() => onChange("")} aria-label={t("models.searchClear")} />}
      miw={280}
    />
  );
}

function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  return (
    <Badge color={STATUS_COLOR[status] ?? "gray"} variant="light">
      {t(`models.${status}`, status)}
    </Badge>
  );
}

function ClassTable({ names }: { names: Record<string, string> }) {
  const { t } = useTranslation();
  return (
    <Table striped withTableBorder fz="sm">
      <Table.Thead>
        <Table.Tr>
          <Table.Th w={70}>{t("models.classId")}</Table.Th>
          <Table.Th>{t("models.className")}</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {Object.entries(names)
          .sort(([a], [b]) => Number(a) - Number(b))
          .map(([id, name]) => (
            <Table.Tr key={id}>
              <Table.Td ff="monospace">{id}</Table.Td>
              <Table.Td ff="monospace">{name}</Table.Td>
            </Table.Tr>
          ))}
      </Table.Tbody>
    </Table>
  );
}

function InfoTable({ info }: { info: ModelInfo }) {
  const { t } = useTranslation();
  const rows: [string, unknown][] = [
    ["models.task", info.task],
    ["models.imgsz", info.imgsz],
    ["models.kpt", info.kpt_shape ? JSON.stringify(info.kpt_shape) : null],
    ["models.epochs", info.epochs],
    ["models.trainedAt", info.trained_at?.slice(0, 10)],
    ["models.version", info.ultralytics_version],
  ];
  return (
    <Table withRowBorders={false} fz="sm">
      <Table.Tbody>
        {rows
          .filter(([, v]) => v != null && v !== "")
          .map(([k, v]) => (
            <Table.Tr key={k}>
              <Table.Td c="dimmed" w={160}>
                {t(k)}
              </Table.Td>
              <Table.Td>{String(v)}</Table.Td>
            </Table.Tr>
          ))}
      </Table.Tbody>
    </Table>
  );
}

function InfoNotes({ info }: { info: ModelInfo }) {
  const { t } = useTranslation();
  return (
    <>
      {info.blocking.length > 0 && (
        <Alert color="red" icon={<IconAlertTriangle size={16} />}>
          {t("models.blocking", { mods: info.blocking.join(", ") })}
        </Alert>
      )}
      {info.needs_compat && info.blocking.length === 0 && (
        <Alert variant="light">
          {t("models.compat", { mods: info.missing_modules.map((m) => m.split(".")[0]).filter((v, i, a) => a.indexOf(v) === i).join(", ") })}
        </Alert>
      )}
    </>
  );
}

function RegisteredModels() {
  const { t } = useTranslation();
  const list = useQuery({ queryKey: ["models"], queryFn: api.models });
  const [alias, setAlias] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const updates = useModelUpdates().data;
  const slots = new Map(updates?.configured ? updates.slots.map((s) => [s.alias, s]) : []);
  const found = (list.data ?? []).filter((m) => matches(search, m.alias, m.file));
  const detail = useQuery({
    queryKey: ["model-detail", alias],
    queryFn: () => api.modelDetail(alias ?? ""),
    enabled: alias != null,
  });
  if (list.data && list.data.length === 0) return <Text c="dimmed">{t("models.none")}</Text>;
  return (
    <Grid>
      <Grid.Col span={{ base: 12, md: 4 }}>
        <SearchBox value={search} onChange={setSearch} />
        <Card withBorder p={0} mt="xs">
          <ScrollArea h={620}>
            {list.data && found.length === 0 && (
              <Text c="dimmed" p="sm">
                {t("models.searchNone")}
              </Text>
            )}
            {found.map((m) => (
              <NavLink
                key={m.alias}
                active={m.alias === alias}
                label={<Text ff="monospace" fz="sm">{m.alias}</Text>}
                description={m.file?.split("/").pop()}
                rightSection={<ReleaseBadge slot={slots.get(m.alias)} />}
                onClick={() => setAlias(m.alias)}
              />
            ))}
          </ScrollArea>
        </Card>
      </Grid.Col>
      <Grid.Col span={{ base: 12, md: 8 }}>
        {!alias && <Text c="dimmed">{t("models.selectModel")}</Text>}
        {detail.error && <Alert color="red">{String(detail.error)}</Alert>}
        {detail.data && (
          <Stack>
            <Card withBorder>
              <Group justify="space-between" mb="xs">
                <Text fw={600} ff="monospace">
                  {alias}
                </Text>
                {detail.data.info && <Badge variant="light">{detail.data.info.task}</Badge>}
              </Group>
              <Text fz="xs" c="dimmed">
                {t("models.file")}: <Code>{detail.data.file}</Code> · {t("models.sha")}: <Code>{detail.data.sha256.slice(0, 12)}</Code>
              </Text>
              {detail.data.error && (
                <Alert color="red" mt="sm">
                  {detail.data.error}
                </Alert>
              )}
              {detail.data.info && <InfoTable info={detail.data.info} />}
            </Card>
            {detail.data.info && (
              <>
                <InfoNotes info={detail.data.info} />
                <Card withBorder>
                  <Text fw={600} mb="xs">
                    {t("models.classes")}
                  </Text>
                  <ClassTable names={detail.data.info.names} />
                </Card>
              </>
            )}
          </Stack>
        )}
      </Grid.Col>
    </Grid>
  );
}

/** Is the model here the published one? (nothing for a model no part uses, or SAM) */
function ReleaseBadge({ slot }: { slot: ModelUpdateSlot | undefined }) {
  const { t } = useTranslation();
  if (!slot) return null;
  return (
    <Badge variant="light" tt="none" size="sm" color={slot.problem ? "orange" : STATE_COLOR[slot.state]}>
      {slot.state === "same" ? t("modelUpdates.inRelease", { n: slot.number }) : t(`modelUpdates.st.${slot.state}`)}
    </Badge>
  );
}

/** Every part: does it have working AI models (file, task, class ids) and its crop on this PC? */
function PartStatusTable({ onOpen }: { onOpen: (id: string) => void }) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const q = useQuery({ queryKey: ["part-status"], queryFn: api.partStatus, staleTime: 30_000 });
  const [all, setAll] = useState(false);
  const [search, setSearch] = useState("");
  const rows = (q.data ?? []).filter((r) => all || r.enabled);
  const shown = rows.filter((r) =>
    matches(search, r.recipe_id, r.name.ja, r.name.en, ...r.models.flatMap((m) => [m.name, m.alias])),
  );
  const ready = rows.filter((r) => r.valid && r.ready).length;
  const state = (r: PartStatus) =>
    !r.valid ? (
      <Badge color="gray">{t("models.stInvalid")}</Badge>
    ) : r.ready ? (
      <Badge color="green" leftSection={<IconCheck size={12} />}>
        {t("models.stReady")}
      </Badge>
    ) : (
      <Badge color="red" leftSection={<IconAlertTriangle size={12} />}>
        {t("models.stNotReady")}
      </Badge>
    );
  return (
    <Stack>
      <Text c="dimmed" fz="sm">
        {t("models.statusHelp")}
      </Text>
      <Group>
        <SearchBox value={search} onChange={setSearch} />
        <Switch label={t("models.showAll")} checked={all} onChange={(e) => setAll(e.currentTarget.checked)} />
        <Button
          variant="default"
          size="xs"
          leftSection={<IconRefresh size={14} />}
          loading={q.isFetching}
          onClick={() => void q.refetch()}
        >
          {t("models.recheck")}
        </Button>
        {q.data && (
          <Text fw={600} c={ready === rows.length ? "green" : "red"}>
            {t("models.readyCount", { n: ready, total: rows.length })}
          </Text>
        )}
      </Group>
      {q.isLoading && <Loader />}
      {q.error && <Alert color="red">{String(q.error)}</Alert>}
      {q.data && (
        <Table fz="sm" verticalSpacing={6} striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t("models.part")}</Table.Th>
              <Table.Th>{t("models.models")}</Table.Th>
              <Table.Th>{t("models.classes")}</Table.Th>
              <Table.Th>{t("models.crop")}</Table.Th>
              <Table.Th>{t("models.status")}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {shown.map((r) => (
              <Table.Tr key={r.recipe_id}>
                <Table.Td>
                  <Text fw={700} ff="monospace" fz="sm">
                    {r.recipe_id}
                  </Text>
                  <Text fz="xs" c="dimmed">
                    {localText(r.name, lang)}
                    {!r.enabled && ` · ${t("models.notOnStation")}`}
                  </Text>
                  {r.error && (
                    <Text fz="xs" c="red" lineClamp={2}>
                      {r.error}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Group gap={4}>
                    {r.models.length === 0 && r.valid && (
                      <Text fz="xs" c="dimmed">
                        {t("models.noModels")}
                      </Text>
                    )}
                    {r.models.map((m) => (
                      <Tooltip key={m.name} label={m.problem ?? `${m.task} · ${m.alias ?? ""}`} multiline maw={420}>
                        <Badge variant="light" color={STATUS_COLOR[m.status] ?? "gray"} tt="none">
                          {m.name}
                          {m.status !== "ok" && ` · ${t(`models.mst.${m.status}`)}`}
                        </Badge>
                      </Tooltip>
                    ))}
                  </Group>
                </Table.Td>
                <Table.Td>
                  {!r.valid || r.models.length === 0 ? (
                    "—"
                  ) : r.class_problems ? (
                    <Text c="red" fz="sm">
                      {t("models.classProblems", { n: r.class_problems })}
                    </Text>
                  ) : (
                    <IconCheck size={16} color="var(--mantine-color-green-5)" />
                  )}
                </Table.Td>
                <Table.Td>
                  {r.kind !== "part" ? (
                    "—"
                  ) : r.local_crop ? (
                    <Text fz="xs" c="orange">
                      {t("models.cropLeftover")}
                    </Text>
                  ) : (
                    <Text fz="xs" c="dimmed">
                      {t("models.cropFile")}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td style={{ whiteSpace: "nowrap", minWidth: 110 }}>{state(r)}</Table.Td>
                <Table.Td>
                  {r.valid && (
                    <Button size="compact-xs" variant="subtle" onClick={() => onOpen(r.recipe_id)}>
                      {t("models.details")}
                    </Button>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      {q.data && shown.length === 0 && search && <Text c="dimmed">{t("models.searchNone")}</Text>}
    </Stack>
  );
}

function PartCheck({ part, setPart }: { part: string | null; setPart: (id: string | null) => void }) {
  const { t } = useTranslation();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const report = useQuery({
    queryKey: ["part-models", part],
    queryFn: () => api.partModels(part ?? ""),
    enabled: part != null,
  });
  return (
    <Stack>
      <Text c="dimmed" fz="sm">
        {t("models.help")}
      </Text>
      <PartSelect
        label={t("models.selectPart")}
        maw={420}
        value={part}
        onChange={setPart}
        data={partOptions((parts.data ?? []).filter((p) => p.valid))}
      />
      {report.error && <Alert color="red">{String(report.error)}</Alert>}
      {report.data && (
        <>
          <Card withBorder>
            <Text fw={600} mb="xs">
              {t("models.recipeModels")}
            </Text>
            <Table fz="sm" verticalSpacing="xs">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("models.model")}</Table.Th>
                  <Table.Th>{t("models.alias")}</Table.Th>
                  <Table.Th>{t("models.task")}</Table.Th>
                  <Table.Th>{t("models.classes")}</Table.Th>
                  <Table.Th>{t("models.status")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {report.data.models.map((m) => (
                  <Table.Tr key={m.name}>
                    <Table.Td ff="monospace">{m.name}</Table.Td>
                    <Table.Td ff="monospace" fz="xs">
                      {m.alias ?? m.file}
                    </Table.Td>
                    <Table.Td>{m.task}</Table.Td>
                    <Table.Td ff="monospace" fz="xs">
                      {m.info
                        ? Object.entries(m.info.names)
                            .map(([i, n]) => `${i} ${n}`)
                            .join(", ")
                        : "—"}
                    </Table.Td>
                    <Table.Td>
                      {m.off ? (
                        <Badge color="gray" variant="light">
                          {t("models.slotOff")}
                        </Badge>
                      ) : (
                        <StatusBadge status={m.status} />
                      )}
                      {m.problem && (
                        <Text fz="xs" c="dimmed">
                          {m.problem}
                        </Text>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Card>
          <Card withBorder>
            <Text fw={600} mb="xs">
              {t("models.recipeClasses")}
            </Text>
            <Table fz="sm" verticalSpacing="xs" striped>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("models.step")}</Table.Th>
                  <Table.Th>{t("models.field")}</Table.Th>
                  <Table.Th>{t("models.model")}</Table.Th>
                  <Table.Th>{t("models.key")}</Table.Th>
                  <Table.Th>{t("models.meaning")}</Table.Th>
                  <Table.Th>{t("models.status")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {report.data.classes.map((c, i) => (
                  <Table.Tr key={`${c.step}-${c.field}-${String(c.key)}-${i}`}>
                    <Table.Td ff="monospace">{c.step}</Table.Td>
                    <Table.Td ff="monospace" fz="xs">
                      {c.field}
                    </Table.Td>
                    <Table.Td ff="monospace">{c.model ?? "—"}</Table.Td>
                    <Table.Td ff="monospace">{String(c.key)}</Table.Td>
                    <Table.Td ff="monospace">{c.label ?? "—"}</Table.Td>
                    <Table.Td>
                      <StatusBadge status={c.status} />
                      {c.message && c.status === "unknown_class" && (
                        <Text fz="xs" c="red">
                          {c.message}
                        </Text>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Card>
        </>
      )}
    </Stack>
  );
}

export function ModelsPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  // the AGC machine (branch agc) has part files of its own: only the list of models fits it
  const agc = !!useStatus().data?.agc;
  const tab = agc ? "registered" : (params.get("tab") ?? "status");
  const [part, setPart] = useState<string | null>(params.get("part")); // ?part=: opened from a part's check
  const setTab = (v: string | null) => setParams({ tab: v ?? "status" }, { replace: true });
  return (
    <Stack>
      <Title order={2}>{t("nav.models")}</Title>
      {tab !== "publish" && !agc && <ModelUpdateBar />}
      {agc && (
        <Text size="sm" c="dimmed">
          {t("agc.modelsHelp")} {/* `aikensa` alone is not on the PATH */}
          <Code>{"backend\\.venv\\Scripts\\python.exe -m aikensa models add <file.pt> --alias AGCJ59JRH/tape_left@current"}</Code>
        </Text>
      )}
      <Tabs value={tab} onChange={setTab} keepMounted={false}>
        <Tabs.List mb="md">
          {!agc && <Tabs.Tab value="status">{t("models.statusTab")}</Tabs.Tab>}
          <Tabs.Tab value="registered">{t("models.registered")}</Tabs.Tab>
          {!agc && (
            <>
              <Tabs.Tab value="part">{t("models.byPart")}</Tabs.Tab>
              <Tabs.Tab value="import">{t("models.importTab")}</Tabs.Tab>
              <Tabs.Tab value="publish">{t("modelUpdates.publishTab")}</Tabs.Tab>
            </>
          )}
        </Tabs.List>
        <Tabs.Panel value="status">
          <PartStatusTable
            onOpen={(id) => {
              setPart(id);
              setTab("part");
            }}
          />
        </Tabs.Panel>
        <Tabs.Panel value="registered">
          <RegisteredModels />
        </Tabs.Panel>
        <Tabs.Panel value="part">
          <PartCheck part={part} setPart={setPart} />
        </Tabs.Panel>
        <Tabs.Panel value="import">
          <ModelImportPanel initialPart={params.get("part")} initialSlot={params.get("slot")} />
        </Tabs.Panel>
        <Tabs.Panel value="publish">
          <ModelPublishPanel />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}
