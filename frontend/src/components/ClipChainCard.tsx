// クリップ構成 (docs/WORKFLOW_DESIGN.md §3.2, §3.6, §5.4): the clip chain of one variant - clips and their expected
// types, the pitch segments, the checks per clip - edited as a list of operations. Every edit is previewed on the
// server (all lists of the part file change together), can be tried on an image (試す) and is saved into the part
// file as one change (元に戻す = the file's previous version).
//
// Layout: one grid that scrolls sideways as a whole. Row 1 = the chain (ends, clips, segments); one row per check
// below it, with its tick box straight under each clip. A check's name opens its panel (what it does, which clips,
// unsure clips, NG reason, on / off, checks that run after it) and its モデル (§5.5: the checkpoint linked to the
// check's slot on this PC; a check whose model is not ready cannot be switched on).
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  Code,
  Divider,
  Drawer,
  FileInput,
  Group,
  Image,
  Modal,
  NumberInput,
  ScrollArea,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import {
  IconArrowBackUp,
  IconArrowRight,
  IconChevronRight,
  IconDeviceFloppy,
  IconFileDiff,
  IconFocus2,
  IconHistory,
  IconPhoto,
  IconPlus,
  IconSchool,
  IconTrash,
  IconUpload,
  IconX,
} from "@tabler/icons-react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { localText, uiLang } from "@/i18n";
import { Link } from "react-router-dom";
import {
  api,
  type ClipChain,
  type ClipChainEdit,
  type ClipChainTest,
  type ClipCheck,
  type ClipColumn,
  type ClipHeight,
  type ClipModel,
  type ClipEnds,
  type ClipMarkItem,
  type ClipOp,
  type TestSource,
} from "@/api/client";
import {
  AddMarkModal,
  EditMarkModal,
  OrderMarkModal,
} from "@/components/MarkingModals";
import { ModelCompare } from "@/components/ModelCompare";
import { SaveTargetBadge } from "@/components/PartFileNote";
import { spanText } from "@/components/pitchSpan";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** "store/7a9fc04e8b0c-hanire.pt" -> "hanire.pt" (the registry keeps files under their SHA-256 prefix). */
const modelName = (file: string) =>
  file.replace(/^store\//, "").replace(/^[0-9a-f]{12}-/, "");
const range = (a: number, b: number) =>
  Array.from({ length: Math.max(0, b - a + 1) }, (_, i) => a + i);
const LABEL_W = 250; // the sticky first column (row names)
const CLIP_W = 112;
const SEG_W = 92;
const END_W = 54;
const PLUS_W = 24;

/** Add an operation. A repeated edit of the same value replaces the previous one; a switch flipped back to how
 * it was (測定しない, on / off) cancels out, so the draft never holds changes that change nothing. */
function pushOp(ops: ClipOp[], op: ClipOp): ClipOp[] {
  const last = ops[ops.length - 1];
  if (last && last.op === op.op) {
    if (
      (op.op === "nominal" && last.column === op.column) ||
      (op.op === "positions" && last.check === op.check) ||
      (op.op === "set_classes" && last.check === op.check) ||
      (op.op === "set_type" && last.clip === op.clip) ||
      op.op === "set_class" ||
      op.op === "ends"
    )
      return [...ops.slice(0, -1), op];
    if (
      ((op.op === "exclude" && last.segment === op.segment) ||
        (op.op === "enable_check" && last.check === op.check)) &&
      last.on !== op.on &&
      op.nominal === undefined
    )
      return ops.slice(0, -1);
  }
  return [...ops, op];
}

/** "operation 3 (exclude): msg" from the server -> which change, in words, and why. */
function opError(
  t: (k: string, o?: Record<string, unknown>) => string,
  e: unknown,
): { what: string; why: string } {
  const m = /^operation (\d+) \((\w+)\): ([\s\S]*)$/.exec(errText(e));
  if (!m) return { what: "", why: errText(e) };
  return {
    what: t("clipChain.opWhat", {
      n: m[1],
      op: t(`clipChain.ops.${m[2]}`, { defaultValue: m[2] }),
    }),
    why: m[3]!,
  };
}

/** 1, 2, 3, 5 -> "C1–C3, C5" */
function clipRanges(clips: number[]): string {
  const out: string[] = [];
  let i = 0;
  while (i < clips.length) {
    let j = i;
    while (j + 1 < clips.length && clips[j + 1] === clips[j]! + 1) j++;
    out.push(j > i ? `C${clips[i]}–C${clips[j]}` : `C${clips[i]}`);
    i = j + 1;
  }
  return out.join(", ");
}

type AddInit = { parent?: string; outcome?: "ok" | "ng" };
/** The marking dialog open: one on its own step, one of the clip order (its number), or a new one. */
type MarkOpen = { item: string } | { order: number } | { add: true };

export function ClipChainCard({ recipeId }: { recipeId: string }) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const qc = useQueryClient();
  const base = useQuery({
    queryKey: ["clip-chain", recipeId],
    queryFn: () => api.clipChain(recipeId),
  });
  const reasons = useQuery({ queryKey: ["reasons"], queryFn: api.reasons });
  const reasonText = (code: string) => {
    const r = reasons.data?.[code];
    return (localText(r, lang) ?? "") || code;
  };
  const [ops, setOps] = useState<ClipOp[]>([]);
  const [variantOnly, setVariantOnly] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const [adding, setAdding] = useState<AddInit | null>(null);
  const [panel, setPanel] = useState<string | null>(null);
  const [linking, setLinking] = useState<ClipCheck | null>(null);
  const [test, setTest] = useState<ClipChainTest | null>(null);
  const [heightOpen, setHeightOpen] = useState(false);
  const [markOpen, setMarkOpen] = useState<MarkOpen | null>(null);
  useEffect(() => {
    setOps([]);
    setVariantOnly(false);
    setTest(null);
    setPanel(null);
    setHeightOpen(false);
    setMarkOpen(null);
  }, [recipeId]);
  const reasonOptions = Object.keys(reasons.data ?? {}).map((code) => ({
    value: code,
    label: `${reasonText(code)} (${code})`,
  }));
  const edit: ClipChainEdit = { ops, variant_only: variantOnly };
  const preview = useQuery({
    queryKey: ["clip-chain-preview", recipeId, ops, variantOnly],
    queryFn: () => api.previewClipChain(recipeId, edit),
    enabled: ops.length > 0,
    retry: false,
    placeholderData: keepPreviousData,
  });
  const offText = ([step, codes]: [string, string[]]) => `${step} (${codes.map(reasonText).join(", ") || "—"})`;
  const dirty = ops.length > 0;
  const chain = dirty ? (preview.data?.chain ?? base.data) : base.data;
  const flagged = new Set(dirty ? (preview.data?.flagged ?? []) : []);
  const add = (op: ClipOp) => setOps((o) => pushOp(o, op));
  const refresh = () => {
    for (const k of [
      "clip-chain",
      "part-pitch",
      "production",
      "daily-check",
      "part-inference",
      "part-models",
      "models",
      "checkpoints",
      "part-status",
    ])
      void qc.invalidateQueries({ queryKey: [k] });
  };
  const save = useMutation({
    mutationFn: () => api.saveClipChain(recipeId, edit),
    onSuccess: (d) => {
      qc.setQueryData(["clip-chain", recipeId], d);
      setOps([]);
      refresh();
    },
  });
  const undo = useMutation({
    mutationFn: () => api.undoPartNominal(recipeId),
    onSuccess: () => {
      setOps([]);
      refresh();
    },
  });
  const failed = preview.error ? opError(t, preview.error) : null;
  const panelCheck = chain?.checks.find((c) => c.id === panel) ?? null;

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group gap="md" align="baseline" wrap="nowrap">
          <Title order={4} style={{ whiteSpace: "nowrap" }}>
            {t("clipChain.title")}
          </Title>
          <Text size="sm" c="dimmed" style={{ flex: 1 }}>
            {t("clipChain.help")}
          </Text>
          {dirty && (
            <Badge color="blue" variant="light">
              {t("clipChain.unsaved", { n: ops.length })}
            </Badge>
          )}
        </Group>
        {base.error && <Alert color="red">{errText(base.error)}</Alert>}
        {base.data && !base.data.available && (
          <Alert color="gray">{t("clipChain.none")}</Alert>
        )}
        {chain?.available && (
          <>
            <ChainInfo chain={chain} test={test} />
            <ClassControl chain={chain} onOp={add} />
            {chain.ends && <EndsControl ends={chain.ends} onOp={add} />}
            <ChainGrid
              chain={chain}
              flagged={flagged}
              test={test}
              onOp={add}
              reasonText={reasonText}
              onOpenCheck={setPanel}
              onAddCheck={() => setAdding({})}
              onOpenHeight={() => setHeightOpen(true)}
              onOpenMark={setMarkOpen}
            />
            <OtherColumns
              chain={chain}
              flagged={flagged}
              test={test}
              onOp={add}
            />
            {failed && (
              <Alert color="red" title={t("clipChain.opFailed")}>
                <Stack gap={6} align="flex-start">
                  {failed.what && (
                    <Text size="sm" fw={600}>
                      {failed.what}
                    </Text>
                  )}
                  <Text size="sm">{failed.why}</Text>
                  <Button
                    size="xs"
                    variant="default"
                    onClick={() => setOps((o) => o.slice(0, -1))}
                  >
                    {t("clipChain.dropLast")}
                  </Button>
                </Stack>
              </Alert>
            )}
            {flagged.size > 0 && (
              <Alert color="yellow" variant="light" py={6}>
                {t("clipChain.flagged", { cols: [...flagged].join(", ") })}
              </Alert>
            )}
            {dirty && Object.keys(preview.data?.switched_off ?? {}).length > 0 && (
              <Alert color="orange" py={6}>
                {t("clipChain.switchedOff", { list: Object.entries(preview.data?.switched_off ?? {}).map(offText).join(" / ") })}
              </Alert>
            )}
            <TestPanel
              recipeId={recipeId}
              chain={chain}
              edit={dirty ? edit : undefined}
              test={test}
              setTest={setTest}
              onTeach={add}
            />
            {dirty && (preview.data?.touched ?? []).length > 0 && (
              <Text size="xs" c="dimmed">
                {t("clipChain.allVariants", {
                  checks: (preview.data?.touched ?? []).join(", "),
                })}
              </Text>
            )}
            <Group gap="xs" align="center">
              <Button
                size="xs"
                color="blue"
                leftSection={<IconDeviceFloppy size={14} />}
                disabled={!dirty || !!preview.error || preview.isFetching}
                loading={save.isPending}
                onClick={() => {
                  const applies =
                    (preview.data?.applies_to ?? [])
                      .filter(Boolean)
                      .join(", ") || recipeId;
                  if (
                    window.confirm(
                      t("clipChain.saveConfirm", {
                        file: chain.part_file ?? "",
                        applies,
                      }),
                    )
                  )
                    save.mutate();
                }}
              >
                {t("partFile.saveFile")}
              </Button>
              <Button
                size="xs"
                variant="default"
                leftSection={<IconFileDiff size={14} />}
                disabled={!dirty || !preview.data}
                onClick={() => setShowDiff(true)}
              >
                {t("clipChain.diff")}
              </Button>
              <Button
                size="xs"
                variant="subtle"
                disabled={!dirty}
                onClick={() => setOps([])}
              >
                {t("parts.discard")}
              </Button>
              <Button
                size="xs"
                variant="default"
                leftSection={<IconArrowBackUp size={14} />}
                disabled={dirty || !chain.backups}
                loading={undo.isPending}
                onClick={() => {
                  if (window.confirm(t("parts.nominalUndoConfirm")))
                    undo.mutate();
                }}
              >
                {t("parts.nominalUndo", { n: chain.backups })}
              </Button>
              <SaveTargetBadge
                storage="part_file"
                appliesTo={
                  dirty
                    ? (preview.data?.applies_to ?? chain.applies_to)
                    : chain.applies_to
                }
              />
              {(base.data?.applies_to ?? []).filter(Boolean).length > 1 && (
                <Switch
                  size="sm"
                  label={t("partFile.variantOnly", {
                    v: recipeId.split("/")[1] ?? "",
                  })}
                  checked={variantOnly}
                  onChange={(e) => setVariantOnly(e.currentTarget.checked)}
                />
              )}
              <Text size="xs" c="dimmed">
                {t("parts.nominalWhere", { file: chain.part_file ?? "—" })}
              </Text>
            </Group>
            {(save.error || undo.error) && (
              <Text size="sm" c="red">
                {errText(save.error ?? undo.error)}
              </Text>
            )}
            <Modal
              opened={showDiff}
              onClose={() => setShowDiff(false)}
              title={t("clipChain.diff")}
              size="xl"
            >
              <ScrollArea.Autosize mah="70vh">
                <Code block>
                  {(preview.data?.diff ?? []).map((l, i) => (
                    <Text
                      key={i}
                      span
                      ff="monospace"
                      size="xs"
                      display="block"
                      c={
                        l.startsWith("+")
                          ? "green"
                          : l.startsWith("-")
                            ? "red"
                            : undefined
                      }
                    >
                      {l}
                    </Text>
                  ))}
                </Code>
              </ScrollArea.Autosize>
            </Modal>
            <CheckPanel
              recipeId={recipeId}
              chain={chain}
              check={panelCheck}
              dirty={dirty}
              onClose={() => setPanel(null)}
              onOp={add}
              reasonText={reasonText}
              onOpenCheck={setPanel}
              onAddAfter={(init) => setAdding(init)}
              onLink={setLinking}
            />
            {linking && (
              <LinkModelModal
                recipeId={recipeId}
                check={linking}
                slot={chain.classifiers.find((m) => m.name === linking.model)}
                onClose={() => setLinking(null)}
                onDone={() => {
                  setLinking(null);
                  refresh();
                }}
              />
            )}
            {heightOpen && (
              <HeightModal
                recipeId={recipeId}
                height={chain.height ?? null}
                onClose={() => setHeightOpen(false)}
                onOp={(op) => {
                  add(op);
                  setHeightOpen(false);
                }}
              />
            )}
            {markOpen && "add" in markOpen && (
              <AddMarkModal
                chain={chain}
                reasons={reasonOptions}
                onOp={(o) => o.forEach(add)}
                onClose={() => setMarkOpen(null)}
              />
            )}
            {markOpen &&
              "order" in markOpen &&
              chain.markings?.marks[markOpen.order] && (
                <OrderMarkModal
                  chain={chain}
                  n={markOpen.order}
                  onOp={(o) => o.forEach(add)}
                  onClose={() => setMarkOpen(null)}
                />
              )}
            {markOpen &&
              "item" in markOpen &&
              (() => {
                const m = chain.marks.find((x) => x.id === markOpen.item);
                return m ? (
                  <EditMarkModal
                    key={m.id}
                    chain={chain}
                    mark={m}
                    reasons={reasonOptions}
                    onOp={(o) => o.forEach(add)}
                    onClose={() => setMarkOpen(null)}
                  />
                ) : null;
              })()}
            {adding && (
              <AddCheckModal
                chain={chain}
                init={adding}
                onClose={() => setAdding(null)}
                onAdd={(op) => {
                  add(op);
                  setAdding(null);
                }}
              />
            )}
          </>
        )}
      </Stack>
    </Card>
  );
}

function ChainInfo({
  chain,
  test,
}: {
  chain: ClipChain;
  test: ClipChainTest | null;
}) {
  const { t } = useTranslation();
  return (
    <Group gap="xs">
      <Text size="sm" fw={600}>
        {t("clipChain.clips", { n: chain.clips })}
      </Text>
      {chain.detector && (
        <Text size="xs" c="dimmed">
          {t("clipChain.detector", { m: chain.detector.name })}
          {!chain.detector.classes && ` — ${t("clipChain.noClasses")}`}
        </Text>
      )}
      {!chain.types && (
        <Text size="xs" c="dimmed">
          ·{" "}
          {chain.markings
            ? t("clipChain.marksTypes")
            : t("clipChain.noTypes")}
        </Text>
      )}
      {test && test.detected !== chain.clips && (
        <Badge color="orange" variant="light">
          {t("clipChain.countDiffers", {
            found: test.detected,
            n: chain.clips,
          })}
        </Badge>
      )}
    </Group>
  );
}

/** 検出するもの: the class of the clip detector that this part's clips are, for every clip at once. A part copied
 * from another one still asks for that part's classes: they are named here, with the way to take them out. */
function ClassControl({
  chain,
  onOp,
}: {
  chain: ClipChain;
  onOp: (op: ClipOp) => void;
}) {
  const { t } = useTranslation();
  const classes = chain.detector?.classes;
  const types = chain.types ?? chain.markings?.clip_types ?? null;
  if (!classes || (!types && !chain.keep)) return null;
  const idOf = (c: number | string) =>
    Object.entries(classes).find(([id, name]) =>
      typeof c === "number" ? id === String(c) : name === c,
    )?.[0] ?? null;
  const used = [...new Set((types ?? chain.keep ?? []).map(idOf))];
  const stale = chain.stale_classes ?? []; // (a server started before this field existed)
  const nameOf = (c: number | string) => (typeof c === "number" ? (classes[c] ?? c) : c);
  const looked = [...new Set([...(types ?? []), ...(chain.keep ?? []), ...stale].map(nameOf))];
  const drop = (c: number | string) => onOp({ op: "drop_class", type: c });
  return (
    <Stack gap="xs">
      <Group gap="sm" align="center" wrap="wrap">
        <Text size="sm" fw={600}>
          {t("clipChain.classTitle")}
        </Text>
        <Select
          size="xs"
          w={220}
          aria-label={t("clipChain.classTitle")}
          data={Object.entries(classes).map(([id, name]) => ({
            value: id,
            label: name,
          }))}
          value={used.length === 1 ? used[0] : null}
          placeholder={
            used.includes(null)
              ? t("clipChain.classChoose")
              : t("clipChain.classMixed")
          }
          allowDeselect={false}
          onChange={(v) => v !== null && onOp({ op: "set_class", type: Number(v) })}
        />
        <Text size="xs" c="dimmed">
          {t("clipChain.classHelp")}
        </Text>
      </Group>
      {looked.length > 1 && (
        <Group gap="xs" align="center" wrap="wrap">
          <Text size="sm">{t("clipChain.dropTitle")}</Text>
          {looked.map((c) => (
            <Button
              key={c}
              size="compact-xs"
              variant="default"
              rightSection={<IconX size={12} />}
              aria-label={t("clipChain.dropOne", { c })}
              onClick={() => drop(c)}
            >
              {c}
            </Button>
          ))}
          <Text size="xs" c="dimmed">
            {t("clipChain.dropHelp")}
          </Text>
        </Group>
      )}
      {stale.length > 0 && (
        <Alert color="red" title={t("clipChain.staleTitle")}>
          <Stack gap={6} align="flex-start">
            <Text size="sm">
              {t("clipChain.staleText", {
                old: stale.join(", "),
                has: Object.values(classes).join(", "),
              })}
            </Text>
            {used.includes(null) ? (
              <>
                <Text size="sm">{t("clipChain.staleChoose")}</Text>
                {looked.length > stale.length && (
                  <Group gap="xs">
                    {stale.map((c) => (
                      <Button key={c} size="xs" color="red" onClick={() => drop(c)}>
                        {t("clipChain.dropClips", { c, n: (types ?? []).filter((x) => x === c).length })}
                      </Button>
                    ))}
                  </Group>
                )}
              </>
            ) : (
              <Button size="xs" color="red" onClick={() => onOp({ op: "set_class" })}>
                {t("clipChain.staleClean", { old: stale.join(", ") })}
              </Button>
            )}
          </Stack>
        </Alert>
      )}
    </Stack>
  );
}

/** 端の検出: how both part ends are found - the end keypoint model, or where the segmentation mask ends
 * (scanning outward from the outermost clip, legacy 658217UA0A / UJ0A). */
function EndsControl({
  ends,
  onOp,
}: {
  ends: ClipEnds;
  onOp: (op: ClipOp) => void;
}) {
  const { t } = useTranslation();
  const [yOff, setYOff] = useState<number | string>(ends.y_offset);
  useEffect(() => setYOff(ends.y_offset), [ends.y_offset]);
  const canKp = ends.keypoint !== null;
  const canMask = ends.mask_steps.length > 0;
  if (ends.method === "other" || (!canKp && !canMask)) return null;
  const model = ends.method === "mask" ? ends.mask_model : ends.keypoint_model;
  const steps =
    ends.method === "mask" ? ends.edge : ends.keypoint;
  return (
    <Group gap="sm" align="center" wrap="wrap">
      <Text size="sm" fw={600}>
        {t("clipChain.endsTitle")}
      </Text>
      <SegmentedControl
        size="xs"
        value={ends.method}
        onChange={(m) =>
          onOp(
            m === "mask"
              ? { op: "ends", method: "mask", y_offset: Number(yOff) || 0 }
              : { op: "ends", method: "keypoint" },
          )
        }
        data={[
          { value: "keypoint", label: t("clipChain.endsKeypoint"), disabled: !canKp },
          { value: "mask", label: t("clipChain.endsMask"), disabled: !canMask },
        ]}
      />
      {ends.method === "mask" && (
        <NumberInput
          size="xs"
          w={150}
          label={t("clipChain.endsYOffset")}
          description={t("clipChain.endsYOffsetHelp")}
          value={yOff}
          min={-2000}
          max={2000}
          step={10}
          allowDecimal={false}
          onChange={setYOff}
          onBlur={() => {
            const v = Number(yOff) || 0;
            if (v !== ends.y_offset) onOp({ op: "ends", method: "mask", y_offset: v });
          }}
        />
      )}
      <Text size="xs" c="dimmed" style={{ flex: 1, minWidth: 260 }}>
        {t(ends.method === "mask" ? "clipChain.endsMaskHelp" : "clipChain.endsKeypointHelp", {
          masks: ends.mask_steps.join(", "),
        })}
        {steps && ` (${steps.join(" / ")})`}
        {model && model.status !== "ok" && ` — ${t("clipChain.endsNoModel", { m: model.name })}`}
      </Text>
    </Group>
  );
}

// ------------------------------------------------------------------------------------------------
// The grid: chain row + one row per check, columns shared
// ------------------------------------------------------------------------------------------------
type El =
  | { kind: "end"; side: "L" | "R" }
  | { kind: "plus"; after: number }
  | { kind: "clip"; k: number }
  | { kind: "seg"; key: string; inner: number | null };

const WIDTH: Record<El["kind"], number> = {
  end: END_W,
  plus: PLUS_W,
  clip: CLIP_W,
  seg: SEG_W,
};

function elements(chain: ClipChain): El[] {
  const n = chain.clips;
  const els: El[] = [];
  if (chain.has_start)
    els.push(
      { kind: "end", side: "L" },
      { kind: "seg", key: "L-C1", inner: null },
    );
  els.push({ kind: "plus", after: 0 });
  for (const k of range(1, n)) {
    els.push({ kind: "clip", k }, { kind: "plus", after: k });
    if (k < n) els.push({ kind: "seg", key: `C${k}-C${k + 1}`, inner: k });
  }
  if (chain.has_end)
    els.push(
      { kind: "seg", key: `C${n}-R`, inner: null },
      { kind: "end", side: "R" },
    );
  return els;
}

/** Parents first, each check's children right under it (with their depth). */
function orderChecks(checks: ClipCheck[]): { c: ClipCheck; depth: number }[] {
  const byId = new Map(checks.map((c) => [c.id, c]));
  const out: { c: ClipCheck; depth: number }[] = [];
  const visit = (c: ClipCheck, depth: number) => {
    if (out.some((x) => x.c === c) || depth > 10) return;
    out.push({ c, depth });
    checks.filter((x) => x.parent === c.id).forEach((x) => visit(x, depth + 1));
  };
  checks
    .filter((c) => !c.parent || !byId.has(c.parent))
    .forEach((c) => visit(c, 0));
  return out;
}

function typeName(
  chain: ClipChain,
  ty: number | string | null | undefined,
): string {
  if (ty === null || ty === undefined) return "—";
  if (typeof ty === "number")
    return chain.detector?.classes?.[ty] ?? String(ty);
  return ty;
}

/** What a check looks at, in words: "全クリップ" / "C1–C3, C5" / "hanire が OK のクリップのうち C1". */
function targetText(
  t: (k: string, o?: Record<string, unknown>) => string,
  c: ClipCheck,
): string {
  const which = c.all_clips
    ? t("clipChain.allClipsShort")
    : c.clips.length === 0
      ? t("clipChain.noClipsShort")
      : clipRanges(c.clips);
  if (!c.parent) return which;
  const from = t(`clipChain.from_${c.after ?? "ok"}`, { p: c.parent });
  return c.after === "uncertain" ? from : `${from} · ${which}`;
}

function ChainGrid({
  chain,
  flagged,
  test,
  onOp,
  reasonText,
  onOpenCheck,
  onAddCheck,
  onOpenHeight,
  onOpenMark,
}: {
  chain: ClipChain;
  flagged: Set<string>;
  test: ClipChainTest | null;
  onOp: (op: ClipOp) => void;
  reasonText: (code: string) => string;
  onOpenCheck: (id: string) => void;
  onAddCheck: () => void;
  onOpenHeight: () => void;
  onOpenMark: (m: MarkOpen) => void;
}) {
  const { t } = useTranslation();
  const n = chain.clips;
  const els = elements(chain);
  const cols = new Map(chain.columns.map((c) => [c.key, c]));
  const rows = orderChecks(chain.checks);
  const found = test && test.detected === n ? test.clips : null;
  const template = `${LABEL_W}px ${els.map((e) => `${WIDTH[e.kind]}px`).join(" ")}`;
  const sticky = {
    position: "sticky" as const,
    left: 0,
    zIndex: 2,
    background: "var(--mantine-color-body)",
    borderRight: "1px solid var(--mantine-color-default-border)",
  };
  const rowLine = {
    borderTop: "1px solid var(--mantine-color-default-border)",
  };
  const classes = chain.detector?.classes;
  // clips and markings checked in one order: the clip entries of that order are the clip types
  const marks = chain.markings;
  const clipTypes = chain.types ?? marks?.clip_types ?? null;
  const typeData = classes
    ? Object.entries(classes).map(([id, name]) => ({
        value: chain.type_by === "id" ? id : name,
        label: name,
      }))
    : null;

  const chainCell = (e: El, i: number): ReactNode => {
    if (e.kind === "end")
      return (
        <Box key={i} p={4} style={{ alignSelf: "center" }}>
          <Text
            size="xs"
            ta="center"
            c="dimmed"
            p={4}
            bg="var(--mantine-color-default-hover)"
            style={{ borderRadius: 4 }}
          >
            {e.side === "L" ? t("parts.spanLeft") : t("parts.spanRight")}
          </Text>
        </Box>
      );
    if (e.kind === "plus")
      return (
        <Box key={i} style={{ alignSelf: "center", textAlign: "center" }}>
          <Tooltip
            label={
              e.after === 0
                ? t("clipChain.addFirst")
                : t("clipChain.addAfter", { k: e.after })
            }
          >
            <Button
              size="compact-xs"
              variant="subtle"
              px={2}
              onClick={() => onOp({ op: "add_clip", after: e.after })}
            >
              <IconPlus size={12} />
            </Button>
          </Tooltip>
        </Box>
      );
    if (e.kind === "seg") {
      const col = cols.get(e.key);
      const excluded = e.inner !== null && chain.exclude.includes(e.inner);
      const measured = test?.measured[e.key];
      return (
        <Stack key={i} gap={2} align="center" justify="center" px={2} py={4}>
          {col ? (
            <NominalInput col={col} flagged={flagged.has(e.key)} onOp={onOp} />
          ) : (
            <Text size="xs" c="dimmed" ta="center" lh={1.2}>
              {excluded ? t("clipChain.notMeasured") : t("clipChain.trimmed")}
            </Text>
          )}
          {measured !== undefined && (
            <Text
              size="xs"
              ff="monospace"
              c={measured === null ? "dimmed" : undefined}
            >
              {measured === null ? "—" : measured.toFixed(1)}
            </Text>
          )}
          <Box
            h={0}
            w="100%"
            style={{
              borderTop: col
                ? "2px solid var(--mantine-color-blue-5)"
                : "2px dashed var(--mantine-color-gray-6)",
            }}
          />
          {e.inner !== null && (col || excluded) && (
            <Tooltip label={t("clipChain.skipHelp")}>
              <Checkbox
                size="xs"
                label={t("clipChain.skip")}
                checked={excluded}
                onChange={(ev) =>
                  onOp({
                    op: "exclude",
                    segment: e.inner,
                    on: ev.currentTarget.checked,
                  })
                }
                styles={{ label: { fontSize: 14, paddingLeft: 4 } }}
              />
            </Tooltip>
          )}
        </Stack>
      );
    }
    const k = e.k;
    const f = found?.[k - 1];
    const want = clipTypes?.[k - 1];
    const wrong =
      f &&
      want !== undefined &&
      want !== null &&
      f.cls !== want &&
      f.name !== want;
    return (
      <Box key={i} p={3}>
        <Card withBorder padding={6} h="100%">
          <Stack gap={4}>
            <Group justify="space-between" wrap="nowrap">
              <Text fw={700} size="sm">
                C{k}
              </Text>
              <Tooltip label={t("clipChain.removeClip", { k })}>
                <Button
                  size="compact-xs"
                  variant="subtle"
                  color="red"
                  px={2}
                  disabled={n < 2}
                  onClick={() => {
                    if (window.confirm(t("clipChain.removeConfirm", { k })))
                      onOp({ op: "remove_clip", clip: k });
                  }}
                >
                  <IconX size={12} />
                </Button>
              </Tooltip>
            </Group>
            {clipTypes && typeData ? (
              <Select
                size="xs"
                data={typeData}
                value={
                  want === null || want === undefined ? null : String(want)
                }
                allowDeselect={false}
                comboboxProps={{ width: 200 }}
                title={
                  want === null || want === undefined
                    ? ""
                    : `${typeName(chain, want)} (${want})`
                }
                onChange={(v) =>
                  v !== null &&
                  onOp({
                    op: "set_type",
                    clip: k,
                    type: chain.type_by === "id" ? Number(v) : v,
                  })
                }
              />
            ) : (
              clipTypes && (
                <Text size="xs" ff="monospace">
                  {typeName(chain, want)}
                </Text>
              )
            )}
            {f && (
              <Text size="xs" c={wrong ? "red" : "dimmed"} truncate>
                {f.name} {f.conf.toFixed(2)}
              </Text>
            )}
          </Stack>
        </Card>
      </Box>
    );
  };

  const height = chain.height;
  const heightCell = (h: ClipHeight, e: El, i: number): ReactNode => {
    if (e.kind !== "clip") return <Box key={`h-${i}`} style={rowLine} />;
    const key = `${h.id}@C${e.k}`;
    const col = cols.get(key);
    const measured = test?.measured[key];
    const ok = test?.heights.find((x) => x.clip === e.k)?.ok;
    return (
      <Stack
        key={`h-${i}`}
        gap={2}
        align="center"
        justify="center"
        style={rowLine}
        py={4}
      >
        {col && (
          <NominalInput col={col} flagged={flagged.has(key)} onOp={onOp} />
        )}
        {measured !== undefined && (
          <Text
            size="xs"
            ff="monospace"
            fw={700}
            c={
              measured === null || ok === false
                ? "red"
                : ok
                  ? "teal"
                  : undefined
            }
          >
            {measured === null ? t("clipChain.heightNoKp") : measured.toFixed(1)}
          </Text>
        )}
      </Stack>
    );
  };

  // markings row: the expected clip type under each clip, the expected marking in its gap (0 = before C1,
  // k = between Ck and Ck+1), and the markings 試す found there
  const gapOf = (e: El): number | null =>
    e.kind === "plus"
      ? e.after
      : e.kind !== "seg"
        ? null
        : e.inner !== null
          ? e.inner
          : e.key.startsWith("L-")
            ? 0
            : n;
  const hasSeg = (g: number) =>
    els.some((x) => x.kind === "seg" && gapOf(x) === g);
  const markFound = found ? (test?.marks ?? []) : null;
  const markResult = (id: string) =>
    test?.mark_results.find((r) => r.id === id) ?? null;
  const gapItems = chain.marks.filter((m) => m.kind === "gap");
  const windowItems = chain.marks.filter((m) => m.kind === "window");
  const showMarks = !!marks || chain.marks.length > 0;
  /** One marking as a chip: its class, how it is judged, and what 試す found. */
  const markChip = (m: ClipMarkItem) => {
    const r = markResult(m.id);
    const col = m.column ? cols.get(m.column) : undefined;
    return (
      <Tooltip
        key={m.id}
        multiline
        w={300}
        label={`${m.id}: ${m.classes.map(String).join(" / ")}${m.wrong.length ? ` · ${t("clipChain.markWrong")}: ${m.wrong.join(" / ")}` : ""}`}
      >
        <UnstyledButton
          onClick={() => onOpenMark({ item: m.id })}
          px={4}
          py={2}
          maw={SEG_W - 4}
          style={{
            borderRadius: 4,
            background: "var(--mantine-color-cyan-light)",
            opacity: m.enabled ? 1 : 0.6,
          }}
        >
          <Text
            size="xs"
            fw={700}
            ta="center"
            c="cyan.3"
            style={{ overflowWrap: "anywhere" }}
          >
            {m.classes.map(String).join(" / ")}
          </Text>
          <Text size="xs" ta="center" c="dimmed" lh={1.2}>
            {col
              ? `${col.nominal} ± ${col.tol ?? "?"}`
              : t("clipChain.markPresence").split(" ")[0]}
          </Text>
          {r && (
            <Text
              size="xs"
              ta="center"
              fw={700}
              c={r.found && !r.wrong ? "teal" : "red"}
            >
              {r.wrong
                ? t("clipChain.markWrongFound")
                : r.found
                  ? r.value != null
                    ? r.value.toFixed(1)
                    : t("clipChain.markFoundOk")
                  : t("clipChain.markFoundNg")}
            </Text>
          )}
        </UnstyledButton>
      </Tooltip>
    );
  };
  const markCell = (e: El, i: number): ReactNode => {
    if (e.kind === "clip") return <Box key={`m-${i}`} style={rowLine} />;
    const g = gapOf(e);
    if (g === null || (e.kind === "plus" && hasSeg(g)))
      return <Box key={`m-${i}`} style={rowLine} />;
    const want = (marks?.marks ?? [])
      .map((x, j) => ({ ...x, j }))
      .filter((x) => x.gap === g);
    const items = gapItems.filter((m) => m.gap === g);
    const got = markFound?.filter((x) => x.gap === g) ?? [];
    const wantNames = want.map((x) => typeName(chain, x.type));
    return (
      <Stack
        key={`m-${i}`}
        gap={2}
        align="center"
        justify="center"
        style={rowLine}
        py={4}
      >
        {want.map((w) => (
          <Tooltip key={`o-${w.j}`} label={t("clipChain.markOrderHelp")} multiline w={320}>
            <UnstyledButton
              onClick={() => onOpenMark({ order: w.j })}
              px={4}
              maw={SEG_W - 4}
              style={{ borderRadius: 4, background: "var(--mantine-color-grape-light)" }}
            >
              <Text
                size="xs"
                fw={700}
                ta="center"
                c="grape.3"
                style={{ overflowWrap: "anywhere" }}
              >
                {typeName(chain, w.type)}
              </Text>
            </UnstyledButton>
          </Tooltip>
        ))}
        {got.map((x, j) => (
          <Text
            key={`f-${j}`}
            size="xs"
            ta="center"
            maw={SEG_W - 4}
            style={{ overflowWrap: "anywhere" }}
            c={wantNames.includes(x.name) ? "teal" : "red"}
          >
            {x.name} {x.conf.toFixed(2)}
          </Text>
        ))}
        {markFound && want.length > 0 && got.length === 0 && (
          <Text size="xs" c="red">
            {t("clipChain.marksNone")}
          </Text>
        )}
        {items.map(markChip)}
      </Stack>
    );
  };

  const checkCell = (row: ClipCheck, e: El, i: number): ReactNode => {
    if (e.kind !== "clip") return <Box key={i} style={rowLine} />;
    const k = e.k;
    const second = row.after === "uncertain";
    const on = row.clips.includes(k);
    const r = found?.[k - 1]?.checks.find((s) => s.check === row.id);
    return (
      <Stack
        key={i}
        gap={0}
        align="center"
        justify="center"
        style={rowLine}
        py={4}
      >
        <Checkbox
          size="sm"
          checked={on}
          disabled={second}
          aria-label={`${row.id} C${k}`}
          onChange={(ev) => {
            const next = ev.currentTarget.checked
              ? [...row.clips, k].sort((a, b) => a - b)
              : row.clips.filter((x) => x !== k);
            onOp({ op: "positions", check: row.id, clips: next });
          }}
        />
        {r && (
          <Tooltip
            label={`${r.label ?? ""} ${r.conf?.toFixed(2) ?? ""} → ${r.final}`}
          >
            <Text
              size="sm"
              fw={800}
              c={
                r.outcome === "OK"
                  ? "teal"
                  : r.outcome === "NG"
                    ? "red"
                    : "orange"
              }
            >
              {r.outcome === "OK" ? "✓" : r.outcome === "NG" ? "✗" : "?"}
            </Text>
          </Tooltip>
        )}
      </Stack>
    );
  };

  return (
    <Stack gap={6}>
      <CheckFlow chain={chain} onOpenCheck={onOpenCheck} />
      <ScrollArea type="auto" offsetScrollbars>
        <Box
          style={{
            display: "grid",
            gridTemplateColumns: template,
            width: "max-content",
          }}
        >
          {/* chain row */}
          <Stack gap={2} justify="center" p={6} style={sticky}>
            <Text size="sm" fw={700}>
              {t("clipChain.rowChain")}
            </Text>
            <Text size="xs" c="dimmed">
              {t("clipChain.rowChainHelp")}
            </Text>
          </Stack>
          {els.map(chainCell)}
          {/* markings: in a gap of the chain (the clip order's and their own) and in windows */}
          {showMarks && [
            <Stack
              key="l-marks"
              gap={2}
              p={6}
              style={{
                ...sticky,
                ...rowLine,
                opacity: !marks || marks.enabled ? 1 : 0.65,
              }}
            >
              <Group gap={6} wrap="nowrap">
                <Text size="sm" fw={700}>
                  {t("clipChain.marksRow")}
                </Text>
                {marks && !marks.enabled && (
                  <Badge size="xs" color="gray" variant="filled">
                    {t("clipChain.off")}
                  </Badge>
                )}
                {found && test?.order_ok != null && (
                  <Badge
                    size="xs"
                    color={test.order_ok ? "teal" : "red"}
                    variant="light"
                  >
                    {test.order_ok
                      ? t("clipChain.marksOrderOk")
                      : t("clipChain.marksOrderNg")}
                  </Badge>
                )}
              </Group>
              <Text size="xs" c="dimmed">
                {t("clipChain.marksRowHelp")}
              </Text>
              {marks && marks.rules.length > 0 && (
                <Tooltip
                  label={marks.rules.map((r) => r.when).join(" / ")}
                >
                  <Text size="xs" c="red.4" lineClamp={2}>
                    NG →{" "}
                    {[...new Set(marks.rules.map((r) => r.reason))]
                      .map(reasonText)
                      .join(" / ")}
                  </Text>
                </Tooltip>
              )}
              {marks && marks.color_rules.length > 0 && (
                <Tooltip
                  multiline
                  w={360}
                  label={marks.color_rules.map((r) => r.when).join(" / ")}
                >
                  <Text size="xs" c="red.4" lineClamp={2}>
                    {t("clipChain.marksColor")}: NG →{" "}
                    {[...new Set(marks.color_rules.map((r) => r.reason))]
                      .map(reasonText)
                      .join(" / ")}
                  </Text>
                </Tooltip>
              )}
              {chain.marks.length > 0 && (
                <Text size="xs" c="red.4" lineClamp={2}>
                  NG →{" "}
                  {[
                    ...new Set(
                      chain.marks.flatMap((m) => m.rules.map((r) => r.reason)),
                    ),
                  ]
                    .map(reasonText)
                    .join(" / ")}
                </Text>
              )}
              {windowItems.length > 0 && (
                <Stack gap={2} align="flex-start">
                  <Text size="xs" c="dimmed">
                    {t("clipChain.markWindowsLabel")}
                  </Text>
                  <Group gap={4}>{windowItems.map(markChip)}</Group>
                </Stack>
              )}
            </Stack>,
            ...els.map((e, i) => markCell(e, i)),
          ]}
          {/* clip heights: one nominal per clip, under the clip */}
          {height && [
            <UnstyledButton
              key="l-height"
              onClick={onOpenHeight}
              p={6}
              style={{ ...sticky, ...rowLine }}
            >
              <Stack gap={2}>
                <Group gap={6} wrap="nowrap">
                  <Text size="sm" fw={700}>
                    {t("clipChain.heightRow")}
                  </Text>
                  {height.model.status !== "ok" && (
                    <Badge size="xs" color="red" variant="light">
                      {t("clipChain.model_missing")}
                    </Badge>
                  )}
                  <IconChevronRight
                    size={14}
                    style={{ marginLeft: "auto", flex: "none" }}
                  />
                </Group>
                <Text size="xs" c="dimmed" lineClamp={1}>
                  {t(`clipChain.heightRef_${height.reference}`)} ·{" "}
                  {t("clipChain.heightRowHelp")}
                </Text>
              </Stack>
            </UnstyledButton>,
            ...els.map((e, i) => heightCell(height, e, i)),
          ]}
          {/* one row per check */}
          {rows.map(({ c, depth }) => {
            const skipped = test?.skipped.includes(c.id);
            return [
              <UnstyledButton
                key={`l-${c.id}`}
                onClick={() => onOpenCheck(c.id)}
                p={6}
                pl={6 + depth * 18}
                style={{ ...sticky, ...rowLine, opacity: c.enabled ? 1 : 0.65 }}
              >
                <Group gap={4} wrap="nowrap" align="flex-start">
                  {depth > 0 && (
                    <Text size="sm" c="dimmed" lh={1.4}>
                      ↳
                    </Text>
                  )}
                  <Stack gap={2} style={{ minWidth: 0, flex: 1 }}>
                    <Group gap={6} wrap="nowrap">
                      <Text size="sm" fw={700} truncate>
                        {c.id}
                      </Text>
                      {!c.enabled && (
                        <Badge size="xs" color="gray" variant="filled">
                          {t("clipChain.off")}
                        </Badge>
                      )}
                      {c.model_state !== "ok" && (
                        <Badge
                          size="xs"
                          color={c.model_state === "classes" ? "orange" : "red"}
                          variant="light"
                        >
                          {t(`clipChain.model_${c.model_state}`)}
                        </Badge>
                      )}
                      {skipped && (
                        <Badge size="xs" color="orange">
                          {t("clipChain.skippedCount")}
                        </Badge>
                      )}
                      <IconChevronRight
                        size={14}
                        style={{ marginLeft: "auto", flex: "none" }}
                      />
                    </Group>
                    <Text size="xs" c="dimmed" lineClamp={1}>
                      {targetText(t, c)}
                    </Text>
                    {c.reasons.length > 0 && (
                      <Text size="xs" c="red.4" lineClamp={1}>
                        NG → {c.reasons.map(reasonText).join(" / ")}
                      </Text>
                    )}
                  </Stack>
                </Group>
              </UnstyledButton>,
              ...els.map((e, i) => checkCell(c, e, i)),
            ];
          })}
          {/* add a check */}
          <Box p={6} style={{ ...sticky, ...rowLine }}>
            <Button
              size="xs"
              variant="light"
              leftSection={<IconPlus size={14} />}
              onClick={onAddCheck}
            >
              {t("clipChain.addCheck")}
            </Button>
            {!height && (
              <Button
                size="xs"
                variant="subtle"
                mt={6}
                leftSection={<IconPlus size={14} />}
                onClick={onOpenHeight}
              >
                {t("clipChain.heightAdd")}
              </Button>
            )}
            <Button
              size="xs"
              variant="subtle"
              mt={6}
              display="block"
              leftSection={<IconPlus size={14} />}
              onClick={() => onOpenMark({ add: true })}
            >
              {t("clipChain.marksAdd")}
            </Button>
          </Box>
          {els.map((_, i) => (
            <Box key={`a-${i}`} style={rowLine} />
          ))}
        </Box>
      </ScrollArea>
      {rows.length === 0 && (
        <Text size="xs" c="dimmed">
          {t("clipChain.noChecks")}
        </Text>
      )}
    </Stack>
  );
}

/** 検査の流れ: each check and the checks that run after it, as one readable line per chain of checks. */
function CheckFlow({
  chain,
  onOpenCheck,
}: {
  chain: ClipChain;
  onOpenCheck: (id: string) => void;
}) {
  const { t } = useTranslation();
  if (!chain.checks.length) return null;
  const rows = orderChecks(chain.checks);
  const chip = (c: ClipCheck) => (
    <Button
      key={c.id}
      size="compact-xs"
      variant={c.enabled ? "light" : "default"}
      color={c.enabled ? "blue" : "gray"}
      onClick={() => onOpenCheck(c.id)}
    >
      {c.id}
      {!c.enabled && ` (${t("clipChain.off")})`}
    </Button>
  );
  return (
    <Group gap={6} wrap="wrap">
      <Text size="xs" fw={600} c="dimmed">
        {t("clipChain.flow")}
      </Text>
      <Badge size="sm" variant="outline" color="gray">
        {t("clipChain.flowClips", { n: chain.clips })}
      </Badge>
      {rows.map(({ c, depth }) => (
        <Group key={c.id} gap={4} wrap="nowrap">
          <IconArrowRight size={12} />
          {depth > 0 && (
            <Badge
              size="xs"
              variant="dot"
              color={
                c.after === "ng" ? "red" : c.after === "ok" ? "teal" : "orange"
              }
            >
              {t(`clipChain.flowAfter_${c.after ?? "ok"}`, { p: c.parent })}
            </Badge>
          )}
          {chip(c)}
        </Group>
      ))}
    </Group>
  );
}

function NominalInput({
  col,
  flagged,
  onOp,
}: {
  col: ClipColumn;
  flagged: boolean;
  onOp: (op: ClipOp) => void;
}) {
  const { t } = useTranslation();
  const [v, setV] = useState<number | string>(col.nominal);
  useEffect(() => setV(col.nominal), [col.nominal, col.key]);
  const commit = () => {
    const x = Number(v);
    if (Number.isFinite(x) && Math.abs(x - col.nominal) > 1e-9)
      onOp({ op: "nominal", column: col.key, value: x });
  };
  return (
    <Tooltip
      label={`${col.label} · ${col.key}${flagged ? ` · ${t("clipChain.checkValue")}` : ""}`}
    >
      <NumberInput
        size="xs"
        w={SEG_W - 14}
        min={0}
        max={100000}
        decimalScale={3}
        hideControls
        value={v}
        onChange={setV}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && commit()}
        styles={{
          input: {
            textAlign: "center",
            fontFamily: "monospace",
            fontWeight: 700,
            background: flagged
              ? "var(--mantine-color-yellow-light)"
              : undefined,
            borderColor: flagged
              ? "var(--mantine-color-yellow-filled)"
              : undefined,
          },
        }}
      />
    </Tooltip>
  );
}

/** Columns that are not clip segments: appended measurements (型部), per-clip tables, TOTAL. */
function OtherColumns({
  chain,
  flagged,
  test,
  onOp,
}: {
  chain: ClipChain;
  flagged: Set<string>;
  test: ClipChainTest | null;
  onOp: (op: ClipOp) => void;
}) {
  const { t } = useTranslation();
  const hid = chain.height?.id;
  const other = chain.columns.filter(
    (c) =>
      c.kind !== "inner" &&
      c.kind !== "end" &&
      !(hid && c.key.startsWith(`${hid}@`)),
  );
  if (!other.length) return null;
  return (
    <Group gap="md" align="flex-end">
      {other.map((c) => (
        <Stack key={c.key} gap={2} align="center">
          <Text size="xs" c="dimmed">
            {c.label} · {spanText(t, [c.a, c.b])}
          </Text>
          <NominalInput col={c} flagged={flagged.has(c.key)} onOp={onOp} />
          {test && c.key in test.measured && (
            <Text size="xs" ff="monospace">
              {test.measured[c.key] === null
                ? "—"
                : test.measured[c.key]!.toFixed(1)}
            </Text>
          )}
        </Stack>
      ))}
    </Group>
  );
}

// ------------------------------------------------------------------------------------------------
// The panel of one check: what it does, which clips, unsure clips, NG reason, on / off, checks after it
// ------------------------------------------------------------------------------------------------
function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Stack gap={6}>
      <Text size="sm" fw={700}>
        {title}
      </Text>
      {children}
    </Stack>
  );
}

/** モデル: the checkpoint linked to the check's slot on this PC, its state, link / history. */
function ModelSection({
  recipeId,
  check: c,
  slot,
  dirty,
  onLink,
}: {
  recipeId: string;
  check: ClipCheck;
  slot: ClipModel | undefined;
  dirty: boolean;
  onLink: () => void;
}) {
  const { t } = useTranslation();
  const color =
    c.model_state === "ok"
      ? "teal"
      : c.model_state === "classes"
        ? "orange"
        : "red";
  const linked = slot?.status !== "not_registered" && !!slot?.sha256;
  return (
    <Section title={t("clipChain.pModel")}>
      <Group gap={6}>
        <Text size="sm">{t("clipChain.slot", { s: c.model })}</Text>
        <Badge color={color} variant="light">
          {t(`clipChain.model_${c.model_state}`)}
        </Badge>
      </Group>
      {c.model_state !== "ok" && (
        <Alert color={color} variant="light" py={6}>
          {c.model_state === "classes"
            ? t("clipChain.modelClassesHelp", { cls: c.unmapped.join(", ") })
            : t(`clipChain.model_${c.model_state}Help`)}
        </Alert>
      )}
      {linked && slot && (
        <Table withRowBorders={false} verticalSpacing={2} fz="xs">
          <Table.Tbody>
            <Table.Tr>
              <Table.Td c="dimmed" w={110}>
                {t("clipChain.modelFile")}
              </Table.Td>
              <Table.Td ff="monospace">
                <Text span size="xs" ff="monospace" title={slot.sha256 ?? ""}>
                  {modelName(slot.file ?? slot.sha256 ?? "")}
                </Text>
              </Table.Td>
            </Table.Tr>
            {slot.since && (
              <Table.Tr>
                <Table.Td c="dimmed">{t("clipChain.modelSince")}</Table.Td>
                <Table.Td>{slot.since.replace("T", " ").slice(0, 16)}</Table.Td>
              </Table.Tr>
            )}
            {slot.note && (
              <Table.Tr>
                <Table.Td c="dimmed">{t("clipChain.modelNote")}</Table.Td>
                <Table.Td>{slot.note}</Table.Td>
              </Table.Tr>
            )}
            {slot.classes && (
              <Table.Tr>
                <Table.Td c="dimmed">{t("clipChain.modelClasses")}</Table.Td>
                <Table.Td>
                  {Object.entries(slot.classes)
                    .map(([id, name]) => `${id} ${name}`)
                    .join(" · ")}
                </Table.Td>
              </Table.Tr>
            )}
            {slot.imgsz != null && (
              <Table.Tr>
                <Table.Td c="dimmed">{t("clipChain.modelImgsz")}</Table.Td>
                <Table.Td>{String(slot.imgsz)}</Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      )}
      <Group gap="xs">
        <Button
          size="xs"
          leftSection={<IconUpload size={14} />}
          disabled={dirty}
          onClick={onLink}
        >
          {t("clipChain.linkModel")}
        </Button>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconHistory size={14} />}
          component={Link}
          to={`/engineering/models?tab=part&part=${encodeURIComponent(recipeId)}`}
        >
          {t("clipChain.modelHistory")}
        </Button>
      </Group>
      {dirty && (
        <Text size="xs" c="dimmed">
          {t("clipChain.linkSaveFirst")}
        </Text>
      )}
    </Section>
  );
}

function CheckPanel({
  recipeId,
  chain,
  check,
  dirty,
  onClose,
  onOp,
  reasonText,
  onOpenCheck,
  onAddAfter,
  onLink,
}: {
  recipeId: string;
  chain: ClipChain;
  check: ClipCheck | null;
  dirty: boolean;
  onClose: () => void;
  onOp: (op: ClipOp) => void;
  reasonText: (code: string) => string;
  onOpenCheck: (id: string) => void;
  onAddAfter: (init: AddInit) => void;
  onLink: (c: ClipCheck) => void;
}) {
  const { t } = useTranslation();
  const c = check;
  const n = chain.clips;
  const children = c ? chain.checks.filter((x) => x.parent === c.id) : [];
  const second = c?.after === "uncertain";
  const unsure = c
    ? chain.checks.find((x) => x.parent === c.id && x.after === "uncertain")
    : undefined;
  const quick = (label: string, clips: number[] | null) => (
    <Button
      size="compact-sm"
      variant="default"
      onClick={() => c && onOp({ op: "positions", check: c.id, clips })}
    >
      {label}
    </Button>
  );
  const classes = c ? Object.entries(c.classes) : [];

  return (
    <Drawer
      opened={!!c}
      onClose={onClose}
      position="right"
      size="md"
      title={c ? `${t("clipChain.check")}: ${c.id}` : ""}
    >
      {c && (
        <Stack gap="md">
          <Group justify="space-between">
            <Switch
              size="md"
              checked={c.enabled}
              disabled={!c.enabled && c.model_state !== "ok"}
              onChange={(e) =>
                onOp({
                  op: "enable_check",
                  check: c.id,
                  on: e.currentTarget.checked,
                })
              }
              label={
                c.enabled ? t("clipChain.onLabel") : t("clipChain.offLabel")
              }
              description={
                !c.enabled && c.model_state !== "ok"
                  ? t("clipChain.switchNeedsModel")
                  : undefined
              }
            />
          </Group>
          {!c.enabled && c.model_state === "ok" && (
            <Alert color="gray" variant="light" py={6}>
              {t("clipChain.offHelp")}
            </Alert>
          )}

          <ModelSection
            recipeId={recipeId}
            check={c}
            slot={chain.classifiers.find((m) => m.name === c.model)}
            dirty={dirty}
            onLink={() => onLink(c)}
          />

          <Divider />
          <Section title={t("clipChain.pWhat")}>
            <Text size="sm">
              {t("clipChain.pWhatText", {
                size: c.crop_size ?? "—",
                model: c.model,
              })}
            </Text>
            <Group gap={6}>
              {classes.map(([cls, res]) => (
                <Badge
                  key={cls}
                  variant="light"
                  color={res === "OK" ? "teal" : "red"}
                >
                  {cls} → {res}
                </Badge>
              ))}
            </Group>
            {c.note && (
              <Text size="xs" c="dimmed">
                {t("clipChain.note")}: {c.note}
              </Text>
            )}
          </Section>

          <Divider />
          <Section title={t("clipChain.pWhich")}>
            {c.parent && (
              <Group gap={6}>
                <Text size="sm">
                  {t(`clipChain.from_${c.after ?? "ok"}`, { p: c.parent })}
                </Text>
                <Button
                  size="compact-xs"
                  variant="subtle"
                  onClick={() => onOpenCheck(c.parent!)}
                >
                  {t("clipChain.openParent", { p: c.parent })}
                </Button>
              </Group>
            )}
            {second ? (
              <Text size="sm" c="dimmed">
                {t("clipChain.secondHelp")}
              </Text>
            ) : (
              <>
                <Text size="sm">
                  {c.all_clips
                    ? t("clipChain.allClipsLong")
                    : c.clips.length
                      ? clipRanges(c.clips)
                      : t("clipChain.noClipsShort")}
                </Text>
                {c.class_filter && (
                  <Text size="xs" c="dimmed">
                    {t("clipChain.onlyType", {
                      types: c.class_filter
                        .map((x) => typeName(chain, x))
                        .join(", "),
                    })}
                  </Text>
                )}
                <Group gap={4}>
                  {quick(t("clipChain.all"), null)}
                  {quick(t("clipChain.noneTick"), [])}
                  {quick(t("clipChain.first"), [1])}
                  {quick(t("clipChain.last"), [n])}
                  {n > 2 && quick(t("clipChain.inner"), range(2, n - 1))}
                </Group>
                <Text size="xs" c="dimmed">
                  {t("clipChain.pWhichHelp")}
                </Text>
              </>
            )}
          </Section>

          <Divider />
          <Section title={t("clipChain.pUnsure")}>
            <Text size="sm">
              {c.min_confidence > 0
                ? unsure
                  ? t("clipChain.unsureNext", {
                      conf: c.min_confidence,
                      next: unsure.id,
                    })
                  : t(
                      `clipChain.unsure_${c.below === "recheck" ? "recheck" : c.below === "OK" ? "ok" : "ng"}`,
                      {
                        conf: c.min_confidence,
                      },
                    )
                : t("clipChain.unsureOff")}
            </Text>
          </Section>

          <Divider />
          <Section title={t("clipChain.pReason")}>
            {c.reasons.length ? (
              c.reasons.map((r) => (
                <Group key={r} gap={6}>
                  <Badge color="red" variant="light">
                    {r}
                  </Badge>
                  <Text size="sm">{reasonText(r)}</Text>
                </Group>
              ))
            ) : (
              <Text size="sm" c="dimmed">
                {t("clipChain.noReason")}
              </Text>
            )}
          </Section>

          <Divider />
          <Section title={t("clipChain.pAfter")}>
            <Text size="xs" c="dimmed">
              {t("clipChain.pAfterHelp")}
            </Text>
            {children.map((x) => (
              <Button
                key={x.id}
                variant="default"
                size="xs"
                justify="space-between"
                rightSection={<IconChevronRight size={14} />}
                onClick={() => onOpenCheck(x.id)}
              >
                {t(`clipChain.flowAfter_${x.after ?? "ok"}`, { p: c.id })} →{" "}
                {x.id}
              </Button>
            ))}
            {!second && (
              <Stack gap={6}>
                <Button
                  variant="light"
                  color="teal"
                  leftSection={<IconPlus size={14} />}
                  justify="flex-start"
                  onClick={() => onAddAfter({ parent: c.id, outcome: "ok" })}
                >
                  {t("clipChain.addAfterOk")}
                </Button>
                <Button
                  variant="light"
                  color="red"
                  leftSection={<IconPlus size={14} />}
                  justify="flex-start"
                  onClick={() => onAddAfter({ parent: c.id, outcome: "ng" })}
                >
                  {t("clipChain.addAfterNg")}
                </Button>
              </Stack>
            )}
          </Section>

          <Divider />
          <Button
            variant="subtle"
            color="red"
            leftSection={<IconTrash size={14} />}
            disabled={children.length > 0}
            onClick={() => {
              if (
                window.confirm(t("clipChain.removeCheckConfirm", { c: c.id }))
              ) {
                onOp({ op: "remove_check", check: c.id });
                onClose();
              }
            }}
          >
            {children.length > 0
              ? t("clipChain.removeFirst")
              : t("clipChain.removeCheck")}
          </Button>
          <Text size="xs" c="dimmed">
            {t("clipChain.panelDraft")}
          </Text>
        </Stack>
      )}
    </Drawer>
  );
}

/** モデルを割り当て from a check: a checkpoint (uploaded here or already imported) -> the check's slot, with OK / NG
 * for each of its classes. The mapping is saved into the part file, the slot's alias moves on this PC. */
function LinkModelModal({
  recipeId,
  check,
  slot,
  onClose,
  onDone,
}: {
  recipeId: string;
  check: ClipCheck;
  slot: ClipModel | undefined;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const [source, setSource] = useState<"upload" | "pick">("upload");
  const [file, setFile] = useState<File | null>(null);
  const [sha, setSha] = useState<string | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [force, setForce] = useState(false);
  const all = useQuery({
    queryKey: ["checkpoints"],
    queryFn: api.allCheckpoints,
    enabled: source === "pick",
  });
  const picks = (all.data ?? []).filter(
    (m) => m.info?.task === "classify" && !m.error,
  );
  const upload = useMutation({
    mutationFn: (f: File) => api.importModel(f),
    onSuccess: (m) => setSha(m.sha256),
  });
  const dry = useQuery({
    queryKey: ["link-model-dry", recipeId, check.id, sha],
    queryFn: () =>
      api.linkCheckModel(recipeId, {
        check: check.id,
        sha256: sha ?? "",
        dry_run: true,
        force: false,
      }),
    enabled: !!sha,
    retry: false,
  });
  useEffect(() => {
    if (dry.data) setMapping(dry.data.classes);
  }, [dry.data]);
  const apply = useMutation({
    mutationFn: () =>
      api.linkCheckModel(recipeId, {
        check: check.id,
        sha256: sha ?? "",
        classes: mapping as Record<string, "OK" | "NG">,
        note: note.trim() || null,
        dry_run: false,
        force,
      }),
    onSuccess: onDone,
  });
  const r = dry.data;
  const blocking = r?.check.blocking ?? [];
  const warnings = r?.check.warnings ?? [];
  const fileName =
    source === "upload"
      ? (file?.name ?? "")
      : modelName(picks.find((m) => m.sha256 === sha)?.file ?? "");
  const ready =
    !!r && !blocking.length && (!warnings.length || force) && !apply.isPending;

  return (
    <Modal
      opened
      onClose={onClose}
      title={t("clipChain.linkTitle", { c: check.id })}
      size="lg"
    >
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("clipChain.linkIntro", {
            slot: check.model,
            alias: slot?.alias ?? "",
          })}
        </Text>
        <SegmentedControl
          value={source}
          onChange={(v) => {
            setSource(v as "upload" | "pick");
            setSha(null);
            setFile(null);
          }}
          data={[
            { value: "upload", label: t("clipChain.linkUpload") },
            { value: "pick", label: t("clipChain.linkPick") },
          ]}
        />
        {source === "upload" ? (
          <FileInput
            label={t("clipChain.linkFile")}
            accept=".pt"
            leftSection={<IconUpload size={14} />}
            value={file}
            onChange={(f) => {
              setFile(f);
              setSha(null);
              if (f) upload.mutate(f);
            }}
            clearable
          />
        ) : (
          <Select
            label={t("clipChain.linkPickLabel")}
            placeholder={
              all.isSuccess && !picks.length
                ? t("clipChain.linkNone")
                : undefined
            }
            value={sha}
            onChange={setSha}
            searchable
            data={picks.map((m) => ({
              value: m.sha256,
              label: `${modelName(m.file)}${m.aliases.length ? `  (${m.aliases.join(", ")})` : ""}`,
            }))}
          />
        )}
        {upload.isPending && (
          <Text size="sm">{t("clipChain.linkUploading")}</Text>
        )}
        {(upload.error || dry.error) && (
          <Alert color="red" py={6}>
            {errText(upload.error ?? dry.error)}
          </Alert>
        )}
        {r && (
          <>
            {blocking.map((b) => (
              <Alert key={b} color="red" py={6}>
                {b}
              </Alert>
            ))}
            <ModelCompare check={r.check} />
            <Stack gap={4}>
              <Text size="sm" fw={500}>
                {t("clipChain.linkMap")}
              </Text>
              <Group gap="md">
                {r.model_classes.map((cls) => (
                  <Stack key={cls} gap={2}>
                    <Text size="xs" fw={600}>
                      {cls}
                    </Text>
                    <SegmentedControl
                      size="xs"
                      value={mapping[cls] ?? "NG"}
                      onChange={(v) => setMapping({ ...mapping, [cls]: v })}
                      data={["OK", "NG"]}
                    />
                  </Stack>
                ))}
              </Group>
              <Text size="xs" c="dimmed">
                {t("clipChain.linkMapSaved")}
              </Text>
            </Stack>
            {warnings.length > 0 && (
              <Alert color="yellow" py={6}>
                <Stack gap={4}>
                  {warnings.map((w) => (
                    <Text key={w} size="sm">
                      {w}
                    </Text>
                  ))}
                  <Checkbox
                    label={t("clipChain.linkForce")}
                    checked={force}
                    onChange={(e) => setForce(e.currentTarget.checked)}
                  />
                </Stack>
              </Alert>
            )}
            <TextInput
              label={t("clipChain.linkNote")}
              maxLength={200}
              value={note}
              onChange={(e) => setNote(e.currentTarget.value)}
            />
          </>
        )}
        {apply.error && (
          <Alert color="red" py={6}>
            {errText(apply.error)}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            disabled={!ready}
            loading={apply.isPending}
            onClick={() => {
              if (
                window.confirm(
                  t("clipChain.linkConfirm", {
                    file: fileName,
                    slot: check.model,
                  }),
                )
              )
                apply.mutate();
            }}
          >
            {t("clipChain.linkApply")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function AddCheckModal({
  chain,
  init,
  onClose,
  onAdd,
}: {
  chain: ClipChain;
  init: AddInit;
  onClose: () => void;
  onAdd: (op: ClipOp) => void;
}) {
  const { t, i18n } = useTranslation();
  const reasons = useQuery({ queryKey: ["reasons"], queryFn: api.reasons });
  const NEW = "\u0000new";
  const [id, setId] = useState("");
  const [slot, setSlot] = useState<string | null>(
    chain.classifiers[0]?.name ?? NEW,
  );
  const [newSlot, setNewSlot] = useState("");
  const [newClasses, setNewClasses] = useState("OK, NG");
  const [map, setMap] = useState<Record<string, "OK" | "NG">>({});
  const [size, setSize] = useState<number | string>(128);
  const [conf, setConf] = useState<number | string>(0);
  const [below, setBelow] = useState<string>("NG");
  const [reason, setReason] = useState<string | null>(null);
  const [parent, setParent] = useState<string | null>(init.parent ?? null);
  const [outcome, setOutcome] = useState<string>(init.outcome ?? "ok");
  const [note, setNote] = useState("");
  const slotInfo = chain.classifiers.find((c) => c.name === slot);
  const classNames = useMemo(
    () =>
      slot === NEW || !slotInfo?.classes
        ? newClasses
            .split(/[,\s]+/)
            .map((s) => s.trim())
            .filter(Boolean)
        : Object.values(slotInfo.classes),
    [slot, slotInfo, newClasses, NEW],
  );
  const mapping = Object.fromEntries(
    classNames.map((c) => [
      c,
      map[c] ?? (c.toUpperCase() === "OK" ? "OK" : "NG"),
    ]),
  );
  const model = slot === NEW ? newSlot.trim() : (slot ?? "");
  const idOk =
    /^[a-z][a-z0-9_]*$/.test(id) && !chain.checks.some((c) => c.id === id);
  const ready =
    idOk &&
    /^[a-z][a-z0-9_]*$/.test(model) &&
    !!reason &&
    classNames.length > 0;
  const lang = uiLang(i18n.language);
  const parents = chain.checks.filter((c) => c.after !== "uncertain");

  return (
    <Modal opened onClose={onClose} title={t("clipChain.addCheck")} size="lg">
      <Stack gap="sm">
        <Alert
          variant="light"
          color={parent ? (outcome === "ng" ? "red" : "teal") : "blue"}
          py={6}
        >
          {parent
            ? t(`clipChain.addIntro_${outcome}`, { p: parent })
            : t("clipChain.addIntro")}
        </Alert>
        <TextInput
          label={t("clipChain.checkId")}
          description={t("clipChain.checkIdHelp")}
          value={id}
          onChange={(e) => setId(e.currentTarget.value.trim())}
          error={id && !idOk ? t("clipChain.checkIdBad") : undefined}
        />
        <Group align="flex-end">
          <Select
            label={t("clipChain.model")}
            w={260}
            value={slot}
            onChange={setSlot}
            allowDeselect={false}
            data={[
              ...chain.classifiers.map((c) => ({
                value: c.name,
                label: `${c.name}${c.status !== "ok" ? ` (${t("clipChain.modelMissing")})` : ""}`,
              })),
              { value: NEW, label: t("clipChain.newSlot") },
            ]}
          />
          {slot === NEW && (
            <TextInput
              label={t("clipChain.slotName")}
              value={newSlot}
              onChange={(e) => setNewSlot(e.currentTarget.value.trim())}
            />
          )}
        </Group>
        {(slot === NEW || !slotInfo?.classes) && (
          <TextInput
            label={t("clipChain.classNames")}
            description={t("clipChain.classNamesHelp")}
            value={newClasses}
            onChange={(e) => setNewClasses(e.currentTarget.value)}
          />
        )}
        {(slot === NEW || slotInfo?.status !== "ok") && (
          <Alert color="yellow" variant="light" py={6}>
            {t("clipChain.addNoModel")}
          </Alert>
        )}
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t("clipChain.classMap")}
          </Text>
          <Group gap="md">
            {classNames.map((c) => (
              <Stack key={c} gap={2}>
                <Text size="xs" fw={600}>
                  {c}
                </Text>
                <SegmentedControl
                  size="xs"
                  value={mapping[c]}
                  onChange={(v) => setMap({ ...map, [c]: v as "OK" | "NG" })}
                  data={["OK", "NG"]}
                />
              </Stack>
            ))}
          </Group>
        </Stack>
        <Group align="flex-end">
          <NumberInput
            label={t("clipChain.cropSize")}
            w={120}
            min={8}
            max={2048}
            value={size}
            onChange={setSize}
          />
          <NumberInput
            label={t("clipChain.minConf")}
            description={t("clipChain.minConfHelp")}
            w={160}
            min={0}
            max={1}
            step={0.05}
            decimalScale={2}
            value={conf}
            onChange={setConf}
          />
          <Select
            label={t("clipChain.below")}
            w={160}
            disabled={!Number(conf)}
            value={below}
            onChange={(v) => setBelow(v ?? "NG")}
            data={[
              { value: "NG", label: "NG" },
              { value: "OK", label: "OK" },
              { value: "recheck", label: t("clipChain.recheck") },
            ]}
          />
        </Group>
        <Select
          label={t("clipChain.reason")}
          searchable
          value={reason}
          onChange={setReason}
          data={Object.entries(reasons.data ?? {}).map(([code, txt]) => ({
            value: code,
            label: `${code} — ${localText(txt, lang) ?? ""}`,
          }))}
        />
        <Group align="flex-end">
          <Select
            label={t("clipChain.afterCheck")}
            description={t("clipChain.afterCheckHelp")}
            w={260}
            clearable
            value={parent}
            onChange={setParent}
            data={parents.map((c) => c.id)}
          />
          {parent && (
            <SegmentedControl
              value={outcome}
              onChange={setOutcome}
              data={[
                { value: "ok", label: t("clipChain.onOk") },
                { value: "ng", label: t("clipChain.onNg") },
              ]}
            />
          )}
        </Group>
        <TextInput
          label={t("clipChain.note")}
          value={note}
          onChange={(e) => setNote(e.currentTarget.value)}
        />
        <Text size="xs" c="dimmed">
          {t("clipChain.addCheckNote")}
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            disabled={!ready}
            onClick={() =>
              onAdd({
                op: "add_check",
                id,
                model,
                classes: mapping,
                crop_size: Number(size) || 128,
                min_confidence: Number(conf) || 0,
                below,
                reason,
                ...(parent ? { after: { check: parent, outcome } } : {}),
                ...(note.trim() ? { note: note.trim() } : {}),
              })
            }
          >
            {t("clipChain.add")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------------
// 試す + 画像から教える
// ------------------------------------------------------------------------------------------------
type Kind = TestSource["kind"];

function TestPanel({
  recipeId,
  chain,
  edit,
  test,
  setTest,
  onTeach,
}: {
  recipeId: string;
  chain: ClipChain;
  edit: ClipChainEdit | undefined;
  test: ClipChainTest | null;
  setTest: (t: ClipChainTest | null) => void;
  onTeach: (op: ClipOp) => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const [kind, setKind] = useState<Kind>("sample");
  const [sample, setSample] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileIs, setFileIs] = useState<"part" | "canvas">("part");
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const profile = parts.data?.find((p) => p.id === recipeId)?.profile;
  const samples = useQuery({
    queryKey: ["merge-samples", profile],
    queryFn: () => api.mergeSamples(profile ?? "").catch(() => []), // a profile without saved canvases: none
    enabled: kind === "sample" && !!profile,
    retry: false,
  });
  const run = useMutation({
    mutationFn: () => {
      const src: TestSource =
        kind === "sample"
          ? { kind, sample: sample ?? "" }
          : kind === "upload"
            ? { kind, file: file!, is: fileIs }
            : { kind: "canvas" };
      return api.testClipChain(recipeId, src, edit);
    },
    onSuccess: setTest,
  });
  const ready =
    kind === "canvas" ||
    (kind === "sample" && !!sample) ||
    (kind === "upload" && !!file);
  const teach = () => {
    if (!test) return;
    const nominal = Object.fromEntries(
      Object.entries(test.measured).filter(([, v]) => v !== null) as [
        string,
        number,
      ][],
    );
    const types = chain.types
      ? test.clips.map((c) => (chain.type_by === "id" ? c.cls : c.name))
      : undefined;
    if (
      window.confirm(
        t("clipChain.teachConfirm", {
          n: test.detected,
          cols: Object.keys(nominal).length,
        }),
      )
    )
      onTeach({
        op: "teach",
        clips: test.detected,
        ...(types ? { types } : {}),
        nominal,
      });
  };

  return (
    <Card withBorder padding="sm" bg="var(--mantine-color-default-hover)">
      <Stack gap="xs">
        <Group align="flex-end" wrap="wrap">
          <Stack gap={4}>
            <Text size="sm" fw={500}>
              {t("detect.source")}
            </Text>
            <SegmentedControl
              size="xs"
              value={kind}
              onChange={(v) => setKind(v as Kind)}
              data={[
                { value: "sample", label: t("detect.srcSample") },
                { value: "canvas", label: t("detect.srcLive") },
                { value: "upload", label: t("detect.srcFile") },
              ]}
            />
          </Stack>
          {kind === "sample" && (
            <Select
              size="xs"
              label={t("detect.sample")}
              w={220}
              value={sample}
              onChange={setSample}
              placeholder={
                samples.data?.length === 0 ? t("detect.noSamples") : undefined
              }
              data={(samples.data ?? []).map((s) => ({
                value: s.name,
                label: s.saved_at.replace("T", " ").slice(0, 19),
              }))}
            />
          )}
          {kind === "upload" && (
            <>
              <FileInput
                size="xs"
                label={t("detect.file")}
                w={220}
                accept="image/png,image/jpeg,image/bmp"
                leftSection={<IconPhoto size={14} />}
                value={file}
                onChange={setFile}
                clearable
              />
              <SegmentedControl
                size="xs"
                value={fileIs}
                onChange={(v) => setFileIs(v as "part" | "canvas")}
                data={[
                  { value: "part", label: t("detect.isPart") },
                  { value: "canvas", label: t("detect.isCanvas") },
                ]}
              />
            </>
          )}
          <Button
            size="xs"
            leftSection={<IconFocus2 size={14} />}
            disabled={!ready}
            loading={run.isPending}
            onClick={() => run.mutate()}
          >
            {edit ? t("clipChain.tryEdits") : t("clipChain.try")}
          </Button>
          <Button
            size="xs"
            variant="light"
            leftSection={<IconSchool size={14} />}
            disabled={!test || test.detected < 1}
            onClick={teach}
          >
            {t("clipChain.teach")}
          </Button>
        </Group>
        <Text size="xs" c="dimmed">
          {t("clipChain.tryHelp")}
        </Text>
        {run.error && (
          <Text size="sm" c="red">
            {errText(run.error)}
          </Text>
        )}
        {test && (
          <Stack gap={4}>
            <Group gap="xs">
              <Badge
                color={
                  test.inspection.status === "OK"
                    ? "teal"
                    : test.inspection.status === "NG"
                      ? "red"
                      : "orange"
                }
              >
                {test.inspection.status}
              </Badge>
              {test.inspection.reason && (
                <Text size="sm">
                  {localText(test.inspection.message, lang) ?? test.inspection.reason}
                </Text>
              )}
              <Text size="xs" c="dimmed">
                {t("clipChain.found", { n: test.detected })}
              </Text>
              <Button
                size="compact-xs"
                variant="subtle"
                onClick={() => setTest(null)}
              >
                {t("clipChain.clearTest")}
              </Button>
            </Group>
            {test.inspection.image_jpeg_b64 && (
              <Image
                src={`data:image/jpeg;base64,${test.inspection.image_jpeg_b64}`}
                fit="contain"
                mah={360}
              />
            )}
            {test.heights.length > 0 && (
              <Stack gap={4}>
                <Group gap="xs" align="baseline">
                  <Text size="sm" fw={600}>
                    {t("clipChain.heightTry")}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {t("clipChain.heightTryHelp")}
                  </Text>
                </Group>
                <ScrollArea type="auto" offsetScrollbars>
                  <Group gap="xs" wrap="nowrap" align="flex-start">
                    {test.heights.map((h) => (
                      <Stack key={h.clip} gap={2} align="center">
                        {h.image_jpeg_b64 && (
                          <Image
                            src={`data:image/jpeg;base64,${h.image_jpeg_b64}`}
                            h={160}
                            w="auto"
                            fit="contain"
                            radius="sm"
                          />
                        )}
                        <Text
                          size="xs"
                          ff="monospace"
                          fw={700}
                          c={
                            h.value === null || h.ok === false
                              ? "red"
                              : h.ok
                                ? "teal"
                                : undefined
                          }
                        >
                          C{h.clip}{" "}
                          {h.value === null
                            ? t("clipChain.heightNoKp")
                            : `${h.value.toFixed(1)} mm`}
                        </Text>
                      </Stack>
                    ))}
                  </Group>
                </ScrollArea>
              </Stack>
            )}
          </Stack>
        )}
      </Stack>
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------
// クリップ高さ: switch on (with nominal / tolerance for every clip) or change / remove (WORKFLOW_DESIGN.md §3.7)
// ------------------------------------------------------------------------------------------------
type HeightRef = ClipHeight["reference"];
const HEIGHT_REFS: HeightRef[] = ["box_centre", "crop_centre", "keypoint"];

function HeightModal({
  recipeId,
  height,
  onClose,
  onOp,
}: {
  recipeId: string;
  height: ClipHeight | null;
  onClose: () => void;
  onOp: (op: ClipOp) => void;
}) {
  const { t } = useTranslation();
  const [nominal, setNominal] = useState<number | string>(2);
  const [tol, setTol] = useState<number | string>(0.5);
  const [pad, setPad] = useState<number | string>(height?.pad ?? 84);
  const [conf, setConf] = useState<number | string>(height?.conf ?? 0.25);
  const [reference, setReference] = useState<HeightRef>(
    height?.reference ?? "box_centre",
  );
  const [kp, setKp] = useState<number | string>(height?.keypoint ?? 0);
  const [refKp, setRefKp] = useState<number | string>(
    height?.ref_keypoint ?? 1,
  );
  const num = (v: number | string) => (v === "" ? NaN : Number(v));
  const settings: Record<string, unknown> = {
    pad: num(pad),
    conf: num(conf),
    reference,
    keypoint: num(kp),
    ...(reference === "keypoint" ? { ref_keypoint: num(refKp) } : {}),
  };
  const changed = height
    ? Object.fromEntries(
        Object.entries(settings).filter(
          ([k, v]) => (height as Record<string, unknown>)[k] !== v,
        ),
      )
    : settings;
  const valid =
    Object.values(settings).every(
      (v) => typeof v !== "number" || Number.isFinite(v),
    ) &&
    (height !== null ||
      (Number.isFinite(num(nominal)) && Number.isFinite(num(tol)))) &&
    !(reference === "keypoint" && num(kp) === num(refKp));
  const model = height?.model;
  return (
    <Modal
      opened
      onClose={onClose}
      title={height ? t("clipChain.heightTitle") : t("clipChain.heightAdd")}
      size="lg"
    >
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("clipChain.heightIntro")}
        </Text>
        {!height && (
          <Group grow align="flex-start">
            <NumberInput
              label={t("clipChain.heightNominal")}
              min={0}
              max={1000}
              decimalScale={3}
              value={nominal}
              onChange={setNominal}
            />
            <NumberInput
              label={t("clipChain.heightTol")}
              description={t("clipChain.heightTolHelp")}
              min={0}
              max={1000}
              decimalScale={3}
              value={tol}
              onChange={setTol}
            />
          </Group>
        )}
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t("clipChain.heightRef")}
          </Text>
          <SegmentedControl
            value={reference}
            onChange={(v) => setReference(v as HeightRef)}
            data={HEIGHT_REFS.map((r) => ({
              value: r,
              label: t(`clipChain.heightRef_${r}`),
            }))}
          />
          <Text size="xs" c="dimmed">
            {t(`clipChain.heightRefHelp_${reference}`)}
          </Text>
        </Stack>
        <Group grow align="flex-start">
          <NumberInput
            label={t("clipChain.heightKp")}
            min={0}
            max={50}
            allowDecimal={false}
            value={kp}
            onChange={setKp}
          />
          {reference === "keypoint" && (
            <NumberInput
              label={t("clipChain.heightRefKp")}
              min={0}
              max={50}
              allowDecimal={false}
              value={refKp}
              onChange={setRefKp}
            />
          )}
        </Group>
        <Group grow align="flex-start">
          <NumberInput
            label={t("clipChain.heightPad")}
            min={0}
            max={1000}
            allowDecimal={false}
            value={pad}
            onChange={setPad}
          />
          <NumberInput
            label={t("clipChain.heightConf")}
            min={0}
            max={1}
            step={0.05}
            decimalScale={3}
            value={conf}
            onChange={setConf}
          />
        </Group>
        {model && (
          <Group gap={6}>
            <Text size="sm">{t("clipChain.heightModel", { s: model.name })}</Text>
            <Badge
              color={model.status === "ok" ? "teal" : "red"}
              variant="light"
            >
              {t(
                `clipChain.model_${model.status === "ok" ? "ok" : model.status === "error" ? "error" : "missing"}`,
              )}
            </Badge>
            {model.keypoints != null && (
              <Text size="xs" c="dimmed">
                {t("clipChain.heightKpCount", { n: model.keypoints })}
              </Text>
            )}
          </Group>
        )}
        {(!model || model.status !== "ok") && (
          <Alert color="orange" variant="light" py={6}>
            {t("clipChain.heightModelMissing")}
          </Alert>
        )}
        <Group justify="space-between">
          <Group gap="xs">
            {height && (
              <Button
                size="xs"
                variant="default"
                leftSection={<IconHistory size={14} />}
                component={Link}
                to={`/engineering/models?tab=part&part=${encodeURIComponent(recipeId)}`}
              >
                {t("clipChain.heightModels")}
              </Button>
            )}
            {height && (
              <Button
                size="xs"
                color="red"
                variant="light"
                leftSection={<IconTrash size={14} />}
                onClick={() => {
                  if (window.confirm(t("clipChain.heightRemoveConfirm")))
                    onOp({ op: "height", on: false });
                }}
              >
                {t("clipChain.heightRemove")}
              </Button>
            )}
          </Group>
          <Group gap="xs">
            <Button variant="default" onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button
              disabled={!valid || (height !== null && !Object.keys(changed).length)}
              onClick={() =>
                onOp(
                  height
                    ? { op: "height", ...changed }
                    : {
                        op: "height",
                        on: true,
                        nominal: num(nominal),
                        tol: num(tol),
                        ...settings,
                      },
                )
              }
            >
              {height ? t("clipChain.heightApply") : t("clipChain.heightAdd")}
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}
