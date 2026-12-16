// Pieces shared by 設定 → モデル更新, モデル管理 → 公開 and the dashboard: the query, problems in plain words,
// the running job, and the dashboard notice.
import { Alert, Button, Group, Progress, Stack, Text } from "@mantine/core";
import { IconCloudDownload, IconPlayerStop } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, ApiError, type ModelUpdates } from "@/api/client";

const mb = (b: number) => (b / 1e6).toFixed(b < 1e7 ? 1 : 0);

export function useModelUpdates() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["modelUpdates"],
    queryFn: api.modelUpdates,
    refetchInterval: (query) => (query.state.data?.job.state === "running" ? 1000 : 15000),
  });
  // a finished job changed models / the release: the other pages read them again
  const finished = q.data?.job.finished_at ?? null;
  const seen = useRef(finished);
  useEffect(() => {
    if (finished === seen.current) return;
    seen.current = finished;
    for (const k of ["publishable", "models", "checkpoints", "part-models", "part-status", "alias", "model-detail"]) {
      void qc.invalidateQueries({ queryKey: [k] });
    }
  }, [finished, qc]);
  return q;
}

export const useSetUpdates = () => {
  const qc = useQueryClient();
  return (out: ModelUpdates) => qc.setQueryData(["modelUpdates"], out);
};

export function useProblemText() {
  const { t } = useTranslation();
  return (p: { code: string; message: string } | Error): string => {
    const code = p instanceof Error ? (p instanceof ApiError ? p.code : undefined) : p.code;
    return code ? t(`modelUpdates.err.${code}`, { defaultValue: p.message, message: p.message }) : p.message;
  };
}

export function UpdateError({ error }: { error: { code: string; message: string } | Error | null | undefined }) {
  const text = useProblemText();
  if (!error) return null;
  return (
    <Alert color="red">
      <Text size="sm">{text(error)}</Text>
      <Text size="xs" c="dimmed">
        {error.message}
      </Text>
    </Alert>
  );
}

export function UpdateJob({ data }: { data: ModelUpdates }) {
  const { t } = useTranslation();
  const set = useSetUpdates();
  const cancel = useMutation({ mutationFn: api.cancelModelUpdates, onSuccess: set });
  const { job } = data;
  if (job.state !== "running") return null;
  return (
    <Stack gap={4} maw={560}>
      <Group justify="space-between">
        <Text size="sm">
          {t(`modelUpdates.job.${job.kind ?? "check"}`)}
          {job.total ? ` ${mb(job.bytes ?? 0)} / ${mb(job.total)} MB` : ""}
        </Text>
        {job.kind !== "publish" && (
          <Button
            size="compact-xs"
            variant="default"
            leftSection={<IconPlayerStop size={14} />}
            onClick={() => cancel.mutate()}
          >
            {t("modelUpdates.cancel")}
          </Button>
        )}
      </Group>
      <Progress
        value={job.total ? (100 * (job.bytes ?? 0)) / job.total : 100}
        animated={!job.total}
        striped={!job.total}
      />
    </Stack>
  );
}

/** Dashboard: only when somebody has to do something (a model is waiting, or one could not be used). */
export function ModelUpdateNotice() {
  const { t } = useTranslation();
  const { data } = useModelUpdates();
  const set = useSetUpdates();
  const install = useMutation({ mutationFn: () => api.installModelUpdates(), onSuccess: set });
  if (!data?.configured) return null;
  const waiting = data.slots.filter((s) => s.state === "new" || s.state === "update");
  const blocked = data.slots.filter((s) => s.problem);
  if (waiting.length === 0 && blocked.length === 0) return null;
  const files = [...new Set((blocked.length ? blocked : waiting).flatMap((s) => s.files))].join(", ");
  return (
    <Alert color={blocked.length ? "orange" : "blue"} py={6} icon={<IconCloudDownload size={18} />}>
      <Group justify="space-between">
        <Text size="sm">
          {t(blocked.length ? "modelUpdates.noticeBlocked" : "modelUpdates.noticeWaiting", { files })}
        </Text>
        <Group gap="xs">
          {blocked.length === 0 && (
            <Button
              size="compact-sm"
              loading={install.isPending || data.job.state === "running"}
              onClick={() => install.mutate()}
            >
              {t("modelUpdates.install")}
            </Button>
          )}
          <Button size="compact-sm" variant="default" component={Link} to="/settings?tab=updates">
            {t("modelUpdates.details")}
          </Button>
        </Group>
      </Group>
    </Alert>
  );
}
