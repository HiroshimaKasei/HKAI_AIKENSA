// Models: what each registered checkpoint was trained with (class ID -> name, task, image size), and for a part
// recipe, every class ID / name the recipe uses checked against its models - so a recipe can be edited safely.
import { Alert, Badge, Card, Code, Grid, Group, NavLink, ScrollArea, Select, Stack, Table, Tabs, Text, Title } from "@mantine/core";
import { IconAlertTriangle } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type ModelInfo } from "@/api/client";
import { ModelImportPanel } from "@/components/ModelImportPanel";

const STATUS_COLOR: Record<string, string> = {
  ok: "green",
  unknown_class: "red",
  error: "red",
  model_unavailable: "gray",
  not_registered: "gray",
  no_model: "yellow",
};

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
  const detail = useQuery({
    queryKey: ["model-detail", alias],
    queryFn: () => api.modelDetail(alias ?? ""),
    enabled: alias != null,
  });
  if (list.data && list.data.length === 0) return <Text c="dimmed">{t("models.none")}</Text>;
  return (
    <Grid>
      <Grid.Col span={{ base: 12, md: 4 }}>
        <Card withBorder p={0}>
          <ScrollArea h={620}>
            {list.data?.map((m) => (
              <NavLink
                key={m.alias}
                active={m.alias === alias}
                label={<Text ff="monospace" fz="sm">{m.alias}</Text>}
                description={m.file?.split("/").pop()}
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

function PartCheck() {
  const { t } = useTranslation();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const [part, setPart] = useState<string | null>(null);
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
      <Select
        label={t("models.selectPart")}
        searchable
        maw={420}
        value={part}
        onChange={setPart}
        data={(parts.data ?? []).filter((p) => p.valid).map((p) => ({ value: p.id, label: `${p.id}  (${p.part_number})` }))}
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
                      <StatusBadge status={m.status} />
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
  return (
    <Stack>
      <Title order={2}>{t("nav.models")}</Title>
      <Tabs defaultValue="registered" keepMounted={false}>
        <Tabs.List mb="md">
          <Tabs.Tab value="registered">{t("models.registered")}</Tabs.Tab>
          <Tabs.Tab value="part">{t("models.byPart")}</Tabs.Tab>
          <Tabs.Tab value="import">{t("models.importTab")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="registered">
          <RegisteredModels />
        </Tabs.Panel>
        <Tabs.Panel value="part">
          <PartCheck />
        </Tabs.Panel>
        <Tabs.Panel value="import">
          <ModelImportPanel />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}
