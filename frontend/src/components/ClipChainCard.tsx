// クリップ構成 (docs/WORKFLOW_DESIGN.md §3.2, §5.4): the clip chain of one variant - clips and their expected
// types, the pitch segments, the checks per clip - edited as a list of operations. Every edit is previewed on the
// server (all lists of the part file change together), can be tried on an image (試す) and is saved into the part
// file as one change (元に戻す = the file's previous version).
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  Code,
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
} from "@mantine/core";
import {
  IconArrowBackUp,
  IconDeviceFloppy,
  IconFileDiff,
  IconFocus2,
  IconPhoto,
  IconPlus,
  IconSchool,
  IconX,
} from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type ClipChain,
  type ClipChainEdit,
  type ClipChainTest,
  type ClipCheck,
  type ClipColumn,
  type ClipOp,
  type TestSource,
} from "@/api/client";
import { SaveTargetBadge } from "@/components/PartFileNote";
import { spanText } from "@/components/pitchSpan";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const range = (a: number, b: number) => Array.from({ length: Math.max(0, b - a + 1) }, (_, i) => a + i);
const CLIP_W = 118; // one clip column (the check rows line up under it)
const SEG_W = 96;

/** Add an operation; a repeated edit of the same value replaces the previous one (no growing list). */
function pushOp(ops: ClipOp[], op: ClipOp): ClipOp[] {
  const last = ops[ops.length - 1];
  const same =
    last &&
    last.op === op.op &&
    ((op.op === "nominal" && last.column === op.column) ||
      (op.op === "positions" && last.check === op.check) ||
      (op.op === "set_type" && last.clip === op.clip));
  return same ? [...ops.slice(0, -1), op] : [...ops, op];
}

export function ClipChainCard({ recipeId }: { recipeId: string }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const base = useQuery({ queryKey: ["clip-chain", recipeId], queryFn: () => api.clipChain(recipeId) });
  const [ops, setOps] = useState<ClipOp[]>([]);
  const [variantOnly, setVariantOnly] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const [adding, setAdding] = useState(false);
  const [test, setTest] = useState<ClipChainTest | null>(null);
  useEffect(() => {
    setOps([]);
    setVariantOnly(false);
    setTest(null);
  }, [recipeId]);
  const edit: ClipChainEdit = { ops, variant_only: variantOnly };
  const preview = useQuery({
    queryKey: ["clip-chain-preview", recipeId, ops, variantOnly],
    queryFn: () => api.previewClipChain(recipeId, edit),
    enabled: ops.length > 0,
    retry: false,
    placeholderData: keepPreviousData,
  });
  const dirty = ops.length > 0;
  const chain = dirty ? (preview.data?.chain ?? base.data) : base.data;
  const flagged = new Set(dirty ? (preview.data?.flagged ?? []) : []);
  const add = (op: ClipOp) => setOps((o) => pushOp(o, op));
  const refresh = () => {
    for (const k of ["clip-chain", "part-pitch", "production", "daily-check", "part-inference", "part-models"])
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

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("clipChain.title")}</Title>
          {dirty && (
            <Badge color="blue" variant="light">
              {t("clipChain.unsaved", { n: ops.length })}
            </Badge>
          )}
        </Group>
        <Text size="sm" c="dimmed">
          {t("clipChain.help")}
        </Text>
        {base.error && <Alert color="red">{errText(base.error)}</Alert>}
        {base.data && !base.data.available && <Alert color="gray">{t("clipChain.none")}</Alert>}
        {chain?.available && (
          <>
            <ChainStrip chain={chain} flagged={flagged} test={test} onOp={add} />
            <OtherColumns chain={chain} flagged={flagged} test={test} onOp={add} />
            <ChecksTable chain={chain} test={test} onOp={add} onAdd={() => setAdding(true)} />
            {preview.error && (
              <Alert color="red" title={t("clipChain.opFailed")}>
                <Stack gap={6} align="flex-start">
                  <Text size="sm">{errText(preview.error)}</Text>
                  <Button size="xs" variant="default" onClick={() => setOps((o) => o.slice(0, -1))}>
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
            <TestPanel
              recipeId={recipeId}
              chain={chain}
              edit={dirty ? edit : undefined}
              test={test}
              setTest={setTest}
              onTeach={add}
            />
            <Group gap="md">
              <SaveTargetBadge
                storage="part_file"
                appliesTo={dirty ? (preview.data?.applies_to ?? chain.applies_to) : chain.applies_to}
              />
              {(base.data?.applies_to ?? []).filter(Boolean).length > 1 && (
                <Switch
                  size="sm"
                  label={t("partFile.variantOnly", { v: recipeId.split("/")[1] ?? "" })}
                  checked={variantOnly}
                  onChange={(e) => setVariantOnly(e.currentTarget.checked)}
                />
              )}
            </Group>
            {dirty && (preview.data?.touched ?? []).length > 0 && (
              <Text size="xs" c="dimmed">
                {t("clipChain.allVariants", { checks: (preview.data?.touched ?? []).join(", ") })}
              </Text>
            )}
            <Group gap="xs">
              <Button
                size="xs"
                color="blue"
                leftSection={<IconDeviceFloppy size={14} />}
                disabled={!dirty || !!preview.error || preview.isFetching}
                loading={save.isPending}
                onClick={() => {
                  const applies = (preview.data?.applies_to ?? []).filter(Boolean).join(", ") || recipeId;
                  if (window.confirm(t("clipChain.saveConfirm", { file: chain.part_file ?? "", applies })))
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
              <Button size="xs" variant="subtle" disabled={!dirty} onClick={() => setOps([])}>
                {t("parts.discard")}
              </Button>
              <Button
                size="xs"
                variant="default"
                leftSection={<IconArrowBackUp size={14} />}
                disabled={dirty || !chain.backups}
                loading={undo.isPending}
                onClick={() => {
                  if (window.confirm(t("parts.nominalUndoConfirm"))) undo.mutate();
                }}
              >
                {t("parts.nominalUndo", { n: chain.backups })}
              </Button>
              <Text size="xs" c="dimmed">
                {t("parts.nominalWhere", { file: chain.part_file ?? "—" })}
              </Text>
            </Group>
            {(save.error || undo.error) && (
              <Text size="sm" c="red">
                {errText(save.error ?? undo.error)}
              </Text>
            )}
            <Modal opened={showDiff} onClose={() => setShowDiff(false)} title={t("clipChain.diff")} size="xl">
              <ScrollArea.Autosize mah="70vh">
                <Code block>
                  {(preview.data?.diff ?? []).map((l, i) => (
                    <Text
                      key={i}
                      span
                      ff="monospace"
                      size="xs"
                      display="block"
                      c={l.startsWith("+") ? "green" : l.startsWith("-") ? "red" : undefined}
                    >
                      {l}
                    </Text>
                  ))}
                </Code>
              </ScrollArea.Autosize>
            </Modal>
            {adding && (
              <AddCheckModal chain={chain} onClose={() => setAdding(false)} onAdd={(op) => (add(op), setAdding(false))} />
            )}
          </>
        )}
      </Stack>
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------
// The chain: [end] seg C1 seg C2 … Cn seg [end]
// ------------------------------------------------------------------------------------------------
function typeName(chain: ClipChain, ty: number | string | null | undefined): string {
  if (ty === null || ty === undefined) return "—";
  if (typeof ty === "number") return chain.detector?.classes?.[ty] ?? String(ty);
  return ty;
}

function ChainStrip({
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
  const n = chain.clips;
  const cols = new Map(chain.columns.map((c) => [c.key, c]));
  const classes = chain.detector?.classes;
  const typeData = classes
    ? Object.entries(classes).map(([id, name]) => ({
        value: chain.type_by === "id" ? id : name,
        label: name, // the id is in the tooltip: the box is narrow
      }))
    : null;
  const found = test && test.detected === n ? test.clips : null;

  const segment = (key: string, inner: number | null) => {
    const col = cols.get(key);
    const excluded = inner !== null && chain.exclude.includes(inner);
    const measured = test?.measured[key];
    return (
      <Stack key={`s-${key}`} gap={2} w={SEG_W} align="center" justify="flex-end" style={{ flex: "none" }}>
        {col ? (
          <NominalInput col={col} flagged={flagged.has(key)} onOp={onOp} />
        ) : (
          <Text size="xs" c="dimmed" h={30} pt={6}>
            {excluded ? t("clipChain.notMeasured") : t("clipChain.trimmed")}
          </Text>
        )}
        {measured !== undefined && (
          <Text size="xs" ff="monospace" c={col && measured !== null ? undefined : "dimmed"}>
            {measured === null ? "—" : measured.toFixed(1)}
          </Text>
        )}
        <Box h={2} w="100%" bg={col ? "blue.4" : "gray.3"} />
        {inner !== null && (col || excluded) && (
          <Checkbox
            size="xs"
            label={t("clipChain.skip")}
            checked={excluded}
            onChange={(e) => onOp({ op: "exclude", segment: inner, on: e.currentTarget.checked })}
          />
        )}
      </Stack>
    );
  };
  const plus = (after: number) => (
    <Tooltip key={`p-${after}`} label={after === 0 ? t("clipChain.addFirst") : t("clipChain.addAfter", { k: after })}>
      <Button
        size="compact-xs"
        variant="subtle"
        px={2}
        style={{ alignSelf: "center", flex: "none" }}
        onClick={() => onOp({ op: "add_clip", after })}
      >
        <IconPlus size={12} />
      </Button>
    </Tooltip>
  );

  const items: React.ReactNode[] = [];
  if (chain.has_start) {
    items.push(<EndBox key="L" label={t("parts.spanLeft")} />, segment(`L-C1`, null));
  }
  items.push(plus(0));
  for (const k of range(1, n)) {
    const f = found?.[k - 1];
    const want = chain.types?.[k - 1];
    const wrong = f && want !== undefined && want !== null && f.cls !== want && f.name !== want;
    items.push(
      <Card key={`c-${k}`} withBorder padding={6} w={CLIP_W} style={{ flex: "none" }}>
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
                  if (window.confirm(t("clipChain.removeConfirm", { k }))) onOp({ op: "remove_clip", clip: k });
                }}
              >
                <IconX size={12} />
              </Button>
            </Tooltip>
          </Group>
          {chain.types && typeData ? (
            <Select
              size="xs"
              data={typeData}
              value={want === null || want === undefined ? null : String(want)}
              allowDeselect={false}
              comboboxProps={{ width: 200 }}
              title={want === null || want === undefined ? "" : `${typeName(chain, want)} (${want})`}
              onChange={(v) =>
                v !== null && onOp({ op: "set_type", clip: k, type: chain.type_by === "id" ? Number(v) : v })
              }
            />
          ) : (
            chain.types && (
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
      </Card>,
    );
    items.push(plus(k));
    if (k < n) items.push(segment(`C${k}-C${k + 1}`, k));
  }
  if (chain.has_end) items.push(segment(`C${n}-R`, null), <EndBox key="R" label={t("parts.spanRight")} />);

  return (
    <Stack gap={4}>
      <Group gap="xs">
        <Text size="sm" fw={600}>
          {t("clipChain.clips", { n })}
        </Text>
        {chain.detector && (
          <Text size="xs" c="dimmed">
            {t("clipChain.detector", { m: chain.detector.name })}
            {!chain.detector.classes && ` — ${t("clipChain.noClasses")}`}
          </Text>
        )}
        {!chain.types && (
          <Text size="xs" c="dimmed">
            {t("clipChain.noTypes")}
          </Text>
        )}
        {test && test.detected !== n && (
          <Badge color="orange" variant="light">
            {t("clipChain.countDiffers", { found: test.detected, n })}
          </Badge>
        )}
      </Group>
      <ScrollArea type="auto" offsetScrollbars>
        <Group gap={2} wrap="nowrap" align="stretch" pb={4}>
          {items}
        </Group>
      </ScrollArea>
    </Stack>
  );
}

function EndBox({ label }: { label: string }) {
  return (
    <Card withBorder padding={6} w={56} bg="var(--mantine-color-default-hover)" style={{ flex: "none" }}>
      <Text size="xs" ta="center" c="dimmed">
        {label}
      </Text>
    </Card>
  );
}

function NominalInput({ col, flagged, onOp }: { col: ClipColumn; flagged: boolean; onOp: (op: ClipOp) => void }) {
  const { t } = useTranslation();
  const [v, setV] = useState<number | string>(col.nominal);
  useEffect(() => setV(col.nominal), [col.nominal, col.key]);
  const commit = () => {
    const x = Number(v);
    if (Number.isFinite(x) && Math.abs(x - col.nominal) > 1e-9) onOp({ op: "nominal", column: col.key, value: x });
  };
  return (
    <Tooltip label={`${col.label} · ${col.key}${flagged ? ` · ${t("clipChain.checkValue")}` : ""}`}>
      <NumberInput
        size="xs"
        w={SEG_W - 12}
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
            background: flagged ? "var(--mantine-color-yellow-light)" : undefined,
            borderColor: flagged ? "var(--mantine-color-yellow-filled)" : undefined,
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
  const other = chain.columns.filter((c) => c.kind !== "inner" && c.kind !== "end");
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
              {test.measured[c.key] === null ? "—" : test.measured[c.key]!.toFixed(1)}
            </Text>
          )}
        </Stack>
      ))}
    </Group>
  );
}

// ------------------------------------------------------------------------------------------------
// Checks per clip
// ------------------------------------------------------------------------------------------------
function ChecksTable({
  chain,
  test,
  onOp,
  onAdd,
}: {
  chain: ClipChain;
  test: ClipChainTest | null;
  onOp: (op: ClipOp) => void;
  onAdd: () => void;
}) {
  const { t } = useTranslation();
  const n = chain.clips;
  const byId = new Map(chain.checks.map((c) => [c.id, c]));
  const depth = (c: ClipCheck): number => {
    let d = 0;
    for (let p = c.parent; p && d < 10; p = byId.get(p)?.parent) d++;
    return d;
  };
  // parents first, each check's children right under it
  const ordered: ClipCheck[] = [];
  const visit = (c: ClipCheck) => {
    if (ordered.includes(c)) return;
    ordered.push(c);
    chain.checks.filter((x) => x.parent === c.id).forEach(visit);
  };
  chain.checks.filter((c) => !c.parent || !byId.has(c.parent)).forEach(visit);
  const result = (clip: number, check: string) =>
    test && test.detected === n ? test.clips[clip - 1]?.checks.find((s) => s.check === check) : undefined;
  const quick = (c: ClipCheck, label: string, clips: number[] | null) => (
    <Button
      key={label}
      size="compact-xs"
      variant="default"
      onClick={() => onOp({ op: "positions", check: c.id, clips })}
    >
      {label}
    </Button>
  );

  return (
    <Stack gap={4}>
      <Group justify="space-between">
        <Text size="sm" fw={600}>
          {t("clipChain.checks")}
        </Text>
        <Button size="xs" variant="light" leftSection={<IconPlus size={14} />} onClick={onAdd}>
          {t("clipChain.addCheck")}
        </Button>
      </Group>
      {ordered.length === 0 && (
        <Text size="sm" c="dimmed">
          {t("clipChain.noChecks")}
        </Text>
      )}
      {ordered.length > 0 && (
        <Table.ScrollContainer minWidth={n * 44 + 420}>
          <Table withColumnBorders verticalSpacing={4} fz="xs">
            <Table.Thead>
              <Table.Tr>
                <Table.Th miw={220}>{t("clipChain.check")}</Table.Th>
                {range(1, n).map((k) => (
                  <Table.Th key={k} ta="center" w={44}>
                    C{k}
                  </Table.Th>
                ))}
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {ordered.map((c) => {
                const second = c.after === "uncertain";
                const skipped = test?.skipped.includes(c.id);
                return (
                  <Table.Tr key={c.id} opacity={c.enabled ? 1 : 0.5}>
                    <Table.Td>
                      <Stack gap={2} pl={depth(c) * 16}>
                        <Group gap={6} wrap="nowrap">
                          {c.parent && <Text size="xs">↳</Text>}
                          <Text size="sm" fw={600}>
                            {c.id}
                          </Text>
                          <Text size="xs" c="dimmed">
                            {c.model}
                          </Text>
                          {c.reasons.map((r) => (
                            <Badge key={r} size="xs" variant="light" color="red">
                              {r}
                            </Badge>
                          ))}
                          {skipped && (
                            <Badge size="xs" color="orange">
                              {t("clipChain.skippedCount")}
                            </Badge>
                          )}
                        </Group>
                        {c.parent && (
                          <Text size="xs" c="dimmed">
                            {t(`clipChain.after_${c.after ?? "ok"}`, { p: c.parent })}
                          </Text>
                        )}
                        {c.class_filter && (
                          <Text size="xs" c="dimmed">
                            {t("clipChain.onlyType", { types: c.class_filter.map((x) => typeName(chain, x)).join(", ") })}
                          </Text>
                        )}
                        {!second && (
                          <Group gap={4}>
                            {quick(c, t("clipChain.all"), null)}
                            {quick(c, t("clipChain.noneTick"), [])}
                            {quick(c, t("clipChain.first"), [1])}
                            {quick(c, t("clipChain.last"), [n])}
                            {n > 2 && quick(c, t("clipChain.inner"), range(2, n - 1))}
                            {c.all_clips && (
                              <Text size="xs" c="dimmed">
                                {t("clipChain.allLater")}
                              </Text>
                            )}
                          </Group>
                        )}
                      </Stack>
                    </Table.Td>
                    {range(1, n).map((k) => {
                      const r = result(k, c.id);
                      return (
                        <Table.Td key={k} ta="center">
                          <Stack gap={0} align="center">
                            <Checkbox
                              size="xs"
                              checked={c.clips.includes(k)}
                              disabled={second}
                              onChange={(e) => {
                                const on = e.currentTarget.checked;
                                const next = on ? [...c.clips, k].sort((a, b) => a - b) : c.clips.filter((x) => x !== k);
                                onOp({ op: "positions", check: c.id, clips: next });
                              }}
                            />
                            {r && (
                              <Tooltip label={`${r.label ?? ""} ${r.conf?.toFixed(2) ?? ""} → ${r.final}`}>
                                <Text
                                  size="xs"
                                  fw={700}
                                  c={r.outcome === "OK" ? "teal" : r.outcome === "NG" ? "red" : "orange"}
                                >
                                  {r.outcome === "OK" ? "✓" : r.outcome === "NG" ? "✗" : "?"}
                                </Text>
                              </Tooltip>
                            )}
                          </Stack>
                        </Table.Td>
                      );
                    })}
                    <Table.Td>
                      <Tooltip label={t("clipChain.removeCheck")}>
                        <Button
                          size="compact-xs"
                          variant="subtle"
                          color="red"
                          onClick={() => {
                            if (window.confirm(t("clipChain.removeCheckConfirm", { c: c.id })))
                              onOp({ op: "remove_check", check: c.id });
                          }}
                        >
                          <IconX size={12} />
                        </Button>
                      </Tooltip>
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Stack>
  );
}

function AddCheckModal({
  chain,
  onClose,
  onAdd,
}: {
  chain: ClipChain;
  onClose: () => void;
  onAdd: (op: ClipOp) => void;
}) {
  const { t, i18n } = useTranslation();
  const reasons = useQuery({ queryKey: ["reasons"], queryFn: api.reasons });
  const NEW = "\u0000new";
  const [id, setId] = useState("");
  const [slot, setSlot] = useState<string | null>(chain.classifiers[0]?.name ?? NEW);
  const [newSlot, setNewSlot] = useState("");
  const [newClasses, setNewClasses] = useState("OK, NG");
  const [map, setMap] = useState<Record<string, "OK" | "NG">>({});
  const [size, setSize] = useState<number | string>(128);
  const [conf, setConf] = useState<number | string>(0);
  const [below, setBelow] = useState<string>("NG");
  const [reason, setReason] = useState<string | null>(null);
  const [parent, setParent] = useState<string | null>(null);
  const [outcome, setOutcome] = useState("ok");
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
    classNames.map((c) => [c, map[c] ?? (c.toUpperCase() === "OK" ? "OK" : "NG")]),
  );
  const model = slot === NEW ? newSlot.trim() : (slot ?? "");
  const idOk = /^[a-z][a-z0-9_]*$/.test(id) && !chain.checks.some((c) => c.id === id);
  const ready = idOk && /^[a-z][a-z0-9_]*$/.test(model) && !!reason && classNames.length > 0;
  const lang = i18n.language.startsWith("ja") ? "ja" : "en";
  const parents = chain.checks.filter((c) => c.after !== "uncertain");

  return (
    <Modal opened onClose={onClose} title={t("clipChain.addCheck")} size="lg">
      <Stack gap="sm">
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
        <Group align="flex-end">
          <NumberInput label={t("clipChain.cropSize")} w={120} min={8} max={2048} value={size} onChange={setSize} />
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
            label: `${code} — ${txt[lang] ?? txt.ja ?? ""}`,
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
        <TextInput label={t("clipChain.note")} value={note} onChange={(e) => setNote(e.currentTarget.value)} />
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
  const lang = i18n.language.startsWith("ja") ? "ja" : "en";
  const [kind, setKind] = useState<Kind>("sample");
  const [sample, setSample] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileIs, setFileIs] = useState<"part" | "canvas">("part");
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const profile = parts.data?.find((p) => p.id === recipeId)?.profile;
  const samples = useQuery({
    queryKey: ["merge-samples", profile],
    queryFn: () => api.mergeSamples(profile ?? ""),
    enabled: kind === "sample" && !!profile,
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
  const ready = kind === "canvas" || (kind === "sample" && !!sample) || (kind === "upload" && !!file);
  const teach = () => {
    if (!test) return;
    const nominal = Object.fromEntries(
      Object.entries(test.measured).filter(([, v]) => v !== null) as [string, number][],
    );
    const types = chain.types ? test.clips.map((c) => (chain.type_by === "id" ? c.cls : c.name)) : undefined;
    if (window.confirm(t("clipChain.teachConfirm", { n: test.detected, cols: Object.keys(nominal).length })))
      onTeach({ op: "teach", clips: test.detected, ...(types ? { types } : {}), nominal });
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
              placeholder={samples.data?.length === 0 ? t("detect.noSamples") : undefined}
              data={(samples.data ?? []).map((s) => ({ value: s.name, label: s.saved_at.replace("T", " ").slice(0, 19) }))}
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
              <Badge color={test.inspection.status === "OK" ? "teal" : test.inspection.status === "NG" ? "red" : "orange"}>
                {test.inspection.status}
              </Badge>
              {test.inspection.reason && (
                <Text size="sm">{test.inspection.message[lang] ?? test.inspection.reason}</Text>
              )}
              <Text size="xs" c="dimmed">
                {t("clipChain.found", { n: test.detected })}
              </Text>
              <Button size="compact-xs" variant="subtle" onClick={() => setTest(null)}>
                {t("clipChain.clearTest")}
              </Button>
            </Group>
            {test.inspection.image_jpeg_b64 && (
              <Image src={`data:image/jpeg;base64,${test.inspection.image_jpeg_b64}`} fit="contain" mah={360} />
            )}
          </Stack>
        )}
      </Stack>
    </Card>
  );
}
