import { Card, Group, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { useTranslation } from "react-i18next";
import { EventList } from "@/components/EventList";
import { IoBits } from "@/components/IoBits";
import { LivePreview } from "@/components/LivePreview";
import { StateBadge } from "@/components/StateBadge";
import { useStatus } from "@/hooks/useStatus";

export function DashboardPage() {
  const { t } = useTranslation();
  const { data: status } = useStatus();
  if (!status) return null;

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>{t("nav.dashboard")}</Title>
        <Group>
          <Text c="dimmed">{t("dashboard.triggers")}</Text>
          <Text fw={700} size="xl">
            {status.trigger_count}
          </Text>
        </Group>
      </Group>

      <SimpleGrid cols={Math.min(status.cameras.length, 2) || 1} spacing="sm">
        {status.cameras.map((c) => (
          <Card key={c.camera_id} withBorder padding="sm">
            <Group justify="space-between" mb="xs">
              <Text fw={600}>{c.camera_id}</Text>
              <Group gap="xs">
                <Text size="sm" c="dimmed">
                  {c.width && c.height ? `${c.width}×${c.height}` : ""} · {t("camera.captureFps", { fps: c.fps.toFixed(1) })}{" "}
                  {t("camera.fpsLimit", { max: c.max_fps })}
                </Text>
                <StateBadge state={c.state} />
              </Group>
            </Group>
            <LivePreview cameraId={c.camera_id} height="min(40vh, 420px)" maxWidth={960} fps={8} />
            {c.last_error && (
              <Text size="xs" c="red" mt={4}>
                {c.last_error}
              </Text>
            )}
          </Card>
        ))}
      </SimpleGrid>

      <SimpleGrid cols={{ base: 1, md: 2 }}>
        <Card withBorder>
          <Group justify="space-between" mb="sm">
            <Text fw={600}>{t("dashboard.io")}</Text>
            {status.io && (
              <StateBadge state={status.io.connected ? "connected" : "disconnected"} />
            )}
          </Group>
          {status.io && <IoBits bits={status.io.inputs} prefix="IN" highlight={status.io.trigger_bit} />}
        </Card>
        <Card withBorder>
          <Text fw={600} mb="sm">
            {t("dashboard.recentEvents")}
          </Text>
          <EventList height={180} />
        </Card>
      </SimpleGrid>
    </Stack>
  );
}
