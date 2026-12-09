// 品番・レシピ管理: per-part settings of this station - picture on 品番選択, pitch tolerances (judged / displayed),
// 拘束 / 梱包 prompt intervals (stored on this PC, layered over the part file) - and the export / import of parts
// with their models to another machine. Full recipe editing arrives in Phase 1c.
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Tabs,
  Text,
  Title,
} from "@mantine/core";
import { IconArrowBackUp, IconDeviceFloppy } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { api, type PartOperator } from "@/api/client";
import { PartPictureCard } from "@/components/PartPictureCard";
import { PartPitchCard } from "@/components/PartPitchCard";
import { PartScaleCard } from "@/components/PartScaleCard";
import { PartTransferPanel } from "@/components/PartTransferPanel";
import { sideOf, variantColor } from "@/parts";
import { partLabel, uiLang } from "@/partLabel";

type Kind = "bundle" | "pack";
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function PartsEditorPage() {
  const { t } = useTranslation();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  // one entry per part file: the prompts apply to all its variants
  const files = useMemo(() => {
    const m = new Map<string, { id: string; part_number: string; label: string; variants: string[] }>();
    for (const p of parts.data ?? []) {
      if (!p.valid) continue;
      const [file = p.id, variant] = p.id.split("/");
      const e = m.get(file) ?? { id: p.id, part_number: p.part_number, label: partLabel(p, uiLang()), variants: [] };
      if (variant) e.variants.push(variant);
      m.set(file, e);
    }
    return [...m.entries()].map(([file, e]) => ({ file, ...e }));
  }, [parts.data]);
  // ?part=<file>/<variant> opens that part (link from the 日常点検 page)
  const [params] = useSearchParams();
  const wanted = params.get("part");
  const [file, setFile] = useState<string | null>(wanted ? (wanted.split("/")[0] ?? null) : null);
  useEffect(() => {
    if (!file && files[0]) setFile(files[0].file);
  }, [file, files]);
  const sel = files.find((f) => f.file === file);
  const [variant, setVariant] = useState<string | null>(null);
  useEffect(() => {
    const [wf, wv] = (wanted ?? "").split("/");
    setVariant(sel && wf === sel.file && wv && sel.variants.includes(wv) ? wv : (sel?.variants[0] ?? null));
  }, [sel?.file]); // eslint-disable-line react-hooks/exhaustive-deps
  const recipeId = sel ? (variant && sel.variants.includes(variant) ? `${sel.file}/${variant}` : sel.id) : null;

  return (
    <Stack>
      <Title order={2}>{t("parts.title")}</Title>
      <Text size="sm" c="dimmed">
        {t("parts.help")}
      </Text>
      {parts.error && <Alert color="red">{errText(parts.error)}</Alert>}
      <Tabs defaultValue="part" keepMounted={false}>
        <Tabs.List mb="md">
          <Tabs.Tab value="part">{t("parts.tabPart")}</Tabs.Tab>
          <Tabs.Tab value="transfer">{t("parts.tabTransfer")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="part">
          <Stack>
            <Group align="flex-end">
              <Select
                label={t("parts.pick")}
                searchable
                w={420}
                value={file}
                onChange={setFile}
                data={files.map((f) => ({ value: f.file, label: `${f.label}  (${f.file})` }))}
              />
              {sel && sel.variants.length > 0 && (
                <Stack gap={2}>
                  <Text size="sm" fw={500}>
                    {t("parts.variant")}
                  </Text>
                  <SegmentedControl
                    value={variant ?? sel.variants[0]}
                    onChange={setVariant}
                    data={sel.variants.map((v) => ({
                      value: v,
                      label: sideOf(v) ? t(`parts.side.${sideOf(v)}`) : v,
                    }))}
                    color={variantColor(variant)}
                  />
                </Stack>
              )}
            </Group>
            {recipeId && (
              <>
                <SimpleGrid cols={{ base: 1, xl: 2 }} spacing="md">
                  <PartPictureCard recipeId={recipeId} />
                  {sel && <PromptsCard recipeId={sel.id} />}
                </SimpleGrid>
                <PartScaleCard recipeId={recipeId} />
                <PartPitchCard recipeId={recipeId} />
              </>
            )}
          </Stack>
        </Tabs.Panel>
        <Tabs.Panel value="transfer">
          <PartTransferPanel />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

function PromptsCard({ recipeId }: { recipeId: string }) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["part-operator", recipeId], queryFn: () => api.partOperator(recipeId) });
  return (
    <Card withBorder>
      <Stack>
        <Title order={4}>{t("parts.promptsTitle")}</Title>
        <Text size="sm" c="dimmed">
          {t("parts.promptsHelp")}
        </Text>
        {q.error && <Alert color="red">{errText(q.error)}</Alert>}
        {q.data && (
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            <PromptEditor recipeId={recipeId} kind="bundle" data={q.data} />
            <PromptEditor recipeId={recipeId} kind="pack" data={q.data} />
          </SimpleGrid>
        )}
      </Stack>
    </Card>
  );
}

function PromptEditor({ recipeId, kind, data }: { recipeId: string; kind: Kind; data: PartOperator }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const cur = data[kind];
  const [every, setEvery] = useState<number>(cur.every ?? 0);
  const [reset, setReset] = useState<boolean>(cur.reset_count);
  useEffect(() => {
    setEvery(cur.every ?? 0);
    setReset(cur.reset_count);
  }, [cur.every, cur.reset_count]);
  const save = useMutation({
    mutationFn: (body: { every: number | null; reset_count?: boolean | null }) =>
      api.setPartOperator(recipeId, { kind, ...body }),
    onSuccess: (d) => {
      qc.setQueryData(["part-operator", recipeId], d);
      void qc.invalidateQueries({ queryKey: ["production"] });
    },
  });
  const dirty = every !== (cur.every ?? 0) || (kind === "pack" && reset !== cur.reset_count);
  const fileValue = cur.recipe_every
    ? `${cur.recipe_every}${kind === "pack" && cur.recipe_reset_count ? ` (${t("parts.resetCount")})` : ""}`
    : t("parts.off");
  return (
    <Card withBorder padding="sm">
      <Stack gap="xs">
        <Group justify="space-between">
          <Text fw={700}>{t(kind === "pack" ? "parts.pack" : "parts.bundle")}</Text>
          {cur.local && <Badge color="orange">{t("parts.local")}</Badge>}
        </Group>
        <NumberInput
          value={every}
          min={0}
          max={100000}
          step={kind === "pack" ? 10 : 1}
          onChange={(v) => setEvery(Number(v) || 0)}
          rightSection={every === 0 ? <Text size="xs" c="dimmed" pr={28}>{t("parts.off")}</Text> : undefined}
          rightSectionWidth={every === 0 ? 70 : undefined}
          w={220}
        />
        {kind === "pack" && (
          <Checkbox
            label={t("parts.resetCount")}
            checked={reset}
            disabled={every === 0}
            onChange={(e) => setReset(e.currentTarget.checked)}
          />
        )}
        <Text size="xs" c="dimmed">
          {t("parts.fileValue", { v: fileValue })}
        </Text>
        <Group gap="xs">
          <Button
            size="xs"
            leftSection={<IconDeviceFloppy size={14} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate({ every, reset_count: kind === "pack" ? reset : null })}
          >
            {t("settings.save")}
          </Button>
          <Button
            size="xs"
            variant="default"
            leftSection={<IconArrowBackUp size={14} />}
            disabled={!cur.local}
            onClick={() => save.mutate({ every: null })}
          >
            {t("parts.backToFile")}
          </Button>
        </Group>
        {save.error && (
          <Text size="sm" c="red">
            {errText(save.error)}
          </Text>
        )}
      </Stack>
    </Card>
  );
}
