import { Box, Code, Group, ScrollArea, Stack, Text } from "@mantine/core";
import { useTranslation } from "react-i18next";
import { eventLine } from "@/eventText";
import { useEvents } from "@/hooks/useEvents";
import { partNumber, uiLang, usePartInfo } from "@/partLabel";

/** The latest events; ``fill``: takes the free height of a flex column (scrolls inside) instead of ``height``;
 *  ``plain``: in words, without the events only the program needs (hover = the event itself). */
export function EventList({
  filter,
  height = 300,
  fill = false,
  plain = false,
}: {
  filter?: (type: string) => boolean;
  height?: number;
  fill?: boolean;
  plain?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const info = usePartInfo();
  const part = (id: string) => {
    const p = info(id);
    return p ? partNumber(p) : id;
  };
  const { events } = useEvents();
  const shown = (filter ? events.filter((e) => filter(e.type)) : events)
    .map((e) => ({ e, line: plain ? eventLine(e, t, uiLang(i18n.language), part) : undefined }))
    .filter(({ line }) => line !== null)
    .filter(({ line }, i, all) => !line || line.text !== all[i + 1]?.line?.text) // said twice in a row: once
    .slice(0, 100);

  const list =
    shown.length === 0 ? (
      <Text c="dimmed" size="sm">
        {t("dashboard.noEvents")}
      </Text>
    ) : (
      <Stack gap={4}>
        {shown.map(({ e, line }, i) => (
          <Group key={`${e.ts}-${i}`} gap="xs" wrap="nowrap" align="flex-start">
            <Text size="xs" c="dimmed" ff="monospace" style={{ whiteSpace: "nowrap" }}>
              {new Date(e.ts * 1000).toLocaleTimeString()}
            </Text>
            {line ? (
              <Text
                size="sm"
                c={line.color}
                title={`${e.type} ${JSON.stringify(e.data)}`}
                style={{ overflowWrap: "anywhere" }}
              >
                {line.text}
              </Text>
            ) : (
              <>
                <Text size="xs" fw={600} style={{ whiteSpace: "nowrap" }}>
                  {e.type}
                </Text>
                <Code style={{ fontSize: 14, whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
                  {JSON.stringify(e.data)}
                </Code>
              </>
            )}
          </Group>
        ))}
      </Stack>
    );
  if (fill) return <Box style={{ flex: 1, minHeight: 0, overflowY: "auto" }}>{list}</Box>;
  return <ScrollArea h={height}>{list}</ScrollArea>;
}
