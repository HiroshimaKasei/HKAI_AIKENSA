import { Badge } from "@mantine/core";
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

/** Colored badge for a camera / connection state; the label is translated via `state.<value>`. */
export function StateBadge({ state, label }: { state: string; label?: string }) {
  const { t } = useTranslation();
  return (
    <Badge color={COLORS[state] ?? "gray"} variant="light">
      {label ?? t(`state.${state}`, { defaultValue: state })}
    </Badge>
  );
}
