// バリエーション: the part numbers of one part file (docs/WORKFLOW_DESIGN.md §3.4.1). Variants are not detected:
// the engineer adds, edits (id, part number, name, side), reorders, splits off and removes them here. Each change
// is written into the part file with a backup (元に戻す).
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconArrowBackUp,
  IconArrowDown,
  IconArrowUp,
  IconCopy,
  IconPencil,
  IconPlus,
  IconScissors,
  IconTrash,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type PartVariant, type PartVariants, type RecipeInfo } from "@/api/client";
import { partOptions } from "@/partLabel";
import { SIDE_COLOR } from "@/parts";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Form = {
  id: string;
  part_number: string;
  name_ja: string;
  name_en: string;
  side: "LH" | "RH" | null;
  copy_from: string | null;
  base_id: string;
  /** recipe id of a part of another part file that moves here as this variant */
  move_from?: string | null;
};

export function VariantsCard({
  fileId,
  onChanged,
}: {
  fileId: string;
  onChanged?: (variant: string | null) => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["part-variants", fileId],
    queryFn: () => api.partVariants(fileId),
  });
  const [form, setForm] = useState<{
    mode: "add" | "edit";
    vid?: string;
    f: Form;
  } | null>(null);
  const [split, setSplit] = useState<{ vid: string; name: string } | null>(
    null,
  );
  const [drop, setDrop] = useState<string | null>(null);

  const done = (data: PartVariants, focus: string | null = null) => {
    qc.setQueryData(["part-variants", fileId], data);
    // every screen that shows parts reads them again (品番選択, this page's selector, pitch, …)
    void qc.invalidateQueries({
      predicate: (x) => x.queryKey[0] !== "part-variants",
    });
    onChanged?.(focus);
  };
  const run = useMutation({
    mutationFn: async (
      fn: () => Promise<{ data: PartVariants; focus: string | null }>,
    ) => fn(),
    onSuccess: ({ data, focus }) => {
      done(data, focus);
      setForm(null);
      setSplit(null);
      setDrop(null);
    },
  });
  const undo = useMutation({
    mutationFn: async () => {
      const first = q.data?.variants[0]?.recipe_id ?? fileId;
      await api.undoPartNominal(first);
      return api.partVariants(fileId);
    },
    onSuccess: (data) => done(data),
  });

  const d = q.data;
  if (!d) return null;
  const vs = d.variants;
  const move = (i: number, by: number) => {
    const order = vs.map((v) => v.id);
    const [x] = order.splice(i, 1);
    order.splice(i + by, 0, x!);
    run.mutate(async () => ({
      data: await api.reorderPartVariants(fileId, order),
      focus: null,
    }));
  };
  const openAdd = () =>
    setForm({
      mode: "add",
      f: {
        id: "",
        part_number: "",
        name_ja: vs[0]?.name_ja ?? "",
        name_en: vs[0]?.name_en ?? "",
        side: null,
        copy_from: null,
        base_id: "",
      },
    });
  const openEdit = (v: PartVariant) =>
    setForm({
      mode: "edit",
      vid: v.id,
      f: {
        id: v.id,
        part_number: v.part_number,
        name_ja: v.name_ja,
        name_en: v.name_en,
        side: v.side ?? null,
        copy_from: null,
        base_id: "",
      },
    });

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between" wrap="nowrap">
          <Group gap="md" align="baseline" wrap="nowrap">
            <Title order={4} style={{ whiteSpace: "nowrap" }}>
              {t("variants.title")}
            </Title>
            <Text size="sm" c="dimmed">
              {t("variants.help")}
            </Text>
          </Group>
          <Group gap="xs" wrap="nowrap">
            <Button
              size="xs"
              leftSection={<IconPlus size={14} />}
              onClick={openAdd}
            >
              {t("variants.add")}
            </Button>
            <Tooltip label={t("variants.undoHelp")}>
              <Button
                size="xs"
                variant="default"
                leftSection={<IconArrowBackUp size={14} />}
                disabled={!d.backups}
                loading={undo.isPending}
                onClick={() => undo.mutate()}
              >
                {t("variants.undo", { n: d.backups })}
              </Button>
            </Tooltip>
          </Group>
        </Group>
        {(run.error || undo.error) && (
          <Alert color="red" py={6}>
            {errText(run.error ?? undo.error)}
          </Alert>
        )}
        {vs.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t("variants.none", { number: d.part_number })}
          </Text>
        ) : (
          <Table fz="sm" verticalSpacing={4}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={64}>{t("variants.order")}</Table.Th>
                <Table.Th>{t("variants.id")}</Table.Th>
                <Table.Th>{t("variants.partNumber")}</Table.Th>
                <Table.Th>{t("variants.name")}</Table.Th>
                <Table.Th>{t("variants.side")}</Table.Th>
                <Table.Th>{t("variants.own")}</Table.Th>
                <Table.Th w={110} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {vs.map((v, i) => {
                const busy = d.selected === v.recipe_id;
                return (
                  <Table.Tr key={v.id}>
                    <Table.Td>
                      <Group gap={2} wrap="nowrap">
                        <ActionIcon
                          size="sm"
                          variant="subtle"
                          disabled={i === 0}
                          onClick={() => move(i, -1)}
                          aria-label="up"
                        >
                          <IconArrowUp size={14} />
                        </ActionIcon>
                        <ActionIcon
                          size="sm"
                          variant="subtle"
                          disabled={i === vs.length - 1}
                          onClick={() => move(i, 1)}
                          aria-label="down"
                        >
                          <IconArrowDown size={14} />
                        </ActionIcon>
                      </Group>
                    </Table.Td>
                    <Table.Td ff="monospace">
                      {v.id}
                      {busy && (
                        <Badge size="xs" ml={6} color="green" variant="light">
                          {t("variants.inUse")}
                        </Badge>
                      )}
                    </Table.Td>
                    <Table.Td ff="monospace" fw={600}>
                      {v.part_number}
                    </Table.Td>
                    <Table.Td>{v.name_ja}</Table.Td>
                    <Table.Td>
                      {v.side ? (
                        <Badge size="sm" color={SIDE_COLOR[v.side]}>
                          {t(`parts.side.${v.side}`)}
                        </Badge>
                      ) : (
                        "—"
                      )}
                    </Table.Td>
                    <Table.Td>
                      {v.overrides.length ? (
                        <Tooltip
                          multiline
                          w={420}
                          label={v.overrides
                            .map((o) => `${o.path.join(".")}: ${o.text}`)
                            .join("\n")}
                          style={{ whiteSpace: "pre-wrap" }}
                        >
                          <Badge variant="light" color="gray" size="sm">
                            {t("variants.overrides", { n: v.overrides.length })}
                          </Badge>
                        </Tooltip>
                      ) : (
                        <Text size="xs" c="dimmed">
                          {t("variants.sameAsBase")}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Group gap={2} wrap="nowrap" justify="flex-end">
                        <Tooltip label={t("variants.edit")}>
                          <ActionIcon
                            variant="subtle"
                            onClick={() => openEdit(v)}
                            aria-label="edit"
                          >
                            <IconPencil size={16} />
                          </ActionIcon>
                        </Tooltip>
                        <Tooltip
                          label={
                            busy ? t("variants.busy") : t("variants.split")
                          }
                        >
                          <ActionIcon
                            variant="subtle"
                            disabled={busy || vs.length < 2}
                            onClick={() =>
                              setSplit({
                                vid: v.id,
                                name: v.part_number.replace(
                                  /[^A-Za-z0-9_-]/g,
                                  "_",
                                ),
                              })
                            }
                            aria-label="split"
                          >
                            <IconScissors size={16} />
                          </ActionIcon>
                        </Tooltip>
                        <Tooltip
                          label={
                            busy ? t("variants.busy") : t("variants.remove")
                          }
                        >
                          <ActionIcon
                            variant="subtle"
                            color="red"
                            disabled={busy || vs.length < 2}
                            onClick={() => setDrop(v.id)}
                            aria-label="remove"
                          >
                            <IconTrash size={16} />
                          </ActionIcon>
                        </Tooltip>
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        )}
      </Stack>

      {form && (
        <VariantForm
          fileId={fileId}
          mode={form.mode}
          initial={form.f}
          current={form.vid ? vs.find((v) => v.id === form.vid) : undefined}
          variants={vs}
          baseNumber={d.part_number}
          pending={run.isPending}
          error={run.error ? errText(run.error) : null}
          onClose={() => {
            setForm(null);
            run.reset();
          }}
          onReset={(path) =>
            run.mutate(async () => {
              const data = await api.resetPartVariantValue(
                fileId,
                form.vid!,
                path,
              );
              setForm(null);
              return { data, focus: form.vid ?? null };
            })
          }
          onSave={(f) =>
            run.mutate(async () => {
              const body = {
                id: f.id.trim(),
                part_number: f.part_number.trim(),
                name_ja: f.name_ja,
                name_en: f.name_en,
                side: f.side,
              };
              const data =
                form.mode === "add"
                  ? await api.addPartVariant(fileId, {
                      ...body,
                      copy_from: f.copy_from,
                      base_id: vs.length ? null : f.base_id.trim() || null,
                      move_from: f.move_from ?? null,
                    })
                  : await api.editPartVariant(fileId, form.vid!, body);
              return { data, focus: body.id };
            })
          }
        />
      )}
      {split && (
        <Modal
          opened
          onClose={() => setSplit(null)}
          title={t("variants.splitTitle", { v: split.vid })}
        >
          <Stack>
            <Text size="sm">{t("variants.splitHelp")}</Text>
            <TextInput
              label={t("variants.splitFile")}
              value={split.name}
              onChange={(e) =>
                setSplit({ ...split, name: e.currentTarget.value })
              }
              rightSection=".yaml"
              rightSectionWidth={52}
            />
            {run.error && <Alert color="red">{errText(run.error)}</Alert>}
            <Group justify="flex-end">
              <Button variant="default" onClick={() => setSplit(null)}>
                {t("common.cancel")}
              </Button>
              <Button
                leftSection={<IconScissors size={16} />}
                loading={run.isPending}
                disabled={!split.name.trim()}
                onClick={() =>
                  run.mutate(async () => ({
                    data: await api.splitPartVariant(
                      fileId,
                      split.vid,
                      split.name.trim(),
                    ),
                    focus: null,
                  }))
                }
              >
                {t("variants.split")}
              </Button>
            </Group>
          </Stack>
        </Modal>
      )}
      {drop && (
        <Modal
          opened
          onClose={() => setDrop(null)}
          title={t("variants.removeTitle", { v: drop })}
        >
          <Stack>
            <Text size="sm">{t("variants.removeHelp")}</Text>
            {run.error && <Alert color="red">{errText(run.error)}</Alert>}
            <Group justify="flex-end">
              <Button variant="default" onClick={() => setDrop(null)}>
                {t("common.cancel")}
              </Button>
              <Button
                color="red"
                leftSection={<IconTrash size={16} />}
                loading={run.isPending}
                onClick={() =>
                  run.mutate(async () => ({
                    data: await api.removePartVariant(fileId, drop),
                    focus: null,
                  }))
                }
              >
                {t("variants.remove")}
              </Button>
            </Group>
          </Stack>
        </Modal>
      )}
    </Card>
  );
}

/** The fields of a variant taken from a part of another part file (ID suggested from its variant / side). */
function fromPart(f: Form, p: RecipeInfo, taken: Set<string>): Form {
  const ownVariant = p.id.includes("/") ? p.id.split("/").pop()! : "";
  const id = f.id.trim() || [ownVariant, p.side ?? "", p.part_number].find((x) => x && !taken.has(x)) || "";
  return {
    ...f,
    id,
    part_number: p.part_number,
    name_ja: p.name.ja ?? "",
    name_en: p.name.en ?? "",
    side: p.side ?? null,
  };
}

function VariantForm({
  fileId,
  mode,
  initial,
  current,
  variants,
  baseNumber,
  pending,
  error,
  onClose,
  onSave,
  onReset,
}: {
  fileId: string;
  mode: "add" | "edit";
  initial: Form;
  current: PartVariant | undefined;
  variants: PartVariant[];
  baseNumber: string;
  pending: boolean;
  error: string | null;
  onClose: () => void;
  onSave: (f: Form) => void;
  onReset: (path: string[]) => void;
}) {
  const { t, i18n } = useTranslation();
  const [f, setF] = useState<Form>(initial);
  const set = (k: keyof Form, v: string | null) => setF({ ...f, [k]: v });
  const first = mode === "add" && variants.length === 0;
  // parts of other part files, to fill this variant's number / names / side from one of them
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts, enabled: mode === "add" });
  const others = (parts.data ?? []).filter((p) => p.id.split("/")[0] !== fileId && p.kind === "part");
  const [picked, setPicked] = useState<string | null>(null);
  const pickedPart = others.find((o) => o.id === picked);
  // the picked part moves here only while it keeps its own part number (one part number = one part)
  const moving = pickedPart && f.part_number.trim() === pickedPart.part_number ? pickedPart : null;
  const taken = new Set([...variants.map((v) => v.id), f.base_id.trim()].filter(Boolean));
  const ok =
    f.id.trim() &&
    f.part_number.trim() &&
    f.name_ja.trim() &&
    (!first || f.base_id.trim());
  return (
    <Modal
      opened
      onClose={onClose}
      size="lg"
      title={
        mode === "add"
          ? t("variants.addTitle")
          : t("variants.editTitle", { v: current?.id ?? "" })
      }
    >
      <Stack gap="sm">
        {first && (
          <>
            <Alert color="blue" variant="light" py={6}>
              {t("variants.firstHelp", { number: baseNumber })}
            </Alert>
            <TextInput
              label={t("variants.baseId", { number: baseNumber })}
              placeholder="RH"
              value={f.base_id}
              onChange={(e) => set("base_id", e.currentTarget.value)}
              required
            />
          </>
        )}
        {mode === "add" && others.length > 0 && (
          <Select
            label={t("variants.fromPart")}
            description={t("variants.fromPartHelp")}
            placeholder={t("variants.fromPartPick")}
            searchable
            clearable
            leftSection={<IconCopy size={14} />}
            data={partOptions(others, undefined, i18n.language?.startsWith("en") ? "en" : "ja")}
            value={picked}
            onChange={(v) => {
              setPicked(v);
              const p = others.find((o) => o.id === v);
              if (p) setF(fromPart(f, p, taken));
            }}
          />
        )}
        <Group grow align="flex-start">
          <TextInput
            label={t("variants.id")}
            description={t("variants.idHelp")}
            placeholder="LH"
            value={f.id}
            onChange={(e) => set("id", e.currentTarget.value)}
            required
            ff="monospace"
          />
          <TextInput
            label={t("variants.partNumber")}
            value={f.part_number}
            onChange={(e) => set("part_number", e.currentTarget.value)}
            required
            ff="monospace"
          />
        </Group>
        <Group grow>
          <TextInput
            label={t("variants.nameJa")}
            value={f.name_ja}
            onChange={(e) => set("name_ja", e.currentTarget.value)}
            required
          />
          <TextInput
            label={t("variants.nameEn")}
            value={f.name_en}
            onChange={(e) => set("name_en", e.currentTarget.value)}
          />
        </Group>
        <Stack gap={2}>
          <Text size="sm" fw={500}>
            {t("variants.side")}
          </Text>
          <SegmentedControl
            value={f.side ?? "none"}
            onChange={(v) => set("side", v === "none" ? null : v)}
            data={[
              { value: "none", label: t("variants.noSide") },
              { value: "LH", label: t("parts.side.LH") },
              { value: "RH", label: t("parts.side.RH") },
            ]}
            color={f.side ? SIDE_COLOR[f.side] : undefined}
          />
        </Stack>
        {moving && (
          <Alert color="orange" variant="light" py={6}>
            {t("variants.moveNote", { number: moving.part_number, file: moving.id.split("/")[0] })}
          </Alert>
        )}
        {mode === "add" && variants.length > 0 && (
          <Select
            label={t("variants.copyFrom")}
            description={t("variants.copyHelp")}
            leftSection={<IconCopy size={14} />}
            value={f.copy_from ?? "__base"}
            onChange={(v) => set("copy_from", v === "__base" || !v ? null : v)}
            data={[
              { value: "__base", label: t("variants.copyBase") },
              ...variants.map((v) => ({
                value: v.id,
                label: `${v.id} · ${v.part_number}${v.overrides.length ? ` (${t("variants.overrides", { n: v.overrides.length })})` : ""}`,
              })),
            ]}
          />
        )}
        {mode === "edit" && current && current.overrides.length > 0 && (
          <Stack gap={4}>
            <Text size="sm" fw={500}>
              {t("variants.ownValues")}
            </Text>
            <Table fz="xs" verticalSpacing={2}>
              <Table.Tbody>
                {current.overrides.map((o) => (
                  <Table.Tr key={o.path.join(".")}>
                    <Table.Td ff="monospace" w={180}>
                      {o.path.join(".")}
                    </Table.Td>
                    <Table.Td ff="monospace" style={{ wordBreak: "break-all" }}>
                      {o.text}
                    </Table.Td>
                    <Table.Td w={120} ta="right">
                      <Button
                        size="compact-xs"
                        variant="default"
                        disabled={pending}
                        onClick={() => onReset(o.path)}
                      >
                        {t("variants.resetValue")}
                      </Button>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            <Text size="xs" c="dimmed">
              {t("variants.ownHelp")}
            </Text>
          </Stack>
        )}
        {error && <Alert color="red">{error}</Alert>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button loading={pending} disabled={!ok} onClick={() => onSave({ ...f, move_from: moving?.id ?? null })}>
            {mode === "add" ? t("variants.add") : t("variants.save")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
