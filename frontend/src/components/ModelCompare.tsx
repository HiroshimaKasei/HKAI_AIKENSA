// The model linked now and the new one side by side, before linking: file, training date, image size and every
// class with its id and name in both. Classes go by name, so another id order is fine; a name that is missing
// or written differently is not.
import { Alert, Badge, Stack, Table, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api, type AssignOut, type ModelDetail } from "@/api/client";

const COLOR = { same: "green", moved: "blue", spelling: "red", added: "gray", missing: "yellow" } as const;

type Row = NonNullable<AssignOut["comparison"]>[number];

/** Worst first: what the parts with this model need, then what only differs. */
function verdict(rows: Row[], byName: boolean): { color: string; key: string } {
  if (rows.some((r) => r.used && (r.status === "missing" || r.status === "spelling"))) return { color: "red", key: "lost" };
  if (rows.every((r) => r.status === "same")) return { color: "green", key: "same" };
  const moved = rows.some((r) => r.status === "moved");
  if (moved && !byName) return { color: "yellow", key: "movedIds" };
  if (rows.some((r) => r.status !== "same" && r.status !== "moved")) return { color: "yellow", key: "differ" };
  return { color: "green", key: "moved" };
}

export function ModelCompare({ check }: { check: AssignOut }) {
  const { t } = useTranslation();
  const all = useQuery({ queryKey: ["checkpoints"], queryFn: api.allCheckpoints });
  const rows = check.comparison;
  if (check.current_sha256 === check.new_sha256 && rows?.every((r) => r.status === "same")) return null;
  if (!rows?.length) {
    return check.current_sha256 ? null : (
      <Text fz="sm" c="dimmed">
        {t("models.compare.first")}
      </Text>
    );
  }
  const old = all.data?.find((m) => m.sha256 === check.current_sha256);
  const now = all.data?.find((m) => m.sha256 === check.new_sha256);
  const byName = check.by_name;
  const v = verdict(rows, byName);
  const size = (m?: ModelDetail) => (Array.isArray(m?.info?.imgsz) ? m.info.imgsz.join(" × ") : (m?.info?.imgsz ?? "—"));
  const facts: [string, (m?: ModelDetail) => string | number][] = [
    [t("models.file"), (m) => m?.file.split("/").pop() ?? "—"],
    [t("models.trainedAt"), (m) => m?.info?.trained_at?.slice(0, 10) ?? "—"],
    [t("models.imgsz"), size],
  ];
  return (
    <Stack gap={6} data-testid="model-compare">
      <Text fz="sm" fw={600}>
        {t("models.compare.title")}
      </Text>
      <Table fz="sm" withTableBorder withColumnBorders>
        <Table.Thead>
          <Table.Tr>
            <Table.Th />
            <Table.Th>{t("models.compare.old")}</Table.Th>
            <Table.Th>{t("models.compare.new")}</Table.Th>
            <Table.Th>{t("models.compare.result")}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {facts.map(([label, of]) => (
            <Table.Tr key={label}>
              <Table.Td c="dimmed">{label}</Table.Td>
              <Table.Td fz="xs" style={{ overflowWrap: "anywhere" }}>
                {of(old)}
              </Table.Td>
              <Table.Td fz="xs" style={{ overflowWrap: "anywhere" }}>
                {of(now)}
              </Table.Td>
              <Table.Td />
            </Table.Tr>
          ))}
          {rows.map((r) => (
            <Table.Tr key={`${r.old_id}-${r.new_id}`}>
              <Table.Td>{r.used && <Badge size="sm">{t("models.compare.used")}</Badge>}</Table.Td>
              <Table.Td ff="monospace">{r.old_id == null ? "—" : `${r.old_id}  ${r.old_name ?? r.name}`}</Table.Td>
              <Table.Td ff="monospace">{r.new_id == null ? "—" : `${r.new_id}  ${r.name}`}</Table.Td>
              <Table.Td>
                <Badge
                  size="sm"
                  variant="light"
                  color={r.status === "missing" && r.used ? "red" : r.status === "moved" && !byName ? "yellow" : COLOR[r.status]}
                >
                  {t(`models.compare.${r.status}`)}
                </Badge>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <Alert color={v.color} p="xs">
        {t(`models.compare.sum.${v.key}`)}
      </Alert>
      {Object.entries(check.unseen).map(([name, parts]) => (
        <Alert key={name} color="yellow" p="xs">
          {t("models.compare.unseen", { name, parts: parts.join(", ") })}
        </Alert>
      ))}
    </Stack>
  );
}
