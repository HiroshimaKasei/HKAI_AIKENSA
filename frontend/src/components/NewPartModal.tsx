// 新規: a new part file as a 下書き (draft), from a copy of an existing part (recommended) or a template
// (docs/WORKFLOW_DESIGN.md §3.4). A draft is not on 品番選択 and cannot be inspected until 公開 on its 基本 tab.
import {
  Alert,
  Autocomplete,
  Button,
  Group,
  Modal,
  Radio,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { IconFilePlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type RecipeInfo } from "@/api/client";
import { partLabel, uiLang } from "@/partLabel";

const FILE_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
const FOLDER = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** A part number as a file name: characters a file name may not have become "-". */
const fileIdOf = (pn: string) => pn.trim().replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^[-_]+/, "").slice(0, 64);

type Side = "LH" | "RH" | null;

export function NewPartModal({
  opened,
  onClose,
  onCreated,
}: {
  opened: boolean;
  onClose: () => void;
  onCreated: (fileId: string) => void;
}) {
  const { t } = useTranslation();
  const lang = uiLang();
  const qc = useQueryClient();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts, enabled: opened });
  const templates = useQuery({ queryKey: ["part-templates"], queryFn: api.partTemplates, enabled: opened });
  const [mode, setMode] = useState<"copy" | "template">("copy");
  const [source, setSource] = useState<string | null>(null);
  const [template, setTemplate] = useState<string | null>(null);
  const [models, setModels] = useState<"own" | "share">("own");
  const [pn, setPn] = useState("");
  const [fileId, setFileId] = useState("");
  const [fileTouched, setFileTouched] = useState(false);
  const [nameJa, setNameJa] = useState("");
  const [nameEn, setNameEn] = useState("");
  const [side, setSide] = useState<Side>(null);
  const [customer, setCustomer] = useState("");
  const [vehicle, setVehicle] = useState("");

  useEffect(() => {
    if (!opened) return;
    setMode("copy");
    setSource(null);
    setTemplate(null);
    setModels("own");
    setPn("");
    setFileId("");
    setFileTouched(false);
    setNameJa("");
    setNameEn("");
    setSide(null);
    setCustomer("");
    setVehicle("");
    setMade(false);
  }, [opened]);

  const usable = useMemo(
    () => (parts.data ?? []).filter((p) => p.valid && p.kind === "part"),
    [parts.data],
  );
  const pick = (id: string | null) => {
    setSource(id);
    const p: RecipeInfo | undefined = usable.find((x) => x.id === id);
    if (!p) return;
    // start from the source's folders and side (a sister part); names are the new part's own
    if (!customer && p.customer) setCustomer(p.customer);
    if (!vehicle && p.vehicle) setVehicle(p.vehicle);
    if (side === null && p.side) setSide(p.side);
  };
  const setNumber = (v: string) => {
    setPn(v);
    if (!fileTouched) setFileId(fileIdOf(v));
  };
  const customers = [...new Set((parts.data ?? []).map((p) => p.customer).filter(Boolean) as string[])].sort();
  const vehicles = [
    ...new Set(
      (parts.data ?? [])
        .filter((p) => !customer || p.customer === customer)
        .map((p) => p.vehicle)
        .filter(Boolean) as string[],
    ),
  ].sort();
  const [made, setMade] = useState(false); // created: the list now has it (no "already used" while closing)
  const numberUsed = !made && (parts.data ?? []).some((p) => p.part_number === pn.trim());
  const fileUsed = !made && (parts.data ?? []).some((p) => p.id.split("/")[0] === fileId);
  const ready =
    pn.trim() !== "" &&
    !numberUsed &&
    FILE_ID.test(fileId) &&
    !fileUsed &&
    nameJa.trim() !== "" &&
    FOLDER.test(customer) &&
    FOLDER.test(vehicle) &&
    (mode === "copy" ? !!source : !!template);

  const create = useMutation({
    mutationFn: () =>
      api.createPart({
        file_id: fileId,
        part_number: pn.trim(),
        name_ja: nameJa.trim(),
        name_en: nameEn.trim(),
        side,
        customer,
        vehicle,
        source: mode === "copy" ? source : null,
        template: mode === "template" ? template : null,
        models,
      }),
    onSuccess: async (d) => {
      setMade(true);
      await qc.invalidateQueries({ queryKey: ["parts"] });
      void qc.invalidateQueries({ queryKey: ["part-status"] });
      onCreated(d.file_id);
      onClose();
    },
  });
  const tpl = templates.data?.find((x) => x.id === template);

  return (
    <Modal opened={opened} onClose={onClose} title={t("newPart.title")} size="xl">
      <Stack>
        <Text size="sm" c="dimmed">
          {t("newPart.help")}
        </Text>
        <Alert color="blue" variant="light" py="xs">
          <Text size="sm">{t("newPart.variantHint")}</Text>
        </Alert>
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t("newPart.start")}
          </Text>
          <SegmentedControl
            value={mode}
            onChange={(v) => setMode(v as "copy" | "template")}
            data={[
              { value: "copy", label: t("newPart.copy") },
              { value: "template", label: t("newPart.template") },
            ]}
          />
        </Stack>
        {mode === "copy" ? (
          <>
            <Select
              label={t("newPart.source")}
              description={t("newPart.sourceHelp")}
              searchable
              value={source}
              onChange={pick}
              data={usable.map((p) => ({
                value: p.id,
                label: `${partLabel(p, lang)}${p.status === "draft" ? ` [${t("newPart.draft")}]` : ""}  (${p.id})`,
              }))}
            />
            <Radio.Group label={t("newPart.models")} value={models} onChange={(v) => setModels(v as "own" | "share")}>
              <Stack gap={6} mt={6}>
                <Radio value="own" label={t("newPart.modelsOwn")} description={t("newPart.modelsOwnHelp")} />
                <Radio value="share" label={t("newPart.modelsShare")} description={t("newPart.modelsShareHelp")} />
              </Stack>
            </Radio.Group>
          </>
        ) : (
          <Select
            label={t("newPart.templatePick")}
            value={template}
            onChange={setTemplate}
            data={(templates.data ?? []).map((x) => ({
              value: x.id,
              label: (lang === "en" ? x.label.en : x.label.ja) ?? x.label.ja ?? x.id,
            }))}
            description={tpl?.help ? ((lang === "en" ? tpl.help.en : tpl.help.ja) ?? tpl.help.ja) : t("newPart.templateHelp")}
          />
        )}
        <SimpleGrid cols={2}>
          <TextInput
            label={t("newPart.partNumber")}
            value={pn}
            onChange={(e) => setNumber(e.currentTarget.value)}
            error={numberUsed ? t("newPart.numberUsed") : undefined}
            required
          />
          <TextInput
            label={t("newPart.fileId")}
            description={t("newPart.fileIdHelp")}
            value={fileId}
            onChange={(e) => {
              setFileTouched(true);
              setFileId(e.currentTarget.value);
            }}
            error={
              fileId && !FILE_ID.test(fileId)
                ? t("newPart.fileIdBad")
                : fileUsed
                  ? t("newPart.fileUsed")
                  : undefined
            }
            required
          />
          <TextInput label={t("newPart.nameJa")} value={nameJa} onChange={(e) => setNameJa(e.currentTarget.value)} required />
          <TextInput label={t("newPart.nameEn")} value={nameEn} onChange={(e) => setNameEn(e.currentTarget.value)} />
          <Autocomplete
            label={t("newPart.customer")}
            value={customer}
            onChange={setCustomer}
            data={customers}
            error={customer && !FOLDER.test(customer) ? t("newPart.folderBad") : undefined}
            required
          />
          <Autocomplete
            label={t("newPart.vehicle")}
            value={vehicle}
            onChange={setVehicle}
            data={vehicles}
            error={vehicle && !FOLDER.test(vehicle) ? t("newPart.folderBad") : undefined}
            required
          />
        </SimpleGrid>
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t("newPart.side")}
          </Text>
          <SegmentedControl
            value={side ?? "none"}
            onChange={(v) => setSide(v === "none" ? null : (v as Side))}
            data={[
              { value: "none", label: t("newPart.sideNone") },
              { value: "LH", label: t("parts.side.LH") },
              { value: "RH", label: t("parts.side.RH") },
            ]}
            w={320}
          />
        </Stack>
        <Text size="xs" c="dimmed">
          {t("newPart.where", { path: `data/parts/${customer || "…"}/${vehicle || "…"}/${fileId || "…"}.yaml` })}
        </Text>
        {create.error && <Alert color="red">{errText(create.error)}</Alert>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            leftSection={<IconFilePlus size={16} />}
            disabled={!ready}
            loading={create.isPending}
            onClick={() => create.mutate()}
          >
            {t("newPart.create")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
