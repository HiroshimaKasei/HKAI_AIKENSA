// 設定 → カメラ: how many cameras this PC has (1 to 8), their names, and the camera sets (カメラ構成) that are merged
// together. Every set has its own template board, canvas and homographies (キャリブレーション → 2). Once chosen, the number
// is locked: parts and calibrations are made for it. Unlocking says what that means, and before saving every part that
// would not work any more is listed. Cameras are opened at the start of AIKENSA, so a change restarts it.
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  Group,
  List,
  Menu,
  Modal,
  MultiSelect,
  NumberInput,
  Popover,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import {
  IconAlertTriangle,
  IconCheck,
  IconDeviceFloppy,
  IconHistory,
  IconLock,
  IconLockOpen,
  IconPlus,
  IconPrinter,
  IconRefresh,
  IconRuler2,
  IconTrash,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, boardPdfUrl, type CameraChange, type StationCameras } from "@/api/client";
import { chooseCameras, type Draft, dropped, fitting, free, type Known, setCount, type SetDraft, squareFromLength, tooMany } from "@/cameraLayoutDraft";
import { setLabel } from "@/cameraSets";
import { localText, uiLang } from "@/i18n";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

const draftOf = (d: StationCameras): Draft => ({
  ids: d.cameras.map((c) => c.id),
  names: Object.fromEntries(d.cameras.map((c) => [c.id, c.name ?? ""])),
  sets: d.sets.map((s) => ({
    name: s.name,
    label: s.label ?? "",
    cameras: s.cameras,
    board: s.board ?? null,
    square_mm: s.square_mm ?? null,
    parts: s.parts ?? 0,
    boards: s.boards ?? [],
  })),
});

const bodyOf = ({ ids, names, sets }: Draft, restart: boolean, autoLabel: (n: number) => string) => ({
  count: ids.length,
  names,
  sets: sets.filter((s) => !dropped(s)).map((s) => ({
    name: s.name,
    label: s.label || (s.auto ? autoLabel(s.cameras.length) : ""),
    cameras: s.cameras,
    board: s.board,
    square_mm: s.square_mm,
  })),
  restart,
});

/** "Long board (3 to 5 cameras) — 44×16 squares, 1320×480 mm": what has to be printed for ``n`` cameras. */
function boardText(t: TFunction, lang: string, d: StationCameras, key: string, n: number) {
  const b = d.boards.find((x) => x.key === key);
  if (!b) return key;
  const p = b.prints.reduce((a, x) => (Math.abs(x.cameras - n) < Math.abs(a.cameras - n) ? x : a));
  return t("camSet.boardOption", {
    label: localText(b.label, uiLang(lang)),
    cols: p.columns,
    rows: b.squares[1],
    w: p.width_mm,
    h: p.height_mm,
  });
}

export function CameraLayoutCard() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["stationCameras"],
    queryFn: api.stationCameras,
    refetchInterval: (x) => (x.state.data?.restarting || x.state.data?.pending ? 2000 : 30_000),
  });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [unlocking, setUnlocking] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const saved = q.data ? JSON.stringify(draftOf(q.data)) : "";
  useEffect(() => setDraft(saved ? (JSON.parse(saved) as Draft) : null), [saved]);
  const done = (d: StationCameras) => {
    qc.setQueryData(["stationCameras"], d);
    check.reset();
    setUnlocking(false);
    setUnderstood(false);
    void qc.invalidateQueries({ queryKey: ["setup"] });
  };
  const [back, setBack] = useState<string | null>(null); // an earlier configuration that is put back
  const body = (x: Draft, restart = false, earlier: string | null = null) => ({
    ...bodyOf(x, restart, (n) => t("camSet.autoLabel", { n })),
    earlier,
  });
  const save = useMutation({
    mutationFn: (restart: boolean) => api.setStationCameras(body(draft!, restart, back)),
    onSuccess: done,
  });
  const lock = useMutation({ mutationFn: api.lockStationCameras, onSuccess: done });
  const check = useMutation({
    mutationFn: (earlier: string | null) => api.checkStationCameras(body(draft!, false, earlier)),
    onMutate: setBack,
  });
  const d = q.data;
  if (!d || !draft) return q.error ? <Alert color="red">{errText(q.error)}</Alert> : null;

  const { ids, names, sets } = draft;
  const before = JSON.parse(saved) as Draft;
  const known: Known = { boards: d.boards, suggested: d.suggested, usedNames: d.used_names };
  const dirty = JSON.stringify(body(draft)) !== JSON.stringify(body(before));
  const savedSet = (name: string) => before.sets.find((x) => x.name === name);
  const wrong = sets.some((s) => (s.cameras.length === 0 && !dropped(s)) || tooMany(s, savedSet(s.name), known));
  const open = d.editable && !d.locked;
  const restarting = d.restarting || (!!save.data?.restarting && d.pending); // until the new program answers
  const setSet = (i: number, v: Partial<SetDraft>) =>
    setDraft({ ...draft, sets: sets.map((s, k) => (k === i ? { ...s, ...v } : s)) });
  const label = (c: string) => (names[c] ? `${c} (${names[c]})` : c);
  const used = d.sets.filter((s) => (s.parts ?? 0) > 0);
  const earlier = d.earlier ?? [];
  const old = earlier.find((e) => e.id === back);
  // what the question before saving is about: the form, or the earlier configuration
  const asked = old ? draftOf({ ...d, cameras: old.cameras, sets: old.sets }) : draft;

  return (
    <Card withBorder>
      <Stack>
        <Group justify="space-between">
          <Group gap="sm">
            <Title order={4}>{t("camSet.title")}</Title>
            {d.editable && d.locked && (
              <Badge size="lg" color="gray" leftSection={<IconLock size={14} />}>
                {t("camSet.lock")}
              </Badge>
            )}
          </Group>
          {d.editable && d.locked && !restarting && (
            <Button variant="default" leftSection={<IconLockOpen size={16} />} onClick={() => setUnlocking(true)}>
              {t("camSet.unlock")}
            </Button>
          )}
          {open && d.decided && (
            <Button
              variant="default"
              leftSection={<IconLock size={16} />}
              loading={lock.isPending}
              onClick={() => lock.mutate(true)}
            >
              {t("camSet.lockAgain")}
            </Button>
          )}
        </Group>
        <Text size="sm" c="dimmed">
          {d.editable && d.locked ? t("camSet.lockedHelp") : t("camSet.help")}
        </Text>
        {!d.editable && (
          <Alert color="gray" variant="light" py={6}>
            {t("camSet.devStation")}
          </Alert>
        )}
        {d.editable && !d.decided && (
          <Alert color="blue" icon={<IconAlertTriangle size={16} />}>
            {t("camSet.undecided")}
          </Alert>
        )}
        {open && d.decided && (
          <Alert color="orange" icon={<IconAlertTriangle size={16} />} title={t("camSet.partsWarning")}>
            <Stack gap={4}>
              <Text size="sm">{t("camSet.unlockHow")}</Text>
              <Text size="sm">{t("camSet.unlockedNote", { min: Math.max(1, Math.ceil((d.unlocked_s ?? 0) / 60)) })}</Text>
            </Stack>
          </Alert>
        )}
        {restarting ? (
          <Alert color="blue" icon={<IconRefresh size={16} />}>
            {t("thisPc.restarting")}
          </Alert>
        ) : (
          d.pending && (
            <Alert color="yellow" py={6}>
              <Group justify="space-between">
                <Text size="sm">{t("camSet.pending")}</Text>
                {d.can_restart && !dirty && open && (
                  <Button size="xs" color="yellow" loading={save.isPending} onClick={() => save.mutate(true)}>
                    {t("thisPc.restartNow")}
                  </Button>
                )}
              </Group>
            </Alert>
          )
        )}

        {!open ? (
          <SetTable d={d} label={label} />
        ) : (
          <>
            <NumberInput
              label={t("camSet.count")}
              value={ids.length}
              min={1}
              max={d.max_cameras}
              allowDecimal={false}
              clampBehavior="strict"
              onChange={(v) => {
                const n = Number(v);
                if (n >= 1 && n <= d.max_cameras) setDraft(setCount(draft, before, n, known));
              }}
              w={200}
            />
            <SimpleGrid cols={{ base: 2, md: 4 }}>
              {ids.map((c) => (
                <TextInput
                  key={c}
                  label={c}
                  placeholder={t("camSet.namePlaceholder")}
                  value={names[c] ?? ""}
                  maxLength={40}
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
            {sets.some((s) => s.auto) && (
              <Alert color="blue" variant="light">
                {t("camSet.autoNote", { name: setLabel(t, sets[0]!), n: ids.length })}
              </Alert>
            )}
            {sets.map((s, i) => (
              <Card key={s.name} withBorder p="sm">
                <Group align="flex-start" wrap="nowrap">
                  <TextInput
                    label={t("camSet.setName")}
                    placeholder={s.name === "default" ? t("camSet.main") : s.auto ? t("camSet.autoLabel", { n: s.cameras.length }) : s.name}
                    value={s.label}
                    maxLength={40}
                    onChange={(e) => setSet(i, { label: e.currentTarget.value })}
                    w={220}
                  />
                  <MultiSelect
                    label={t("camSet.setCameras")}
                    data={ids.map((c) => ({ value: c, label: label(c) }))}
                    value={s.cameras}
                    // in the order of the cameras, not of the clicks
                    onChange={(v) => setSet(i, chooseCameras(s, ids.filter((c) => v.includes(c)), known))}
                    error={s.cameras.length === 0 && !dropped(s) ? t("camSet.noCamera") : undefined}
                    description={dropped(s) ? t("camSet.dropped") : undefined}
                    style={{ flex: 1 }}
                  />
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    size="lg"
                    mt={28}
                    disabled={i === 0}
                    aria-label={t("camSet.removeSet")}
                    title={t("camSet.removeSet")}
                    onClick={() => setDraft({ ...draft, sets: sets.filter((_, k) => k !== i) })}
                  >
                    <IconTrash size={18} />
                  </ActionIcon>
                </Group>
                <BoardRow d={d} known={known} s={s} saved={savedSet(s.name)} onChange={(v) => setSet(i, v)} lang={i18n.language} />
              </Card>
            ))}
            <Group>
              <Button
                variant="light"
                leftSection={<IconPlus size={16} />}
                onClick={() =>
                  setDraft({
                    ...draft,
                    sets: [
                      ...sets,
                      {
                        name: free("set", [...d.used_names, ...sets.map((s) => s.name)], 2),
                        label: "",
                        cameras: [],
                        board: null,
                        square_mm: null,
                        parts: 0,
                        boards: d.boards.map((b) => b.key),
                        edited: true,
                      },
                    ],
                  })
                }
              >
                {t("camSet.addSet")}
              </Button>
              {earlier.length > 0 && (
                <Menu position="top-start" withinPortal>
                  <Menu.Target>
                    <Button variant="default" leftSection={<IconHistory size={16} />} loading={check.isPending}>
                      {t("camSet.earlier")}
                    </Button>
                  </Menu.Target>
                  <Menu.Dropdown>
                    <Menu.Label>{t("camSet.earlierHelp")}</Menu.Label>
                    {earlier.map((e) => (
                      <Menu.Item key={e.id} onClick={() => check.mutate(e.id)}>
                        <Text size="sm" fw={600}>
                          {t("camSet.earlierItem", { n: e.cameras.length, date: new Date(e.saved_at).toLocaleString() })}
                        </Text>
                        <Text size="xs" c="dimmed">
                          {e.sets.map((s) => `${setLabel(t, s)}: ${s.cameras.join(", ")}`).join(" / ")}
                        </Text>
                      </Menu.Item>
                    ))}
                  </Menu.Dropdown>
                </Menu>
              )}
              <Button
                leftSection={<IconDeviceFloppy size={16} />}
                disabled={!dirty || wrong}
                loading={check.isPending || save.isPending}
                onClick={() => check.mutate(null)}
              >
                {d.can_restart ? t("camSet.saveRestart") : t("common.save")}
              </Button>
              {!d.decided && !dirty && (
                <Button
                  color="green"
                  leftSection={<IconCheck size={16} />}
                  loading={lock.isPending}
                  onClick={() => lock.mutate(true)}
                >
                  {t("camSet.decide")}
                </Button>
              )}
            </Group>
          </>
        )}
        {[save.error, check.error, lock.error].map((e, i) => e && <Alert key={i} color="red">{errText(e)}</Alert>)}
      </Stack>

      <Modal opened={unlocking} onClose={() => setUnlocking(false)} title={t("camSet.unlockTitle")} size="lg">
        <Stack>
          <Alert color="orange" icon={<IconAlertTriangle size={18} />} title={t("camSet.partsWarning")}>
            {t("camSet.unlockHow")}
          </Alert>
          {used.length > 0 && (
            <div>
              <Text size="sm" fw={600}>
                {t("camSet.usedBy")}
              </Text>
              <List size="sm">
                {used.map((s) => (
                  <List.Item key={s.name}>{t("camSet.usedRow", { name: setLabel(t, s), n: s.parts })}</List.Item>
                ))}
              </List>
            </div>
          )}
          <Checkbox
            label={t("camSet.understood")}
            checked={understood}
            onChange={(e) => setUnderstood(e.currentTarget.checked)}
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setUnlocking(false)}>
              {t("common.cancel")}
            </Button>
            <Button
              color="orange"
              leftSection={<IconLockOpen size={16} />}
              disabled={!understood}
              loading={lock.isPending}
              onClick={() => lock.mutate(false)}
            >
              {t("camSet.unlockDo")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <ConfirmChange
        change={check.data}
        draft={asked}
        gone={d.cameras.map((c) => c.id).filter((c) => !asked.ids.includes(c))}
        restart={d.can_restart}
        decided={d.decided}
        saving={save.isPending}
        onClose={() => check.reset()}
        onSave={() => save.mutate(d.can_restart)}
      />
    </Card>
  );
}

/** The number and the sets while they are locked. */
function SetTable({ d, label }: { d: StationCameras; label: (c: string) => string }) {
  const { t, i18n } = useTranslation();
  return (
    <Stack gap="xs">
      <Text>
        {t("camSet.count")}: <b>{d.cameras.length}</b>
      </Text>
      <Table>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>{t("camSet.sets")}</Table.Th>
            <Table.Th>{t("camSet.setCameras")}</Table.Th>
            <Table.Th>{t("camSet.board")}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {d.sets.map((s) => (
            <Table.Tr key={s.name}>
              <Table.Td>{setLabel(t, s)}</Table.Td>
              <Table.Td>{s.cameras.map(label).join(", ")}</Table.Td>
              <Table.Td>
                {s.board
                  ? boardText(t, i18n.language, d, s.board, s.cameras.length)
                  : t("camSet.boardOwn", { squares: s.squares.join("×") })}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Stack>
  );
}

/** The template board of one set: which one, its measured square, the PDF to print. */
function BoardRow({
  d,
  known,
  s,
  saved,
  onChange,
  lang,
}: {
  d: StationCameras;
  known: Known;
  s: SetDraft;
  saved: SetDraft | undefined;
  onChange: (v: Partial<SetDraft>) => void;
  lang: string;
}) {
  const { t } = useTranslation();
  const n = s.cameras.length;
  if (n === 0) return null;
  const now = d.sets.find((x) => x.name === s.name);
  const data = fitting(s, n, known).map((b) => ({ value: b.key, label: boardText(t, lang, d, b.key, n) }));
  const own = d.boards.find((b) => b.key === s.board);
  if (own && !data.some((x) => x.value === own.key)) data.unshift({ value: own.key, label: boardText(t, lang, d, own.key, n) });
  if (!s.board)
    data.unshift({ value: "", label: t("camSet.boardOwn", { squares: (now?.squares ?? [30, 20]).join("×") }) });
  return (
    <Group align="flex-start" mt="xs">
      <Select
        label={t("camSet.board")}
        description={s.parts > 0 ? t("camSet.boardInUse", { n: s.parts }) : undefined}
        data={data}
        value={s.board ?? ""}
        allowDeselect={false}
        onChange={(v) => v !== null && onChange({ board: v || null, square_mm: null })}
        error={tooMany(s, saved, known) ? t("camSet.boardTooMany", { n }) : undefined}
        style={{ flex: 1, minWidth: 420 }}
      />
      <NumberInput
        label={t("camSet.squareMm")}
        title={t("camSet.squareHelp")}
        value={s.square_mm ?? own?.square_mm ?? ""}
        min={1}
        max={200}
        step={0.1}
        decimalScale={4}
        onChange={(v) => onChange({ square_mm: Number(v) > 0 ? Number(v) : null })}
        w={210}
        mt={s.parts > 0 ? 24 : 0}
      />
      <SquareFromLength
        columns={own ? (own.prints.find((x) => x.cameras === n)?.columns ?? own.squares[0]!) : (now?.squares?.[0] ?? 30)}
        mt={s.parts > 0 ? 52 : 28}
        onUse={(mm) => onChange({ square_mm: mm })}
      />
      {own && (
        <Button
          component="a"
          href={boardPdfUrl(own.key, Math.min(Math.max(n, own.cameras[0]!), own.cameras[1]!))}
          download
          variant="default"
          leftSection={<IconPrinter size={16} />}
          mt={s.parts > 0 ? 52 : 28}
        >
          {t("camSet.print")}
        </Button>
      )}
    </Group>
  );
}

/** One square from a length over many of them: a ruler on a single square is wrong by millimetres over a long row. */
function SquareFromLength({ columns, mt, onUse }: { columns: number; mt: number; onUse: (mm: number) => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const many = Math.max(1, Math.floor((columns - 2) / 10) * 10);
  const [count, setCount] = useState<number | string>(many);
  const [length, setLength] = useState<number | string>("");
  useEffect(() => setCount(many), [many]);
  const mm = squareFromLength(Number(count), Number(length));
  return (
    <Popover opened={open} onChange={setOpen} width={380} withArrow shadow="md">
      <Popover.Target>
        <ActionIcon
          variant="default"
          size="input-sm"
          mt={mt}
          title={t("camSet.squareFrom")}
          aria-label={t("camSet.squareFrom")}
          onClick={() => setOpen((o) => !o)}
        >
          <IconRuler2 size={18} />
        </ActionIcon>
      </Popover.Target>
      <Popover.Dropdown>
        <Stack gap="xs">
          <Text fw={600}>{t("camSet.squareFrom")}</Text>
          <Text size="sm">{t("camSet.squareFromHelp")}</Text>
          <Group grow align="flex-end">
            <NumberInput
              label={t("camSet.squareCount")}
              value={count}
              onChange={setCount}
              min={1}
              max={columns}
              allowDecimal={false}
            />
            <NumberInput
              label={t("camSet.squareLength")}
              value={length}
              onChange={setLength}
              min={0}
              decimalScale={2}
              data-autofocus
            />
          </Group>
          <Button
            disabled={mm === null || mm > 200}
            onClick={() => {
              if (mm !== null) onUse(mm);
              setOpen(false);
            }}
          >
            {mm === null ? t("camSet.squareUse") : `${mm} mm: ${t("camSet.squareUse")}`}
          </Button>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  );
}

/** Before it is saved: what the change does to every part, and what has to be calibrated afterwards. */
function ConfirmChange({
  change,
  draft,
  gone,
  restart,
  decided,
  saving,
  onClose,
  onSave,
}: {
  change: CameraChange | undefined;
  draft: Draft;
  gone: string[];
  restart: boolean;
  decided: boolean;
  saving: boolean;
  onClose: () => void;
  onSave: () => void;
}) {
  const { t } = useTranslation();
  const [seen, setSeen] = useState(false);
  useEffect(() => setSeen(false), [change]);
  // on another canvas the gauge is not refused: its crop and positions have to be set again
  const moved = (change?.effects ?? []).some((e) => e.code === "moved");
  const lost = (change?.effects ?? []).filter((e) => e.code !== "moved");
  const what = (e: (typeof lost)[number]) =>
    e.kind === "gauge" ? t("nav.dailyCheck") : e.kind === "layout" ? t("camSet.layoutId", { id: e.id }) : e.id;
  const why = (e: (typeof lost)[number]) => t(`camSet.problem.${e.code}`, { cams: e.cameras.join(", ") });
  const reasons = [...new Set(lost.map(why))];
  const name = (n: string) => setLabel(t, draft.sets.find((s) => s.name === n) ?? { name: n });
  return (
    <Modal opened={!!change} onClose={onClose} title={t(restart ? "camSet.saveRestart" : "common.save")} size="lg">
      {change && (
        <Stack>
          {restart && <Text size="sm">{t("camSet.confirm", { n: draft.ids.length })}</Text>}
          {gone.length > 0 && (
            <Text size="sm" c="orange">
              {t("camSet.confirmFewer", { list: gone.join(", ") })}
            </Text>
          )}
          {decided && (
            <Alert color="orange" icon={<IconAlertTriangle size={18} />} py={8}>
              {t("camSet.partsWarning")}
            </Alert>
          )}
          {change.kept > 0 && (
            <Alert color="green" icon={<IconCheck size={18} />} py={8}>
              {t("camSet.kept", { n: change.kept })}
            </Alert>
          )}
          {lost.length > 0 && (
            <Alert color="red" icon={<IconAlertTriangle size={18} />} title={t("camSet.effectsTitle", { n: lost.length })}>
              <Stack gap="xs">
                <Text size="sm">{t("camSet.effectsHelp")}</Text>
                <Box mah="40vh" style={{ overflowY: "auto" }}>
                  {reasons.map((r) => (
                    <div key={r}>
                      <Text size="sm">{r}:</Text>
                      <List size="sm" fw={700} pb={4}>
                        {lost
                          .filter((e) => why(e) === r)
                          .map((e) => (
                            <List.Item key={`${e.kind}${e.id}`}>{what(e)}</List.Item>
                          ))}
                      </List>
                    </div>
                  ))}
                </Box>
                <Checkbox label={t("camSet.effectsOk")} checked={seen} onChange={(e) => setSeen(e.currentTarget.checked)} />
              </Stack>
            </Alert>
          )}
          {moved && (
            <Alert color="yellow" py={8}>
              {t("camSet.gaugeMoved")}
            </Alert>
          )}
          {change.calibrate.length > 0 && (
            <Text size="sm">
              {t("camSet.calibrateNext", {
                list: change.calibrate.map((c) => `${name(c.set)} (${c.cameras.join(", ")})`).join(" / "),
              })}
            </Text>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button loading={saving} disabled={lost.length > 0 && !seen} onClick={onSave}>
              {t(restart ? "camSet.saveRestart" : "common.save")}
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
