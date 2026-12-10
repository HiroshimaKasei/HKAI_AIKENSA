// スケール (mm/px) of one part variant: saved in the part file (日常点検: this PC), what 100 mm is in pixels,
// the 日常点検 gauge's scale for comparison, and a helper that computes a new value from a length measured by hand.
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconCalculator } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { LeftoverAlert, PartFileUndo, SaveTargetBadge, usePartRefresh } from "@/components/PartFileNote";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const fmt = (v: number) => v.toFixed(6).replace(/0+$/, "").replace(/\.$/, "");

export function PartScaleCard({ recipeId }: { recipeId: string }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["part-geometry", recipeId], queryFn: () => api.partGeometry(recipeId) });
  const [value, setValue] = useState<number | string>("");
  const [measured, setMeasured] = useState<number | string>("");
  const [real, setReal] = useState<number | string>("");
  useEffect(() => {
    if (q.data) setValue(q.data.mm_per_px);
  }, [q.data?.mm_per_px, recipeId]); // eslint-disable-line react-hooks/exhaustive-deps
  const refresh = usePartRefresh();
  const [variantOnly, setVariantOnly] = useState(false);
  useEffect(() => setVariantOnly(false), [recipeId]);
  const save = useMutation({
    mutationFn: (v: number | null) =>
      api.setPartGeometry(recipeId, { mm_per_px: v, ...(variantOnly ? { variant_only: true } : {}) }),
    onSuccess: (g) => {
      qc.setQueryData(["part-geometry", recipeId], g);
      refresh();
    },
  });
  const g = q.data;
  const v = typeof value === "number" ? value : Number(value);
  const valid = Number.isFinite(v) && v > 0 && v <= 10;
  const m = Number(measured);
  const r = Number(real);
  const suggested = g && m > 0 && r > 0 ? (g.mm_per_px * r) / m : null;
  const changed = g && valid && Math.abs(v - g.mm_per_px) > 1e-12;
  const vsGauge = g?.gauge_mm_per_px && g.kind === "part" ? (g.mm_per_px / g.gauge_mm_per_px - 1) * 100 : null;

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("scale.title")}</Title>
          {g &&
            (g.storage === "part_file" ? (
              <SaveTargetBadge
                storage="part_file"
                appliesTo={variantOnly ? [recipeId.split("/")[1] ?? ""] : g.scale_applies_to}
                local={g.local_mm_per_px}
              />
            ) : (
              <Badge color={g.local_mm_per_px ? "orange" : "gray"} variant="light">
                {g.local_mm_per_px ? t("scale.local") : t("scale.fromFile")}
              </Badge>
            ))}
        </Group>
        <Text size="sm" c="dimmed">
          {t("scale.help")}
        </Text>
        {q.error && <Alert color="red">{errText(q.error)}</Alert>}
        {g && (
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
            <Stack gap="xs">
              <Table withRowBorders={false} verticalSpacing={2}>
                <Table.Tbody>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("scale.fileValue")}</Table.Td>
                    <Table.Td ff="monospace">{fmt(g.file_mm_per_px)} mm/px</Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("scale.used")}</Table.Td>
                    <Table.Td ff="monospace" fw={700}>
                      {fmt(g.mm_per_px)} mm/px
                    </Table.Td>
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Td c="dimmed">{t("scale.hundred")}</Table.Td>
                    <Table.Td ff="monospace">{(100 / g.mm_per_px).toFixed(1)} px</Table.Td>
                  </Table.Tr>
                  {g.gauge_mm_per_px != null && g.kind === "part" && (
                    <Table.Tr>
                      <Table.Td c="dimmed">{t("scale.gauge")}</Table.Td>
                      <Table.Td ff="monospace">
                        {fmt(g.gauge_mm_per_px)} mm/px ({vsGauge! >= 0 ? "+" : ""}
                        {vsGauge!.toFixed(2)} %)
                      </Table.Td>
                    </Table.Tr>
                  )}
                </Table.Tbody>
              </Table>
              <Group align="flex-end" gap="xs">
                <NumberInput
                  label={t("scale.thisPc")}
                  value={value}
                  onChange={setValue}
                  decimalScale={7}
                  step={0.0001}
                  min={0.000001}
                  max={10}
                  w={180}
                />
                <Button disabled={!changed} loading={save.isPending} onClick={() => save.mutate(v)}>
                  {t("common.save")}
                </Button>
                {g.local_mm_per_px && (
                  <Button variant="light" onClick={() => save.mutate(null)}>
                    {g.storage === "part_file" ? t("partFile.discardOne") : t("scale.backToFile")}
                  </Button>
                )}
                {g.storage === "part_file" && (
                  <PartFileUndo recipeId={recipeId} backups={g.backups} disabled={!!changed} />
                )}
              </Group>
              {g.storage === "part_file" && g.scale_applies_to.filter(Boolean).length > 1 && (
                <Switch
                  size="sm"
                  label={t("partFile.variantOnly", { v: recipeId.split("/")[1] ?? "" })}
                  checked={variantOnly}
                  onChange={(e) => setVariantOnly(e.currentTarget.checked)}
                />
              )}
              {g.storage === "part_file" && <LeftoverAlert recipeId={recipeId} show={g.leftover} />}
              {changed && (
                <Text size="xs" c="orange">
                  {t("scale.effect", {
                    pct: ((v / g.mm_per_px - 1) * 100).toFixed(2),
                    mm: (((v / g.mm_per_px - 1) * 100) / 1).toFixed(2),
                  })}
                </Text>
              )}
              {save.error && <Alert color="red">{errText(save.error)}</Alert>}
            </Stack>
            <Card withBorder bg="var(--mantine-color-default-hover)" padding="sm">
              <Stack gap="xs">
                <Group gap={6}>
                  <IconCalculator size={18} />
                  <Text fw={600}>{t("scale.calcTitle")}</Text>
                </Group>
                <Text size="xs" c="dimmed">
                  {t("scale.calcHelp")}
                </Text>
                <Group gap="xs" grow>
                  <NumberInput label={t("scale.calcMeasured")} value={measured} onChange={setMeasured} decimalScale={2} min={0} />
                  <NumberInput label={t("scale.calcReal")} value={real} onChange={setReal} decimalScale={2} min={0} />
                </Group>
                <Group justify="space-between">
                  <Text ff="monospace">{suggested ? `→ ${fmt(suggested)} mm/px` : "—"}</Text>
                  <Button size="xs" variant="light" disabled={!suggested} onClick={() => suggested && setValue(Number(fmt(suggested)))}>
                    {t("scale.calcUse")}
                  </Button>
                </Group>
              </Stack>
            </Card>
          </SimpleGrid>
        )}
      </Stack>
    </Card>
  );
}
