import { Code, Group, ScrollArea, Stack, Text } from "@mantine/core";
import { useTranslation } from "react-i18next";
import { useEvents } from "@/hooks/useEvents";

export function EventList({ filter, height = 300 }: { filter?: (type: string) => boolean; height?: number }) {
  const { t } = useTranslation();
  const { events } = useEvents();
  const shown = (filter ? events.filter((e) => filter(e.type)) : events).slice(0, 100);

  return (
    <ScrollArea h={height}>
      {shown.length === 0 ? (
        <Text c="dimmed" size="sm">
          {t("dashboard.noEvents")}
        </Text>
      ) : (
        <Stack gap={4}>
          {shown.map((e, i) => (
            <Group key={`${e.ts}-${i}`} gap="xs" wrap="nowrap" align="flex-start">
              <Text size="xs" c="dimmed" ff="monospace" style={{ whiteSpace: "nowrap" }}>
                {new Date(e.ts * 1000).toLocaleTimeString()}
              </Text>
              <Text size="xs" fw={600} style={{ whiteSpace: "nowrap" }}>
                {e.type}
              </Text>
              <Code style={{ fontSize: 11, whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
                {JSON.stringify(e.data)}
              </Code>
            </Group>
          ))}
        </Stack>
      )}
    </ScrollArea>
  );
}
