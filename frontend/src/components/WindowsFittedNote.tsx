// After the shared 日常点検 crop changed: the positions' windows that were pushed in / shrunk to fit it.
import { Alert, Text } from "@mantine/core";
import { IconInfoCircle } from "@tabler/icons-react";
import { useTranslation } from "react-i18next";

import type { PartGeometry } from "@/api/client";

type Fitted = PartGeometry["windows_fitted"];

const r4 = (r: readonly number[]) => `[${r.join(", ")}]`;

export function WindowsFittedNote({ items, onClose }: { items: Fitted | null | undefined; onClose: () => void }) {
  const { t } = useTranslation();
  if (!items?.length) return null;
  return (
    <Alert color="yellow" variant="light" icon={<IconInfoCircle size={18} />} withCloseButton onClose={onClose}>
      <Text size="sm" fw={600}>
        {t("daily.windowsFitted")}
      </Text>
      {items.map((w) => (
        <Text key={`${w.recipe_id}/${w.step}`} size="sm" ff="monospace">
          {w.recipe_id} · {w.step}: {r4(w.before)} → {r4(w.after)}
        </Text>
      ))}
      <Text size="xs" c="dimmed" mt={4}>
        {t("daily.windowsFittedHint")}
      </Text>
    </Alert>
  );
}
