// 設定 → カメラ: how many cameras this PC has (1 to 8), their names, and the camera sets (カメラ構成) that are merged
// together. Every set has its own canvas and homographies (キャリブレーション → 2). Cameras are opened at the start of
// AIKENSA, so a change restarts it.
import { ActionIcon, Alert, Button, Card, Group, Modal, MultiSelect, NumberInput, SimpleGrid, Stack, Text, TextInput, Title } from "@mantine/core";
import { IconDeviceFloppy, IconPlus, IconRefresh, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type StationCameras } from "@/api/client";

type SetDraft = { name: string; label: string; cameras: string[] };
type Draft = { ids: string[]; names: Record<string, string>; sets: SetDraft[] };

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

const draftOf = (d: StationCameras): Draft => {
  const main = d.sets.find((s) => s.name === "default");
  return {
    ids: d.cameras.map((c) => c.id),
    names: Object.fromEntries(d.cameras.map((c) => [c.id, c.name ?? ""])),
    sets: [
      { name: "default", label: main?.label ?? "", cameras: d.default_cameras },
      ...d.sets.filter((s) => s.name !== "default").map((s) => ({ name: s.name, label: s.label ?? "", cameras: s.cameras })),
    ],
  };
};

/** The next free id "camN" / "setN" (never one in use: calibration files carry the name). */
const free = (prefix: string, used: string[], from: number) => {
  let n = from;
  while (used.includes(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
};

export function CameraLayoutCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["stationCameras"], queryFn: api.stationCameras });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [confirm, setConfirm] = useState(false);
  const saved = q.data ? JSON.stringify(draftOf(q.data)) : "";
  useEffect(() => setDraft(saved ? (JSON.parse(saved) as Draft) : null), [saved]);
  const save = useMutation({
    mutationFn: (restart: boolean) => {
      const { ids, names, sets } = draft!;
      // the main set is only written down when it is not simply "all cameras"
      const plain = (s: SetDraft) => s.name === "default" && !s.label.trim() && s.cameras.length === ids.length;
      return api.setStationCameras({ count: ids.length, names, sets: sets.filter((s) => !plain(s)), restart });
    },
    onSuccess: (d) => {
      qc.setQueryData(["stationCameras"], d);
      setConfirm(false);
    },
  });
  const d = q.data;
  if (!d || !draft) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;

  const { ids, names, sets } = draft;
  const dirty = JSON.stringify(draft) !== saved;
  const empty = sets.some((s) => s.cameras.length === 0);
  const setCount = (n: number) => {
    const next = ids.slice(0, n);
    const added: string[] = [];
    while (next.length < n) {
      const id = free("cam", next, next.length + 1);
      next.push(id);
      added.push(id);
    }
    const all = sets[0]!.cameras.length === ids.length; // the main set followed "all cameras": it still does
    setDraft({
      ids: next,
      names: Object.fromEntries(next.map((c) => [c, names[c] ?? ""])),
      sets: sets.map((s, i) => ({
        ...s,
        cameras: i === 0 && all ? next : s.cameras.filter((c) => next.includes(c)),
      })),
    });
  };
  const setSet = (i: number, v: Partial<SetDraft>) =>
    setDraft({ ...draft, sets: sets.map((s, k) => (k === i ? { ...s, ...v } : s)) });
  const label = (c: string) => (names[c] ? `${c} (${names[c]})` : c);

  return (
    <Card withBorder>
      <Stack>
        <Title order={4}>{t("camSet.title")}</Title>
        <Text size="sm" c="dimmed">
          {t("camSet.help")}
        </Text>
        {!d.editable && (
          <Alert color="gray" variant="light" py={6}>
            {t("camSet.devStation")}
          </Alert>
        )}
        {save.data?.restarting ? (
          <Alert color="blue" icon={<IconRefresh size={16} />}>
            {t("thisPc.restarting")}
          </Alert>
        ) : (
          d.pending && (
            <Alert color="yellow" py={6}>
              <Group justify="space-between">
                <Text size="sm">{t("camSet.pending")}</Text>
                {d.can_restart && !dirty && (
                  <Button size="xs" color="yellow" loading={save.isPending} onClick={() => save.mutate(true)}>
                    {t("thisPc.restartNow")}
                  </Button>
                )}
              </Group>
            </Alert>
          )
        )}
        <NumberInput
          label={t("camSet.count")}
          value={ids.length}
          min={1}
          max={d.max_cameras}
          allowDecimal={false}
          clampBehavior="strict"
          disabled={!d.editable}
          onChange={(v) => {
            const n = Number(v);
            if (n >= 1 && n <= d.max_cameras) setCount(n);
          }}
          w={160}
        />
        <SimpleGrid cols={{ base: 2, md: 4 }}>
          {ids.map((c) => (
            <TextInput
              key={c}
              label={c}
              placeholder={t("camSet.namePlaceholder")}
              value={names[c] ?? ""}
              maxLength={40}
              disabled={!d.editable}
              onChange={(e) => setDraft({ ...draft, names: { ...names, [c]: e.currentTarget.value } })}
            />
          ))}
        </SimpleGrid>
        <div>
          <Text fw={600}>{t("camSet.sets")}</Text>
          <Text size="sm" c="dimmed">
            {t("camSet.setsHelp")}
          </Text>
        </div>
        {sets.map((s, i) => (
          <Group key={s.name} align="flex-start" wrap="nowrap">
            <TextInput
              label={t("camSet.setName")}
              placeholder={s.name === "default" ? t("camSet.main") : s.name}
              value={s.label}
              maxLength={40}
              disabled={!d.editable}
              onChange={(e) => setSet(i, { label: e.currentTarget.value })}
              w={220}
            />
            <MultiSelect
              label={t("camSet.setCameras")}
              data={ids.map((c) => ({ value: c, label: label(c) }))}
              value={s.cameras}
              disabled={!d.editable}
              // in the order of the cameras, not of the clicks
              onChange={(v) => setSet(i, { cameras: ids.filter((c) => v.includes(c)) })}
              error={s.cameras.length === 0 ? t("camSet.noCamera") : undefined}
              style={{ flex: 1 }}
            />
            <ActionIcon
              variant="subtle"
              color="red"
              size="lg"
              mt={28}
              disabled={!d.editable || i === 0}
              aria-label={t("camSet.removeSet")}
              title={t("camSet.removeSet")}
              onClick={() => setDraft({ ...draft, sets: sets.filter((_, k) => k !== i) })}
            >
              <IconTrash size={18} />
            </ActionIcon>
          </Group>
        ))}
        <Group>
          <Button
            variant="light"
            leftSection={<IconPlus size={16} />}
            disabled={!d.editable}
            onClick={() =>
              setDraft({
                ...draft,
                sets: [...sets, { name: free("set", sets.map((s) => s.name), 2), label: "", cameras: [] }],
              })
            }
          >
            {t("camSet.addSet")}
          </Button>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            disabled={!d.editable || !dirty || empty}
            loading={save.isPending}
            onClick={() => (d.can_restart ? setConfirm(true) : save.mutate(false))}
          >
            {d.can_restart ? t("camSet.saveRestart") : t("common.save")}
          </Button>
        </Group>
        {save.error && <Alert color="red">{errText(save.error)}</Alert>}
      </Stack>
      <Modal opened={confirm} onClose={() => setConfirm(false)} title={t("camSet.saveRestart")}>
        <Stack>
          <Text size="sm">{t("camSet.confirm", { n: ids.length })}</Text>
          {ids.length < d.cameras.length && (
            <Text size="sm" c="orange">
              {t("camSet.confirmFewer", { list: d.cameras.map((c) => c.id).filter((c) => !ids.includes(c)).join(", ") })}
            </Text>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setConfirm(false)}>
              {t("common.cancel")}
            </Button>
            <Button loading={save.isPending} onClick={() => save.mutate(true)}>
              {t("camSet.saveRestart")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Card>
  );
}
