// AI model settings of one part: for every step that runs a model, the model input size (imgsz; SAHI: the size
// each tile is resized to) and the confidence threshold. They live in the part file (every station that uses it).
// Workflow: on the 検出ビューア, change a value and press 検出する — the run uses the unsaved value — then 保存
// writes it into the part file (backup kept; 元に戻す puts the previous file back). The part page shows the same
// card with a link to the viewer. 備考: a one-line note per step, saved with the same button (not a trial value).
// A sam_refine step (YOLO box → SAM outline) has the box expansion instead: % of the box + px on every side.
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  Table,
  Text,
  TextInput,
  Tooltip,
} from "@mantine/core";
import { IconArrowBackUp, IconDeviceFloppy, IconFocus2, IconInfoCircle, IconX } from "@tabler/icons-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { api, type InferenceStep, type InferenceValues, type StepValues } from "@/api/client";

type Row = StepValues;

/** ``draft`` / ``onDraft``: the unsaved values, kept by the page (the 検出ビューア runs with them). Without
 * them the card keeps its own. ``tryHint``: say that 検出する uses the unsaved values. */
export function InferenceSettingsCard({
  recipeId,
  draft: outer,
  onDraft,
  tryHint = false,
  viewerLink = false,
}: {
  recipeId: string;
  draft?: InferenceValues;
  onDraft?: (d: InferenceValues) => void;
  tryHint?: boolean;
  viewerLink?: boolean;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [own, setOwn] = useState<InferenceValues>({});
  const draft = outer ?? own;
  const setDraft = onDraft ?? setOwn;
  const [notes, setNotes] = useState<Record<string, string>>({}); // 備考 being typed, per step
  useEffect(() => setNotes({}), [recipeId]);
  const q = useQuery({
    queryKey: ["part-inference", recipeId],
    queryFn: () => api.partInference(recipeId),
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["part-inference", recipeId] });
    void qc.invalidateQueries({ queryKey: ["part-pitch", recipeId] });
  };
  const noteChanged = (s: InferenceStep) =>
    notes[s.step] !== undefined && notes[s.step]!.trim() !== (s.note ?? "");
  const save = useMutation({
    mutationFn: async () => {
      for (const s of q.data?.steps ?? []) {
        const values = draft[s.step];
        const note = noteChanged(s) ? notes[s.step]!.trim() : undefined;
        if (values || note !== undefined) await api.setPartInference(recipeId, s.step, values ?? {}, note);
      }
    },
    onSuccess: () => (setDraft({}), setNotes({}), refresh()),
    onSettled: refresh,
  });
  const undo = useMutation({
    mutationFn: async () => {
      if (!q.data?.builtin) return void (await api.undoPartNominal(recipeId));
      // a part that comes with the program: this PC's values go, the program's apply again
      for (const s of q.data.steps) if (s.local_keys.length) await api.resetPartInference(recipeId, s.step);
    },
    onSuccess: () => (setDraft({}), setNotes({}), refresh()),
  });

  const data = q.data;
  const steps = data?.steps ?? [];
  const dirty = Object.keys(draft).length > 0 || steps.some(noteChanged);
  const expandCol = steps.some((s) => s.expand_keys.length > 0);

  const change = (s: InferenceStep, patch: Row) => {
    const next: Row = { ...draft[s.step], ...patch };
    if (next.conf !== undefined && next.conf === s.conf) delete next.conf;
    if (next.imgsz !== undefined && next.imgsz === s.imgsz) delete next.imgsz;
    if (next.margin_px !== undefined && next.margin_px === s.margin_px) delete next.margin_px;
    if (next.margin !== undefined && next.margin === s.margin) delete next.margin;
    const all = { ...draft };
    if (Object.keys(next).length) all[s.step] = next;
    else delete all[s.step];
    setDraft(all);
  };

  const builtin = !!data?.builtin;
  const scopeText = (s: InferenceStep) =>
    builtin
      ? s.local_keys.length
        ? t("infer.scopeLocal")
        : t("infer.scopeProgram")
      : s.scope === "variant"
      ? t("infer.scopeVariant")
      : s.variants.length > 1
        ? t("infer.scopeAll", { list: s.variants.join(", ") })
        : t("infer.scopeFile");

  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs" wrap="nowrap" align="baseline">
        <Group gap="md" align="baseline" wrap="nowrap">
          <Text fw={700} style={{ whiteSpace: "nowrap" }}>
            {t("infer.title")}
          </Text>
          <Text size="sm" c="dimmed">
            {t("infer.help")} {tryHint && t("infer.tryHint")}
          </Text>
        </Group>
        {viewerLink && (
          <Anchor
            component={Link}
            to={`/engineering/detection?part=${encodeURIComponent(recipeId)}`}
            size="sm"
            style={{ whiteSpace: "nowrap" }}
          >
            <Group gap={4}>
              <IconFocus2 size={16} />
              {t("infer.openViewer")}
            </Group>
          </Anchor>
        )}
      </Group>
      {q.error && <Alert color="red">{q.error.message}</Alert>}
      {data && steps.length === 0 && <Text c="dimmed">{t("infer.none")}</Text>}
      {steps.length > 0 && (
        <Table.ScrollContainer minWidth={980}>
          <Table verticalSpacing={4} style={{ whiteSpace: "nowrap" }}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("infer.step")}</Table.Th>
                <Table.Th>{t("infer.model")}</Table.Th>
                <Table.Th w={230}>{t("infer.imgsz")}</Table.Th>
                <Table.Th w={110}>{t("infer.conf")}</Table.Th>
                {expandCol && (
                  <Table.Th w={220}>
                    <Tooltip label={t("infer.expandHelp")} multiline w={320}>
                      <Group gap={4} wrap="nowrap" style={{ cursor: "help" }}>
                        {t("infer.expand")}
                        <IconInfoCircle size={14} style={{ opacity: 0.6 }} />
                      </Group>
                    </Tooltip>
                  </Table.Th>
                )}
                <Table.Th>{t("infer.appliesTo")}</Table.Th>
                <Table.Th miw={220}>{t("infer.note")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {steps.map((s) => {
                const d = draft[s.step] ?? {};
                const size = d.imgsz !== undefined ? d.imgsz : s.imgsz;
                const conf = d.conf !== undefined ? d.conf : s.conf;
                const marginPx = d.margin_px !== undefined ? d.margin_px : s.margin_px;
                const margin = d.margin !== undefined ? d.margin : s.margin;
                const changed =
                  d.imgsz !== undefined ||
                  d.conf !== undefined ||
                  d.margin_px !== undefined ||
                  d.margin !== undefined ||
                  noteChanged(s);
                return (
                  <Table.Tr
                    key={s.step}
                    style={changed ? { background: "var(--mantine-color-orange-light)" } : undefined}
                  >
                    <Table.Td>
                      <Group gap={6} wrap="nowrap">
                        <Text ff="monospace" fw={600} size="sm">
                          {s.step}
                        </Text>
                        <Badge size="xs" variant="light" color="gray" tt="none">
                          {s.type}
                        </Badge>
                        {!s.enabled && (
                          <Badge size="xs" color="gray">
                            {t("detect.disabled")}
                          </Badge>
                        )}
                        {changed && (
                          <Badge size="xs" color="orange">
                            {t("infer.unsaved")}
                          </Badge>
                        )}
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={6} wrap="nowrap">
                        <Text size="sm" fw={600}>
                          {s.model}
                        </Text>
                        {s.alias && (
                          <Text size="xs" c="dimmed" ff="monospace" truncate="end" maw={300} title={s.alias}>
                            {s.alias}
                          </Text>
                        )}
                        {s.model_status !== "ok" && (
                          <Badge size="xs" color="red">
                            {t(`models.mst.${s.model_status}`)}
                          </Badge>
                        )}
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      {s.size_key ? (
                        <Group gap={6} wrap="nowrap">
                          <NumberInput
                            size="xs"
                            w={96}
                            value={size ?? ""}
                            min={32}
                            max={4096}
                            step={32}
                            allowDecimal={false}
                            placeholder={
                              s.trained_imgsz ? t("infer.trained", { n: s.trained_imgsz }) : t("infer.modelDefault")
                            }
                            onChange={(v) => change(s, { imgsz: v === "" ? null : Number(v) })}
                          />
                          <SizeHint s={s} size={size ?? null} />
                        </Group>
                      ) : (
                        <Text c="dimmed">—</Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      {s.conf_key ? (
                        <Tooltip
                          label={t(s.conf_key === "min_confidence" ? "infer.confClassifier" : "infer.confDetect")}
                          multiline
                          w={300}
                        >
                          <NumberInput
                            size="xs"
                            value={conf ?? ""}
                            min={0}
                            max={1}
                            step={0.05}
                            decimalScale={3}
                            w={90}
                            onChange={(v) => v !== "" && change(s, { conf: Number(v) })}
                          />
                        </Tooltip>
                      ) : (
                        <Text c="dimmed">—</Text>
                      )}
                    </Table.Td>
                    {expandCol && (
                      <Table.Td>
                        {s.expand_keys.length > 0 ? (
                          <Group gap={4} wrap="nowrap">
                            <NumberInput
                              size="xs"
                              w={84}
                              min={0}
                              max={200}
                              step={1}
                              decimalScale={1}
                              suffix={` ${t("infer.expandPct")}`}
                              value={margin != null ? Math.round(margin * 1000) / 10 : ""}
                              onChange={(v) => v !== "" && change(s, { margin: Number(v) / 100 })}
                            />
                            <Text size="xs">+</Text>
                            <NumberInput
                              size="xs"
                              w={84}
                              min={0}
                              max={500}
                              step={2}
                              allowDecimal={false}
                              suffix={` ${t("infer.expandPx")}`}
                              value={marginPx ?? ""}
                              onChange={(v) => v !== "" && change(s, { margin_px: Number(v) })}
                            />
                          </Group>
                        ) : (
                          <Text c="dimmed">—</Text>
                        )}
                      </Table.Td>
                    )}
                    <Table.Td>
                      <Text size="xs" c="dimmed">
                        {scopeText(s)}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <TextInput
                        size="xs"
                        maxLength={500}
                        value={notes[s.step] ?? s.note ?? ""}
                        placeholder={builtin ? t("infer.noteProgram") : t("infer.notePlaceholder")}
                        disabled={builtin}
                        onChange={(e) => {
                          const v = e.currentTarget.value;
                          setNotes((n) => ({ ...n, [s.step]: v }));
                        }}
                      />
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      {(save.error || undo.error) && (
        <Alert color="red" mt="xs">
          {(save.error ?? undo.error)?.message}
        </Alert>
      )}
      {steps.length > 0 && (
        <Group justify="space-between" mt="sm">
          <Text size="xs" c="dimmed">
            {builtin ? t("infer.saveToPc") : t("infer.saveTo", { file: data?.part_file ?? "?" })}
          </Text>
          <Group gap="xs">
            <Button
              size="xs"
              variant="default"
              leftSection={<IconArrowBackUp size={16} />}
              disabled={(builtin ? !steps.some((s) => s.local_keys.length) : !data?.backups) || dirty}
              loading={undo.isPending}
              onClick={() => undo.mutate()}
            >
              {builtin ? t("infer.toProgram") : t("infer.undo", { n: data?.backups ?? 0 })}
            </Button>
            <Button
              size="xs"
              variant="default"
              leftSection={<IconX size={16} />}
              disabled={!dirty}
              onClick={() => (setDraft({}), setNotes({}))}
            >
              {t("infer.discard")}
            </Button>
            <Button
              size="xs"
              color="orange"
              leftSection={<IconDeviceFloppy size={16} />}
              disabled={!dirty}
              loading={save.isPending}
              onClick={() => save.mutate()}
            >
              {builtin ? t("infer.savePc") : t("infer.save")}
            </Button>
          </Group>
        </Group>
      )}
    </Card>
  );
}

/** Next to the image-size input, on the same line: the size the model really runs at when it is not a multiple of
 * 32 (orange), the trained size, and an (i) with the whole explanation (SAHI tiles included). */
function SizeHint({ s, size }: { s: InferenceStep; size: number | null }) {
  const { t } = useTranslation();
  const runs = size != null && size % 32 !== 0 ? Math.ceil(size / 32) * 32 : null;
  const full = [
    runs != null ? t("infer.runsAt", { n: runs }) : null,
    s.trained_imgsz ? t("infer.trainedShort", { n: s.trained_imgsz }) : null,
    s.slice ? t("infer.tile", { h: s.slice[0], w: s.slice[1] }) : null,
  ].filter(Boolean);
  if (full.length === 0) return null;
  return (
    <Tooltip label={full.join(" · ")} multiline w={280}>
      <Group gap={4} wrap="nowrap" style={{ cursor: "help" }}>
        {runs != null ? (
          <Text size="xs" c="orange" fw={600}>
            {t("infer.runsAtShort", { n: runs })}
          </Text>
        ) : s.trained_imgsz ? (
          <Text size="xs" c="dimmed">
            {t("infer.trainedShort", { n: s.trained_imgsz })}
          </Text>
        ) : null}
        <IconInfoCircle size={14} style={{ opacity: 0.6, flex: "none" }} />
      </Group>
    </Tooltip>
  );
}
