// Where a part's crop / window / scale is saved: the part file (every station; 2026-12-10) or, for the 日常点検,
// this PC. Plus: undo of the part file's last change, and values left on this PC from before (move them into the
// part file, or drop them).
import { Alert, Badge, Button, Group, Text } from "@mantine/core";
import { IconArrowBackUp, IconFileImport, IconTrash } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { api } from "@/api/client";

/** Every cached view of a part that a part-file change can move. */
export function usePartRefresh() {
  const qc = useQueryClient();
  return () => {
    for (const key of [
      "part-geometry",
      "part-regions",
      "window-checks",
      "part-pitch",
      "part-inference",
      "daily-check",
      "setup",
      "part-status",
    ]) {
      void qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

/** 「品番ファイル · RH, LH 共通」 / 「この PC」 */
export function SaveTargetBadge({
  storage,
  appliesTo,
  local = false,
}: {
  storage: "part_file" | "pc";
  appliesTo?: string[];
  local?: boolean;
}) {
  const { t } = useTranslation();
  if (storage === "pc") {
    return (
      <Badge variant="light" color={local ? "blue" : "gray"}>
        {local ? t("settings.areaLocal") : t("settings.areaFile")}
      </Badge>
    );
  }
  const named = (appliesTo ?? []).filter(Boolean);
  return (
    <Group gap={6} wrap="nowrap">
      <Badge variant="light" color="teal">
        {t("partFile.badge")}
      </Badge>
      {named.length > 0 && (
        <Text size="xs" c="dimmed">
          {named.length > 1
            ? t("partFile.appliesAll", { list: named.join(", ") })
            : t("partFile.appliesOne", { v: named[0] })}
        </Text>
      )}
      {local && (
        <Badge variant="light" color="orange">
          {t("partFile.leftoverBadge")}
        </Badge>
      )}
    </Group>
  );
}

/** 元に戻す: the part file's last change (whatever it was: crop, window, nominal, AI setting). */
export function PartFileUndo({ recipeId, backups, disabled }: { recipeId: string; backups: number; disabled?: boolean }) {
  const { t } = useTranslation();
  const refresh = usePartRefresh();
  const undo = useMutation({ mutationFn: () => api.undoPartNominal(recipeId), onSuccess: refresh });
  return (
    <>
      <Button
        variant="default"
        leftSection={<IconArrowBackUp size={16} />}
        disabled={!backups || disabled}
        loading={undo.isPending}
        onClick={() => undo.mutate()}
      >
        {t("partFile.undo", { n: backups })}
      </Button>
      {undo.error && <Text c="red" size="xs">{undo.error.message}</Text>}
    </>
  );
}

/** Crop / scale / window values still on this PC for a part: move them into the part file, or drop them. */
export function LeftoverAlert({ recipeId, show }: { recipeId: string; show: boolean }) {
  const { t } = useTranslation();
  const refresh = usePartRefresh();
  const act = useMutation({
    mutationFn: (action: "adopt" | "discard") => api.partLocalSettings(recipeId, action),
    onSuccess: refresh,
  });
  if (!show) return null;
  return (
    <Alert color="orange" variant="light" title={t("partFile.leftoverTitle")}>
      <Text size="sm">{t("partFile.leftoverText")}</Text>
      <Group gap="xs" mt="xs">
        <Button
          size="xs"
          leftSection={<IconFileImport size={16} />}
          loading={act.isPending && act.variables === "adopt"}
          onClick={() => act.mutate("adopt")}
        >
          {t("partFile.adopt")}
        </Button>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconTrash size={16} />}
          loading={act.isPending && act.variables === "discard"}
          onClick={() => act.mutate("discard")}
        >
          {t("partFile.discard")}
        </Button>
      </Group>
      {act.error && (
        <Text c="red" size="sm" mt="xs">
          {act.error.message}
        </Text>
      )}
    </Alert>
  );
}
