// 品番・レシピ管理 → 領域・ウィンドウ: checks on one window of the part image, added without editing the part
// file by hand. 検出: a detector looks only inside the window and the number of objects is checked (e.g. the 型部
// mark is there, no foreign object). 分類: the window is cut out and classified (e.g. the right label). Saved in
// the part file for every variant; a check whose model is not linked on this PC yet is saved switched off.
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  TagsInput,
  Text,
  Textarea,
  TextInput,
  Title,
} from "@mantine/core";
import { IconPlus, IconTrash, IconViewfinder } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { localText, uiLang } from "@/i18n";
import { Link } from "react-router-dom";

import { api, partImageUrl, type Rect4, type WindowCheck, type WindowChecks } from "@/api/client";
import { usePartRefresh } from "@/components/PartFileNote";
import { normalizeRect, RoiEditor } from "@/components/RoiEditor";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const ID = /^[a-z][a-z0-9_]{0,40}$/;
type Kind = "detect" | "classify";
type Mode = "exact" | "at_least" | "at_most";

export function WindowChecksCard({
  recipeId,
  sample,
  onShowWindow,
}: {
  recipeId: string;
  sample: string | null;
  onShowWindow?: (step: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const qc = useQueryClient();
  const refresh = usePartRefresh();
  const q = useQuery({ queryKey: ["window-checks", recipeId], queryFn: () => api.windowChecks(recipeId) });
  const reasons = useQuery({ queryKey: ["reasons"], queryFn: api.reasons, staleTime: 60_000 });
  const reasonText = (code: string) => localText(reasons.data?.[code], lang) ?? code;
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<WindowCheck | null>(null);
  const done = (d: WindowChecks) => {
    qc.setQueryData(["window-checks", recipeId], d);
    refresh();
  };
  const enable = useMutation({
    mutationFn: ({ id, on }: { id: string; on: boolean }) => api.enableWindowCheck(recipeId, id, on),
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.removeWindowCheck(recipeId, id),
    onSuccess: (d) => {
      done(d);
      setRemoving(null);
    },
  });
  const d = q.data;

  const rule = (c: WindowCheck) => {
    if (c.kind === "detect") {
      const sign = c.mode === "at_least" ? "≥" : c.mode === "at_most" ? "≤" : "=";
      const what = c.keep_classes?.length ? ` (${c.keep_classes.join(", ")})` : "";
      return t("wcheck.ruleDetect", { sign, n: c.expect, what });
    }
    const cls = Object.entries(c.classes ?? {});
    const ok = cls.filter(([, v]) => v === "OK").map(([k]) => k);
    const ng = cls.filter(([, v]) => v === "NG").map(([k]) => k);
    return t("wcheck.ruleClassify", { ok: ok.join(", ") || "—", ng: ng.join(", ") || "—" });
  };

  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between" align="start">
          <div>
            <Title order={4}>{t("wcheck.title")}</Title>
            <Text size="sm" c="dimmed">
              {t("wcheck.help")}
            </Text>
          </div>
          <Button leftSection={<IconPlus size={16} />} onClick={() => setAdding(true)} disabled={!d}>
            {t("wcheck.add")}
          </Button>
        </Group>
        {q.error && <Alert color="red">{errText(q.error)}</Alert>}
        {d && d.checks.length === 0 && (
          <Text size="sm" c="dimmed">
            {t("wcheck.none")}
          </Text>
        )}
        {d && d.checks.length > 0 && (
          <Table withTableBorder verticalSpacing={6} fz="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t("wcheck.name")}</Table.Th>
                <Table.Th>{t("wcheck.kind")}</Table.Th>
                <Table.Th>{t("wcheck.window")}</Table.Th>
                <Table.Th>{t("wcheck.model")}</Table.Th>
                <Table.Th>{t("wcheck.rule")}</Table.Th>
                <Table.Th>{t("wcheck.reason")}</Table.Th>
                <Table.Th>{t("wcheck.on")}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {d.checks.map((c) => (
                <Table.Tr key={c.id}>
                  <Table.Td>
                    <Text ff="monospace" size="sm">
                      {c.id}
                    </Text>
                    {c.note && (
                      <Text size="xs" c="dimmed">
                        {c.note}
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>
                    <Badge variant="light" color={c.kind === "detect" ? "blue" : "grape"}>
                      {t(`wcheck.kind_${c.kind}`)}
                    </Badge>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4} wrap="nowrap">
                      <Text size="xs" ff="monospace">
                        {c.rect.join(", ")}
                      </Text>
                      {onShowWindow && (
                        <Button
                          size="compact-xs"
                          variant="subtle"
                          leftSection={<IconViewfinder size={12} />}
                          onClick={() => onShowWindow(c.window_step)}
                        >
                          {t("wcheck.show")}
                        </Button>
                      )}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <Stack gap={2}>
                      <Text size="xs" ff="monospace">
                        {c.model}
                      </Text>
                      {c.model_state === "ok" ? (
                        <Badge size="xs" color="teal" variant="light">
                          {t("wcheck.modelOk")}
                        </Badge>
                      ) : (
                        <Anchor
                          component={Link}
                          size="xs"
                          to={`/engineering/models?tab=import&part=${encodeURIComponent(recipeId)}&slot=${encodeURIComponent(c.model)}`}
                        >
                          {c.model_state === "missing" ? t("wcheck.modelMissing") : t("wcheck.modelError")}
                        </Anchor>
                      )}
                    </Stack>
                  </Table.Td>
                  <Table.Td>{rule(c)}</Table.Td>
                  <Table.Td>
                    {c.reasons.map((r) => (
                      <Text key={r} size="xs">
                        {reasonText(r)}
                      </Text>
                    ))}
                  </Table.Td>
                  <Table.Td>
                    <Switch
                      checked={c.enabled}
                      disabled={enable.isPending || (!c.enabled && c.model_state !== "ok")}
                      onChange={(e) => enable.mutate({ id: c.id, on: e.currentTarget.checked })}
                    />
                  </Table.Td>
                  <Table.Td>
                    <Button
                      size="compact-sm"
                      variant="subtle"
                      color="red"
                      leftSection={<IconTrash size={14} />}
                      onClick={() => setRemoving(c)}
                    >
                      {t("wcheck.remove")}
                    </Button>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
        {d && d.applies_to.length > 1 && (
          <Text size="xs" c="dimmed">
            {t("wcheck.allVariants", { list: d.applies_to.join(", ") })}
          </Text>
        )}
        {enable.error && <Alert color="red">{errText(enable.error)}</Alert>}
      </Stack>
      {d && (
        <AddWindowCheck
          opened={adding}
          onClose={() => setAdding(false)}
          recipeId={recipeId}
          sample={sample}
          data={d}
          reasonOptions={Object.keys(reasons.data ?? {}).map((code) => ({
            value: code,
            label: `${reasonText(code)} (${code})`,
          }))}
          onAdded={(res, step) => {
            done(res);
            setAdding(false);
            onShowWindow?.(step);
          }}
        />
      )}
      <Modal opened={removing != null} onClose={() => setRemoving(null)} title={t("wcheck.removeTitle")} centered>
        {removing && (
          <Stack>
            <Text size="sm">{t("wcheck.removeText", { id: removing.id, steps: removing.steps.join(", ") })}</Text>
            {remove.error && <Alert color="red">{errText(remove.error)}</Alert>}
            <Group justify="flex-end">
              <Button variant="default" onClick={() => setRemoving(null)}>
                {t("common.cancel")}
              </Button>
              <Button color="red" loading={remove.isPending} onClick={() => remove.mutate(removing.id)}>
                {t("wcheck.remove")}
              </Button>
            </Group>
          </Stack>
        )}
      </Modal>
    </Card>
  );
}

function AddWindowCheck({
  opened,
  onClose,
  recipeId,
  sample,
  data,
  reasonOptions,
  onAdded,
}: {
  opened: boolean;
  onClose: () => void;
  recipeId: string;
  sample: string | null;
  data: WindowChecks;
  reasonOptions: { value: string; label: string }[];
  onAdded: (d: WindowChecks, windowStep: string) => void;
}) {
  const { t } = useTranslation();
  const size = (data.part_image_size ?? [1000, 300]) as [number, number];
  const [kind, setKind] = useState<Kind>("detect");
  const [id, setId] = useState("");
  const [rect, setRect] = useState<Rect4>([0, 0, 100, 100]);
  const [slot, setSlot] = useState<string | null>(null); // an existing slot, or null = a new one
  const [newSlot, setNewSlot] = useState("");
  const [classes, setClasses] = useState<string[]>([]); // detect: which classes to count
  const [expect, setExpect] = useState<number>(1);
  const [mode, setMode] = useState<Mode>("at_least");
  const [conf, setConf] = useState<number>(0.5);
  const [meaning, setMeaning] = useState<Record<string, "OK" | "NG">>({}); // classify
  const [okNames, setOkNames] = useState<string[]>([]);
  const [ngNames, setNgNames] = useState<string[]>([]);
  const [minConf, setMinConf] = useState<number>(0);
  const [below, setBelow] = useState<"NG" | "OK" | "recheck">("NG");
  const [reason, setReason] = useState<string | null>(null);
  const [note, setNote] = useState("");
  useEffect(() => {
    if (!opened) return;
    const [w, h] = size;
    setRect(normalizeRect([Math.round(w * 0.4), Math.round(h * 0.25), Math.round(w * 0.12), Math.round(h * 0.5)], size));
    setId("");
    setNewSlot("");
    setSlot(null);
    setClasses([]);
    setMeaning({});
    setOkNames([]);
    setNgNames([]);
    setNote("");
  }, [opened]); // eslint-disable-line react-hooks/exhaustive-deps
  const task = kind === "detect" ? "detect" : "classify";
  const slots = data.models.filter((m) => m.task === task);
  const slotInfo = slots.find((m) => m.name === slot);
  const slotClasses = useMemo(() => Object.values(slotInfo?.classes ?? {}), [slotInfo]);
  useEffect(() => {
    setMeaning(Object.fromEntries(slotClasses.map((c, i) => [c, i === 0 ? "OK" : "NG"])) as Record<string, "OK" | "NG">);
  }, [slotClasses.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const model = slot ?? newSlot;
  const classMap: Record<string, "OK" | "NG"> = slotClasses.length
    ? meaning
    : { ...Object.fromEntries(okNames.map((n) => [n, "OK"])), ...Object.fromEntries(ngNames.map((n) => [n, "NG"])) };
  const valid =
    ID.test(id) &&
    ID.test(model) &&
    reason != null &&
    (kind === "detect" || (Object.keys(classMap).length > 0 && Object.values(classMap).includes("OK")));
  const add = useMutation({
    mutationFn: () =>
      api.addWindowCheck(recipeId, {
        id,
        kind,
        rect,
        model,
        reason: reason ?? "",
        note: note || null,
        classes: kind === "detect" ? (classes.length ? classes : null) : classMap,
        expect,
        mode,
        conf,
        min_confidence: minConf,
        below,
      }),
    onSuccess: (d) => onAdded(d, kind === "detect" ? `${id}_find` : id),
  });
  const imgUrl = useMemo(() => (opened ? partImageUrl(recipeId, 2400, sample) : null), [opened, recipeId, sample]);
  // every window of the part as a grey reference (the windows of the other steps and of the checks)
  const regions = useQuery({
    queryKey: ["part-regions", recipeId],
    queryFn: () => api.partRegions(recipeId),
    enabled: opened,
  });
  const ghosts = (regions.data?.windows ?? []).flatMap((w) =>
    w.kind === "rect" && w.rect ? [{ rect: w.rect as Rect4, label: w.step }] : [],
  );
  const [zoom, setZoom] = useState(false);
  // a long strip (6528 × 431) gets a low editor, a near-square part a high one
  const editorHeight = Math.round(Math.max(160, Math.min(440, (1100 * size[1]) / size[0])));
  const setR = (i: number, v: number | string) => {
    const r = [...rect] as Rect4;
    r[i] = Number(v) || 0;
    setRect(normalizeRect(r, size));
  };

  return (
    <Modal opened={opened} onClose={onClose} title={t("wcheck.addTitle")} size="90%" centered>
      <Stack>
        <SegmentedControl
          value={kind}
          onChange={(v) => {
            setKind(v as Kind);
            setSlot(null);
          }}
          data={[
            { value: "detect", label: t("wcheck.kindDetectLong") },
            { value: "classify", label: t("wcheck.kindClassifyLong") },
          ]}
        />
        <Text size="sm" c="dimmed">
          {t(kind === "detect" ? "wcheck.detectHelp" : "wcheck.classifyHelp")}
        </Text>
        <Group justify="space-between" wrap="nowrap" align="end">
          <Text size="sm" fw={500}>
            {t("wcheck.drawWindow", { w: size[0], h: size[1] })}
          </Text>
          <SegmentedControl
            size="xs"
            value={zoom ? "zoom" : "all"}
            onChange={(v) => setZoom(v === "zoom")}
            data={[
              { value: "all", label: t("wcheck.viewAll") },
              { value: "zoom", label: t("wcheck.viewZoom") },
            ]}
          />
        </Group>
        <RoiEditor
          imageUrl={imgUrl}
          size={size}
          rect={rect}
          onChange={setRect}
          ghosts={ghosts}
          zoom={zoom}
          height={zoom ? 440 : editorHeight}
        />
        <SimpleGrid cols={4} spacing="xs" maw={560}>
          {(["x", "y", "w", "h"] as const).map((n, i) => (
            <NumberInput key={n} label={n} value={rect[i]} min={0} step={10} onChange={(v) => setR(i, v)} />
          ))}
        </SimpleGrid>
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          <TextInput
            label={t("wcheck.id")}
            description={t("wcheck.idHelp")}
            value={id}
            onChange={(e) => {
              const v = e.currentTarget.value.toLowerCase();
              setId(v);
              if (!slot) setNewSlot(v ? `${v}_${kind === "detect" ? "det" : "cls"}` : "");
            }}
            error={id && !ID.test(id) ? t("wcheck.idBad") : undefined}
          />
          <Select
            label={t("wcheck.reason")}
            searchable
            value={reason}
            onChange={setReason}
            data={reasonOptions}
            description={t("wcheck.reasonHelp")}
          />
          <Select
            label={t("wcheck.modelSlot")}
            description={t("wcheck.modelSlotHelp")}
            value={slot ?? "__new"}
            onChange={(v) => setSlot(v === "__new" || v == null ? null : v)}
            data={[
              { value: "__new", label: t("wcheck.newSlot") },
              ...slots.map((m) => ({
                value: m.name,
                label: `${m.name}${m.status === "ok" ? "" : ` (${t("wcheck.modelMissing")})`}`,
              })),
            ]}
          />
          {slot == null && (
            <TextInput
              label={t("wcheck.newSlotName")}
              description={t("wcheck.newSlotHelp")}
              value={newSlot}
              onChange={(e) => setNewSlot(e.currentTarget.value.toLowerCase())}
              error={newSlot && !ID.test(newSlot) ? t("wcheck.idBad") : undefined}
            />
          )}
        </SimpleGrid>
        {kind === "detect" ? (
          <SimpleGrid cols={{ base: 1, md: 4 }}>
            <SegmentedControl
              value={mode}
              onChange={(v) => setMode(v as Mode)}
              data={[
                { value: "at_least", label: t("wcheck.atLeast") },
                { value: "exact", label: t("wcheck.exact") },
                { value: "at_most", label: t("wcheck.atMost") },
              ]}
              style={{ alignSelf: "end" }}
            />
            <NumberInput label={t("wcheck.expect")} value={expect} min={0} max={1000} onChange={(v) => setExpect(Number(v) || 0)} />
            <TagsInput
              label={t("wcheck.countClasses")}
              description={t("wcheck.countClassesHelp")}
              data={slotClasses}
              value={classes}
              onChange={setClasses}
            />
            <NumberInput
              label={t("wcheck.conf")}
              value={conf}
              min={0.05}
              max={1}
              step={0.05}
              decimalScale={2}
              onChange={(v) => setConf(Number(v) || 0.5)}
            />
          </SimpleGrid>
        ) : (
          <Stack gap="xs">
            {slotClasses.length > 0 ? (
              <Group gap="md">
                {slotClasses.map((c) => (
                  <Group key={c} gap={6}>
                    <Text size="sm" ff="monospace">
                      {c}
                    </Text>
                    <SegmentedControl
                      size="xs"
                      value={meaning[c] ?? "NG"}
                      onChange={(v) => setMeaning({ ...meaning, [c]: v as "OK" | "NG" })}
                      data={["OK", "NG"]}
                      color={meaning[c] === "OK" ? "teal" : "red"}
                    />
                  </Group>
                ))}
              </Group>
            ) : (
              <SimpleGrid cols={{ base: 1, md: 2 }}>
                <TagsInput label={t("wcheck.okClasses")} description={t("wcheck.classesTyped")} value={okNames} onChange={setOkNames} />
                <TagsInput label={t("wcheck.ngClasses")} description={t("wcheck.classesTyped")} value={ngNames} onChange={setNgNames} />
              </SimpleGrid>
            )}
            <SimpleGrid cols={{ base: 1, md: 2 }} maw={640}>
              <NumberInput
                label={t("wcheck.minConf")}
                description={t("wcheck.minConfHelp")}
                value={minConf}
                min={0}
                max={1}
                step={0.05}
                decimalScale={2}
                onChange={(v) => setMinConf(Number(v) || 0)}
              />
              <Select
                label={t("wcheck.below")}
                value={below}
                onChange={(v) => setBelow((v as "NG" | "OK" | "recheck") ?? "NG")}
                disabled={minConf === 0}
                data={[
                  { value: "NG", label: "NG" },
                  { value: "recheck", label: t("wcheck.recheck") },
                  { value: "OK", label: "OK" },
                ]}
              />
            </SimpleGrid>
          </Stack>
        )}
        <Textarea label={t("wcheck.note")} value={note} onChange={(e) => setNote(e.currentTarget.value)} autosize minRows={1} />
        {!(slotInfo?.status === "ok") && <Alert color="yellow">{t("wcheck.savedOff")}</Alert>}
        {add.error && <Alert color="red">{errText(add.error)}</Alert>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button leftSection={<IconPlus size={16} />} disabled={!valid} loading={add.isPending} onClick={() => add.mutate()}>
            {t("wcheck.addSave")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
