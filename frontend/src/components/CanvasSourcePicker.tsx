// 設定 → 検査領域: which merged canvas the crop editors show. Live = the cameras now; a saved merged canvas
// (キャリブレーション → 合成画像を保存) lets an engineer set crops without parts or running cameras.
import { Card, Group, Select, Text } from "@mantine/core";
import { IconPhoto } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";

import { api } from "@/api/client";

export function CanvasSourcePicker({
  value,
  onChange,
  profile,
}: {
  /** Only the saved pictures of this camera set. */
  profile?: string;
  value: string | null;
  onChange: (sample: string | null) => void;
}) {
  const { t } = useTranslation();
  const samples = useQuery({
    queryKey: ["merge-samples"],
    queryFn: async () => {
      const st = await api.calibration();
      const out: { profile: string; name: string; saved_at: string }[] = [];
      for (const p of st.profiles) {
        try {
          for (const s of await api.mergeSamples(p.name))
            out.push({ profile: p.name, ...s });
        } catch {
          /* profile without saved images */
        }
      }
      return out.sort((a, b) => b.saved_at.localeCompare(a.saved_at));
    },
  });
  const list = (samples.data ?? []).filter((s) => !profile || s.profile === profile);
  const many = new Set(list.map((s) => s.profile)).size > 1;
  // a deleted image falls back to the live cameras
  useEffect(() => {
    if (value && samples.data && !list.some((s) => s.name === value))
      onChange(null);
  }, [value, samples.data]);

  return (
    <Card withBorder padding="sm">
      <Group align="end" wrap="wrap" gap="md">
        <Select
          label={t("settings.sourceLabel")}
          leftSection={<IconPhoto size={16} />}
          w={420}
          value={value ?? ""}
          onChange={(v) => onChange(v || null)}
          allowDeselect={false}
          data={[
            { value: "", label: t("settings.sourceLive") },
            ...list.map((s) => ({
              value: s.name,
              label: `${t("settings.sourceSaved")} ${new Date(s.saved_at).toLocaleString()}${many ? ` (${s.profile})` : ""}`,
            })),
          ]}
        />
        <Text size="sm" c="dimmed" maw={640}>
          {list.length === 0
            ? t("settings.sourceNone")
            : t("settings.sourceHelp")}
        </Text>
      </Group>
    </Card>
  );
}
