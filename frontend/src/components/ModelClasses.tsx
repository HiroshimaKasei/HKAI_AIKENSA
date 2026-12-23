// Every class of the new model and what it counts as here: its own name, a name the parts ask for, or 使わない (its
// detections are left out). For a model whose classes differ from the part's: no training needed. What is linked is a
// copy of the model with these names; the weights are the same.
import { Alert, Badge, Button, Group, Select, Stack, Table, Text } from "@mantine/core";
import { useTranslation } from "react-i18next";
import type { AssignOut } from "@/api/client";

export type ClassEdits = Record<string, string | null>;
const OFF = "\u0000off"; // (no class can be called this)

const nameNow = (c: AssignOut["model_classes"][number], edits: ClassEdits): string | null => {
  const v = edits[String(c.id)];
  return v === undefined ? c.name : v;
};

/** Names two classes would have after the changes: not possible. */
export function doubleNames(check: AssignOut, edits: ClassEdits): string[] {
  const names = check.model_classes.flatMap((c) => nameNow(c, edits) ?? []);
  return [...new Set(names.filter((n, i) => names.indexOf(n) !== i))];
}

/** ``check``: the check of the model as it is (without the changes). */
export function ModelClasses({
  check,
  edits,
  onChange,
}: {
  check: AssignOut;
  edits: ClassEdits;
  onChange: (edits: ClassEdits) => void;
}) {
  const { t } = useTranslation();
  if (!check.model_classes.length || !["detect", "classify"].includes(check.task_found ?? "")) return null;
  const own = check.model_classes.flatMap((c) => [c.trained, ...(c.name ? [c.name] : [])]);
  const before = (check.comparison ?? []).flatMap((r) => (r.old_id == null ? [] : [r.old_name ?? r.name]));
  const names = [...new Set([...check.asked, ...before, ...own])];
  const twice = doubleNames(check, edits);
  const set = (id: number, was: string | null, v: string | null) => {
    const next = { ...edits };
    if (v === was) delete next[String(id)];
    else next[String(id)] = v;
    onChange(next);
  };
  return (
    <Stack gap={6} data-testid="model-classes">
      <Group gap="xs" justify="space-between">
        <Text fz="sm" fw={600}>
          {t("models.useAs.title")}
        </Text>
        {Object.keys(edits).length > 0 && (
          <Button size="compact-xs" variant="default" onClick={() => onChange({})}>
            {t("models.useAs.reset")}
          </Button>
        )}
      </Group>
      <Text fz="xs" c="dimmed">
        {t("models.useAs.help")}
      </Text>
      <Table fz="sm" withTableBorder withColumnBorders>
        <Table.Thead>
          <Table.Tr>
            <Table.Th w={60}>ID</Table.Th>
            <Table.Th>{t("models.useAs.trained")}</Table.Th>
            <Table.Th>{t("models.useAs.as")}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {check.model_classes.map((c) => {
            const now = nameNow(c, edits);
            return (
              <Table.Tr key={c.id}>
                <Table.Td ff="monospace">{c.id}</Table.Td>
                <Table.Td ff="monospace">{c.trained}</Table.Td>
                <Table.Td>
                  <Group gap="xs" wrap="nowrap">
                    <Select
                      size="xs"
                      style={{ flex: 1 }}
                      aria-label={`${t("models.useAs.as")} ${c.id}`}
                      allowDeselect={false}
                      value={now ?? OFF}
                      onChange={(v) => v !== null && set(c.id, c.name, v === OFF ? null : v)}
                      error={now !== null && twice.includes(now)}
                      data={[
                        ...names.map((n) => ({ value: n, label: n })),
                        ...(check.task_found === "detect" ? [{ value: OFF, label: t("models.useAs.off") }] : []),
                      ]}
                    />
                    {now === null ? (
                      <Badge size="sm" color="gray">
                        {t("models.useAs.off")}
                      </Badge>
                    ) : (
                      now !== c.trained && (
                        <Badge size="sm" color="blue" variant="light">
                          {t("models.useAs.changed")}
                        </Badge>
                      )
                    )}
                  </Group>
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
      {twice.length > 0 && (
        <Alert color="red" p="xs">
          {t("models.useAs.twice", { names: twice.join(", ") })}
        </Alert>
      )}
    </Stack>
  );
}
