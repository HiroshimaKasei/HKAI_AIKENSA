// マーキング of クリップ構成 (docs/WORKFLOW_DESIGN.md §3.9): add, change and remove markings. A marking is found
// either between two clips (a class of the clip detector) or by its own detector in a window (like the 型部), and is
// judged either by being there (and the right colour) or by its distance from a clip / end with a tolerance (a
// column of the pitch table, left out of TOTAL). Every change is an operation of the clip-chain draft: previewed,
// tried with 試す and saved with the rest.
import {
  Alert,
  Button,
  Checkbox,
  Group,
  Modal,
  NumberInput,
  SegmentedControl,
  Select,
  Stack,
  TagsInput,
  Text,
  TextInput,
} from "@mantine/core";
import { IconTrash } from "@tabler/icons-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import type { ClipChain, ClipMarkItem, ClipOp } from "@/api/client";

type T = (k: string, o?: Record<string, unknown>) => string;
export type ReasonOption = { value: string; label: string };

/** Where a gap is, in words: 端 – C1 / C1 の前, C2 – C3, C5 – 端 / C5 の後. */
export function gapText(t: T, chain: ClipChain, g: number): string {
  const n = chain.clips;
  if (g <= 0)
    return chain.has_start
      ? t("clipChain.markGapStart")
      : t("clipChain.markGapBefore");
  if (g >= n)
    return chain.has_end
      ? t("clipChain.markGapEnd", { n })
      : t("clipChain.markGapAfter", { n });
  return t("clipChain.markGap", { a: g, b: g + 1 });
}

const gapData = (t: T, chain: ClipChain) =>
  Array.from({ length: chain.clips + 1 }, (_, g) => ({
    value: String(g),
    label: gapText(t, chain, g),
  }));

const same = (a: unknown[], b: unknown[]) =>
  a.length === b.length && a.every((x, i) => String(x) === String(b[i]));
const names = (xs: (string | number)[]) => xs.map(String);
const ruleReason = (m: ClipMarkItem, func: string) =>
  m.rules.find((r) => r.when.replace(/\s/g, "") === `${func}(${m.id})`)
    ?.reason ?? null;

/** Opens 2. 領域・ウィンドウ (where the window of a window marking is moved). */
function MoveWindow({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const [, setParams] = useSearchParams();
  return (
    <Button
      size="xs"
      variant="default"
      onClick={() => {
        onClose();
        setParams(
          (p) => {
            p.set("ptab", "area");
            return p;
          },
          { replace: true },
        );
      }}
    >
      {t("clipChain.markWindowMove")}
    </Button>
  );
}

function Judge({
  t,
  window,
  pitchStyle,
  measure,
  setMeasure,
}: {
  t: T;
  window: boolean;
  pitchStyle: boolean; // 型部 (marker_pitch): measured or not, no side
  measure: string;
  setMeasure: (m: string) => void;
}) {
  const on = measure !== "none";
  return (
    <Stack gap={6}>
      <Text size="sm" fw={600}>
        {t("clipChain.markJudge")}
      </Text>
      <SegmentedControl
        size="xs"
        value={on ? "distance" : "presence"}
        onChange={(v) =>
          setMeasure(v === "presence" ? "none" : pitchStyle ? "clip" : "left")
        }
        data={[
          { value: "presence", label: t("clipChain.markPresence") },
          { value: "distance", label: t("clipChain.markDistance") },
        ]}
      />
      {on && !pitchStyle && (
        <Stack gap={4}>
          <Text size="xs" c="dimmed">
            {t("clipChain.markFrom")}
          </Text>
          <SegmentedControl
            size="xs"
            value={measure}
            onChange={setMeasure}
            data={[
              {
                value: "left",
                label: t(
                  window ? "clipChain.markFromLeftW" : "clipChain.markFromLeft",
                ),
              },
              {
                value: "right",
                label: t(
                  window
                    ? "clipChain.markFromRightW"
                    : "clipChain.markFromRight",
                ),
              },
            ]}
          />
        </Stack>
      )}
    </Stack>
  );
}

function NomTol({
  t,
  nominal,
  tol,
  setNominal,
  setTol,
}: {
  t: T;
  nominal: number | string;
  tol: number | string;
  setNominal: (v: number | string) => void;
  setTol: (v: number | string) => void;
}) {
  return (
    <Group gap="sm" grow>
      <NumberInput
        size="xs"
        label={t("clipChain.markNominal")}
        min={0}
        max={100000}
        decimalScale={3}
        value={nominal}
        onChange={setNominal}
      />
      <NumberInput
        size="xs"
        label={t("clipChain.markTol")}
        min={0}
        max={100000}
        decimalScale={3}
        value={tol}
        onChange={setTol}
      />
    </Group>
  );
}

/** Change a marking on its own step (gap_marking, or the 型部 marker_pitch). */
export function EditMarkModal({
  chain,
  mark,
  reasons,
  onOp,
  onClose,
}: {
  chain: ClipChain;
  mark: ClipMarkItem;
  reasons: ReasonOption[];
  onOp: (ops: ClipOp[]) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const legacy = mark.step_type === "marker_pitch";
  const inWindow = mark.kind === "window";
  const col = chain.columns.find((c) => c.key === mark.column);
  const [classes, setClasses] = useState(names(mark.classes));
  const [wrong, setWrong] = useState(names(mark.wrong));
  const [ref, setRef] = useState(names(mark.ref_classes));
  const [gap, setGap] = useState(String(mark.gap ?? 0));
  const [measure, setMeasure] = useState<string>(mark.measure);
  const [pick, setPick] = useState(mark.pick ?? "rightmost");
  const [nominal, setNominal] = useState<number | string>(col?.nominal ?? 0);
  const [tol, setTol] = useState<number | string>(col?.tol ?? 1);
  const [reason, setReason] = useState(ruleReason(mark, "missing"));
  const [wrongReason, setWrongReason] = useState(
    ruleReason(mark, "wrong") ?? "MARKING_COLOR_MISMATCH",
  );
  const suggest = inWindow
    ? Object.values(mark.model?.classes ?? {})
    : chain.marking_classes;

  const apply = () => {
    const op: ClipOp = { op: "edit_marking", marking: mark.id };
    const extra: ClipOp[] = [];
    if (!same(classes, names(mark.classes))) op.classes = classes;
    if (!legacy && !same(wrong, names(mark.wrong))) op.wrong_classes = wrong;
    if (inWindow && !same(ref, names(mark.ref_classes))) op.ref_classes = ref;
    if (!inWindow && Number(gap) !== mark.gap) op.gap = Number(gap);
    if (legacy && pick !== mark.pick) op.pick = pick;
    const wasOn = mark.measure !== "none";
    const on = measure !== "none";
    if (measure !== mark.measure) op.measure = measure;
    if (on && !wasOn) {
      op.nominal = Number(nominal);
      op.tol = Number(tol);
    } else if (on && wasOn && col) {
      if (Number(tol) !== col.tol) op.tol = Number(tol);
      if (Number(nominal) !== col.nominal)
        extra.push({ op: "nominal", column: col.key, value: Number(nominal) });
    }
    if (reason && reason !== ruleReason(mark, "missing")) op.reason = reason;
    if (
      wrong.length > 0 &&
      wrongReason &&
      wrongReason !== ruleReason(mark, "wrong")
    )
      op.wrong_reason = wrongReason;
    const ops = Object.keys(op).length > 2 ? [op, ...extra] : extra;
    if (ops.length) onOp(ops);
    onClose();
  };

  return (
    <Modal
      opened
      onClose={onClose}
      size="lg"
      title={
        <Text fw={700}>
          {t("clipChain.markTitle", { id: mark.id })} ·{" "}
          {t(`clipChain.markKind_${mark.kind}`)}
        </Text>
      }
    >
      <Stack gap="sm">
        <TagsInput
          size="xs"
          label={t("clipChain.markClasses")}
          description={
            suggest.length
              ? t("clipChain.markClassesHelp")
              : t("clipChain.markNoClasses")
          }
          data={suggest}
          value={classes}
          onChange={setClasses}
          maxTags={legacy ? 1 : undefined}
        />
        {!legacy && (
          <TagsInput
            size="xs"
            label={t("clipChain.markWrong")}
            description={t("clipChain.markWrongHelp")}
            data={suggest.filter((c) => !classes.includes(c))}
            value={wrong}
            onChange={setWrong}
          />
        )}
        {inWindow ? (
          <Stack gap={4}>
            <Text size="sm" fw={600}>
              {t("clipChain.markWhere")}
            </Text>
            <Group gap="sm">
              <Text size="sm" ff="monospace">
                {t("clipChain.markWindow", {
                  rect: (mark.rect ?? []).join(", "),
                })}
              </Text>
              <MoveWindow onClose={onClose} />
            </Group>
            {mark.model && (
              <Text size="xs" c="dimmed">
                {t("clipChain.markModel")}: {mark.model.name} ·{" "}
                {t("clipChain.markModelHelp")}
              </Text>
            )}
          </Stack>
        ) : (
          <Select
            size="xs"
            label={t("clipChain.markWhere")}
            data={gapData(t, chain)}
            value={gap}
            onChange={(v) => v !== null && setGap(v)}
            allowDeselect={false}
          />
        )}
        <Judge
          t={t}
          window={inWindow}
          pitchStyle={legacy}
          measure={measure}
          setMeasure={setMeasure}
        />
        {measure !== "none" && legacy && (
          <Select
            size="xs"
            label={t("clipChain.markPick")}
            data={["rightmost", "leftmost", "first_two"].map((p) => ({
              value: p,
              label: t(`clipChain.markPick_${p}`),
            }))}
            value={pick}
            onChange={(v) => v && setPick(v)}
            allowDeselect={false}
          />
        )}
        {measure !== "none" && inWindow && (
          <TagsInput
            size="xs"
            label={t("clipChain.markRef")}
            data={suggest}
            value={ref}
            onChange={setRef}
            maxTags={legacy ? 1 : undefined}
          />
        )}
        {measure !== "none" && (
          <>
            <NomTol
              t={t}
              nominal={nominal}
              tol={tol}
              setNominal={setNominal}
              setTol={setTol}
            />
            {col && (
              <Text size="xs" c="dimmed">
                {t("clipChain.markColumnTotal", { c: `${col.label} (${col.key})` })}
              </Text>
            )}
          </>
        )}
        <Group gap="sm" grow align="flex-start">
          <Select
            size="xs"
            label={t("clipChain.markReason")}
            data={reasons}
            value={reason}
            onChange={setReason}
            searchable
          />
          {!legacy && wrong.length > 0 && (
            <Select
              size="xs"
              label={t("clipChain.markWrongReason")}
              data={reasons}
              value={wrongReason}
              onChange={(v) => v && setWrongReason(v)}
              searchable
            />
          )}
        </Group>
        <Group justify="space-between">
          <Button
            size="xs"
            color="red"
            variant="light"
            leftSection={<IconTrash size={14} />}
            onClick={() => {
              if (window.confirm(t("clipChain.markRemoveConfirm", { id: mark.id }))) {
                onOp([{ op: "remove_marking", marking: mark.id }]);
                onClose();
              }
            }}
          >
            {t("clipChain.markRemove")}
          </Button>
          <Button size="xs" disabled={!classes.length} onClick={apply}>
            {t("clipChain.markApply")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** A marking of the clips + markings order list (828387YA1A): move it, change its class, remove it. */
export function OrderMarkModal({
  chain,
  n,
  onOp,
  onClose,
}: {
  chain: ClipChain;
  n: number;
  onOp: (ops: ClipOp[]) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const mk = chain.markings!;
  const m = mk.marks[n]!;
  const det = chain.detector?.classes ?? null;
  const markingNames = new Set([
    ...mk.classes.map(String),
    ...chain.marking_classes,
  ]);
  const typeData = det
    ? Object.entries(det)
        .filter(([, name]) => markingNames.has(name))
        .map(([id, name]) => ({
          value: chain.type_by === "id" ? id : name,
          label: name,
        }))
    : [...markingNames].map((x) => ({ value: x, label: x }));
  const [gap, setGap] = useState(String(m.gap));
  const [type, setType] = useState(String(m.type));
  const apply = () => {
    const op: ClipOp = { op: "order_mark", mark: n };
    if (Number(gap) !== m.gap) op.gap = Number(gap);
    if (type !== String(m.type))
      op.type = chain.type_by === "id" ? Number(type) : type;
    if (Object.keys(op).length > 2) onOp([op]);
    onClose();
  };
  return (
    <Modal
      opened
      onClose={onClose}
      title={<Text fw={700}>{t("clipChain.markOrderTitle", { n: n + 1 })}</Text>}
    >
      <Stack gap="sm">
        <Alert color="gray" variant="light" py={6}>
          <Text size="xs">{t("clipChain.markOrderHelp")}</Text>
        </Alert>
        <Select
          size="xs"
          label={t("clipChain.markClasses")}
          data={typeData}
          value={type}
          onChange={(v) => v !== null && setType(v)}
          allowDeselect={false}
        />
        <Select
          size="xs"
          label={t("clipChain.markWhere")}
          data={gapData(t, chain)}
          value={gap}
          onChange={(v) => v !== null && setGap(v)}
          allowDeselect={false}
        />
        <Group justify="space-between">
          <Button
            size="xs"
            color="red"
            variant="light"
            leftSection={<IconTrash size={14} />}
            disabled={mk.marks.length < 2}
            onClick={() => {
              onOp([{ op: "order_mark", mark: n, remove: true }]);
              onClose();
            }}
          >
            {t("clipChain.markRemove")}
          </Button>
          <Button size="xs" onClick={apply}>
            {t("clipChain.markApply")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** Add a marking (every variant of the file; the others mirrored by default). */
export function AddMarkModal({
  chain,
  reasons,
  onOp,
  onClose,
}: {
  chain: ClipChain;
  reasons: ReasonOption[];
  onOp: (ops: ClipOp[]) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<"gap" | "window">("gap");
  const [id, setId] = useState(`mark${chain.marks.length + 1}`);
  const [model, setModel] = useState("");
  const [classes, setClasses] = useState<string[]>([]);
  const [wrong, setWrong] = useState<string[]>([]);
  const [ref, setRef] = useState<string[]>([]);
  const [gap, setGap] = useState(String(Math.min(1, chain.clips)));
  const [measure, setMeasure] = useState("none");
  const [nominal, setNominal] = useState<number | string>(0);
  const [tol, setTol] = useState<number | string>(1);
  const [reason, setReason] = useState<string | null>("MARKING_NOT_FOUND");
  const [wrongReason, setWrongReason] = useState("MARKING_COLOR_MISMATCH");
  const [mirror, setMirror] = useState(true);
  const [w0, h0] = chain.image_size ?? [800, 400];
  const rw = Math.min(400, w0);
  const rh = Math.min(200, h0);
  const [rect, setRect] = useState<(number | string)[]>([
    Math.round((w0 - rw) / 2),
    Math.round((h0 - rh) / 2),
    rw,
    rh,
  ]);
  const suggest = kind === "gap" ? chain.marking_classes : [];
  const many = chain.applies_to.length > 1 || chain.variants.length > 1;
  const add = () => {
    const op: ClipOp = {
      op: "add_marking",
      id,
      kind,
      classes,
      measure,
      reason,
      mirror: many ? mirror : false,
    };
    if (wrong.length) {
      op.wrong_classes = wrong;
      op.wrong_reason = wrongReason;
    }
    if (kind === "gap") op.gap = Number(gap);
    else {
      op.model = model || id;
      op.rect = rect.map(Number);
      if (ref.length) op.ref_classes = ref;
    }
    if (measure !== "none") {
      op.nominal = Number(nominal);
      op.tol = Number(tol);
    }
    onOp([op]);
    onClose();
  };
  return (
    <Modal
      opened
      onClose={onClose}
      size="lg"
      title={<Text fw={700}>{t("clipChain.markAddTitle")}</Text>}
    >
      <Stack gap="sm">
        <SegmentedControl
          size="xs"
          value={kind}
          onChange={(v) => setKind(v as "gap" | "window")}
          data={[
            { value: "gap", label: t("clipChain.markKind_gap") },
            { value: "window", label: t("clipChain.markKind_window") },
          ]}
        />
        <Text size="xs" c="dimmed">
          {t(`clipChain.markKindHelp_${kind}`)}
        </Text>
        <Group gap="sm" grow align="flex-start">
          <TextInput
            size="xs"
            label={t("clipChain.markId")}
            value={id}
            onChange={(e) => setId(e.currentTarget.value.trim())}
          />
          {kind === "window" && (
            <TextInput
              size="xs"
              label={t("clipChain.markModel")}
              description={t("clipChain.markModelHelp")}
              placeholder={id}
              value={model}
              onChange={(e) => setModel(e.currentTarget.value.trim())}
            />
          )}
        </Group>
        <TagsInput
          size="xs"
          label={t("clipChain.markClasses")}
          description={
            suggest.length || kind === "window"
              ? t("clipChain.markClassesHelp")
              : t("clipChain.markNoClasses")
          }
          data={suggest}
          value={classes}
          onChange={setClasses}
        />
        <TagsInput
          size="xs"
          label={t("clipChain.markWrong")}
          description={t("clipChain.markWrongHelp")}
          data={suggest.filter((c) => !classes.includes(c))}
          value={wrong}
          onChange={setWrong}
        />
        {kind === "gap" ? (
          <Select
            size="xs"
            label={t("clipChain.markWhere")}
            data={gapData(t, chain)}
            value={gap}
            onChange={(v) => v !== null && setGap(v)}
            allowDeselect={false}
          />
        ) : (
          <Stack gap={4}>
            <Text size="xs" c="dimmed">
              {t("clipChain.markWindowNew")}
            </Text>
            <Group gap="xs" grow>
              {["x", "y", "w", "h"].map((k, i) => (
                <NumberInput
                  key={k}
                  size="xs"
                  label={k}
                  min={i < 2 ? 0 : 1}
                  value={rect[i]}
                  onChange={(v) =>
                    setRect((r) => r.map((x, j) => (j === i ? v : x)))
                  }
                />
              ))}
            </Group>
          </Stack>
        )}
        <Judge
          t={t}
          window={kind === "window"}
          pitchStyle={false}
          measure={measure}
          setMeasure={setMeasure}
        />
        {measure !== "none" && kind === "window" && (
          <TagsInput
            size="xs"
            label={t("clipChain.markRef")}
            value={ref}
            onChange={setRef}
          />
        )}
        {measure !== "none" && (
          <>
            <NomTol
              t={t}
              nominal={nominal}
              tol={tol}
              setNominal={setNominal}
              setTol={setTol}
            />
            <Text size="xs" c="dimmed">
              {t("clipChain.markColumn", { c: id })}
            </Text>
          </>
        )}
        <Group gap="sm" grow align="flex-start">
          <Select
            size="xs"
            label={t("clipChain.markReason")}
            data={reasons}
            value={reason}
            onChange={setReason}
            searchable
          />
          {wrong.length > 0 && (
            <Select
              size="xs"
              label={t("clipChain.markWrongReason")}
              data={reasons}
              value={wrongReason}
              onChange={(v) => v && setWrongReason(v)}
              searchable
            />
          )}
        </Group>
        {many && (
          <Checkbox
            size="sm"
            label={t("clipChain.markMirror")}
            checked={mirror}
            onChange={(e) => setMirror(e.currentTarget.checked)}
          />
        )}
        <Group justify="flex-end">
          <Button
            size="xs"
            disabled={!id || !classes.length || !reason}
            onClick={add}
          >
            {t("clipChain.marksAdd")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
