import { Button, Card, Code, Grid, Group, Stack, Table, Text, Title } from "@mantine/core";
import { IconDownload, IconSearch } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api, snapshotUrl } from "@/api/client";
import { FpsText } from "@/components/FpsText";
import { LivePreview } from "@/components/LivePreview";
import { StateBadge } from "@/components/StateBadge";
import { useStatus } from "@/hooks/useStatus";

export function CamerasPage() {
  const { t } = useTranslation();
  const { data: status } = useStatus();
  const discover = useMutation({ mutationFn: api.discoverCameras });

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>{t("nav.cameras")}</Title>
        <Button
          variant="default"
          leftSection={<IconSearch size={16} />}
          loading={discover.isPending}
          onClick={() => discover.mutate()}
        >
          {t("camera.discover")}
        </Button>
      </Group>

      {discover.data && (
        <Card withBorder>
          <Text fw={600} mb="xs">
            {t("camera.discovered")} (IC4)
          </Text>
          {discover.data.sdk_problem && <Text c="red">{discover.data.sdk_problem}</Text>}
          {discover.data.ic4.length === 0 ? (
            <Text c="dimmed">{t("camera.noneFound")}</Text>
          ) : (
            <Table>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("camera.model")}</Table.Th>
                  <Table.Th>{t("camera.serial")}</Table.Th>
                  <Table.Th>{t("settings.role")}</Table.Th>
                  <Table.Th>{t("settings.support")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {discover.data.ic4.map((d) => (
                  <Table.Tr key={d.serial}>
                    <Table.Td>{d.model}</Table.Td>
                    <Table.Td ff="monospace">{d.serial}</Table.Td>
                    <Table.Td>{d.assigned_to ?? "-"}</Table.Td>
                    <Table.Td c={d.supported ? "green" : "red"}>
                      {d.supported ? t("settings.supported") : d.reason}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
        </Card>
      )}

      {status?.cameras.map((c) => (
        <Card key={c.camera_id} withBorder>
          <Group justify="space-between" mb="sm">
            <Group>
              <Title order={4}>{c.camera_id}</Title>
              <StateBadge state={c.state} />
            </Group>
            <Button
              component="a"
              href={snapshotUrl(c.camera_id)}
              download={`${c.camera_id}_${Date.now()}.jpg`}
              variant="light"
              leftSection={<IconDownload size={16} />}
            >
              {t("camera.snapshot")}
            </Button>
          </Group>
          {/* Preview left and details right on wide screens, details below on narrow ones. Long values (a file
              camera's folder path) wrap instead of widening the details column and squeezing the preview. */}
          <Grid align="flex-start">
            <Grid.Col span={{ base: 12, lg: 8 }}>
              <LivePreview cameraId={c.camera_id} height={560} maxWidth={1600} fps={10} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, lg: 4 }} miw={0}>
              <Table withRowBorders={false} layout="fixed">
                <colgroup>
                  <col style={{ width: 130 }} />
                  <col />
                </colgroup>
                <Table.Tbody>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("camera.driver")}</Table.Td>
                    <Table.Td>{c.driver}</Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("camera.resolution")}</Table.Td>
                    <Table.Td>{c.width && c.height ? `${c.width} × ${c.height}` : "-"}</Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("camera.fps")}</Table.Td>
                    <Table.Td>
                      <FpsText fps={c.fps} maxFps={c.max_fps} />
                    </Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("camera.frames")}</Table.Td>
                    <Table.Td>{c.frames}</Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed" style={{ verticalAlign: "top" }}>
                      {t("camera.settings")}
                    </Table.Td>
                    <Table.Td>
                      <Code block style={{ fontSize: 11, whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
                        {JSON.stringify(c.driver_info, null, 1)}
                      </Code>
                    </Table.Td>
                  </Table.Tr>
                </Table.Tbody>
              </Table>
            </Grid.Col>
          </Grid>
          {c.last_error && (
            <Text c={c.state === "unsupported" ? "red" : "orange"} size="sm" mt="xs">
              {c.last_error}
            </Text>
          )}
        </Card>
      ))}
    </Stack>
  );
}
