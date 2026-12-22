// Pieces of the 検査 screen shared by one part (InspectionPage) and an inspection layout (LayoutInspection).
import { Badge, Button, Card, Group, Modal, SimpleGrid, Stack, Table, Text } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Counters, type PitchSpec, type Production, type ProductionPart, type Prompt } from "@/api/client";
import { spanText } from "@/components/pitchSpan";
import { type Lang, localText } from "@/i18n";

export const VERDICT_COLOR: Record<string, string> = {
  OK: "green",
  NG: "red",
  RECHECK: "orange",
};

export interface PitchTable {
  labels?: string[];
  values?: (number | null)[];
  results?: boolean[];
  spec?: (number | null)[];
  tol?: number[];
  tol_minus?: number[];
}

/** Lot and day counts of one part, with the correction buttons. ``ask``: name the part in the request (a layout
 * can inspect several, each with its own count). */
export function CounterCard({
  part,
  counters: c,
  ask = false,
}: {
  part: ProductionPart | null | undefined;
  counters: Counters | null | undefined;
  ask?: boolean;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [confirmReset, setConfirmReset] = useState(false);
  const done = () => void qc.invalidateQueries({ queryKey: ["production"] });
  const adjust = useMutation({
    mutationFn: ({ ok, ng }: { ok: number; ng: number }) => api.adjustCounters(ok, ng, ask ? part?.id : undefined),
    onSuccess: done,
  });
  const reset = useMutation({
    mutationFn: () => api.resetLot(ask ? part?.id : undefined),
    onSuccess: () => (done(), setConfirmReset(false)),
  });
  const lot = c?.lot ?? { ok: 0, ng: 0 };
  const steps = [-10, -1, 1, 10];
  const row = (kind: "ok" | "ng") => (
    <Group gap={4} wrap="nowrap" justify="center">
      {steps.map((d) => (
        <Button
          key={d}
          size="compact-sm"
          variant="default"
          disabled={adjust.isPending || (d < 0 && lot[kind] === 0)}
          onClick={() => adjust.mutate(kind === "ok" ? { ok: d, ng: 0 } : { ok: 0, ng: d })}
        >
          {d > 0 ? `+${d}` : d}
        </Button>
      ))}
    </Group>
  );
  const every = [part?.bundle_every, part?.pack_every].filter(Boolean);
  return (
    <Card withBorder padding="sm">
      <Group justify="space-between" mb={4}>
        <Group gap={6}>
          <Text fw={700}>{t("prod.lot")}</Text>
          {(c?.lot.recheck ?? 0) > 0 && (
            <Badge color={VERDICT_COLOR.RECHECK} variant="filled" title={t("prod.recheckHelp")}>
              RECHECK {c?.lot.recheck}
            </Badge>
          )}
        </Group>
        <Text size="sm" c="dimmed">
          {t("prod.today")}: OK {c?.today.ok ?? 0} / NG {c?.today.ng ?? 0}
          {(c?.today.recheck ?? 0) > 0 && (
            <Text span inherit c={VERDICT_COLOR.RECHECK} fw={700}>
              {" "}
              / RECHECK {c?.today.recheck}
            </Text>
          )}
        </Text>
      </Group>
      <SimpleGrid cols={2} spacing="xs">
        {(["ok", "ng"] as const).map((k) => (
          <Stack key={k} gap={4} align="center">
            <Text fw={700} c={k === "ok" ? "green" : "red"}>
              {k.toUpperCase()}
            </Text>
            <Text fz={56} fw={900} lh={1} ff="monospace">
              {lot[k]}
            </Text>
            {row(k)}
          </Stack>
        ))}
      </SimpleGrid>
      <Group justify="space-between" mt="sm">
        <Text size="xs" c="dimmed">
          {every.length > 0 &&
            [
              part?.bundle_every && t("prod.bundleEvery", { n: part.bundle_every }),
              part?.pack_every && t("prod.packEvery", { n: part.pack_every }),
            ]
              .filter(Boolean)
              .join(" · ")}
        </Text>
        <Button size="compact-sm" color="hkRed" variant="light" onClick={() => setConfirmReset(true)}>
          {t("prod.resetLot")}
        </Button>
      </Group>
      {(adjust.error || reset.error) && (
        <Text c="red" size="sm" mt={4}>
          {(adjust.error ?? reset.error)?.message}
        </Text>
      )}
      <Modal opened={confirmReset} onClose={() => setConfirmReset(false)} title={t("prod.resetLot")} centered>
        <Text mb="md">{t("prod.resetConfirm")}</Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setConfirmReset(false)}>
            {t("prod.cancel")}
          </Button>
          <Button color="hkRed" loading={reset.isPending} onClick={() => reset.mutate()}>
            {t("prod.resetLot")}
          </Button>
        </Group>
      </Modal>
    </Card>
  );
}

/** The pitch table: the part's nominal values and displayed tolerance (from the part settings, always shown) and
 * the measured values of the last inspection (red cell = out of the judging tolerance). */
export function PitchStrip({ spec, m }: { spec: PitchSpec | null | undefined; m: PitchTable }) {
  const { t } = useTranslation();
  const values = m.values ?? [];
  const nominal = spec?.spec ?? m.spec ?? [];
  const tol = spec?.tol ?? m.tol ?? [];
  const tolMinus = spec?.tol_minus?.length ? spec.tol_minus : (m.tol_minus ?? tol);
  const labels = (values.length ? m.labels : spec?.labels) ?? spec?.labels ?? [];
  const n = Math.max(nominal.length, values.length);
  const fmt = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toFixed(1));
  if (n === 0) {
    return (
      <Card withBorder padding="xs">
        <Text c="dimmed" ta="center">
          {t("prod.noPitch")}
        </Text>
      </Card>
    );
  }
  const cols = [...Array(n).keys()];
  const head = (label: string) => (
    <Table.Td ta="left" c="dimmed" fz="sm" style={{ whiteSpace: "nowrap" }}>
      {label}
    </Table.Td>
  );
  return (
    <Card withBorder padding="xs">
      <Table.ScrollContainer minWidth={n * 76 + 120}>
        <Table withColumnBorders withRowBorders ta="center" verticalSpacing={2}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th ta="left" w={120}>
                {t("prod.pitch")}
              </Table.Th>
              {cols.map((i) => (
                <Table.Th key={i} ta="center">
                  {labels[i] ?? `P${i + 1}`}
                  <Text size="xs" c="dimmed" fw={400} style={{ whiteSpace: "nowrap" }}>
                    {spanText(t, spec?.spans?.[i])}
                  </Text>
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            <Table.Tr>
              {head(t("prod.spec"))}
              {cols.map((i) => (
                <Table.Td key={i} ff="monospace" fz="md" fw={600}>
                  {fmt(nominal[i])}
                </Table.Td>
              ))}
            </Table.Tr>
            <Table.Tr>
              {head(t("prod.tolerance"))}
              {cols.map((i) => (
                <Table.Td key={i} ff="monospace" fz="sm" c="dimmed">
                  {tol[i] === undefined
                    ? "—"
                    : tolMinus[i] !== undefined && Math.abs(tolMinus[i]! - tol[i]!) > 1e-9
                      ? `+${fmt(tol[i])} / −${fmt(tolMinus[i])}`
                      : `±${fmt(tol[i])}`}
                </Table.Td>
              ))}
            </Table.Tr>
            <Table.Tr>
              {head(t("prod.measured"))}
              {cols.map((i) => {
                const ok = values.length ? m.results?.[i] : undefined;
                return (
                  <Table.Td
                    key={i}
                    fz={22}
                    fw={800}
                    ff="monospace"
                    c={ok === undefined ? "dimmed" : ok ? "green" : "white"}
                    bg={ok === false ? "var(--mantine-color-red-filled)" : undefined}
                  >
                    {values.length ? fmt(values[i]) : "—"}
                  </Table.Td>
                );
              })}
            </Table.Tr>
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Card>
  );
}

export function MySqlBadge({ prod }: { prod: Production }) {
  const { t } = useTranslation();
  const m = prod.mysql;
  if (m.state === "disabled") return null;
  const color = m.state === "ok" && m.pending === 0 ? "green" : m.state === "ok" ? "yellow" : m.state === "offline" ? "orange" : "red";
  return (
    <Badge color={color} variant="light" size="lg" title={m.last_error ?? undefined}>
      MySQL {t(`prod.mysql.${m.state}`)}
      {m.pending > 0 ? ` · ${t("prod.mysqlPending", { n: m.pending })}` : ""}
    </Badge>
  );
}

/** The 拘束 / 梱包 window: stays until 確認. ``title``: which part it is about (a layout has several). */
export function PromptModal({
  prompt,
  title,
  lang,
  onClose,
}: {
  prompt: Prompt | null;
  title?: string;
  lang: Lang;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Modal opened={prompt !== null} onClose={onClose} centered size="lg" withCloseButton={false} closeOnClickOutside={false}>
      {prompt && (
        <Stack align="center" gap="lg" py="lg">
          <Badge size="xl" color={prompt.kind === "pack" ? "hkRed" : "hkBlue"}>
            {t(prompt.kind === "pack" ? "prod.packTitle" : "prod.bundleTitle")}
          </Badge>
          {title && (
            <Text fz={28} fw={700} ff="monospace">
              {title}
            </Text>
          )}
          <Text fz={36} fw={800} ta="center">
            {localText(prompt.text, lang) ??
              t(prompt.kind === "pack" ? "prod.packDefault" : "prod.bundleDefault", { n: prompt.every })}
          </Text>
          <Button size="xl" onClick={onClose} data-autofocus>
            {t("prod.promptOk")}
          </Button>
        </Stack>
      )}
    </Modal>
  );
}
