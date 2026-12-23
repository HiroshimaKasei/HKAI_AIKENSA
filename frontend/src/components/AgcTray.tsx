// The tray of an AGC machine (branch agc): its positions (live picture before an inspection, result picture
// after) with what each gave, and the two tray marker crops. Used by 検査 (rows and badges also elsewhere).
import { Alert, Badge, Box, Card, Group, Image, Stack, Text, Tooltip } from "@mantine/core";
import { useTranslation } from "react-i18next";
import { agcMarkerUrl, agcStripUrl, type AgcPhase, type AgcStatus } from "@/api/client";

export const STATUS_COLOR: Record<string, string> = {
  absent: "orange",
  set_ok: "green",
  set_ng: "red",
  tape_ok: "teal",
  tape_ng: "red",
};

export type AgcPosition = {
  index: number;
  state: string;
  check?: {
    left: { state: string; dx: number | null };
    right: { state: string; dx: number | null };
    center: { ok: boolean }[] | null;
  } | null;
};

/** The phase whose pictures stand for the current result (the newest of them). */
export function currentPhase(s: AgcStatus): AgcPhase | null {
  if (!s.statuses.some((x) => x)) return null;
  const phases = Object.values(s.last).sort((a, b) => (a.ts < b.ts ? 1 : -1));
  return phases[0]?.phase ?? null;
}

/** "L OK 20.0 · R — " under a position: the side checks and their Δx. */
export function SideText({ pos }: { pos: AgcPosition | undefined }) {
  const { t } = useTranslation();
  if (!pos?.check) return null;
  const side = (x: { state: string; dx: number | null }) =>
    `${t(`agc.side_${x.state}`)}${x.dx != null ? ` ${x.dx.toFixed(1)}` : ""}`;
  return (
    <Tooltip label={t("agc.detailHelp")}>
      <Text size="xs" c="dimmed" ta="center">
        L {side(pos.check.left)} · R {side(pos.check.right)}
      </Text>
    </Tooltip>
  );
}

export function StatusBadge({ st, size = "xl" }: { st: string | null; size?: "md" | "lg" | "xl" }) {
  const { t } = useTranslation();
  return (
    <Badge
      size={size}
      radius="sm"
      fullWidth
      color={st ? (STATUS_COLOR[st] ?? "gray") : "gray"}
      variant={st ? "filled" : "light"}
    >
      {st ? t(`agc.status_${st}`) : "—"}
    </Badge>
  );
}

/** One position row: number, picture (1701 x 109), status. */
export function PositionRow({
  index,
  src,
  st,
  pos,
}: {
  index: number;
  src: string | null;
  st: string | null;
  pos?: AgcPosition;
}) {
  return (
    <Group wrap="nowrap" gap="sm" align="center">
      <Text fw={700} size="xl" w={28} ta="center">
        {index}
      </Text>
      <Box style={{ flex: 1, minWidth: 0, background: "var(--mantine-color-dark-7)", borderRadius: 8 }}>
        {src ? (
          <Image src={src} radius="sm" fit="contain" style={{ aspectRatio: "1701 / 109" }} />
        ) : (
          <Box style={{ aspectRatio: "1701 / 109" }} />
        )}
      </Box>
      <Stack gap={2} w={150} align="stretch">
        <StatusBadge st={st} />
        <SideText pos={pos} />
      </Stack>
    </Group>
  );
}

/** The two tray marker crops; ids when the markers were read (tray.check on). */
export function MarkerPair({
  left,
  right,
  ids,
}: {
  left: string | null;
  right: string | null;
  ids?: (number | null)[];
}) {
  const { t } = useTranslation();
  return (
    <Group gap="sm" wrap="nowrap" align="flex-start">
      <Text size="sm" c="dimmed" w={90}>
        {t("agc.markers")}
      </Text>
      {[left, right].map((src, i) => (
        <Stack key={i} gap={2} align="center">
          <Box w={96} h={96} style={{ background: "var(--mantine-color-dark-7)", borderRadius: 6 }}>
            {src && <Image src={src} w={96} h={96} radius="sm" fit="contain" />}
          </Box>
          <Text size="xs" c="dimmed">
            {i === 0 ? t("agc.markerLeft") : t("agc.markerRight")}
            {ids && ids[i] != null ? ` · ${ids[i]}` : ""}
          </Text>
        </Stack>
      ))}
    </Group>
  );
}

/** The tray card of the live status: live pictures until a result, then the newest phase's pictures. */
export function AgcTrayCard({ s, tick }: { s: AgcStatus; tick: number }) {
  const { t } = useTranslation();
  const phase = currentPhase(s);
  const view = phase ? s.last[phase] : null;
  const result = view?.result as
    | { positions?: AgcPosition[]; markers?: (number | null)[]; error?: string; iv4?: boolean }
    | undefined;
  const positions = result?.positions ?? [];
  const n = s.part?.positions ?? 5;
  const v = view?.ts ?? "";
  return (
    <Card withBorder padding="sm" style={{ minHeight: 0, overflowY: "auto" }}>
      <Group justify="space-between" mb="xs">
        <Text fw={700}>{phase ? t("agc.showResult", { phase: t(`agc.phase_${phase}`) }) : t("agc.showLive")}</Text>
        {view && (
          <Text size="sm" c="dimmed">
            {new Date(view.ts).toLocaleTimeString()} · {t(`agc.source_${view.source}`, { defaultValue: view.source })}
          </Text>
        )}
      </Group>
      <Stack gap="sm">
        {result?.iv4 && (
          <Alert color="blue" py={6}>
            {t("agc.resIv4")}
          </Alert>
        )}
        {result?.error && (
          <Alert color="red" py={6} title={t(view?.source === "ui" ? "agc.errorBadgeUi" : "agc.errorBadge")}>
            {result.error}
          </Alert>
        )}
        {Array.from({ length: n }, (_, i) => (
          <PositionRow
            key={i}
            index={i + 1}
            st={s.statuses[i] ?? null}
            pos={positions[i]}
            // a result without pictures: a failed inspection, a lot the IV4 sensor checked
            src={!s.part || (phase && !view?.jpegs) ? null : phase ? agcStripUrl(i + 1, phase, v) : agcStripUrl(i + 1, "live", tick)}
          />
        ))}
        {s.part && (
          <MarkerPair
            left={phase && view?.markers ? agcMarkerUrl("left", phase, v) : agcMarkerUrl("left", "live", tick)}
            right={phase && view?.markers ? agcMarkerUrl("right", phase, v) : agcMarkerUrl("right", "live", tick)}
            ids={result?.markers}
          />
        )}
      </Stack>
    </Card>
  );
}
