// Banner on every screen when a camera does not run: what is wrong in plain words, what to check and do
// (by problem kind), the technical detail for an engineer, and links to the camera settings / live view.
import { Alert, Button, Group, List, Stack, Text } from "@mantine/core";
import { IconAlertTriangle, IconCamera, IconSettings } from "@tabler/icons-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import type { components } from "@/api/schema";

type Problem = components["schemas"]["CameraProblemOut"];
type Kind = Problem["kind"];
const SETTINGS_KINDS: Kind[] = ["none_connected", "not_found", "not_chosen", "unsupported"];

export function CameraProblems({ problems }: { problems: Problem[] }) {
  const { t } = useTranslation();
  if (problems.length === 0) return null;
  // one block per kind: "no camera connected" for cam1 and cam2 is one message
  const groups = new Map<Kind, Problem[]>();
  for (const p of problems) groups.set(p.kind, [...(groups.get(p.kind) ?? []), p]);
  const settings = problems.some((p) => SETTINGS_KINDS.includes(p.kind));

  return (
    <Alert color="red" variant="filled" mb="md" icon={<IconAlertTriangle size={24} />} title={t("app.cameraWarning")}>
      <Stack gap="md">
        {[...groups.entries()].map(([kind, ps]) => {
          const cams = ps.map((p) => p.camera_id).filter(Boolean).join(", ");
          const steps = t(`camProblem.${kind}.steps`, { cam: cams }).split("\n");
          return (
            <Stack key={kind} gap={4}>
              <Text fw={700} size="lg">
                {t(`camProblem.${kind}.title`, { cam: cams })}
              </Text>
              <List type="ordered" size="sm" spacing={2} c="white">
                {steps.map((s) => (
                  <List.Item key={s}>{s}</List.Item>
                ))}
              </List>
              {ps.map((p) => (
                <Text key={`${p.camera_id}-${p.detail}`} size="xs" style={{ opacity: 0.8 }} ff="monospace">
                  {p.camera_id ? `${p.camera_id}: ` : ""}
                  {p.detail}
                </Text>
              ))}
            </Stack>
          );
        })}
        <Group gap="xs">
          {settings && (
            <Button component={Link} to="/settings" size="xs" variant="white" color="red" leftSection={<IconSettings size={14} />}>
              {t("camProblem.openSettings")}
            </Button>
          )}
          <Button component={Link} to="/cameras" size="xs" variant="white" color="red" leftSection={<IconCamera size={14} />}>
            {t("camProblem.openCameras")}
          </Button>
          <Text size="xs">{t("camProblem.footer")}</Text>
        </Group>
      </Stack>
    </Alert>
  );
}
