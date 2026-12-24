import { Badge, Card, Group, Loader, Text, TextInput } from "@mantine/core";
import { IconAlertTriangle } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Production } from "@/api/client";

/** i18n key of the message for a refused inspection press (production.rejected / trigger reply). */
export function rejectedKey(reason: unknown): string {
  if (reason === "busy") return "prod.rejectedBusy";
  if (reason === "no_inspector") return "prod.rejectedNoInspector";
  if (reason === "draft") return "prod.rejectedDraft";
  if (reason === "daily_check") return "prod.rejectedDailyCheck";
  if (reason === "cameras") return "prod.rejectedCameras";
  if (reason === "interlock") return "prod.rejectedInterlock";
  if (reason === "part_refused") return "prod.rejectedPartRefused";
  if (reason === "layout_invalid") return "prod.rejectedLayoutInvalid";
  return "prod.rejectedNoPart";
}

/** 社員番号 (required: a press without it is refused) and PPMS (optional), shared by 検査 and 日常点検.
 * `noPpms`: 日常点検 has no lot, so no PPMS field (its results never carry one; the production PPMS is kept). */
export function OperatorInputs({ prod, noPpms = false }: { prod: Production; noPpms?: boolean }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [inspector, setInspector] = useState(prod.operator.inspector_id ?? "");
  const [ppms, setPpms] = useState(prod.operator.ppms ?? "");
  // follow changes made elsewhere (another window) unless the operator is typing
  useEffect(() => setInspector(prod.operator.inspector_id ?? ""), [prod.operator.inspector_id]);
  useEffect(() => setPpms(prod.operator.ppms ?? ""), [prod.operator.ppms]);
  const save = useMutation({
    mutationFn: () => api.setOperator(inspector || null, ppms || null),
    onSuccess: (data) => qc.setQueryData(["production"], data),
  });
  const dirty = inspector !== (prod.operator.inspector_id ?? "") || ppms !== (prod.operator.ppms ?? "");
  const commit = () => dirty && save.mutate();
  const onKey = (e: React.KeyboardEvent) => e.key === "Enter" && commit();
  return (
    <Card withBorder padding="xs">
      <Group gap="md" align="flex-end">
        <TextInput
          label={t("prod.inspector")}
          value={inspector}
          onChange={(e) => setInspector(e.currentTarget.value)}
          onBlur={commit}
          onKeyDown={onKey}
          size="md"
          style={{ flex: "2 1 150px" }}
          error={!prod.operator.inspector_id}
        />
        {!noPpms && (
          <TextInput
            label={t("prod.ppms")}
            value={ppms}
            onChange={(e) => setPpms(e.currentTarget.value)}
            onBlur={commit}
            onKeyDown={onKey}
            size="md"
            style={{ flex: "3 1 200px" }}
            placeholder={t("prod.ppmsOptional")}
          />
        )}
        {/* PPMS is optional (it may not be available): only a missing inspector number is flagged */}
        {!prod.operator.inspector_id && (
          <Badge color="yellow" size="lg" leftSection={<IconAlertTriangle size={14} />} mb={6}>
            {t("prod.input.no_inspector")}
          </Badge>
        )}
        {save.isPending && <Loader size="sm" mb={8} />}
        {save.error && (
          <Text c="red" size="sm" mb={8}>
            {save.error.message}
          </Text>
        )}
      </Group>
    </Card>
  );
}
