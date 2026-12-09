import { ActionIcon, Button, Card, Grid, Group, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { IconChevronLeft, IconChevronRight } from "@tabler/icons-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { EventList } from "@/components/EventList";
import { IoBits } from "@/components/IoBits";
import { LivePreview } from "@/components/LivePreview";
import {
  CurrentPartBar,
  HealthRow,
  HourlyChart,
  KpiRow,
  PartsTable,
  ReasonsCard,
  useRefreshOnResult,
} from "@/components/ProductionMetrics";
import { StateBadge } from "@/components/StateBadge";
import { useProduction, useProductionSummary } from "@/hooks/useProduction";
import { useStatus } from "@/hooks/useStatus";

/** Local YYYY-MM-DD (not UTC: the results are stored by local day). */
function isoDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function shiftDay(day: string, n: number): string {
  const [y = 2000, m = 1, d = 1] = day.split("-").map(Number);
  return isoDay(new Date(y, m - 1, d + n));
}

export function DashboardPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language.startsWith("en") ? "en" : "ja";
  const { data: status } = useStatus();
  const { data: prod } = useProduction();
  const today = isoDay(new Date());
  const [day, setDay] = useState<string>(today);
  const isToday = day === today;
  const { data: sum, error } = useProductionSummary(isToday ? undefined : day);
  useRefreshOnResult();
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

      <Group justify="space-between">
        <Title order={4}>{isToday ? t("metrics.today", { day }) : t("metrics.ofDay", { day })}</Title>
        <Group gap="xs">
          <ActionIcon variant="default" size="lg" aria-label={t("metrics.prevDay")} onClick={() => setDay(shiftDay(day, -1))}>
            <IconChevronLeft size={18} />
          </ActionIcon>
          <Button variant="default" disabled={isToday} onClick={() => setDay(today)}>
            {t("metrics.backToday")}
          </Button>
          <ActionIcon
            variant="default"
            size="lg"
            aria-label={t("metrics.nextDay")}
            disabled={isToday}
            onClick={() => setDay(shiftDay(day, 1))}
          >
            <IconChevronRight size={18} />
          </ActionIcon>
        </Group>
      </Group>
      {error && (
        <Text c="red" size="sm">
          {error instanceof Error ? error.message : String(error)}
        </Text>
      )}
      {sum && (
        <>
          {isToday && <CurrentPartBar prod={prod} sum={sum} lang={lang} />}
          <KpiRow sum={sum} />
          <Grid gutter="sm">
            <Grid.Col span={{ base: 12, md: 7 }}>
              <HourlyChart sum={sum} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 5 }}>
              <ReasonsCard sum={sum} lang={lang} />
            </Grid.Col>
          </Grid>
          <PartsTable sum={sum} lang={lang} />
          {isToday && <HealthRow sum={sum} prod={prod} status={status} />}
        </>
      )}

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
