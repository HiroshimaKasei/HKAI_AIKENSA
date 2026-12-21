// 品番選択 on an AGC machine (branch agc): the part is chosen automatically by the PLC (register part_number).
// This page only shows which one and the parts the PLC can choose; nothing here can change it.
import { Alert, Badge, Card, Group, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { IconRobot } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { localText, uiLang } from "@/i18n";

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function AgcPartSelectPage() {
  const { t } = useTranslation();
  const lang = uiLang();
  const q = useQuery({ queryKey: ["agcStatus"], queryFn: api.agcStatus, refetchInterval: 1000 });
  const s = q.data;
  if (!s) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;
  const plcCode = s.plc?.part_number ?? 0;

  return (
    <Stack>
      <Group gap="md" align="baseline">
        <Title order={2}>{t("nav.parts")}</Title>
        <Text c="dimmed" size="sm">
          {t("agc.selHelp")}
        </Text>
      </Group>
      {s.parts.length === 0 && <Alert color="orange">{t("agc.noParts")}</Alert>}

      <Card withBorder>
        <Group justify="space-between">
          <Stack gap={2}>
            <Text size="sm" c="dimmed">
              {t("agc.selPlc", { code: plcCode })}
            </Text>
            <Title order={3}>{s.part ? localText(s.part.name, lang) : t("agc.noPart")}</Title>
          </Stack>
          <Badge size="lg" color={s.part ? "green" : "gray"} leftSection={<IconRobot size={14} />}>
            {t("agc.selAuto")}
          </Badge>
        </Group>
      </Card>

      <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
        {s.parts.map((p) => {
          const current = s.part?.id === p.id;
          return (
            <Card
              key={p.id}
              withBorder
              style={current ? { borderColor: "var(--mantine-color-green-6)", borderWidth: 2 } : { opacity: 0.7 }}
            >
              <Stack gap="xs">
                <Group justify="space-between" wrap="nowrap">
                  <Title order={4}>{localText(p.name, lang)}</Title>
                  {current && <Badge color="green">{t("agc.selCurrent")}</Badge>}
                </Group>
                <Text size="sm" c="dimmed">
                  {t("agc.selCode", { code: p.plc_code })}
                </Text>
              </Stack>
            </Card>
          );
        })}
      </SimpleGrid>
    </Stack>
  );
}
