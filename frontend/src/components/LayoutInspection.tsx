// 検査 with an inspection layout (検査ビルダー): one press inspects every position. A card per position (live strip,
// then its result with verdict, reason and pitch values), the verdict of the press, one count per part.
// Results stay on screen for the layout's result time, then the live strips come back.
import { Alert, Badge, Box, Button, Card, Center, Grid, Group, Loader, Modal, SegmentedControl, SimpleGrid, Stack, Table, Text, TextInput, Title } from "@mantine/core"; // prettier-ignore
import { IconAlertTriangle, IconLayoutRows, IconListDetails, IconPencil, IconPlayerPlay } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import {
  api,
  type AikensaEvent,
  type PositionResult,
  positionImageUrl,
  type Production,
  type ProductionLayout,
} from "@/api/client";
import { DailyCheckNotice } from "@/components/DailyCheckNotice";
import { FitScreen, fillStyle, useFitScreen } from "@/components/FitScreen";
import { CounterCard, MySqlBadge, type PitchTable, PitchStrip, PromptModal } from "@/components/InspectionPieces";
import { OperatorInputs, rejectedKey } from "@/components/OperatorInputs";
import { useLiveJpeg } from "@/components/PartLiveView";
import { PartTimerBar } from "@/components/PartTimerBar";
import { PartRateLine, useRefreshOnResult } from "@/components/ProductionMetrics";
import { useEngineering } from "@/hooks/useEngineering";
import { playSound, useNewEvents, useProduction, useProductionSummary } from "@/hooks/useProduction";
import { type Lang, localText, uiLang } from "@/i18n";
import { layoutName, positionLabel, STATE_COLOR } from "@/layouts";
import { partNumber, usePartInfo } from "@/partLabel";

type Position = ProductionLayout["positions"][number];
type LayoutPartRow = ProductionLayout["parts"][number];

export function LayoutInspection({ prod, layout }: { prod: Production; layout: ProductionLayout }) {
  const { t, i18n } = useTranslation();
  const lang: Lang = uiLang(i18n.language);
  const fit = useFitScreen("75em");
  const qc = useQueryClient();
  const { dataUpdatedAt } = useProduction();
  const { unlocked } = useEngineering(); // レイアウト編集 is an engineer's
  const partInfo = usePartInfo();
  const [view, setViewState] = useState<"result" | "live">("live");
  const [notice, setNotice] = useState<{ color: string; text: string } | null>(null);
  const [zoom, setZoom] = useState<number | null>(null); // position shown large
  const back = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(back.current), []);
  const setView = (v: "result" | "live", auto = false) => {
    window.clearTimeout(back.current);
    setViewState(v);
    if (v === "result" && auto && layout.result_hold_s)
      back.current = window.setTimeout(() => setViewState("live"), layout.result_hold_s * 1000);
  };

  // 拘束 / 梱包: the server names the one that is open; after 確認 the next part's follows
  const open = prod.prompt ?? null;
  const [confirmed, setConfirmed] = useState<number | null>(null);
  const heard = useRef<number | null>(open?.result_id ?? null); // one that waits when the page opens makes no sound
  useEffect(() => {
    if (!open || heard.current === open.result_id) return;
    heard.current = open.result_id;
    const id = window.setTimeout(() => playSound(open.prompt.sound), 700);
    return () => window.clearTimeout(id);
  }, [open?.result_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const confirmPrompt = () => {
    if (!open) return;
    setConfirmed(open.result_id);
    void api
      .promptDone(open.result_id)
      .catch(() => setConfirmed(null)) // not told to the server: ask again
      .then(() => qc.invalidateQueries({ queryKey: ["production"] }));
  };
  const prompt = open && open.result_id !== confirmed ? open : null;

  useNewEvents((ev: AikensaEvent) => {
    const d = ev.data as Record<string, unknown>;
    if (ev.type === "inspection.result") {
      setNotice(null);
      setView("result", true);
      playSound(d.sound as string | null);
    } else if (ev.type === "production.empty") {
      setNotice({ color: "orange", text: t("layout.allEmpty") });
      setView("result", true);
    } else if (ev.type === "production.error") {
      setNotice({ color: "red", text: t("prod.error", { message: String(d.message ?? "") }) });
    } else if (ev.type === "production.rejected") {
      setNotice({ color: "yellow", text: t(rejectedKey(d.reason)) });
    }
  });
  const inspect = useMutation({
    mutationFn: api.inspect,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["production"] }),
  });

  const last = layout.last ?? null;
  const busy = prod.state === "busy";
  const shown = layout.positions.filter((p) => p.enabled);
  const off = layout.positions.filter((p) => !p.enabled);
  const resultOf = (no: number) => last?.positions.find((r) => r.no === no) ?? null;
  const one = layout.parts.length === 1 ? layout.parts[0]! : null;
  const number = (id: string, fallback: string) => {
    const info = partInfo(id);
    return info ? partNumber(info) : fallback;
  };
  const zoomed = zoom == null ? null : resultOf(zoom);

  return (
    <FitScreen fit={fit}>
      <DailyCheckNotice small />
      <Group justify="space-between" wrap="nowrap">
        <Group gap="md" wrap="nowrap" style={{ minWidth: 0 }}>
          <IconLayoutRows size={30} style={{ flexShrink: 0 }} />
          <Title order={2} style={{ whiteSpace: "nowrap" }}>
            {layoutName(layout, lang)}
          </Title>
          {one && (
            <Text size="xl" ff="monospace" fw={700} style={{ whiteSpace: "nowrap" }}>
              {number(one.id, one.part_number)}
            </Text>
          )}
          <Text size="lg" c="dimmed" truncate>
            {one ? localText(one.name, lang) : t("layout.partsN", { n: layout.parts.length })}
          </Text>
          {off.length > 0 && (
            <Badge size="lg" variant="outline" color="gray" style={{ flexShrink: 0 }}>
              {t("layout.offList", { list: off.map((p) => positionLabel(p, p.no)).join(" · ") })}
            </Badge>
          )}
        </Group>
        <Group gap="xs" wrap="nowrap">
          <MySqlBadge prod={prod} />
          {unlocked && (
            <Button component={Link} to={`/engineering/layouts?id=${layout.id}`} variant="default" leftSection={<IconPencil size={18} />}>
              {t("layout.edit")}
            </Button>
          )}
          <Button component={Link} to="/parts" variant="default" leftSection={<IconListDetails size={18} />}>
            {t("prod.changePart")}
          </Button>
        </Group>
      </Group>

      {notice && (
        <Alert color={notice.color} icon={<IconAlertTriangle size={18} />} withCloseButton onClose={() => setNotice(null)}>
          {notice.text}
        </Alert>
      )}

      <Card data-keep-clear withBorder padding="xs" style={fit ? { ...fillStyle(), overflow: "visible" } : undefined}>
        <Group justify="space-between" mb={6} style={{ flex: "none" }}>
          <SegmentedControl
            size="md"
            value={view}
            onChange={(v) => setView(v as "result" | "live")}
            data={[
              { value: "result", label: t("prod.viewResult") },
              { value: "live", label: t("prod.viewLive") },
            ]}
          />
          {last && (
            <Text size="md" c="dimmed">
              {last.ts.replace("T", " ")} · {t("prod.duration", { ms: Math.round(last.duration_ms) })}
            </Text>
          )}
        </Group>
        {prod.timer && <PartTimerBar timer={prod.timer} at={dataUpdatedAt} />}
        <Box pos="relative" style={fit ? { flex: 1, minHeight: 0, overflowY: "auto" } : undefined}>
          <Box
            style={{
              display: "grid",
              gridTemplateColumns: `repeat(${layout.columns}, minmax(0, 1fr))`,
              gridAutoRows: fit ? "minmax(104px, 1fr)" : "auto",
              gap: 8,
              height: fit ? "100%" : undefined,
            }}
          >
            {shown.map((p) => (
              <PositionCard
                key={p.no}
                p={p}
                number={one ? null : number(p.part, layout.parts.find((x) => x.id === p.part)?.part_number ?? p.part)}
                result={resultOf(p.no)}
                press={last?.press ?? null}
                live={view === "live"}
                fps={shown.length > 6 ? 2 : 4}
                fit={fit}
                wrapped={layout.columns > 1}
                lang={lang}
                onZoom={() => setZoom(p.no)}
              />
            ))}
          </Box>
          {busy && (
            <Center pos="absolute" inset={0} bg="rgba(0,0,0,0.35)" style={{ borderRadius: 8 }}>
              <Stack align="center" gap={4}>
                <Loader size="xl" color="white" />
                <Text c="white" fw={700} size="xl">
                  {t("prod.busy")}
                </Text>
              </Stack>
            </Center>
          )}
        </Box>
      </Card>

      <Grid gutter="sm" data-keep-clear>
        <Grid.Col span={{ base: 12, md: 5, lg: one ? 4 : 3 }}>
          <Stack gap="sm">
            <LayoutVerdict last={last} />
            <Button
              size="xl"
              h={64}
              fz={28}
              leftSection={<IconPlayerPlay size={30} />}
              loading={busy || inspect.isPending}
              onClick={() => inspect.mutate()}
            >
              {t("prod.inspect")}
            </Button>
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 7, lg: one ? 4 : 5 }}>
          {one ? <CounterCard part={one} counters={one.counters} ask /> : <PartCounts layout={layout} number={number} />}
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Stack gap="sm">
            {one && <Rate partId={one.id} />}
            {/* with several parts every part has its own PPMS (in the table) */}
            <OperatorInputs prod={prod} noPpms={!one} />
          </Stack>
        </Grid.Col>
      </Grid>

      <PromptModal
        prompt={prompt?.prompt ?? null}
        title={
          prompt
            ? [
                prompt.position != null && positionLabel(layout.positions.find((p) => p.no === prompt.position) ?? {}, prompt.position),
                number(prompt.recipe_id, prompt.part_number),
              ]
                .filter(Boolean)
                .join(" · ")
            : undefined
        }
        lang={lang}
        onClose={confirmPrompt}
      />

      <Modal
        opened={zoom != null && !!zoomed?.result && !!last}
        onClose={() => setZoom(null)}
        size="95%"
        title={
          zoomed && (
            <Group gap="sm">
              <StateBadge r={zoomed} />
              <Text fw={700} size="lg">
                {positionLabel(layout.positions.find((p) => p.no === zoomed.no) ?? {}, zoomed.no)} · {number(zoomed.part, zoomed.part)}
              </Text>
              <Text>{localText(zoomed.result?.message, lang)}</Text>
            </Group>
          )
        }
      >
        {zoomed?.result && last && (
          <Stack>
            <img src={positionImageUrl(zoomed.no, last.press)} alt="kekka" style={{ width: "100%", maxHeight: "60vh", objectFit: "contain" }} />
            <PitchStrip
              spec={layout.parts.find((x) => x.id === zoomed.part)?.pitch}
              m={(zoomed.result.measurements ?? {}) as PitchTable}
            />
          </Stack>
        )}
      </Modal>
    </FitScreen>
  );
}

function StateBadge({ r, before = false }: { r: PositionResult; before?: boolean }) {
  const { t } = useTranslation();
  const text = t(`layout.state.${r.state}`);
  return (
    <Badge size={before ? "md" : "xl"} variant={before ? "outline" : "filled"} color={STATE_COLOR[r.state]} style={{ flexShrink: 0 }}>
      {before ? t("layout.before", { state: text }) : text}
    </Badge>
  );
}

function PositionCard({
  p,
  number,
  result,
  press,
  live,
  fps,
  fit,
  wrapped,
  lang,
  onZoom,
}: {
  p: Position;
  number: string | null;
  result: PositionResult | null;
  press: string | null;
  live: boolean;
  fps: number;
  fit: boolean;
  wrapped: boolean; // positions side by side: the values get their own line, so the NG reason stays readable
  lang: Lang;
  onZoom: () => void;
}) {
  const { t } = useTranslation();
  const r = result?.result;
  const m = (r?.measurements ?? {}) as PitchTable;
  const values = !live && !!m.values?.length && (
    <Group
      gap={8}
      wrap={wrapped ? "wrap" : "nowrap"}
      ml={wrapped ? undefined : "auto"}
      mb={wrapped ? 4 : undefined}
      style={wrapped ? { flex: "none", rowGap: 2 } : { overflow: "hidden" }}
    >
      {m.values.map((v, i) => (
        <Text
          key={i}
          ff="monospace"
          fz={18}
          fw={800}
          px={m.results?.[i] === false ? 4 : 0}
          c={m.results?.[i] === false ? "white" : "green"}
          bg={m.results?.[i] === false ? "var(--mantine-color-red-filled)" : undefined}
        >
          {v == null ? "—" : v.toFixed(1)}
        </Text>
      ))}
    </Group>
  );
  return (
    <Card
      withBorder
      padding={6}
      style={{
        borderWidth: 3,
        borderColor: !live && result ? `var(--mantine-color-${STATE_COLOR[result.state]}-filled)` : undefined,
        minHeight: 0,
        display: "flex",
        flexDirection: "column",
      }}
    >
      <Group gap="sm" wrap="nowrap" mb={4} style={{ flex: "none", minHeight: 30 }}>
        <Text fw={900} fz={22} lh={1} style={{ whiteSpace: "nowrap" }}>
          {positionLabel(p, p.no)}
        </Text>
        {number && (
          <Text fw={700} ff="monospace" truncate style={{ flexShrink: 1 }}>
            {number}
          </Text>
        )}
        {result && <StateBadge r={result} before={live} />}
        {live && p.present != null && (
          <Badge size="lg" variant="light" color={p.present ? "green" : "gray"} style={{ flexShrink: 0 }}>
            {t(p.present ? "layout.present" : "layout.absent")}
          </Badge>
        )}
        {!live && result && result.state !== "OK" && (
          <Text fw={700} truncate c={result.state === "EMPTY" ? "dimmed" : STATE_COLOR[result.state]}>
            {result.state === "EMPTY"
              ? t(result.by === "sensor" ? "layout.emptySensor" : "layout.emptyVision")
              : (localText(r?.message, lang) ?? r?.reason ?? "")}
          </Text>
        )}
        {!wrapped && values}
      </Group>
      {wrapped && values}
      <Box
        bg="dark.8"
        style={{ position: "relative", flex: 1, minHeight: fit ? 40 : 120, borderRadius: 6, overflow: "hidden" }}
      >
        {live ? (
          <PositionLive p={p} fps={fps} />
        ) : r && press ? (
          <img
            src={positionImageUrl(p.no, press)}
            alt={positionLabel(p, p.no)}
            title={t("layout.zoom")}
            onClick={onZoom}
            style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain", cursor: "zoom-in" }}
          />
        ) : (
          <Center pos="absolute" inset={0}>
            <Text c="dimmed" size="lg">
              {result?.state === "EMPTY" ? t("layout.state.EMPTY") : t("prod.noResult")}
            </Text>
          </Center>
        )}
      </Box>
    </Card>
  );
}

function PositionLive({ p, fps }: { p: Position; fps: number }) {
  const { t } = useTranslation();
  const { src, error } = useLiveJpeg(p.part, null, 1280, fps, p.no);
  if (src && !error)
    return (
      <img
        src={src}
        alt={positionLabel(p, p.no)}
        style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain" }}
      />
    );
  return (
    <Center pos="absolute" inset={0} px="sm">
      {error ? (
        <Text size="sm" c="yellow" ta="center" lineClamp={3}>
          {t("layout.noLive")}: {error}
        </Text>
      ) : (
        <Loader color="gray" size="sm" />
      )}
    </Center>
  );
}

/** The verdict of the press (NG when one position is NG), and how many of each. */
function LayoutVerdict({ last }: { last: ProductionLayout["last"] }) {
  const { t } = useTranslation();
  const n = (s: string) => last?.positions.filter((p) => p.state === s).length ?? 0;
  const list = ["OK", "NG", "RECHECK", "EMPTY"].filter((s) => n(s) > 0).map((s) => `${t(`layout.state.${s}`)} ${n(s)}`);
  return (
    <Card
      padding="md"
      bg={last ? `var(--mantine-color-${STATE_COLOR[last.status]}-filled)` : undefined}
      withBorder={!last}
      style={{ textAlign: "center" }}
    >
      <Text fz={64} fw={900} lh={1} c={last ? "white" : "dimmed"}>
        {last ? t(`layout.state.${last.status}`) : "—"}
      </Text>
      <Text fz="xl" fw={700} c={last ? "white" : "dimmed"} mt={4} mih={30}>
        {last ? list.join(" · ") : t("prod.waiting")}
      </Text>
    </Card>
  );
}

function Rate({ partId }: { partId: string }) {
  const { data } = useProductionSummary();
  useRefreshOnResult();
  return <PartRateLine rate={data?.parts.find((p) => p.recipe_id === partId)} />;
}

/** Several parts: one line each with its count and PPMS; the pencil opens the correction of that count. */
function PartCounts({ layout, number }: { layout: ProductionLayout; number: (id: string, fallback: string) => string }) {
  const { t } = useTranslation();
  const [edit, setEdit] = useState<string | null>(null);
  const row = layout.parts.find((p) => p.id === edit) ?? null;
  return (
    <Card withBorder padding="xs">
      <Box style={{ maxHeight: 230, overflowY: "auto" }}>
        <Table verticalSpacing={3} stickyHeader>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t("layout.part")}</Table.Th>
              <Table.Th ta="right" c="green">
                OK
              </Table.Th>
              <Table.Th ta="right" c="red">
                NG
              </Table.Th>
              <Table.Th ta="right">{t("prod.today")}</Table.Th>
              <Table.Th>PPMS</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {layout.parts.map((p) => (
              <Table.Tr key={p.id}>
                <Table.Td ff="monospace" fw={700}>
                  {number(p.id, p.part_number)}
                  {(p.counters.lot.recheck ?? 0) > 0 && (
                    <Badge ml={6} color="orange" variant="filled" title={t("prod.recheckHelp")}>
                      RECHECK {p.counters.lot.recheck}
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td ta="right" fz={26} fw={900} lh={1} ff="monospace">
                  {p.counters.lot.ok}
                </Table.Td>
                <Table.Td ta="right" fz={26} fw={900} lh={1} ff="monospace">
                  {p.counters.lot.ng}
                </Table.Td>
                <Table.Td ta="right" c="dimmed" fz="sm" style={{ whiteSpace: "nowrap" }}>
                  {p.counters.today.ok} / {p.counters.today.ng}
                </Table.Td>
                <Table.Td>
                  <PartPpms part={p} />
                </Table.Td>
                <Table.Td ta="right">
                  <Button size="compact-sm" variant="default" onClick={() => setEdit(p.id)}>
                    {t("layout.correct")}
                  </Button>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Box>
      <Modal opened={row != null} onClose={() => setEdit(null)} title={row && number(row.id, row.part_number)} centered>
        {row && (
          <SimpleGrid cols={1}>
            <CounterCard part={row} counters={row.counters} ask />
          </SimpleGrid>
        )}
      </Modal>
    </Card>
  );
}

function PartPpms({ part }: { part: LayoutPartRow }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const saved = part.ppms ?? "";
  const [text, setText] = useState(saved);
  useEffect(() => setText(saved), [saved]);
  const save = useMutation({
    mutationFn: () => api.setPartPpms(part.id, text.trim() || null),
    onSuccess: (data) => qc.setQueryData(["production"], data),
  });
  const commit = () => text.trim() !== saved && save.mutate();
  return (
    <TextInput
      size="xs"
      w={130}
      aria-label={t("prod.ppms")}
      placeholder={t("layout.ppmsOptional")}
      value={text}
      error={save.error?.message}
      onChange={(e) => setText(e.currentTarget.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && commit()}
    />
  );
}
