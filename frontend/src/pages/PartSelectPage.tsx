// 品番選択: the parts this station inspects, grouped by customer / vehicle. Selecting one opens the inspection screen.
// A part file with an LH and an RH variant is shown as one pair, LH on the left and RH on the right, each side in
// its own colour; a part can show a picture (part file `thumbnail:` or one uploaded on 品番・レシピ管理).
// The part selected now is named in a green bar at the top (button: show it) and its card is filled green with a
// thick border and a 選択中 ribbon; the page scrolls to it when it opens. The inspection layouts of the 検査ビルダー
// (several parts with one press) come first.
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Grid,
  Group,
  Image,
  Loader,
  SimpleGrid,
  Stack,
  Text,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import { IconAlertTriangle, IconCheck, IconLayoutRows, IconPlayerPlay, IconScan } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { localText, type Lang, uiLang } from "@/i18n";
import { Link, useNavigate } from "react-router-dom";
import { api, type LayoutRow, partPictureUrl, type PartStatus, type RecipeInfo } from "@/api/client";
import { useProduction } from "@/hooks/useProduction";
import { layoutKey, layoutName, positionLabel, useLayouts } from "@/layouts";
import { SIDE_COLOR, type Side, sideOf, variantOf } from "@/parts";
import { partNumber, usePartInfo } from "@/partLabel";
import { useNoParts } from "@/components/NoPartsBanner";
import { DailyCheckNotice } from "@/components/DailyCheckNotice";

type Row = { kind: "single"; part: RecipeInfo } | { kind: "pair"; lh: RecipeInfo; rh: RecipeInfo };

function groupParts(parts: RecipeInfo[]) {
  const groups = new Map<string, RecipeInfo[]>();
  for (const p of parts) {
    const key = [p.customer, p.vehicle_code].filter(Boolean).join(" / ") || "—";
    groups.set(key, [...(groups.get(key) ?? []), p]);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

const sideOfPart = (p: RecipeInfo) => (p.side as Side | null | undefined) ?? sideOf(variantOf(p.id));

/** LH + RH variants of the same part file become one pair (in the position of the first of the two). */
function rows(items: RecipeInfo[]): Row[] {
  const out: Row[] = [];
  const done = new Set<string>();
  const file = (p: RecipeInfo) => p.id.split("/")[0];
  for (const p of items) {
    if (done.has(p.id)) continue;
    const side = sideOfPart(p);
    const want = side === "LH" ? "RH" : "LH";
    const other = side
      ? items.find((q) => q !== p && !done.has(q.id) && file(q) === file(p) && sideOfPart(q) === want)
      : undefined;
    if (side && other) {
      done.add(p.id).add(other.id);
      out.push(side === "LH" ? { kind: "pair", lh: p, rh: other } : { kind: "pair", lh: other, rh: p });
    } else {
      done.add(p.id);
      out.push({ kind: "single", part: p });
    }
  }
  return out;
}

export function PartSelectPage() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const parts = useQuery({
    queryKey: ["production-parts"],
    queryFn: api.productionParts,
    select: (list) => list.filter((p) => p.kind !== "daily_check" && p.status !== "draft"), // 日常点検: own page; draft: not yet
  });
  const { data: prod } = useProduction();
  const noPartsOnPc = useNoParts(); // the banner above says it: import a part package
  // AI models of each part (file, task, class ids): a part that cannot be inspected shows a warning
  const status = useQuery({ queryKey: ["part-status"], queryFn: api.partStatus, staleTime: 60_000 });
  const statusOf = new Map((status.data ?? []).map((s) => [s.recipe_id, s]));
  const select = useMutation({
    mutationFn: (id: string) => api.selectPart(id),
    onSuccess: (data) => {
      qc.setQueryData(["production"], data);
      navigate("/inspection");
    },
  });
  const lang = uiLang(i18n.language);
  const layouts = useLayouts().data?.layouts ?? [];
  const activeId = prod?.selected ?? null;
  const activePart = (parts.data ?? []).find((p) => p.id === activeId);
  const activeLayout = layouts.find((r) => layoutKey(r.layout.id) === activeId);
  const active = activePart
    ? { number: partNumber(activePart), name: localText(activePart.name, lang) }
    : activeLayout && {
        number: layoutName(activeLayout.layout, lang),
        name: t("layout.positionsN", { n: activeLayout.layout.positions.filter((p) => p.enabled).length }),
      };
  // scroll to the selected part once, when the list is there
  const scrolled = useRef(false);
  const showActive = (smooth = true) =>
    document
      .querySelector('[data-active-part="true"]')
      ?.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "auto" });
  useEffect(() => {
    if (scrolled.current || !active) return;
    scrolled.current = true;
    window.setTimeout(() => showActive(false), 50);
  }, [active?.number]);
  const card = (p: RecipeInfo) => (
    <PartCard
      key={p.id}
      p={p}
      status={statusOf.get(p.id)}
      lang={lang}
      active={p.id === activeId}
      disabled={!p.valid || select.isPending || prod?.state === "busy"}
      pending={select.isPending && select.variables === p.id}
      onSelect={() => select.mutate(p.id)}
    />
  );

  return (
    <Stack>
      <Title order={2}>{t("prod.selectTitle")}</Title>
      <Text c="dimmed">{t("prod.selectHelp")}</Text>
      <DailyCheckNotice />
      {active && (
        <Card padding="sm" radius="md" bg="var(--mantine-color-green-filled)" c="white">
          <Group justify="space-between" wrap="nowrap">
            <Group gap="md" wrap="nowrap" style={{ minWidth: 0 }}>
              <IconCheck size={28} style={{ flexShrink: 0 }} />
              <Text fw={700} size="lg" style={{ flexShrink: 0 }}>
                {t("prod.currentPart")}
              </Text>
              <Text fw={800} size="xl" ff="monospace">
                {active.number}
              </Text>
              <Text size="lg" truncate>
                {active.name}
              </Text>
            </Group>
            <Group gap="xs" wrap="nowrap">
              <Button variant="white" color="green" leftSection={<IconScan size={18} />} onClick={() => showActive()}>
                {t("prod.showCurrent")}
              </Button>
              <Button
                component={Link}
                to="/inspection"
                variant="white"
                color="green"
                leftSection={<IconPlayerPlay size={18} />}
              >
                {t("prod.backToInspection")}
              </Button>
            </Group>
          </Group>
        </Card>
      )}
      {select.error && (
        <Alert color="red" icon={<IconAlertTriangle size={18} />}>
          {select.error.message}
        </Alert>
      )}
      {parts.isLoading && <Loader />}
      {parts.data?.length === 0 && !noPartsOnPc && <Alert color="yellow">{t("prod.noParts")}</Alert>}
      {layouts.length > 0 && (
        <Stack gap="xs">
          <Text fw={700} size="lg">
            {t("layout.many")}
          </Text>
          <Grid>
            {layouts.map((r) => (
              <Grid.Col key={r.layout.id} span={{ base: 12, sm: 6, lg: 4 }}>
                <LayoutCard
                  row={r}
                  lang={lang}
                  active={layoutKey(r.layout.id) === activeId}
                  disabled={!r.usable || select.isPending || prod?.state === "busy"}
                  pending={select.isPending && select.variables === layoutKey(r.layout.id)}
                  onSelect={() => select.mutate(layoutKey(r.layout.id))}
                />
              </Grid.Col>
            ))}
          </Grid>
        </Stack>
      )}
      {groupParts(parts.data ?? []).map(([group, items]) => (
        <Stack key={group} gap="xs">
          <Text fw={700} size="lg">
            {group}
          </Text>
          <Grid>
            {rows(items).map((r) =>
              r.kind === "pair" ? (
                <Grid.Col key={r.lh.id} span={{ base: 12, lg: 8, xl: 6 }}>
                  <Card withBorder padding={6} bg="var(--mantine-color-default-hover)" h="100%">
                    <SimpleGrid cols={2} spacing={6} h="100%">
                      {card(r.lh)}
                      {card(r.rh)}
                    </SimpleGrid>
                  </Card>
                </Grid.Col>
              ) : (
                <Grid.Col key={r.part.id} span={{ base: 12, sm: 6, lg: 4, xl: 3 }}>
                  {card(r.part)}
                </Grid.Col>
              ),
            )}
          </Grid>
        </Stack>
      ))}
    </Stack>
  );
}

const PICTURE = 112;

/** An inspection layout: its name and which part lies at which position. */
function LayoutCard({
  row,
  lang,
  active,
  disabled,
  pending,
  onSelect,
}: {
  row: LayoutRow;
  lang: Lang;
  active: boolean;
  disabled: boolean;
  pending: boolean;
  onSelect: () => void;
}) {
  const { t } = useTranslation();
  const info = usePartInfo();
  const { layout } = row;
  return (
    <UnstyledButton disabled={disabled} onClick={onSelect} h="100%" w="100%" data-active-part={active || undefined}>
      <Card
        withBorder
        padding="md"
        h="100%"
        bg={active ? "var(--mantine-color-green-light)" : undefined}
        style={{
          borderColor: active ? "var(--mantine-color-green-filled)" : undefined,
          borderWidth: active ? 4 : undefined,
          opacity: row.usable ? 1 : 0.6,
        }}
      >
        <Group gap="sm" wrap="nowrap" mb="xs">
          <IconLayoutRows size={26} style={{ flexShrink: 0 }} />
          <Text fw={800} size="xl" lineClamp={2}>
            {layoutName(layout, lang)}
          </Text>
          {active && (
            <Badge color="green" size="lg" ml="auto" style={{ flexShrink: 0 }}>
              {t("layout.inUse")}
            </Badge>
          )}
        </Group>
        <Group gap={6}>
          {layout.positions.map((p, i) =>
            p.enabled ? (
              <Badge key={i} size="lg" variant="light" color="gray" tt="none">
                {positionLabel(p, i + 1)} · {info(p.part) ? partNumber(info(p.part)!) : p.part}
              </Badge>
            ) : null,
          )}
        </Group>
        {!row.usable && (
          <Text size="sm" c="red" mt="xs">
            {t("layout.unusable")}
          </Text>
        )}
        {pending && <Loader size="sm" mt="xs" />}
      </Card>
    </UnstyledButton>
  );
}

interface CardProps {
  p: RecipeInfo;
  status?: PartStatus;
  lang: Lang;
  active: boolean;
  disabled: boolean;
  pending: boolean;
  onSelect: () => void;
}

function PartCard({ p, status, lang, active, disabled, pending, onSelect }: CardProps) {
  const { t } = useTranslation();
  const variant = variantOf(p.id);
  const side = sideOfPart(p);
  const sideColor = side ? `var(--mantine-color-${SIDE_COLOR[side]}-filled)` : undefined;
  return (
    <UnstyledButton disabled={disabled} onClick={onSelect} h="100%" w="100%" data-active-part={active || undefined}>
      <Card
        withBorder
        padding="md"
        pt={active ? 0 : "md"}
        h="100%"
        bg={active ? "var(--mantine-color-green-light)" : undefined}
        style={{
          borderColor: active ? "var(--mantine-color-green-filled)" : undefined,
          borderWidth: active ? 4 : undefined,
          borderLeft: sideColor ? `8px solid ${sideColor}` : undefined,
          boxShadow: active ? "0 0 0 4px var(--mantine-color-green-light), 0 0 18px var(--mantine-color-green-filled)" : undefined,
          opacity: p.valid ? 1 : 0.6,
          minHeight: PICTURE + 34,
        }}
      >
        {active && (
          <Group
            gap={6}
            justify="center"
            mx="calc(var(--mantine-spacing-md) * -1)"
            mb="sm"
            py={4}
            bg="var(--mantine-color-green-filled)"
            c="white"
          >
            <IconCheck size={18} />
            <Text fw={800} size="md">
              {t("prod.currentRibbon")}
            </Text>
          </Group>
        )}
        <Group justify="space-between" align="flex-start" wrap="nowrap" gap="sm">
          <Stack gap={4} style={{ minWidth: 0 }}>
            <Text fw={800} size="xl" ff="monospace" style={{ wordBreak: "break-all" }}>
              {partNumber(p)}
            </Text>
            <Text size="md" lineClamp={2}>
              {localText(p.name, lang)}
            </Text>
            <Group gap={6} mt={4}>
              {side && (
                <Badge size="xl" color={SIDE_COLOR[side]} variant="filled">
                  {t(`parts.side.${side}`)}
                </Badge>
              )}
              {variant && sideOf(variant) !== side && (
                <Badge size="xl" variant="light" color="gray">
                  {variant}
                </Badge>
              )}
              {status?.camera_problem && (
                <Tooltip
                  multiline
                  maw={420}
                  label={t(`camSet.problem.${status.camera_problem.code}`, { cams: status.camera_problem.cameras.join(", ") })}
                >
                  <Badge color="red" leftSection={<IconAlertTriangle size={12} />}>
                    {t("prod.camerasNotReady")}
                  </Badge>
                </Tooltip>
              )}
              {status && status.valid && !status.ready && (
                <Tooltip
                  multiline
                  maw={420}
                  label={status.models
                    .filter((m) => m.status !== "ok")
                    .map((m) => `${m.name}: ${m.problem ?? m.status}`)
                    .concat(status.class_problems ? [t("models.classProblems", { n: status.class_problems })] : [])
                    .join(" / ")}
                >
                  <Badge color="orange" leftSection={<IconAlertTriangle size={12} />}>
                    {t("prod.modelNotReady")}
                  </Badge>
                </Tooltip>
              )}
            </Group>
          </Stack>
          {p.thumbnail && (
            <Box
              w={PICTURE}
              h={PICTURE}
              bg="dark.6"
              style={{
                flexShrink: 0,
                borderRadius: 6,
                overflow: "hidden",
                border: "1px solid var(--mantine-color-default-border)",
              }}
            >
              <Image src={partPictureUrl(p.id, p.thumbnail)} alt={p.part_number} w={PICTURE} h={PICTURE} fit="contain" />
            </Box>
          )}
        </Group>
        {!p.valid && (
          <Text size="xs" c="red" mt="xs" lineClamp={2}>
            {t("prod.invalid")}: {p.error}
          </Text>
        )}
        {pending && <Loader size="sm" mt="xs" />}
      </Card>
    </UnstyledButton>
  );
}
