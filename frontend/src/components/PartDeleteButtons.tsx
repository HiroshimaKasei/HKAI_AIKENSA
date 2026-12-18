// 品番・レシピ管理: delete a part of this PC (made by mistake) and put a deleted one back. A deleted part goes to
// the part history (data/part_history/<file>/deleted/<time>/); results, models and camera offsets stay.
import { Alert, Badge, Button, Group, Modal, Stack, Table, Text } from "@mantine/core";
import { IconArrowBackUp, IconTrash, IconTrashX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { localText } from "@/i18n";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

function useRefresh() {
  const qc = useQueryClient();
  return () => {
    for (const k of ["parts", "deletedParts", "partUpdates", "production", "transfer-contents"])
      void qc.invalidateQueries({ queryKey: [k] });
  };
}

export function DeletePartButton({
  fileId,
  label,
  onDeleted,
}: {
  fileId: string;
  label: string;
  onDeleted: () => void;
}) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const del = useMutation({
    mutationFn: () => api.deletePart(fileId),
    onSuccess: () => {
      refresh();
      onDeleted();
    },
  });
  return (
    <Stack gap={4}>
      <Button
        variant="light"
        color="red"
        leftSection={<IconTrash size={16} />}
        loading={del.isPending}
        onClick={() => {
          if (window.confirm(t("partDelete.confirm", { label, file: fileId }))) del.mutate();
        }}
      >
        {t("partDelete.button")}
      </Button>
      {del.error && (
        <Text size="xs" c="red" maw={320}>
          {errText(del.error)}
        </Text>
      )}
    </Stack>
  );
}

export function DeletedPartsButton({ onRestored }: { onRestored: (fileId: string) => void }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const [open, setOpen] = useState(false);
  const list = useQuery({ queryKey: ["deletedParts"], queryFn: api.deletedParts });
  const restore = useMutation({
    mutationFn: (v: { file: string; stamp: string }) => api.restorePart(v.file, v.stamp),
    onSuccess: (_, v) => {
      refresh();
      setOpen(false);
      onRestored(v.file);
    },
  });
  const rows = list.data ?? [];
  if (rows.length === 0 && !open) return null;
  return (
    <>
      <Button variant="subtle" color="gray" leftSection={<IconTrashX size={16} />} onClick={() => setOpen(true)}>
        {t("partDelete.deleted", { n: rows.length })}
      </Button>
      <Modal opened={open} onClose={() => setOpen(false)} title={t("partDelete.title")} size="xl">
        <Stack gap="xs">
          <Text size="sm" c="dimmed">
            {t("partDelete.help")}
          </Text>
          {rows.length === 0 && <Text size="sm">{t("partDelete.none")}</Text>}
          {rows.length > 0 && (
            <Table verticalSpacing={6} fz="sm">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("partDelete.part")}</Table.Th>
                  <Table.Th>{t("partDelete.when")}</Table.Th>
                  <Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {rows.map((d) => (
                  <Table.Tr key={`${d.file_id}/${d.stamp}`}>
                    <Table.Td>
                      <Group gap={6}>
                        <Text size="sm">
                          {[d.part_numbers.join(" / "), localText(d.name)].filter(Boolean).join(" · ") || d.file_id}
                        </Text>
                        {d.draft && (
                          <Badge size="sm" variant="light" color="gray" tt="none">
                            {t("newPart.draft")}
                          </Badge>
                        )}
                      </Group>
                      <Text size="xs" c="dimmed" ff="monospace">
                        {d.path}
                      </Text>
                      {d.exists && (
                        <Text size="xs" c="orange">
                          {t("partDelete.exists", { file: d.file_id })}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td fz="xs">{d.deleted_at.slice(0, 16).replace("T", " ")}</Table.Td>
                    <Table.Td>
                      <Button
                        size="compact-sm"
                        leftSection={<IconArrowBackUp size={14} />}
                        disabled={d.exists}
                        loading={restore.isPending && restore.variables?.stamp === d.stamp}
                        onClick={() => restore.mutate({ file: d.file_id, stamp: d.stamp })}
                      >
                        {t("partDelete.restore")}
                      </Button>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
          {restore.error && <Alert color="red">{errText(restore.error)}</Alert>}
        </Stack>
      </Modal>
    </>
  );
}
