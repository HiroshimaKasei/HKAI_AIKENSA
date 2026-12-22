// 検査結果: the inspections stored on this PC (local SQLite), newest first. Filter by day range, part,
// verdict and text (part number / inspector / PPMS), page back, open one result (images, pitch values,
// models, step errors) and download the filtered list as CSV.
import { type ReactNode, useMemo, useState } from "react";
import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { PartSelect } from "@/components/PartSelect";
import { localText } from "@/i18n";
import {
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Card,
  Code,
  Group,
  Image,
  Loader,
  Modal,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconDownload, IconSearch } from "@tabler/icons-react";

import { api, resultImageUrl, resultsCsvUrl, type ResultQuery, type ResultRow } from "@/api/client";
import { FitScreen, fillStyle, useFitScreen } from "@/components/FitScreen";
import { partLabel, partOptions, uiLang } from "@/partLabel";

const PAGE = 100;
const STATUS_COLOR: Record<string, string> = {
  OK: "green",
  NG: "red",
  RECHECK: "yellow",
};

const isoDay = (d: Date) => {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
};

interface Pitch {
  labels?: string[];
  values?: (number | null)[];
  results?: boolean[];
  spec?: (number | null)[];
  tol?: number[];
  tol_minus?: number[];
}

export function ResultsPage() {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const today = isoDay(new Date());
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [part, setPart] = useState<string | null>(null);
  const [status, setStatus] = useState("all");
  const [text, setText] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  // 1920 x 1080: header, filters and the table header stay; only the rows scroll (in the space that is left)
  const fit = useFitScreen();

  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const reasons = useQuery({
    queryKey: ["reasons"],
    queryFn: api.reasons,
    staleTime: 600_000,
  });
  const byId = useMemo(() => new Map((parts.data ?? []).map((p) => [p.id, p])), [parts.data]);

  const filter: ResultQuery = {
    day_from: from || undefined,
    day_to: to || undefined,
    recipe_id: part ?? undefined,
    status: status === "all" ? undefined : status,
    q: text.trim() || undefined,
  };
  const list = useInfiniteQuery({
    queryKey: ["results", filter],
    queryFn: ({ pageParam }) =>
      api.results({
        ...filter,
        limit: PAGE,
        before_id: pageParam ?? undefined,
      }),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => (last.length < PAGE ? null : (last.at(-1)?.id ?? null)),
    refetchInterval: 10_000,
  });
  const rows = list.data?.pages.flat() ?? [];
  const nOk = rows.filter((r) => r.status === "OK").length;
  const nNg = rows.length - nOk;

  const reasonText = (code: string | null | undefined) =>
    code ? (localText(reasons.data?.[code], lang) ?? code) : "";
  const partText = (r: ResultRow) => {
    const p = byId.get(r.recipe_id);
    return p ? partLabel(p, uiLang(i18n.language)) : r.part_number;
  };
  const setDays = (a: string, b: string) => {
    setFrom(a);
    setTo(b);
  };
  const shift = (days: number) => {
    const d = new Date();
    d.setDate(d.getDate() - days);
    return isoDay(d);
  };

  return (
    <FitScreen fit={fit} minHeight={560}>
      <Group gap="md" align="baseline" wrap="wrap">
        <Title order={2}>{t("results.title")}</Title>
        <Text c="dimmed" size="sm">
          {t("results.help")}
        </Text>
      </Group>

      <Card withBorder>
        <Stack gap="sm">
          <Group align="end" wrap="wrap">
            <TextInput
              type="date"
              label={t("results.from")}
              value={from}
              onChange={(e) => setFrom(e.currentTarget.value)}
              w={160}
            />
            <TextInput
              type="date"
              label={t("results.to")}
              value={to}
              onChange={(e) => setTo(e.currentTarget.value)}
              w={160}
            />
            <Group gap={4}>
              <Button size="xs" variant="light" onClick={() => setDays(today, today)}>
                {t("results.today")}
              </Button>
              <Button size="xs" variant="light" onClick={() => setDays(shift(1), shift(1))}>
                {t("results.yesterday")}
              </Button>
              <Button size="xs" variant="light" onClick={() => setDays(shift(6), today)}>
                {t("results.week")}
              </Button>
              <Button size="xs" variant="light" onClick={() => setDays("", "")}>
                {t("results.all")}
              </Button>
            </Group>
          </Group>
          <Group align="end" wrap="wrap">
            <PartSelect
              label={t("results.part")}
              placeholder={t("results.allParts")}
              data={partOptions((parts.data ?? []).filter((p) => p.valid))}
              value={part}
              onChange={setPart}
              clearable
              w={420}
            />
            <SegmentedControl
              value={status}
              onChange={setStatus}
              data={[
                { value: "all", label: t("results.all") },
                { value: "OK", label: "OK" },
                { value: "NG", label: "NG" },
                { value: "RECHECK", label: t("results.recheck") },
              ]}
            />
            <TextInput
              label={t("results.search")}
              placeholder={t("results.searchHint")}
              leftSection={<IconSearch size={16} />}
              value={text}
              onChange={(e) => setText(e.currentTarget.value)}
              maxLength={64}
              w={260}
            />
            <Button
              component="a"
              href={resultsCsvUrl(filter, lang)}
              download
              variant="light"
              leftSection={<IconDownload size={16} />}
            >
              {t("results.csv")}
            </Button>
          </Group>
        </Stack>
      </Card>

      <Card withBorder style={fit ? fillStyle(240) : undefined}>
        <Group justify="space-between" mb="xs">
          <Text size="sm">
            {t("results.shown", { n: rows.length })}
            {list.hasNextPage ? "+" : ""} · OK {nOk} · NG {nNg}
          </Text>
          {list.isFetching && <Loader size="xs" />}
        </Group>
        {list.isError ? (
          <Alert color="red">{String(list.error)}</Alert>
        ) : rows.length === 0 && !list.isLoading ? (
          <Text c="dimmed">{t("results.none")}</Text>
        ) : (
          <TableScroll fit={fit}>
            <Table striped highlightOnHover verticalSpacing={4} stickyHeader={fit} miw={900}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("results.time")}</Table.Th>
                  <Table.Th>{t("results.part")}</Table.Th>
                  <Table.Th>{t("results.verdict")}</Table.Th>
                  <Table.Th>{t("results.reason")}</Table.Th>
                  <Table.Th>{t("results.inspector")}</Table.Th>
                  <Table.Th>PPMS</Table.Th>
                  <Table.Th>{t("results.pitch")}</Table.Th>
                  <Table.Th ta="right">{t("results.cycle")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {rows.map((r) => (
                  <Table.Tr key={r.id} onClick={() => setOpen(r.id)} style={{ cursor: "pointer" }}>
                    <Table.Td style={{ whiteSpace: "nowrap" }}>{r.ts.slice(0, 19).replace("T", " ")}</Table.Td>
                    <Table.Td>
                      {partText(r)}
                      {r.position != null && (
                        <Badge ml={6} variant="light" color="gray" title={t("results.position")}>
                          P{r.position}
                        </Badge>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Badge color={STATUS_COLOR[r.status]}>{r.status}</Badge>
                    </Table.Td>
                    <Table.Td>{reasonText(r.reason)}</Table.Td>
                    <Table.Td>{r.inspector_id ?? ""}</Table.Td>
                    <Table.Td>{r.ppms ?? ""}</Table.Td>
                    <Table.Td>
                      <PitchInline m={(r.measurements ?? {}) as Pitch} />
                    </Table.Td>
                    <Table.Td ta="right">
                      {r.duration_ms == null ? "" : `${(r.duration_ms / 1000).toFixed(1)} s`}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            {list.hasNextPage && (
              <Group justify="center" my="sm">
                <Button variant="light" loading={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>
                  {t("results.more")}
                </Button>
              </Group>
            )}
          </TableScroll>
        )}
      </Card>

      <ResultModal id={open} onClose={() => setOpen(null)} reasonText={reasonText} partText={partText} />
    </FitScreen>
  );
}

/** The result rows: their own scroll box filling the card (`fit`), else a horizontal scroll container. */
function TableScroll({ fit, children }: { fit: boolean; children: ReactNode }) {
  if (!fit) return <Table.ScrollContainer minWidth={900}>{children}</Table.ScrollContainer>;
  return <Box style={{ flex: 1, minHeight: 0, overflow: "auto" }}>{children}</Box>;
}

/** Pitch values in one line; NG values red. */
function PitchInline({ m }: { m: Pitch }) {
  const v = m.values ?? [];
  if (v.length === 0) return null;
  return (
    <Text size="xs" ff="monospace" style={{ whiteSpace: "nowrap" }}>
      {v.map((x, i) => (
        <Text
          span
          key={i}
          c={m.results?.[i] === false ? "red" : undefined}
          fw={m.results?.[i] === false ? 700 : undefined}
        >
          {i > 0 ? " " : ""}
          {x == null ? "–" : x.toFixed(1)}
        </Text>
      ))}
    </Text>
  );
}

function ResultModal({
  id,
  onClose,
  reasonText,
  partText,
}: {
  id: number | null;
  onClose: () => void;
  reasonText: (code: string | null | undefined) => string;
  partText: (r: ResultRow) => string;
}) {
  const { t } = useTranslation();
  const q = useQuery({
    queryKey: ["result", id],
    queryFn: () => api.result(id as number),
    enabled: id != null,
    placeholderData: keepPreviousData, // no spinner while the modal closes
  });
  const r = q.data;
  const m = (r?.measurements ?? {}) as Pitch;
  const errors = (r?.trace ?? []).filter((s) => s && (s as { error?: unknown }).error);

  return (
    <Modal opened={id != null} onClose={onClose} size="90%" title={r ? `#${r.id} · ${partText(r)}` : ""}>
      {q.isLoading || !r ? (
        <Loader />
      ) : (
        <Stack>
          <Group gap="lg">
            <Badge size="lg" color={STATUS_COLOR[r.status]}>
              {r.status}
            </Badge>
            {r.reason && <Text fw={600}>{reasonText(r.reason)}</Text>}
            <Text size="sm">{r.ts.slice(0, 19).replace("T", " ")}</Text>
            <Text size="sm">
              {t("results.inspector")}: {r.inspector_id ?? "–"} · PPMS: {r.ppms ?? "–"}
            </Text>
            <Text size="sm">
              {t("results.input")}: {r.input_status} · {t("results.trigger")}: {r.trigger ?? "–"}
            </Text>
            {r.position != null && (
              <Text size="sm">
                {t("results.position")}: P{r.position} ({r.layout})
              </Text>
            )}
            {r.duration_ms != null && (
              <Text size="sm">
                {t("results.cycle")}: {(r.duration_ms / 1000).toFixed(2)} s
              </Text>
            )}
          </Group>

          {/* an image may have been deleted after the retention days (Settings → 画像の保存); the row stays */}
          {r.image_result && r.image_result_exists ? (
            <Image src={resultImageUrl(r.id, "kekka")} alt="kekka" radius="sm" fit="contain" mah="55vh" />
          ) : (
            <Text c="dimmed">{t(r.image_result ? "results.imageDeleted" : "results.noImage")}</Text>
          )}
          {r.image_raw &&
            (r.image_raw_exists ? (
              <Anchor href={resultImageUrl(r.id, "nama")} target="_blank" size="sm">
                {t("results.rawImage")}
              </Anchor>
            ) : (
              <Text size="sm" c="dimmed">
                {t("results.rawDeleted")}
              </Text>
            ))}

          {(m.values ?? []).length > 0 && (
            <Table.ScrollContainer minWidth={500}>
              <Table withTableBorder withColumnBorders ta="center">
                <Table.Tbody>
                  <Table.Tr>
                    <Table.Th>{t("results.label")}</Table.Th>
                    {(m.values ?? []).map((_, i) => (
                      <Table.Td key={i}>{m.labels?.[i] ?? i + 1}</Table.Td>
                    ))}
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Th>{t("results.spec")}</Table.Th>
                    {(m.values ?? []).map((_, i) => (
                      <Table.Td key={i}>{m.spec?.[i] ?? "–"}</Table.Td>
                    ))}
                  </Table.Tr>
                  <Table.Tr>
                    <Table.Th>{t("results.measured")}</Table.Th>
                    {(m.values ?? []).map((v, i) => (
                      <Table.Td key={i} c={m.results?.[i] === false ? "red" : "green"} fw={700}>
                        {v == null ? "–" : v.toFixed(2)}
                      </Table.Td>
                    ))}
                  </Table.Tr>
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          )}

          <SimpleGrid cols={{ base: 1, md: 2 }}>
            <Stack gap={4}>
              <Text fw={600} size="sm">
                {t("results.models")}
              </Text>
              {Object.entries(r.models ?? {}).length === 0 ? (
                <Text size="sm" c="dimmed">
                  –
                </Text>
              ) : (
                Object.entries(r.models ?? {}).map(([k, v]) => (
                  <Text size="xs" key={k} ff="monospace">
                    {k}: {v}
                  </Text>
                ))
              )}
            </Stack>
            <Stack gap={4}>
              <Text fw={600} size="sm">
                {t("results.stepErrors")}
              </Text>
              {errors.length === 0 ? (
                <Text size="sm" c="dimmed">
                  –
                </Text>
              ) : (
                errors.map((s, i) => (
                  <Code block key={i}>
                    {String((s as { id?: unknown }).id ?? "")}: {String((s as { error?: unknown }).error)}
                  </Code>
                ))
              )}
            </Stack>
          </SimpleGrid>
        </Stack>
      )}
    </Modal>
  );
}
