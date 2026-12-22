// Shown instead of a merged-canvas preview that cannot be drawn: what is missing (per camera: lens calibration,
// template homography), which step to do next, and the server's message for debugging.
import { Badge, Box, Button, Code, Group, Stack, Table, Text, ThemeIcon, Title } from "@mantine/core";
import { IconAlertTriangle, IconArrowRight, IconCheck, IconX } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api, type CalibrationStatus } from "@/api/client";
import { setLabel, setOf } from "@/cameraSets";

export type CalibTab = "intrinsics" | "homography";
type Mark = "ok" | "missing" | "stale" | "optional";

const MARK: Record<Mark, { color: string; icon: typeof IconCheck }> = {
  ok: { color: "green", icon: IconCheck },
  missing: { color: "red", icon: IconX },
  stale: { color: "orange", icon: IconAlertTriangle },
  optional: { color: "yellow", icon: IconAlertTriangle },
};

interface Props {
  profile: string;
  message: string;
  status?: CalibrationStatus;
  onGo?: (tab: CalibTab) => void;
  height?: number | string;
  compact?: boolean;
}

export function CalibrationNotReady({ profile, message, status, onGo, height, compact }: Props) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["calibration"], queryFn: api.calibration, enabled: !status });
  const st = status ?? q.data;
  const prof = st?.profiles.find((p) => p.name === profile);
  const cams = setOf(st, profile).cameras;
  const rows = cams.map((cid) => {
    const c = st?.cameras.find((x) => x.camera_id === cid);
    const h = prof?.cameras.find((x) => x.camera_id === cid);
    const lens: Mark = c?.intrinsics ? (c.intrinsics_problem ? "stale" : "ok") : "optional";
    const tmpl: Mark = h?.present ? (h.problem ? "stale" : "ok") : "missing";
    return { cid, lens, tmpl, lensNote: c?.intrinsics_problem, tmplNote: h?.problem };
  });
  const needTemplate = rows.some((r) => r.tmpl !== "ok");
  const lensIssue = rows.some((r) => r.lens === "stale");
  const headline = !st
    ? t("calib.nr.headCamera")
    : needTemplate
      ? t("calib.nr.headTemplate")
      : lensIssue
        ? t("calib.nr.headLens")
        : t("calib.nr.headCamera");
  const next: CalibTab | null = lensIssue ? "intrinsics" : needTemplate ? "homography" : null;

  const cell = (m: Mark, label: string, note?: string | null) => {
    const { color, icon: Icon } = MARK[m];
    return (
      <Group gap={6} wrap="nowrap" title={note ?? undefined}>
        <ThemeIcon size="sm" radius="xl" color={color} variant="filled">
          <Icon size={12} />
        </ThemeIcon>
        <Text size="sm">{label}</Text>
      </Group>
    );
  };

  return (
    <Box
      h={height}
      p={compact ? "sm" : "lg"}
      style={{
        border: "2px dashed var(--mantine-color-orange-6)",
        borderRadius: 10,
        background: "var(--mantine-color-orange-light)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "auto",
      }}
    >
      <Stack gap={compact ? 6 : "sm"} align="center" maw={720} w="100%">
        <Group gap="sm" wrap="nowrap">
          <ThemeIcon size={compact ? 32 : 48} radius="xl" color="orange" variant="filled">
            <IconAlertTriangle size={compact ? 20 : 30} />
          </ThemeIcon>
          <Stack gap={0}>
            <Title order={compact ? 5 : 3}>{headline}</Title>
            <Text size="sm" c="dimmed">
              {t("calib.nr.sub", { profile: setLabel(t, prof ?? { name: profile }) })}
            </Text>
          </Stack>
        </Group>
        {rows.length > 0 && (
          <Table withTableBorder w="auto" miw={compact ? 0 : 420} verticalSpacing={4} bg="var(--mantine-color-body)">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("calib.nr.camera")}</Table.Th>
                <Table.Th>1. {t("calib.tabLens")}</Table.Th>
                <Table.Th>2. {t("calib.tabHomography")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((r) => (
                <Table.Tr key={r.cid}>
                  <Table.Td fw={700}>{r.cid}</Table.Td>
                  <Table.Td>{cell(r.lens, t(`calib.nr.lens.${r.lens}`), r.lensNote)}</Table.Td>
                  <Table.Td>{cell(r.tmpl, t(`calib.nr.tmpl.${r.tmpl}`), r.tmplNote)}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
        {next && onGo && (
          <Button color="orange" rightSection={<IconArrowRight size={16} />} onClick={() => onGo(next)}>
            {t(next === "intrinsics" ? "calib.nr.goLens" : "calib.nr.goTemplate")}
          </Button>
        )}
        {next && !onGo && (
          <Badge color="orange" variant="light" size="lg">
            {t(next === "intrinsics" ? "calib.nr.goLens" : "calib.nr.goTemplate")}
          </Badge>
        )}
        <Text size="xs" c="dimmed" ta="center">
          {t("calib.nr.detail")} <Code>{message}</Code>
        </Text>
      </Stack>
    </Box>
  );
}
