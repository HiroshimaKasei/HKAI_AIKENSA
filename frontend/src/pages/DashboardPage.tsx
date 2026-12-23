// ダッシュボード: the day's production numbers on one screen (no camera views: the 検査 page shows the part live).
// At the station window size (1920 x 1080) everything fits without scrolling; the parts table and the event list
// scroll inside their cards.
import { ActionIcon, Box, Button, Card, Group, Stack, Text, Title } from "@mantine/core";
import { IconChevronLeft, IconChevronRight } from "@tabler/icons-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { uiLang } from "@/i18n";
import { AgcHealthRow, AgcPartBar } from "@/components/AgcDashboard";
import { EventList } from "@/components/EventList";
import { FitScreen, useFitScreen } from "@/components/FitScreen";
import { IoBits } from "@/components/IoBits";
import {
  CurrentPartBar,
  HealthRow,
  HourlyChart,
  KpiRow,
  PartsTable,
  ReasonsCard,
  useRefreshOnResult,
} from "@/components/ProductionMetrics";
import { ModelUpdateNotice } from "@/components/ModelUpdateParts";
import { PartUpdateNotice } from "@/components/PartAssetsPanel";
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
  const lang = uiLang(i18n.language);
  const fit = useFitScreen();
  const { data: status } = useStatus();
  const { data: prod } = useProduction();
  const today = isoDay(new Date());
  const [day, setDay] = useState<string>(today);
  const isToday = day === today;
  const { data: sum, error } = useProductionSummary(isToday ? undefined : day);
  useRefreshOnResult();
  if (!status) return null;

  return (
    <FitScreen fit={fit}>
      <Group justify="space-between" wrap="nowrap">
        <Group gap="lg" wrap="nowrap" align="baseline">
          <Title order={2}>{t("nav.dashboard")}</Title>
          <Title order={4}>{isToday ? t("metrics.today", { day }) : t("metrics.ofDay", { day })}</Title>
        </Group>
        <Group gap="lg" wrap="nowrap">
          <Group gap="xs" wrap="nowrap">
            <ActionIcon
              variant="default"
              size="lg"
              aria-label={t("metrics.prevDay")}
              onClick={() => setDay(shiftDay(day, -1))}
            >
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
          {/* the AGC line (branch agc) has no inspect button, no 日常点検 and no SiO inputs of its own */}
          {!status.agc && (
            <Group gap="xs" wrap="nowrap">
              <Text c="dimmed">{t("dashboard.triggers")}</Text>
              <Text fw={700} size="xl">
                {status.trigger_count}
              </Text>
            </Group>
          )}
        </Group>
      </Group>
      {error && (
        <Text c="red" size="sm">
          {error instanceof Error ? error.message : String(error)}
        </Text>
      )}
      {/* released models and part settings: of the 2-camera line only */}
      {!status.agc && <ModelUpdateNotice />}
      {!status.agc && <PartUpdateNotice />}
      {sum && isToday && (status.agc ? <AgcPartBar sum={sum} lang={lang} /> : <CurrentPartBar prod={prod} sum={sum} lang={lang} />)}
      {sum && <KpiRow sum={sum} />}

      {/* the free height: chart + parts (left), NG reasons + I/O + events (right) */}
      <Box
        style={{
          flex: fit ? 1 : undefined,
          minHeight: fit ? 0 : undefined,
          display: "grid",
          gridTemplateColumns: fit ? "minmax(0, 7fr) minmax(0, 5fr)" : "minmax(0, 1fr)",
          gridTemplateRows: fit ? "minmax(0, 1fr)" : undefined,
          gap: "var(--mantine-spacing-sm)",
        }}
      >
        <Stack gap="sm" mih={0}>
          {sum && <HourlyChart sum={sum} />}
          {sum && <PartsTable sum={sum} lang={lang} fill={fit} />}
        </Stack>
        <Stack gap="sm" mih={0}>
          {sum && <ReasonsCard sum={sum} lang={lang} />}
          {!status.agc && (
            <Card withBorder padding="sm">
              <Group justify="space-between" mb="xs">
                <Text fw={600}>{t("dashboard.io")}</Text>
                {status.io && <StateBadge state={status.io.connected ? "connected" : "disconnected"} />}
              </Group>
              {status.io && <IoBits bits={status.io.inputs} prefix="IN" highlight={status.io.trigger_bit} />}
            </Card>
          )}
          <Card
            withBorder
            padding="sm"
            style={fit ? { flex: 1, minHeight: 120, display: "flex", flexDirection: "column" } : undefined}
          >
            <Text fw={600} mb="xs">
              {t("dashboard.recentEvents")}
            </Text>
            <EventList height={180} fill={fit} plain />
          </Card>
        </Stack>
      </Box>

      {sum && isToday && (status.agc ? <AgcHealthRow sum={sum} status={status} /> : <HealthRow sum={sum} prod={prod} status={status} />)}
    </FitScreen>
  );
}
