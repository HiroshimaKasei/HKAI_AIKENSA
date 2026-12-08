// 品番選択: the parts this station inspects, grouped by customer / vehicle. Selecting one opens the inspection screen.
import { Alert, Badge, Card, Group, Loader, SimpleGrid, Stack, Text, Title, UnstyledButton } from "@mantine/core";
import { IconAlertTriangle, IconCheck } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { api, type RecipeInfo } from "@/api/client";
import { useProduction } from "@/hooks/useProduction";

function groupParts(parts: RecipeInfo[]) {
  const groups = new Map<string, RecipeInfo[]>();
  for (const p of parts) {
    const key = [p.customer, p.vehicle].filter(Boolean).join(" / ") || "—";
    groups.set(key, [...(groups.get(key) ?? []), p]);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

export function PartSelectPage() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const parts = useQuery({ queryKey: ["production-parts"], queryFn: api.productionParts });
  const { data: prod } = useProduction();
  const select = useMutation({
    mutationFn: (id: string) => api.selectPart(id),
    onSuccess: (data) => {
      qc.setQueryData(["production"], data);
      navigate("/inspection");
    },
  });
  const lang = i18n.language.startsWith("en") ? "en" : "ja";
  const current = prod?.part?.id;

  return (
    <Stack>
      <Title order={2}>{t("prod.selectTitle")}</Title>
      <Text c="dimmed">{t("prod.selectHelp")}</Text>
      {select.error && (
        <Alert color="red" icon={<IconAlertTriangle size={18} />}>
          {select.error.message}
        </Alert>
      )}
      {parts.isLoading && <Loader />}
      {parts.data?.length === 0 && <Alert color="yellow">{t("prod.noParts")}</Alert>}
      {groupParts(parts.data ?? []).map(([group, items]) => (
        <Stack key={group} gap="xs">
          <Text fw={700} size="lg">
            {group}
          </Text>
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 3, xl: 4 }}>
            {items.map((p) => {
              const active = p.id === current;
              const variant = p.id.includes("/") ? p.id.split("/")[1] : null;
              return (
                <UnstyledButton
                  key={p.id}
                  disabled={!p.valid || select.isPending || prod?.state === "busy"}
                  onClick={() => select.mutate(p.id)}
                >
                  <Card
                    withBorder
                    padding="lg"
                    style={{
                      borderColor: active ? "var(--mantine-primary-color-filled)" : undefined,
                      borderWidth: active ? 3 : undefined,
                      opacity: p.valid ? 1 : 0.6,
                      minHeight: 120,
                    }}
                  >
                    <Group justify="space-between" align="flex-start" wrap="nowrap">
                      <Stack gap={2}>
                        <Text fw={800} size="xl" ff="monospace">
                          {p.part_number}
                        </Text>
                        <Text size="md">{p.name[lang] ?? p.name.ja}</Text>
                      </Stack>
                      <Stack gap={4} align="flex-end">
                        {variant && <Badge size="lg">{variant}</Badge>}
                        {active && (
                          <Badge color="green" leftSection={<IconCheck size={12} />}>
                            {t("prod.current")}
                          </Badge>
                        )}
                      </Stack>
                    </Group>
                    {!p.valid && (
                      <Text size="xs" c="red" mt="xs" lineClamp={2}>
                        {t("prod.invalid")}: {p.error}
                      </Text>
                    )}
                    {select.isPending && select.variables === p.id && <Loader size="sm" mt="xs" />}
                  </Card>
                </UnstyledButton>
              );
            })}
          </SimpleGrid>
        </Stack>
      ))}
    </Stack>
  );
}
