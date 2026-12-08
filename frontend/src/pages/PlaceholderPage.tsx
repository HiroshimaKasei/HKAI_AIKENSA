import { Card, Stack, Text, Title } from "@mantine/core";
import { useTranslation } from "react-i18next";

/** Screens on the roadmap (PROPOSAL.md §7) that are not implemented yet. */
export function PlaceholderPage({ titleKey, phase }: { titleKey: string; phase: string }) {
  const { t } = useTranslation();
  return (
    <Stack>
      <Title order={2}>{t(titleKey)}</Title>
      <Card withBorder>
        <Text fw={600}>{t("placeholder.title")}</Text>
        <Text c="dimmed">{t("placeholder.body", { phase })}</Text>
      </Card>
    </Stack>
  );
}
