// 品番・レシピ管理: everything about one part, in the order an engineer sets a part up (docs/WORKFLOW_DESIGN.md
// §5.6). 新規 makes a new part as a 下書き (draft, §3.4: checklist + 公開 on 基本). 基本 (variants, picture, prompts) → 領域・ウィンドウ (where the part sits on the canvas, its windows, extra
// checks on a window) → クリップ・ピッチ (mm/px, clip chain, tolerances) → 検出設定. Values are saved in the part
// file (data/parts, backup + undo). The other tab moves parts with their models to another machine.
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  NumberInput,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Switch,
  Tabs,
  Text,
  Title,
} from "@mantine/core";
import { IconArrowBackUp, IconDeviceFloppy, IconFilePlus, IconRocket } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type CSSProperties, type ReactNode, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { PartSelect } from "@/components/PartSelect";
import { InferenceSettingsCard } from "@/components/InferenceSettingsCard";
import { NewPartModal } from "@/components/NewPartModal";
import { PartDraftCard } from "@/components/PartDraftCard";
import { DeletedPartsButton, DeletePartButton } from "@/components/PartDeleteButtons";
import { useSearchParams } from "react-router-dom";
import { api, type PartOperator } from "@/api/client";
import { CanvasSourcePicker } from "@/components/CanvasSourcePicker";
import { ClipChainCard } from "@/components/ClipChainCard";
import { PartAreaCard } from "@/components/PartAreaCard";
import { PartWindowsPanel } from "@/components/PartWindowsPanel";
import { WindowChecksCard } from "@/components/WindowChecksCard";
import { PartPictureCard } from "@/components/PartPictureCard";
import { PartPitchCard } from "@/components/PartPitchCard";
import { PartScaleCard } from "@/components/PartScaleCard";
import { PartTransferPanel } from "@/components/PartTransferPanel";
import { PartAssetsPanel } from "@/components/PartAssetsPanel";
import { VariantsCard } from "@/components/VariantsCard";
import { SIDE_COLOR, type Side, sideOf, variantColor } from "@/parts";
import { partLabel, partName, partNumber, uiLang } from "@/partLabel";

import classes from "./PartsEditorPage.module.css";

type Kind = "bundle" | "pack";
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** A card of the part page in its own colour (left stripe, light tint, coloured title). Not green / red: those mean OK / NG. */
function Tinted({ color, children }: { color: string; children: ReactNode }) {
  return (
    <div className={classes.tint} style={{ "--tint": `var(--mantine-color-${color}-5)` } as CSSProperties}>
      {children}
    </div>
  );
}

type VariantItem ={ variant: string; number: string; side: Side | null; name: string };

/** What the names of a file's variants share: "W/STRIP, HOOD RR SIDE LH" + "… RH" -> "W/STRIP, HOOD RR SIDE". */
function commonName(names: string[]): string {
  if (!names.length) return "";
  let p = names[0]!;
  for (const n of names.slice(1)) while (!n.startsWith(p)) p = p.slice(0, -1);
  if (p === names[0] && names.every((n) => n === p)) return p;
  p = p.replace(/[\s,(（・/-]+$/u, "").trim();
  return p.length >= 3 ? p : names[0]!;
}

export function PartsEditorPage() {
  const { t } = useTranslation();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  // one entry per part file: the prompts apply to all its variants. A file holds several part numbers
  // (5902A509 = LH, 5902A510 = RH): the list names every one of them with its side.
  const files = useMemo(() => {
    const lang = uiLang();
    const m = new Map<
      string,
      {
        id: string;
        part_number: string;
        label: string;
        variants: string[];
        items: VariantItem[];
        draft: boolean;
        builtin: boolean;
      }
    >();
    for (const p of parts.data ?? []) {
      if (!p.valid) continue;
      const [file = p.id, variant] = p.id.split("/");
      const e = m.get(file) ?? {
        id: p.id,
        part_number: p.part_number,
        label: partLabel(p, lang),
        variants: [],
        items: [],
        draft: false,
        builtin: p.builtin ?? false,
      };
      if (p.status === "draft") e.draft = true;
      if (variant) {
        e.variants.push(variant);
        e.items.push({ variant, number: partNumber(p), side: (p.side as Side | null) ?? sideOf(variant), name: partName(p, lang) });
      }
      m.set(file, e);
    }
    return [...m.entries()].map(([file, e]) => {
      if (e.items.length < 2) return { file, ...e, label: e.label + (e.part_number === file ? "" : `  (${file})`) };
      const p = (parts.data ?? []).find((x) => x.id === e.id);
      const numbers = [...new Set(e.items.map((i) => (i.side ? `${i.number} (${i.side})` : i.number)))].join(" / ");
      const name = commonName(e.items.map((i) => i.name));
      const own = e.items.some((i) => i.number === file) ? "" : `  (${file})`;
      return { file, ...e, label: [p?.vehicle_code, numbers, name].filter(Boolean).join(" · ") + own };
    });
  }, [parts.data]);
  // ?part=<file>/<variant> opens that part (link from the 日常点検 page)
  const [params, setParams] = useSearchParams();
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
  // a variant removed or undone: show the file's first one instead of a stale id (not while the list reloads:
  // a renamed variant is selected under its new id before the list has it)
  useEffect(() => {
    if (sel && variant && !parts.isFetching && !sel.variants.includes(variant)) setVariant(sel.variants[0] ?? null);
  }, [sel, variant, parts.isFetching]);
  const recipeId = sel ? (variant && sel.variants.includes(variant) ? `${sel.file}/${variant}` : sel.id) : null;
  const cur = sel?.items.find((i) => i.variant === (variant ?? sel.variants[0]));
  // the section of the part (?ptab=area opens 領域・ウィンドウ: links from the old 切り出しツール / 検査領域)
  const ptab = params.get("ptab") ?? "basic";
  const setPtab = (v: string | null) =>
    setParams(
      (p) => {
        p.set("ptab", v ?? "basic");
        return p;
      },
      { replace: true },
    );
  const [sample, setSample] = useState<string | null>(null); // live cameras or a saved merged image
  const [creating, setCreating] = useState(false); // the 新規 dialog
  const [published, setPublished] = useState<string | null>(null); // file just published (message)
  const [focus, setFocus] = useState<string | null>(null); // the window shown in the windows editor

  return (
    <Stack>
      <Title order={2}>{t("parts.title")}</Title>
      <Text size="sm" c="dimmed">
        {t("parts.help")}
      </Text>
      {parts.error && <Alert color="red">{errText(parts.error)}</Alert>}
      <Tabs defaultValue={params.get("tab") ?? "part"} keepMounted={false}>
        <Tabs.List mb="md">
          <Tabs.Tab value="part">{t("parts.tabPart")}</Tabs.Tab>
          <Tabs.Tab value="transfer">{t("parts.tabTransfer")}</Tabs.Tab>
          <Tabs.Tab value="assets">{t("parts.tabAssets")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="part">
          <Stack>
            <Group align="flex-end">
              <PartSelect
                label={t("parts.pick")}
                w={620}
                value={file}
                onChange={setFile}
                data={files.map((f) => ({ value: f.file, label: f.draft ? `[${t("newPart.draft")}] ${f.label}` : f.label }))}
              />
              <Button variant="light" leftSection={<IconFilePlus size={16} />} onClick={() => setCreating(true)}>
                {t("newPart.newButton")}
              </Button>
              {sel && !sel.builtin && (
                <DeletePartButton fileId={sel.file} label={sel.label} onDeleted={() => setFile(null)} />
              )}
              <DeletedPartsButton onRestored={(f) => setFile(f)} />
              {sel && sel.variants.length > 0 && (
                <Stack gap={2}>
                  <Text size="sm" fw={500}>
                    {t("parts.variant")}
                  </Text>
                  <SegmentedControl
                    value={variant ?? sel.variants[0]}
                    onChange={setVariant}
                    data={sel.items.map((i) => {
                      const side = i.side ? t(`parts.side.${i.side}`) : null;
                      const head = sideOf(i.variant) ? side : side ? `${i.variant} ${side}` : i.variant;
                      return { value: i.variant, label: `${head} · ${i.number}` };
                    })}
                    color={variantColor(variant) ?? (cur?.side ? SIDE_COLOR[cur.side] : undefined)}
                  />
                </Stack>
              )}
            </Group>
            {sel && cur && sel.items.length > 1 && (
              <Text size="sm" c="dimmed">
                {t("parts.fileHolds", {
                  file: sel.file,
                  list: sel.items
                    .map((i) => (i.side ? `${i.number} (${t(`parts.side.${i.side}`)})` : `${i.number} (${i.variant})`))
                    .join(" · "),
                  number: cur.number,
                  name: cur.name,
                })}
              </Text>
            )}
            {recipeId && sel && (
              <Tabs value={ptab} onChange={setPtab} variant="pills" keepMounted={false}>
                <Tabs.List mb="sm">
                  {(["basic", "area", "clips", "detect"] as const).map((k, i) => (
                    <Tabs.Tab key={k} value={k}>
                      {`${i + 1}. ${t(`parts.sec.${k}`)}`}
                    </Tabs.Tab>
                  ))}
                </Tabs.List>
                <Tabs.Panel value="basic">
                  <Stack>
                    {sel.draft && (
                      <Tinted color="orange">
                        <PartDraftCard
                          fileId={sel.file}
                          onRemoved={() => setFile(null)}
                          onPublished={() => setPublished(sel.file)}
                        />
                      </Tinted>
                    )}
                    {!sel.draft && published === sel.file && (
                      <Alert color="teal" icon={<IconRocket />} withCloseButton onClose={() => setPublished(null)}>
                        {t("draft.published", { file: sel.file })}
                      </Alert>
                    )}
                    <Tinted color="cyan">
                      <VariantsCard fileId={sel.file} onChanged={(v) => v && setVariant(v)} />
                    </Tinted>
                    <SimpleGrid cols={{ base: 1, xl: 2 }} spacing="md">
                      <Tinted color="grape">
                        <PartPictureCard recipeId={recipeId} />
                      </Tinted>
                      <Tinted color="yellow">
                        <PromptsCard recipeId={sel.id} />
                      </Tinted>
                    </SimpleGrid>
                  </Stack>
                </Tabs.Panel>
                <Tabs.Panel value="area">
                  <Stack>
                    <Text size="sm" c="dimmed">
                      {t("parts.areaFlow")}
                    </Text>
                    <CanvasSourcePicker value={sample} onChange={setSample} />
                    <Tinted color="teal">
                      <PartAreaCard sample={sample} part={recipeId} onPart={() => undefined} hidePicker />
                    </Tinted>
                    <Tinted color="indigo">
                      <Card withBorder>
                        <PartWindowsPanel part={recipeId} sample={sample} focus={focus} />
                      </Card>
                    </Tinted>
                    <Tinted color="orange">
                      <WindowChecksCard
                        recipeId={recipeId}
                        sample={sample}
                        onShowWindow={(step) => {
                          setFocus(step);
                          document.getElementById("part-windows")?.scrollIntoView({ behavior: "smooth" });
                        }}
                      />
                    </Tinted>
                  </Stack>
                </Tabs.Panel>
                <Tabs.Panel value="clips">
                  <Stack>
                    <Tinted color="teal">
                      <PartScaleCard recipeId={recipeId} />
                    </Tinted>
                    <Tinted color="blue">
                      <ClipChainCard recipeId={recipeId} />
                    </Tinted>
                    <Tinted color="orange">
                      <PartPitchCard recipeId={recipeId} />
                    </Tinted>
                  </Stack>
                </Tabs.Panel>
                <Tabs.Panel value="detect">
                  <Tinted color="pink">
                    <InferenceSettingsCard recipeId={recipeId} viewerLink />
                  </Tinted>
                </Tabs.Panel>
              </Tabs>
            )}
          </Stack>
        </Tabs.Panel>
        <Tabs.Panel value="transfer">
          <PartTransferPanel />
        </Tabs.Panel>
        <Tabs.Panel value="assets">
          <PartAssetsPanel />
        </Tabs.Panel>
      </Tabs>
      <NewPartModal
        opened={creating}
        onClose={() => setCreating(false)}
        onCreated={(f) => {
          setFile(f);
          setPtab("basic");
        }}
      />
    </Stack>
  );
}

function PromptsCard({ recipeId }: { recipeId: string }) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["part-operator", recipeId], queryFn: () => api.partOperator(recipeId) });
  return (
    <Card withBorder>
      <Stack>
        <Group gap="md" align="baseline" wrap="nowrap">
          <Title order={4} style={{ whiteSpace: "nowrap" }}>
            {t("parts.promptsTitle")}
          </Title>
          <Text size="sm" c="dimmed">
            {t("parts.promptsHelp")}
          </Text>
        </Group>
        {q.error && <Alert color="red">{errText(q.error)}</Alert>}
        {q.data && (
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            <PromptEditor recipeId={recipeId} kind="bundle" data={q.data} />
            <PromptEditor recipeId={recipeId} kind="pack" data={q.data} />
          </SimpleGrid>
        )}
        {q.data && <ResultHoldEditor recipeId={recipeId} data={q.data} />}
        {q.data?.timer && <PartTimerEditor recipeId={recipeId} timer={q.data.timer} />}
      </Stack>
    </Card>
  );
}

/** 検査 page: seconds the result of this part stays on screen (part file; else each PC's default). */
function ResultHoldEditor({ recipeId, data }: { recipeId: string; data: PartOperator }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const cur = data.result_hold;
  const [sec, setSec] = useState<number>(cur.seconds);
  useEffect(() => setSec(cur.seconds), [cur.seconds]);
  const save = useMutation({
    mutationFn: (b: { seconds?: number | null; pc_default?: boolean }) => api.setPartResultHold(recipeId, b),
    onSuccess: (d) => {
      qc.setQueryData(["part-operator", recipeId], d);
      void qc.invalidateQueries({ queryKey: ["production"] });
      void qc.invalidateQueries({ queryKey: ["part-pitch", recipeId] }); // undo count
      void qc.invalidateQueries({ queryKey: ["part-geometry"] });
    },
  });
  const show = (v: number) => (v === 0 ? t("parts.holdStay") : `${v}${t("settings.seconds")}`);
  return (
    <Card withBorder padding="sm">
      <Stack gap="xs">
        <Group gap="md" align="baseline" wrap="nowrap">
          <Text fw={700} style={{ whiteSpace: "nowrap" }}>
            {t("parts.holdTitle")}
          </Text>
          <Text size="xs" c="dimmed" style={{ flex: 1 }}>
            {t("parts.holdHelp")}
          </Text>
          {cur.local && <Badge color="orange">{t("parts.local")}</Badge>}
        </Group>
        <Group gap="xs" align="center">
          <NumberInput
            value={sec}
            min={0}
            max={600}
            step={0.5}
            decimalScale={1}
            suffix={t("settings.seconds")}
            onChange={(v) => setSec(Math.max(0, Number(v) || 0))}
            rightSection={sec === 0 ? <Text size="xs" c="dimmed" pr={28}>{t("parts.holdStay")}</Text> : undefined}
            rightSectionWidth={sec === 0 ? 130 : undefined}
            w={200}
          />
          <Button
            size="xs"
            leftSection={<IconDeviceFloppy size={14} />}
            disabled={sec === cur.seconds && !cur.local}
            loading={save.isPending}
            onClick={() => save.mutate({ seconds: sec })}
          >
            {t("parts.savedFile")}
          </Button>
          {cur.recipe_seconds != null && (
            <Button size="xs" variant="default" onClick={() => save.mutate({ pc_default: true })}>
              {t("parts.holdUsePc")}
            </Button>
          )}
          {cur.local && (
            <Button
              size="xs"
              variant="default"
              leftSection={<IconArrowBackUp size={14} />}
              onClick={() => save.mutate({ seconds: null })}
            >
              {t("parts.backToFile")}
            </Button>
          )}
          <Text size="xs" c="dimmed">
            {cur.recipe_seconds != null
              ? t("parts.holdFile", { v: show(cur.recipe_seconds) })
              : t("parts.holdPc", { s: cur.pc_seconds })}
          </Text>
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

/** 検査 page: the timer bar over the live view (part file; off by default, the seconds stay when off). */
function PartTimerEditor({ recipeId, timer }: { recipeId: string; timer: NonNullable<PartOperator["timer"]> }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [on, setOn] = useState(timer.enabled);
  const [sec, setSec] = useState<number>(timer.seconds);
  useEffect(() => {
    setOn(timer.enabled);
    setSec(timer.seconds);
  }, [timer.enabled, timer.seconds]);
  const save = useMutation({
    mutationFn: () => api.setPartTimer(recipeId, { enabled: on, seconds: sec }),
    onSuccess: (d) => {
      qc.setQueryData(["part-operator", recipeId], d);
      void qc.invalidateQueries({ queryKey: ["production"] });
      void qc.invalidateQueries({ queryKey: ["part-pitch", recipeId] }); // undo count
      void qc.invalidateQueries({ queryKey: ["part-geometry"] });
    },
  });
  return (
    <Card withBorder padding="sm">
      <Stack gap="xs">
        <Group gap="md" align="baseline" wrap="nowrap">
          <Text fw={700} style={{ whiteSpace: "nowrap" }}>
            {t("parts.timerTitle")}
          </Text>
          <Text size="xs" c="dimmed" style={{ flex: 1 }}>
            {t("parts.timerHelp")}
          </Text>
        </Group>
        <Group gap="md" align="center">
          <Switch label={t("parts.timerShow")} checked={on} onChange={(e) => setOn(e.currentTarget.checked)} />
          <NumberInput
            aria-label={t("parts.timerSeconds")}
            value={sec}
            min={1}
            max={3600}
            step={1}
            decimalScale={1}
            suffix={t("settings.seconds")}
            disabled={!on}
            onChange={(v) => setSec(Number(v) || 0)}
            w={150}
          />
          <Button
            size="xs"
            leftSection={<IconDeviceFloppy size={14} />}
            disabled={(on === timer.enabled && sec === timer.seconds) || sec < 1}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            {t("parts.savedFile")}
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
      void qc.invalidateQueries({ queryKey: ["part-pitch", recipeId] }); // undo count
      void qc.invalidateQueries({ queryKey: ["part-geometry"] });
    },
  });
  const dirty = cur.local || every !== (cur.every ?? 0) || (kind === "pack" && reset !== cur.reset_count);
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
        <Group gap="xs" align="center">
          <NumberInput
            value={every}
            min={0}
            max={100000}
            step={kind === "pack" ? 10 : 1}
            onChange={(v) => setEvery(Number(v) || 0)}
            rightSection={every === 0 ? <Text size="xs" c="dimmed" pr={28}>{t("parts.off")}</Text> : undefined}
            rightSectionWidth={every === 0 ? 70 : undefined}
            w={150}
          />
          {kind === "pack" && (
            <Checkbox
              label={t("parts.resetCount")}
              checked={reset}
              disabled={every === 0}
              onChange={(e) => setReset(e.currentTarget.checked)}
            />
          )}
        </Group>
        <Group gap="xs" align="center">
          <Button
            size="xs"
            leftSection={<IconDeviceFloppy size={14} />}
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate({ every, reset_count: kind === "pack" ? reset : null })}
          >
            {t("parts.savedFile")}
          </Button>
          {cur.local && (
            <Button
              size="xs"
              variant="default"
              leftSection={<IconArrowBackUp size={14} />}
              onClick={() => save.mutate({ every: null })}
            >
              {t("parts.backToFile")}
            </Button>
          )}
          <Text size="xs" c="dimmed">
            {t("parts.fileValue", { v: fileValue })}
          </Text>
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
