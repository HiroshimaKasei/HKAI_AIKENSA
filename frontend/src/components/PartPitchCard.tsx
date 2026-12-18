// Pitch table of one variant: nominal values, the tolerance that decides OK / NG and the tolerance shown to the
// operator, all saved into the part file (every station). Old per-PC tolerances still apply until discarded.
// A part that comes with the program (日常点検 gauge): its file is never edited, so its nominal value is fixed
// and its tolerances are this PC's (sent to other PCs with the asset manager).
import { Alert, Badge, Button, Card, Group, NumberInput, Stack, Switch, Table, Text, Title } from "@mantine/core";
import { IconArrowBackUp, IconDeviceFloppy } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type PartPitch, type PartPitchIn } from "@/api/client";
import { SaveTargetBadge } from "@/components/PartFileNote";
import { spanText } from "@/components/pitchSpan";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const same = (a: number[], b: number[]) => a.length === b.length && a.every((v, i) => Math.abs(v - b[i]!) < 1e-9);

export function PartPitchCard({ recipeId }: { recipeId: string }) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["part-pitch", recipeId], queryFn: () => api.partPitch(recipeId) });
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group gap="md" align="baseline">
          <Title order={4}>{t("parts.pitchTitle")}</Title>
          <Text size="sm" c="dimmed" style={{ flex: "1 1 400px" }}>
            {t("parts.pitchHelp")}
          </Text>
        </Group>
        {q.error && <Alert color="red">{errText(q.error)}</Alert>}
        {q.data && !q.data.table && <Alert color="gray">{t("parts.noPitchCheck")}</Alert>}
        {q.data?.table && <PitchEditor recipeId={recipeId} data={q.data} />}
      </Stack>
    </Card>
  );
}

const differs = (a: number[], b: number[]) => a.some((v, i) => Math.abs(v - (b[i] ?? v)) > 1e-9);
const tolText = (plus: number[], minus: number[]) =>
  plus.map((p, i) => (Math.abs(p - (minus[i] ?? p)) > 1e-9 ? `+${p}/−${minus[i]}` : `±${p}`)).join(", ");

function PitchEditor({ recipeId, data }: { recipeId: string; data: PartPitch }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const table = data.table!;
  const tJm = table.judge_tol_minus?.length ? table.judge_tol_minus : table.judge_tol;
  const tSm = table.tol_minus?.length ? table.tol_minus : table.tol;
  const [nominal, setNominal] = useState<number[]>(table.spec);
  const [judge, setJudge] = useState<number[]>(table.judge_tol);
  const [judgeM, setJudgeM] = useState<number[]>(tJm);
  const [shown, setShown] = useState<number[]>(table.tol);
  const [shownM, setShownM] = useState<number[]>(tSm);
  const [asym, setAsym] = useState(differs(table.judge_tol, tJm) || differs(table.tol, tSm));
  const [variantOnly, setVariantOnly] = useState(false);
  useEffect(() => setVariantOnly(false), [recipeId]);
  const variantName = recipeId.split("/")[1] ?? "";
  const builtin = !!data.builtin;
  const sharedBy = (data.applies_to ?? []).filter(Boolean);
  useEffect(() => {
    setNominal(table.spec);
    setJudge(table.judge_tol);
    setJudgeM(tJm);
    setShown(table.tol);
    setShownM(tSm);
    setAsym(differs(table.judge_tol, tJm) || differs(table.tol, tSm));
  }, [table]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: (body: PartPitchIn) => api.setPartPitch(recipeId, body),
    onSuccess: (d) => {
      qc.setQueryData(["part-pitch", recipeId], d);
      void qc.invalidateQueries({ queryKey: ["production"] });
      void qc.invalidateQueries({ queryKey: ["part-pitch"] }); // other variants may share the list
      void qc.invalidateQueries({ queryKey: ["part-geometry"] }); // the old-value alert
    },
  });
  const nominalDirty = !same(nominal, table.spec);
  const saveNominal = useMutation({
    mutationFn: (spec: number[]) => api.setPartNominal(recipeId, spec),
    onSuccess: (d) => {
      qc.setQueryData(["part-pitch", recipeId], d);
      void qc.invalidateQueries({ queryKey: ["production"] });
      void qc.invalidateQueries({ queryKey: ["daily-check"] });
    },
  });
  const undoNominal = useMutation({
    mutationFn: () => api.undoPartNominal(recipeId),
    onSuccess: (d) => {
      qc.setQueryData(["part-pitch", recipeId], d);
      void qc.invalidateQueries({ queryKey: ["part-inference", recipeId] }); // the undone change may be one
      void qc.invalidateQueries({ queryKey: ["production"] });
      void qc.invalidateQueries({ queryKey: ["daily-check"] });
    },
  });
  // with the switch off the - side follows the + side
  const jm = asym ? judgeM : judge;
  const sm = asym ? shownM : shown;
  const judgeDirty = !same(judge, table.judge_tol) || !same(jm, tJm);
  const shownDirty = !same(shown, table.tol) || !same(sm, tSm);
  const body = (): PartPitchIn => ({
    ...(variantOnly ? { variant_only: true } : {}),
    ...(judgeDirty ? { tol: judge, tol_minus: asym && differs(judge, jm) ? jm : null } : {}),
    ...(shownDirty ? { display_tol: shown, display_tol_minus: asym && differs(shown, sm) ? sm : null } : {}),
  });
  const cols = table.spec.map((_, i) => i);
  const fileJm = data.file_judge_tol_minus?.length ? data.file_judge_tol_minus : data.file_judge_tol;
  const fileDisplay = data.file_display_tol ?? data.file_judge_tol;
  const fileDisplayM = data.file_display_tol_minus ?? (data.file_display_tol ? data.file_display_tol : fileJm);
  const looser = cols.filter(
    (i) => (judge[i] ?? 0) > (shown[i] ?? 0) + 1e-9 || (jm[i] ?? 0) > (sm[i] ?? 0) + 1e-9,
  );

  const row = (label: string, values: number[], set: (v: number[]) => void, file: number[], local: boolean) => (
    <Table.Tr>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Group gap={6} wrap="nowrap">
          <Text size="sm" fw={600}>
            {label}
          </Text>
          {local && (
            <Badge color="orange" size="xs">
              {builtin ? t("settings.areaLocal") : t("parts.local")}
            </Badge>
          )}
        </Group>
      </Table.Td>
      {cols.map((i) => (
        <Table.Td key={i} p={2}>
          <NumberInput
            size="xs"
            w={74}
            mx="auto" // centred under its P1 / P2 … header
            min={0}
            max={1000}
            step={0.1}
            decimalScale={2}
            hideControls
            value={values[i] ?? 0}
            onChange={(v) => set(values.map((x, j) => (j === i ? Number(v) || 0 : x)))}
            styles={{ input: { textAlign: "center", fontFamily: "monospace", fontWeight: 600 } }}
            title={t("parts.fileValue", { v: file[i] })}
          />
        </Table.Td>
      ))}
    </Table.Tr>
  );

  return (
    <Stack gap="xs">
      <Group justify="space-between">
        <Switch
          checked={asym}
          onChange={(e) => {
            const on = e.currentTarget.checked;
            setAsym(on);
            if (on) {
              setJudgeM(judge);
              setShownM(shown);
            }
          }}
          label={t("parts.asym")}
        />
        <Text size="xs" c="dimmed">
          {t("parts.asymHelp")}
        </Text>
      </Group>
      <Table.ScrollContainer minWidth={cols.length * 80 + 200}>
        <Table withColumnBorders ta="center" verticalSpacing={4}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={190} />
              {cols.map((i) => (
                <Table.Th key={i} ta="center">
                  {table.labels[i] ?? `P${i + 1}`}
                  <Text size="xs" c="dimmed" fw={400} style={{ whiteSpace: "nowrap" }}>
                    {spanText(t, table.spans?.[i])}
                  </Text>
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            <Table.Tr bg={nominalDirty ? "var(--mantine-color-blue-light)" : undefined}>
              <Table.Td style={{ whiteSpace: "nowrap" }}>
                <Group gap={6} wrap="nowrap">
                  <Text size="sm" fw={700}>
                    {t("parts.nominal")}
                  </Text>
                  <Badge color={builtin ? "gray" : "blue"} size="xs" variant="light">
                    {builtin ? t("parts.builtinBadge") : t("parts.inPartFile")}
                  </Badge>
                </Group>
              </Table.Td>
              {cols.map((i) => (
                <Table.Td key={i} p={2}>
                  <NumberInput
                    size="xs"
                    w={74}
                    mx="auto"
                    min={0}
                    max={100000}
                    step={0.5}
                    decimalScale={3}
                    hideControls
                    disabled={builtin}
                    value={nominal[i] ?? 0}
                    onChange={(v) => setNominal(nominal.map((x, j) => (j === i ? Number(v) || 0 : x)))}
                    styles={{
                      input: {
                        textAlign: "center",
                        fontFamily: "monospace",
                        fontWeight: 800,
                        borderColor:
                          Math.abs((nominal[i] ?? 0) - (table.spec[i] ?? 0)) > 1e-9
                            ? "var(--mantine-color-blue-filled)"
                            : undefined,
                      },
                    }}
                    title={t("parts.nominalNow", { v: table.spec[i] })}
                  />
                </Table.Td>
              ))}
            </Table.Tr>
            {row(asym ? t("parts.judgeTolPlus") : t("parts.judgeTol"), judge, setJudge, data.file_judge_tol, data.local_judge_tol)}
            {asym && row(t("parts.judgeTolMinus"), judgeM, setJudgeM, fileJm, data.local_judge_tol)}
            {row(asym ? t("parts.displayTolPlus") : t("parts.displayTol"), shown, setShown, fileDisplay, data.local_display_tol)}
            {asym && row(t("parts.displayTolMinus"), shownM, setShownM, fileDisplayM, data.local_display_tol)}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {builtin ? (
        <Text size="xs" c="dimmed">
          {t("parts.builtinNominal")}
        </Text>
      ) : (
      <Group gap="xs" align="center">
        <Button
          size="xs"
          color="blue"
          leftSection={<IconDeviceFloppy size={14} />}
          disabled={!nominalDirty}
          loading={saveNominal.isPending}
          onClick={() => {
            if (window.confirm(t("parts.nominalConfirm", { file: data.part_file ?? "" }))) saveNominal.mutate(nominal);
          }}
        >
          {t("parts.saveNominal")}
        </Button>
        <Button size="xs" variant="subtle" disabled={!nominalDirty} onClick={() => setNominal(table.spec)}>
          {t("parts.discard")}
        </Button>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconArrowBackUp size={14} />}
          disabled={!data.nominal_backups}
          loading={undoNominal.isPending}
          onClick={() => {
            if (window.confirm(t("parts.nominalUndoConfirm"))) undoNominal.mutate();
          }}
        >
          {t("parts.nominalUndo", { n: data.nominal_backups ?? 0 })}
        </Button>
        <Text size="xs" c="dimmed">
          {t("parts.nominalWhere", { file: data.part_file ?? "—" })}
        </Text>
      </Group>
      )}
      {(saveNominal.error || undoNominal.error) && (
        <Text size="sm" c="red">
          {errText(saveNominal.error ?? undoNominal.error)}
        </Text>
      )}
      <Text size="xs" c="dimmed">
        {t(builtin ? "parts.tolProgram" : "parts.tolFile", {
          judge: tolText(data.file_judge_tol, fileJm),
          shown: data.file_display_tol || data.file_display_tol_minus ? tolText(fileDisplay, fileDisplayM) : t("parts.sameAsJudge"),
        })}
      </Text>
      {looser.length > 0 && (
        <Alert color="yellow" variant="light" py={6}>
          {t("parts.looserWarning", { cols: looser.map((i) => table.labels[i] ?? `P${i + 1}`).join(", ") })}
        </Alert>
      )}
      <Group gap="xs" align="center">
        <Button
          size="xs"
          color="orange"
          leftSection={<IconDeviceFloppy size={14} />}
          disabled={!judgeDirty && !shownDirty}
          loading={save.isPending}
          onClick={() => {
            const applies = (variantOnly ? [variantName] : sharedBy).join(", ") || recipeId;
            const ask = builtin
              ? t("parts.tolLocalConfirm", { applies })
              : t("parts.tolConfirm", { file: data.part_file ?? "", applies });
            if (window.confirm(ask)) save.mutate(body());
          }}
        >
          {builtin ? t("parts.saveTolLocal") : t("parts.saveTol")}
        </Button>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconArrowBackUp size={14} />}
          disabled={!data.local_judge_tol}
          onClick={() => save.mutate({ tol: null })}
        >
          {builtin ? t("parts.judgeBackProgram") : t("parts.judgeBack")}
        </Button>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconArrowBackUp size={14} />}
          disabled={!data.local_display_tol}
          onClick={() => save.mutate({ display_tol: null })}
        >
          {builtin ? t("parts.displayBackProgram") : t("parts.displayBack")}
        </Button>
        {builtin ? (
          <SaveTargetBadge storage="pc" local />
        ) : (
          <SaveTargetBadge storage="part_file" appliesTo={variantOnly ? [variantName] : data.applies_to} />
        )}
        {sharedBy.length > 1 && (
          <Switch
            size="sm"
            label={t("partFile.variantOnly", { v: variantName })}
            checked={variantOnly}
            onChange={(e) => setVariantOnly(e.currentTarget.checked)}
          />
        )}
      </Group>
      {builtin && (
        <Text size="xs" c="dimmed">
          {t("parts.tolLocalWhere")}
        </Text>
      )}
      {save.error && (
        <Text size="sm" c="red">
          {errText(save.error)}
        </Text>
      )}
    </Stack>
  );
}
