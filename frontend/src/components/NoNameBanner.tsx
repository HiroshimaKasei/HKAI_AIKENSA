// A PC whose station has no name yet (made automatically on the first start): every screen asks for one and
// links to セットアップ (docs/WORKFLOW_DESIGN.md §6.3).
import { Alert, Button, Group, Text } from "@mantine/core";
import { IconDeviceDesktop } from "@tabler/icons-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { useThisPc } from "@/components/ThisPcCard";

export function NoNameBanner({ showButton = true }: { showButton?: boolean }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const q = useThisPc();
  if (!q.data || q.data.name_set) return null;
  return (
    <Alert
      color="orange"
      variant="light"
      icon={<IconDeviceDesktop />}
      title={t("noName.title")}
      mb="sm"
    >
      <Group justify="space-between" wrap="nowrap" gap="md">
        <Text size="sm">{t("noName.help", { id: q.data.id })}</Text>
        {showButton && (
          <Button
            color="orange"
            leftSection={<IconDeviceDesktop size={16} />}
            onClick={() => navigate("/engineering/setup")}
          >
            {t("noName.button")}
          </Button>
        )}
      </Group>
    </Alert>
  );
}
