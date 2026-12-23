// Pieces shared by 設定 → モデル更新, モデル管理 → 公開 and the dashboard: the query, problems in plain words,
// looking for a release, the running job, the bar on モデル管理 and the dashboard notice.
import { Alert, Button, Card, Group, Progress, Stack, Text } from "@mantine/core";
import { IconCircleCheck, IconCloudDownload, IconPlayerStop, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, ApiError, type ModelUpdates } from "@/api/client";
import { useEngineering } from "@/hooks/useEngineering";
import { slotName } from "@/eventText";

export const STATE_COLOR: Record<string, string> = {
  same: "green",
  update: "blue",
  new: "blue",
  kept: "yellow",
  local: "yellow",
  unpublished: "gray",
};
const when = (s: string | null | undefined) => s?.slice(0, 16).replace("T", " ") ?? "—";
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

/** The newest release seen, 今すぐ確認, 更新 and the running job. */
export function UpdateControls({ data, children }: { data: ModelUpdates; children?: ReactNode }) {
  const { t } = useTranslation();
  const set = useSetUpdates();
  const check = useMutation({ mutationFn: api.checkModelUpdates, onSuccess: set });
  const install = useMutation({ mutationFn: () => api.installModelUpdates(), onSuccess: set });
  const running = data.job.state === "running";
  const waiting = data.slots.filter((s) => s.state === "new" || s.state === "update").length;
  const r = data.release;
  const last = data.last_update;
  const released = data.slots.filter((s) => s.released_sha256);
  const differ = released.filter((s) => s.state !== "same").length;
  return (
    <>
      <Stack gap={2}>
        <Text size="sm">
          {r
            ? t("modelUpdates.release", { n: r.number, at: when(r.created_at), by: r.publisher })
            : t("modelUpdates.noRelease")}
          {r?.note ? ` — ${r.note}` : ""}
        </Text>
        <Text size="xs" c="dimmed">
          {t("modelUpdates.times", { checked: when(data.checked_at), updated: when(data.updated_at) })}
          {last && ` — ${t("modelUpdates.lastWhat", { n: last.number, list: last.aliases.map(slotName).join(", ") })}`}
        </Text>
        {r && !running && released.length > 0 && (
          <Text size="sm" fw={600} c={differ ? "yellow" : "green"}>
            {differ ? t("modelUpdates.someDiffer", { n: differ }) : t("modelUpdates.allSame", { n: r.number })}
          </Text>
        )}
      </Stack>
      <Group>
        <Button
          variant="default"
          leftSection={<IconRefresh size={16} />}
          disabled={running}
          loading={check.isPending}
          onClick={() => check.mutate()}
        >
          {t("modelUpdates.checkNow")}
        </Button>
        {waiting > 0 && (
          <Button
            leftSection={<IconCloudDownload size={16} />}
            disabled={running}
            loading={install.isPending}
            onClick={() => install.mutate()}
          >
            {t("modelUpdates.installN", { n: waiting })}
          </Button>
        )}
        {children}
      </Group>
      <UpdateJob data={data} />
      <UpdateError error={check.error ?? install.error ?? (running ? null : data.problem)} />
    </>
  );
}

/** モデル管理: look for released models from here too (only on a PC that is connected to a repository). */
export function ModelUpdateBar() {
  const { t } = useTranslation();
  const { data } = useModelUpdates();
  if (!data?.configured) return null;
  return (
    <Card withBorder padding="sm">
      <Stack gap="xs">
        <UpdateControls data={data}>
          <Button variant="subtle" component={Link} to="/settings?tab=updates">
            {t("modelUpdates.details")}
          </Button>
        </UpdateControls>
      </Stack>
    </Card>
  );
}

const SEEN = "aikensa.modelUpdateSeen"; // the update somebody closed the message of (this browser)
const TOLD_MS = 24 * 3600 * 1000;

/** Dashboard: "the models were updated", for a day or until somebody closes it. */
function UpdatedNotice({ data }: { data: ModelUpdates }) {
  const { t } = useTranslation();
  const [seen, setSeen] = useState(() => localStorage.getItem(SEEN));
  const last = data.last_update;
  if (!last || seen === last.at || Date.now() - Date.parse(last.at) > TOLD_MS) return null;
  return (
    <Alert
      color="green"
      py={6}
      icon={<IconCircleCheck size={18} />}
      withCloseButton
      closeButtonLabel={t("modelUpdates.close")}
      onClose={() => {
        localStorage.setItem(SEEN, last.at);
        setSeen(last.at);
      }}
    >
      <Text size="sm" fw={600}>
        {t("modelUpdates.noticeUpdated", {
          at: when(last.at),
          n: last.number,
          list: last.aliases.map(slotName).join(", "),
        })}
      </Text>
      {last.note && <Text size="sm">{last.note}</Text>}
    </Alert>
  );
}

/** Dashboard: the models were updated, or somebody has to do something (one is waiting / could not be used). */
export function ModelUpdateNotice() {
  const { t } = useTranslation();
  const { data } = useModelUpdates();
  const { unlocked } = useEngineering(); // locked: the message without the buttons
  const set = useSetUpdates();
  const install = useMutation({ mutationFn: () => api.installModelUpdates(), onSuccess: set });
  if (!data?.configured) return null;
  const waiting = data.slots.filter((s) => s.state === "new" || s.state === "update");
  const blocked = data.slots.filter((s) => s.problem);
  if (waiting.length === 0 && blocked.length === 0) return <UpdatedNotice data={data} />;
  const files = [...new Set((blocked.length ? blocked : waiting).flatMap((s) => s.files))].join(", ");
  return (
    <Alert color={blocked.length ? "orange" : "blue"} py={6} icon={<IconCloudDownload size={18} />}>
      <Group justify="space-between">
        <Text size="sm">
          {t(blocked.length ? "modelUpdates.noticeBlocked" : "modelUpdates.noticeWaiting", { files })}
        </Text>
        <Group gap="xs" display={unlocked ? undefined : "none"}>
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
