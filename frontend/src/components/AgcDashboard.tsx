// ダッシュボード on an AGC machine (branch agc): the part, lot and serial the PLC gave, and the state of the PLC, the
// cameras and MySQL. The day's numbers are the same cards as on the 2-camera line (they count tray positions).
import { Badge, Card, Group, Text } from "@mantine/core";
import { IconCamera, IconCheck, IconDatabase, IconPlayerPause, IconPlayerPlay, IconPlugConnected } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api, type ProductionSummary, type Status } from "@/api/client";
import { fmtAgo, Health } from "@/components/ProductionMetrics";
import { useProduction } from "@/hooks/useProduction";
import { localText, type Lang } from "@/i18n";

const useAgcStatus = () => useQuery({ queryKey: ["agcStatus"], queryFn: api.agcStatus, refetchInterval: 2000 });

export function AgcPartBar({ sum, lang }: { sum: ProductionSummary; lang: Lang }) {
  const { t } = useTranslation();
  const st = useAgcStatus().data;
  const { data: prod } = useProduction();
  const lot = st?.counters?.lot_counts;
  const cell = (label: string, value: React.ReactNode) => (
    <div>
      <Text size="xs" c="dimmed">
        {label}
      </Text>
      <Text component="div">{value}</Text>
    </div>
  );
  return (
    <Card withBorder padding="sm">
      <Group justify="space-between" wrap="wrap" gap="lg">
        <Group gap="sm" wrap="nowrap">
          {sum.running ? <IconPlayerPlay size={28} color="var(--mantine-color-green-6)" /> : <IconPlayerPause size={28} color="var(--mantine-color-gray-6)" />}
          <div>
            <Text size="xs" c="dimmed">
              {t("metrics.currentPart")}
            </Text>
            <Text fz={22} fw={700} lh={1.2}>
              {st?.part ? localText(st.part.name, lang) : t("agc.noPart")}
            </Text>
          </div>
        </Group>
        {cell(
          t("metrics.state"),
          <Badge size="lg" color={sum.running ? "green" : "gray"} variant="light">
            {t(sum.running ? "metrics.running" : "metrics.stopped")} · {t("metrics.lastInspection")} {fmtAgo(sum.since_last_s, t)}
          </Badge>,
        )}
        {cell(t("agc.resInspector"), prod?.operator.inspector_id ?? "—")}
        {cell(`${t("agc.lot")} / ${t("agc.serial")}`, <Text ff="monospace">{st ? `${st.lot} / ${st.serial}` : "—"}</Text>)}
        {cell(
          t("agc.lotCounts"),
          <>
            <Text span c="green" fw={700}>
              OK {lot?.ok ?? 0}
            </Text>
            {" · "}
            <Text span c="red" fw={700}>
              NG {lot?.ng ?? 0}
            </Text>
          </>,
        )}
      </Group>
    </Card>
  );
}

export function AgcHealthRow({ sum, status }: { sum: ProductionSummary; status: Status }) {
  const { t } = useTranslation();
  const st = useAgcStatus().data;
  const cams = status.cameras.filter((c) => c.state === "running").length;
  const plc = !!status.agc?.plc_connected;
  return (
    <Card withBorder padding="sm">
      <Group gap="xl" wrap="wrap">
        <Health ok={plc} icon={<IconPlugConnected size={18} />}>
          {t(plc ? "metrics.plcOk" : "metrics.plcNg")}
        </Health>
        <Health ok={cams === status.cameras.length} icon={<IconCamera size={18} />}>
          {t("metrics.cameras", { n: cams, of: status.cameras.length })}
        </Health>
        {st && st.mysql.state !== "disabled" && (
          <Health ok={st.mysql.state === "ok"} icon={<IconDatabase size={18} />}>
            {t("metrics.mysql", { n: st.mysql.pending })}
          </Health>
        )}
        <Health ok={null} icon={<IconCheck size={18} />}>
          {t("metrics.idleRule", { min: String(Math.round(sum.idle_gap_min)) })}
        </Health>
      </Group>
    </Card>
  );
}
