// この PC: this PC's station name, 号機 number and kind of machine (docs/WORKFLOW_DESIGN.md §6.3). Shown on
// セットアップ (step 1) and 設定 → この PC. The name applies at once; another kind of machine restarts AIKENSA.
import {
  Alert,
  Badge,
  Button,
  Group,
  Modal,
  NumberInput,
  Radio,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { IconDeviceFloppy, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type ThisPc } from "@/api/client";
import { useAgc } from "@/hooks/useAgc";
import { uiLang } from "@/partLabel";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function useThisPc() {
  return useQuery({
    queryKey: ["this-pc"],
    queryFn: api.thisPc,
    staleTime: 10_000,
  });
}

export function ThisPcForm({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation();
  const agc = useAgc();
  const qc = useQueryClient();
  const q = useThisPc();
  const [name, setName] = useState("");
  const [no, setNo] = useState<number | string>("");
  const [kind, setKind] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const d = q.data;
  // follow the saved values (not every background refresh: typing is kept)
  const savedName = d?.name;
  const savedNo = d?.machine_no;
  const savedKind = d ? (d.file_template ?? d.template ?? null) : undefined;
  useEffect(() => {
    if (savedName !== undefined) setName(savedName);
  }, [savedName]);
  useEffect(() => {
    setNo(savedNo ?? "");
  }, [savedNo]);
  useEffect(() => {
    if (savedKind !== undefined) setKind(savedKind);
  }, [savedKind]);

  const after = (data: ThisPc) => {
    qc.setQueryData(["this-pc"], data);
    void qc.invalidateQueries({ queryKey: ["status"] });
    void qc.invalidateQueries({ queryKey: ["setup"] });
    void qc.invalidateQueries({ queryKey: ["mysqlSettings"] });
  };
  const save = useMutation({
    mutationFn: () => {
      const n = typeof no === "number" ? no : null;
      return api.setThisPc({
        name: name.trim(),
        machine_no: n,
        set_machine_no: n !== (d?.machine_no ?? null),
      });
    },
    onSuccess: after,
  });
  const change = useMutation({
    mutationFn: (restart: boolean) =>
      api.setThisPcTemplate({ template: kind ?? "", restart }),
    onSuccess: (data) => {
      after(data);
      setConfirm(false);
    },
  });

  if (q.error) return <Alert color="red">{errText(q.error)}</Alert>;
  if (!d) return null;
  const own = d.source === "pc";
  const lang = uiLang();
  const label = (key: string | null | undefined) => {
    const tpl = d.templates.find((x) => x.key === key);
    return tpl
      ? lang !== "ja"
        ? tpl.label_en
        : tpl.label_ja
      : (key ?? t("thisPc.handWritten"));
  };
  const pending =
    own && d.file_template != null && d.file_template !== d.template;
  const dirty =
    name.trim() !== d.name ||
    (typeof no === "number" ? no : null) !== (d.machine_no ?? null);
  const kindDirty =
    own && kind != null && kind !== (d.file_template ?? d.template);

  return (
    <Stack gap="sm">
      {!own && (
        <Alert color="gray" variant="light" py={6}>
          {t("thisPc.devStation", { file: d.file })}
        </Alert>
      )}
      {change.data?.restarting && (
        <Alert color="blue" icon={<IconRefresh size={16} />}>
          {t("thisPc.restarting")}
        </Alert>
      )}
      {pending && !change.data?.restarting && (
        <Alert color="yellow" py={6}>
          <Group justify="space-between" wrap="nowrap">
            <Text size="sm">
              {t("thisPc.pendingKind", { kind: label(d.file_template) })}
            </Text>
            {d.can_restart && (
              <Button
                size="xs"
                color="yellow"
                loading={change.isPending}
                onClick={() => change.mutate(true)}
              >
                {t("thisPc.restartNow")}
              </Button>
            )}
          </Group>
        </Alert>
      )}
      <Group align="flex-end" wrap="wrap" gap="md">
        <TextInput
          label={t("thisPc.name")}
          description={compact ? undefined : t("thisPc.nameHelp")}
          placeholder={t("thisPc.namePlaceholder")}
          value={name}
          onChange={(e) => setName(e.currentTarget.value)}
          maxLength={40}
          disabled={!own}
          required
          w={360}
          error={
            own && !d.name_set && !name.trim()
              ? t("thisPc.nameMissing")
              : undefined
          }
        />
        <NumberInput
          display={agc ? "none" : undefined} // only the 2-camera line's MySQL table has it
          label={t("thisPc.machineNo")}
          description={compact ? undefined : t("thisPc.machineNoHelp")}
          value={no}
          onChange={setNo}
          min={0}
          max={9999}
          allowDecimal={false}
          w={240}
        />
        <Button
          leftSection={<IconDeviceFloppy size={16} />}
          disabled={!dirty || (own && !name.trim())}
          loading={save.isPending}
          onClick={() => save.mutate()}
        >
          {t("common.save")}
        </Button>
      </Group>
      {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      <Text size="xs" c="dimmed">
        {t("thisPc.idLine", { id: d.id, file: d.file ?? "" })}
      </Text>
      {own && (
        <Stack gap={6} mt="xs">
          <Text size="sm" fw={500}>
            {t("thisPc.kind")}
          </Text>
          {!compact && (
            <Text size="xs" c="dimmed">
              {t("thisPc.kindHelp")}
            </Text>
          )}
          <Radio.Group value={kind} onChange={setKind}>
            <Stack gap={6}>
              {d.templates.map((x) => (
                <Radio
                  key={x.key}
                  value={x.key}
                  label={
                    <Group gap={6}>
                      <Text size="sm">
                        {lang === "ja" ? x.label_ja : x.label_en}
                      </Text>
                      {x.key === d.template && (
                        <Badge size="xs" variant="light">
                          {t("thisPc.running")}
                        </Badge>
                      )}
                    </Group>
                  }
                  description={x.description ?? undefined}
                />
              ))}
              {!d.template && !d.file_template && (
                <Text size="xs" c="dimmed">
                  {t("thisPc.handWrittenHelp")}
                </Text>
              )}
            </Stack>
          </Radio.Group>
          <Group>
            <Button
              variant="default"
              disabled={!kindDirty}
              onClick={() => setConfirm(true)}
            >
              {t("thisPc.kindChange")}
            </Button>
          </Group>
          {change.error && <Alert color="red">{errText(change.error)}</Alert>}
        </Stack>
      )}
      <Modal
        opened={confirm}
        onClose={() => setConfirm(false)}
        title={t("thisPc.kindConfirmTitle")}
      >
        <Stack>
          <Text size="sm">
            {t("thisPc.kindConfirm", { kind: label(kind) })}
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setConfirm(false)}>
              {t("common.cancel")}
            </Button>
            {d.can_restart ? (
              <Button
                loading={change.isPending}
                onClick={() => change.mutate(true)}
              >
                {t("thisPc.kindRestart")}
              </Button>
            ) : (
              <Button
                loading={change.isPending}
                onClick={() => change.mutate(false)}
              >
                {t("thisPc.kindSaveOnly")}
              </Button>
            )}
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
