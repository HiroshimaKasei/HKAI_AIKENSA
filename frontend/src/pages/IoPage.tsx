import { Alert, Button, Card, Group, Stack, Text, Title } from "@mantine/core";
import { IconHandFinger, IconPlayerPlay } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { EventList } from "@/components/EventList";
import { IoBits } from "@/components/IoBits";
import { StateBadge } from "@/components/StateBadge";
import { useStatus } from "@/hooks/useStatus";

export function IoPage() {
  const { t } = useTranslation();
  const { data: status } = useStatus();
  const io = status?.io;
  const simulated = io?.driver === "sim";

  const toggle = useMutation({ mutationFn: ({ bit, value }: { bit: number; value: boolean }) => api.setSimInput(bit, value) });
  const press = useMutation({ mutationFn: (bit: number) => api.pulseSimInput(bit, 200) });
  const soft = useMutation({ mutationFn: api.trigger });

  if (!io) return null;
  const named = (name: string, position?: number | null) => (position ? `P${position} ${name}` : name);
  const inNames = Object.fromEntries(io.functions.inputs.map((r) => [r.bit, named(t(`dio.in.${r.function}`), r.position)]));
  const outNames = Object.fromEntries(io.functions.outputs.map((r) => [r.bit, named(t(`dio.out.${r.function}`), r.position)]));
  const legend = (names: Record<number, string>, prefix: string) =>
    Object.keys(names).length > 0 && (
      <Text size="sm" c="dimmed" mt={6}>
        {Object.entries(names)
          .map(([bit, name]) => `${prefix}${bit}: ${name}`)
          .join(" · ")}
      </Text>
    );

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>{t("nav.io")}</Title>
        <Group>
          <Text c="dimmed">{io.driver}</Text>
          <StateBadge state={io.connected ? "connected" : "disconnected"} />
        </Group>
      </Group>

      {io.last_error && <Alert color="red">{io.last_error}</Alert>}

      <Card withBorder>
        <Stack>
          {simulated && (
            <Text size="sm" c="dimmed">
              {t("io.simulated")}
            </Text>
          )}
          <div>
            <Text fw={600} mb={6}>
              {t("io.inputs")}
            </Text>
            <IoBits
              bits={io.inputs}
              prefix="IN"
              highlight={io.trigger_bit}
              names={inNames}
              onToggle={simulated ? (bit, value) => toggle.mutate({ bit, value }) : undefined}
            />
            {legend(inNames, "IN")}
          </div>
          <div>
            <Text fw={600} mb={6}>
              {t("io.outputs")}
            </Text>
            <IoBits bits={io.outputs} prefix="OUT" names={outNames} />
            {legend(outNames, "OUT")}
          </div>
          <Group>
            {simulated && io.trigger_bit != null && (
              <Button
                size="lg"
                leftSection={<IconHandFinger size={20} />}
                onClick={() => press.mutate(io.trigger_bit!)}
              >
                {t("io.pressButton")}
              </Button>
            )}
            <Button size="lg" variant="default" leftSection={<IconPlayerPlay size={20} />} onClick={() => soft.mutate()}>
              {t("io.softTrigger")}
            </Button>
          </Group>
        </Stack>
      </Card>

      <Card withBorder>
        <Text fw={600} mb="sm">
          {t("io.eventLog")}
        </Text>
        <EventList filter={(type) => type.startsWith("io.") || type.startsWith("dio.") || type === "inspection.trigger"} height={320} />
      </Card>
    </Stack>
  );
}
