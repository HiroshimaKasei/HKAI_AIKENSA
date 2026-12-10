// A new PC has no parts (they are not installed with the program): until a part package (.zip) is imported,
// every screen says so and links to the import.
import { Alert, Button, Group, Text } from "@mantine/core";
import { IconPackageImport } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";

export const IMPORT_PATH = "/engineering/parts?tab=transfer";

/** true once the part list is loaded and empty. */
export function useNoParts(): boolean {
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts, staleTime: 30_000 });
  return parts.isSuccess && parts.data.length === 0;
}

export function NoPartsBanner({ showButton = true }: { showButton?: boolean }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  if (!useNoParts()) return null;
  return (
    <Alert color="orange" variant="light" icon={<IconPackageImport />} title={t("noParts.title")} mb="sm">
      <Group justify="space-between" wrap="nowrap" gap="md">
        <Text size="sm">{t("noParts.help")}</Text>
        {showButton && (
          <Button color="orange" leftSection={<IconPackageImport size={16} />} onClick={() => navigate(IMPORT_PATH)}>
            {t("noParts.button")}
          </Button>
        )}
      </Group>
    </Alert>
  );
}
