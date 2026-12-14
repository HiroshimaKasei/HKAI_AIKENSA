import { Card, Code, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";

export function SystemPage() {
  const { t } = useTranslation();
  const info = useQuery({ queryKey: ["system-info"], queryFn: api.systemInfo });
  const station = useQuery({ queryKey: ["station"], queryFn: api.station });

  return (
    <Stack>
      <Title order={2}>{t("nav.system")}</Title>
      <SimpleGrid cols={{ base: 1, lg: 2 }}>
        <Card withBorder>
          {info.data && (
            <Table withRowBorders={false}>
              <Table.Tbody>
                <Table.Tr>
                  <Table.Td c="dimmed">{t("system.version")}</Table.Td>
                  <Table.Td>{info.data.version}</Table.Td>
                </Table.Tr>
                <Table.Tr>
                  <Table.Td c="dimmed">{t("dashboard.station")}</Table.Td>
                  <Table.Td>
                    {info.data.station_name} ({info.data.station_id})
                  </Table.Td>
                </Table.Tr>
                <Table.Tr>
                  <Table.Td c="dimmed">{t("system.python")}</Table.Td>
                  <Table.Td>{info.data.python}</Table.Td>
                </Table.Tr>
                <Table.Tr>
                  <Table.Td c="dimmed">{t("system.platform")}</Table.Td>
                  <Table.Td>{info.data.platform}</Table.Td>
                </Table.Tr>
                {Object.entries(info.data.paths).map(([k, v]) => (
                  <Table.Tr key={k}>
                    <Table.Td c="dimmed">
                      {t("system.paths")}: {k}
                    </Table.Td>
                    <Table.Td ff="monospace" fz="xs" style={{ wordBreak: "break-all" }}>
                      {v}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
        </Card>
        <Card withBorder>
          <Text fw={600} mb="xs">
            {t("system.stationConfig")}
          </Text>
          <Code block style={{ fontSize: 14, maxHeight: 520, overflow: "auto" }}>
            {station.data ? JSON.stringify(station.data, null, 2) : "…"}
          </Code>
        </Card>
      </SimpleGrid>
    </Stack>
  );
}
