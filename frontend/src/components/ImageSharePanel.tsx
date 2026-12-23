// 設定 → 画像の共有: every station sends a share of its inspection images to one place in the background (a private
// Hugging Face bucket next to the models, or a folder); the collecting PC takes them and deletes the old ones there.
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  NumberInput,
  PasswordInput,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconCloudDownload, IconCloudUpload, IconDeviceFloppy, IconFolderOpen, IconPlugConnected } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type ImageShare, type ImageShareIn } from "@/api/client";

const size = (b: number) =>
  b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} kB`;
const when = (ts: string | null | undefined) => (ts ? ts.replace("T", " ") : "—");
const STATE_COLOR: Record<string, string> = {
  off: "gray",
  idle: "green",
  sending: "blue",
  reading: "blue",
  deleting: "orange",
  downloading: "blue",
  error: "red",
};

type Form = Omit<ImageShareIn, "token" | "target"> & { target: string };
const formOf = (d: ImageShare): Form => ({ ...d.settings, target: d.settings.target ?? "" });

export function ImageSharePanel() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["imageShare"], queryFn: api.imageShare, refetchInterval: 5000 });
  const [form, setForm] = useState<Form | null>(null);
  const [token, setToken] = useState("");
  useEffect(() => {
    if (q.data && form === null) setForm(formOf(q.data));
  }, [q.data, form]);
  const problem = (e: unknown) =>
    e instanceof ApiError && e.code
      ? t(`imageShare.err.${e.code}`, { defaultValue: e.message, message: e.message })
      : e instanceof Error
        ? e.message
        : String(e);
  const save = useMutation({
    mutationFn: (body: ImageShareIn) => api.setImageShare(body),
    onSuccess: (d) => {
      qc.setQueryData(["imageShare"], d);
      setForm(formOf(d));
      setToken("");
    },
  });
  const test = useMutation({ mutationFn: api.testImageShare });
  const now = useMutation({
    mutationFn: api.imageShareNow,
    onSuccess: (d) => qc.setQueryData(["imageShare"], d),
  });
  const openFolder = useMutation({ mutationFn: api.openCollectedImages });
  const d = q.data;
  if (!d || !form) return q.error ? <Alert color="red">{problem(q.error)}</Alert> : null;
  const set = (change: Partial<Form>) => setForm({ ...form, ...change });
  const dirty = JSON.stringify(form) !== JSON.stringify(formOf(d)) || token !== "";
  const doSave = (removeKey = false) =>
    save.mutate({ ...form, target: form.target.trim() || null, token: removeKey ? "" : token || null });
  const saveButtons = (
    <Group>
      <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={save.isPending} onClick={() => doSave()}>
        {t("settings.save")}
      </Button>
      {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
    </Group>
  );
  const shown = (p: { code: string; message: string } | null) =>
    p && (
      <Alert color="red" py="xs">
        {t(`imageShare.err.${p.code}`, { defaultValue: p.message, message: p.message })}
      </Alert>
    );
  const send = d.send;
  const col = d.collect;
  return (
    <Stack maw={1000}>
      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("imageShare.sendTitle")}</Title>
            <Badge color={STATE_COLOR[send.state]}>{t(`imageShare.state.${send.state}`)}</Badge>
          </Group>
          <Text size="sm" c="dimmed">
            {t("imageShare.sendHelp")}
          </Text>
          <Switch
            size="md"
            label={t("imageShare.upload")}
            checked={form.upload}
            onChange={(e) => set({ upload: e.currentTarget.checked })}
          />
          <Group align="flex-end">
            <NumberInput
              maw={200}
              label={t("imageShare.percent")}
              min={0}
              max={100}
              step={5}
              allowDecimal={false}
              suffix=" %"
              value={form.percent}
              onChange={(v) => set({ percent: Math.min(100, Math.max(0, Math.round(Number(v) || 0))) })}
            />
            <Checkbox
              mb={8}
              label={t("imageShare.alwaysNg")}
              checked={form.always_ng}
              onChange={(e) => set({ always_ng: e.currentTarget.checked })}
            />
          </Group>
          <Group>
            <Checkbox label={t("imageShare.raw")} checked={form.raw} onChange={(e) => set({ raw: e.currentTarget.checked })} />
            <Checkbox
              label={t("imageShare.result")}
              checked={form.result}
              onChange={(e) => set({ result: e.currentTarget.checked })}
            />
          </Group>
          <NumberInput
            maw={260}
            label={t("imageShare.keepDays")}
            description={t("imageShare.keepDaysHelp")}
            min={1}
            max={365}
            allowDecimal={false}
            suffix={t("settings.storageDaysSuffix")}
            value={form.keep_days}
            onChange={(v) => set({ keep_days: Math.min(365, Math.max(1, Math.round(Number(v) || 1))) })}
          />
          <TextInput
            maw={620}
            label={t("imageShare.target")}
            description={
              d.target
                ? t(d.target_from === "own" ? "imageShare.targetOwn" : "imageShare.targetModels", { target: d.target })
                : t("imageShare.targetNone")
            }
            placeholder={d.target_from === "models" && d.target ? d.target : "owner/aikensa-images"}
            value={form.target}
            onChange={(e) => set({ target: e.currentTarget.value })}
          />
          {d.kind !== "folder" && (
            <Group align="flex-end">
              <PasswordInput
                miw={360}
                label={t("imageShare.token")}
                description={t(
                  d.has_token ? "imageShare.tokenOwn" : d.models_has_token ? "imageShare.tokenModels" : "imageShare.tokenNone",
                )}
                placeholder={d.has_token ? "••••••••" : "hf_…"}
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.currentTarget.value)}
              />
              {d.has_token && (
                <Button variant="default" onClick={() => doSave(true)}>
                  {t("imageShare.tokenRemove")}
                </Button>
              )}
            </Group>
          )}
          {saveButtons}
          {save.error && <Alert color="red">{problem(save.error)}</Alert>}
          <Group>
            <Button
              variant="default"
              leftSection={<IconPlugConnected size={16} />}
              disabled={dirty || !d.target}
              loading={test.isPending}
              onClick={() => test.mutate()}
            >
              {t("imageShare.test")}
            </Button>
            <Button
              variant="default"
              leftSection={<IconCloudUpload size={16} />}
              disabled={dirty || !d.target || !d.settings.upload}
              loading={now.isPending}
              onClick={() => now.mutate()}
            >
              {t(d.collector ? "imageShare.nowBoth" : "imageShare.now")}
            </Button>
          </Group>
          {test.data && (
            <Text c="green" style={{ wordBreak: "break-all" }}>
              {t("imageShare.testOk", { target: test.data.target, files: test.data.files, size: size(test.data.bytes) })}
            </Text>
          )}
          {test.error && <Alert color="red">{problem(test.error)}</Alert>}
          {shown(send.error)}
          <Stack gap={2}>
            <Text size="sm">
              {t("imageShare.sentToday", { files: send.today_files, size: size(send.today_bytes) })} ·{" "}
              {t("imageShare.lastSent", { ts: when(send.last_sent_at) })}
            </Text>
            <Text size="xs" c="dimmed">
              {t("imageShare.waiting", { n: send.waiting, station: d.station })}
            </Text>
          </Stack>
        </Stack>
      </Card>

      <Card withBorder>
        <Stack>
          <Group justify="space-between">
            <Title order={4}>{t("imageShare.collectTitle")}</Title>
            <Badge color={d.collector ? STATE_COLOR[col.state] : "gray"}>
              {d.collector ? t(`imageShare.state.${col.state}`) : t("imageShare.notCollector")}
            </Badge>
          </Group>
          <Text size="sm" c="dimmed">
            {t("imageShare.collectHelp")}
          </Text>
          <Select
            maw={420}
            label={t("imageShare.collect")}
            allowDeselect={false}
            value={form.collect === null ? "auto" : form.collect ? "yes" : "no"}
            data={[
              { value: "auto", label: t(d.publisher ? "imageShare.collectAutoYes" : "imageShare.collectAutoNo") },
              { value: "yes", label: t("imageShare.collectYes") },
              { value: "no", label: t("imageShare.collectNo") },
            ]}
            onChange={(v) => set({ collect: v === "auto" ? null : v === "yes" })}
          />
          <Switch
            label={t("imageShare.cleanup", { n: form.keep_days })}
            description={t("imageShare.cleanupHelp")}
            checked={form.cleanup}
            onChange={(e) => set({ cleanup: e.currentTarget.checked })}
          />
          <Switch
            label={t("imageShare.autoDownload")}
            description={t("imageShare.autoDownloadHelp")}
            checked={form.auto_download}
            onChange={(e) => set({ auto_download: e.currentTarget.checked })}
          />
          {saveButtons}
          {d.collector && (
            <>
              <Group>
                <Button
                  leftSection={<IconCloudDownload size={16} />}
                  disabled={dirty || !d.target}
                  loading={now.isPending}
                  onClick={() => now.mutate()}
                >
                  {t("imageShare.collectNow")}
                </Button>
                {d.here && (
                  <Button
                    variant="light"
                    leftSection={<IconFolderOpen size={16} />}
                    loading={openFolder.isPending}
                    onClick={() => openFolder.mutate()}
                  >
                    {t("imageShare.openFolder")}
                  </Button>
                )}
              </Group>
              {openFolder.isSuccess && <Text size="sm">{t("imageShare.opened")}</Text>}
              {openFolder.error && <Alert color="red">{problem(openFolder.error)}</Alert>}
              {shown(col.error)}
              <Text size="xs" c="dimmed" ff="monospace">
                {t("imageShare.folder", { dir: col.folder })}
              </Text>
              <Text size="sm">
                {col.last_cleanup
                  ? t("imageShare.lastCleanup", {
                      ts: when(col.last_cleanup.ts),
                      files: col.last_cleanup.deleted_files,
                      size: size(col.last_cleanup.freed_bytes),
                      n: col.last_cleanup.keep_days,
                    })
                  : t("imageShare.lastCleanupNone")}
              </Text>
              <Text size="sm">
                {col.last_download
                  ? t("imageShare.lastDownload", {
                      ts: when(col.last_download.ts),
                      files: col.last_download.files,
                      size: size(col.last_download.bytes),
                    })
                  : t("imageShare.lastDownloadNone")}
              </Text>
              {col.listing && (
                <>
                  <Text size="sm" fw={500}>
                    {t("imageShare.listing", {
                      ts: when(col.listing.listed_at),
                      files: col.listing.files,
                      size: size(col.listing.bytes),
                    })}
                  </Text>
                  <Table withTableBorder striped maw={760}>
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>{t("imageShare.colStation")}</Table.Th>
                        <Table.Th>{t("imageShare.colFiles")}</Table.Th>
                        <Table.Th>{t("imageShare.colSize")}</Table.Th>
                        <Table.Th>{t("imageShare.colHere")}</Table.Th>
                        <Table.Th>{t("imageShare.colDays")}</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {col.listing.stations.map((s) => (
                        <Table.Tr key={s.station}>
                          <Table.Td>{s.station}</Table.Td>
                          <Table.Td>{s.files.toLocaleString()}</Table.Td>
                          <Table.Td>{size(s.bytes)}</Table.Td>
                          <Table.Td>{s.here.toLocaleString()}</Table.Td>
                          <Table.Td>{s.oldest_day && s.newest_day ? `${s.oldest_day} – ${s.newest_day}` : "—"}</Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </>
              )}
            </>
          )}
        </Stack>
      </Card>
    </Stack>
  );
}
