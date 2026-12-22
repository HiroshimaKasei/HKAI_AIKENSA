import { Badge, Box, Tooltip } from "@mantine/core";
import { useTranslation } from "react-i18next";

const COLORS: Record<string, string> = {
  running: "green",
  open: "green",
  connected: "green",
  opening: "yellow",
  connecting: "yellow",
  error: "red",
  unsupported: "red",
  closed: "red",
  disconnected: "red",
  stopped: "gray",
};

/** Cameras in the header: a badge each for one or two; more would not fit, so one badge says how many run. */
export function CameraBadges({ cameras }: { cameras: { camera_id: string; state: string }[] }) {
  const { t } = useTranslation();
  const one = (c: { camera_id: string; state: string }) => `${c.camera_id}: ${t(`state.${c.state}`)}`;
  if (cameras.length <= 2)
    return cameras.map((c) => <StateBadge key={c.camera_id} state={c.state} label={one(c)} />);
  const bad = cameras.filter((c) => c.state !== "running");
  const shown = bad.find((c) => c.state !== "opening") ?? bad[0];
  return (
    <Tooltip
      label={cameras.map((c) => (
        <div key={c.camera_id}>{one(c)}</div>
      ))}
    >
      <Box component="span">
        <StateBadge
          state={shown?.state ?? "running"}
          label={
            shown
              ? `${one(shown)} (${cameras.length - bad.length}/${cameras.length})`
              : `${t("camSet.cameras")} ${cameras.length}: ${t("state.running")}`
          }
        />
      </Box>
    </Tooltip>
  );
}

/** Colored badge for a camera / connection state; the label is translated via `state.<value>`. */
export function StateBadge({ state, label }: { state: string; label?: string }) {
  const { t } = useTranslation();
  return (
    <Badge color={COLORS[state] ?? "gray"} variant="light">
      {label ?? t(`state.${state}`, { defaultValue: state })}
    </Badge>
  );
}
