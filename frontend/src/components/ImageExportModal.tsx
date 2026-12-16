// 画像を書き出す: the pictures saved with the inspections of one part (raw nama, result kekka) as one .zip with
// results.csv. Opened from 検査 (the selected part) and データ収集 (the person picks the part). Default: OK and NG
// of today, raw pictures only. What matches is counted before the download.
import { Alert, Button, Checkbox, Group, Loader, Modal, SegmentedControl, Stack, Text, TextInput } from "@mantine/core";
import { IconAlertTriangle, IconDownload, IconInfoCircle } from "@tabler/icons-react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { PartSelect } from "@/components/PartSelect";
import { api, imageExport, type ImageExportContents, type ImageExportQuery } from "@/api/client";
import { partOptions, uiLang } from "@/partLabel";
import { variantOf } from "@/parts";

type Period = "today" | "week" | "all" | "range";

/** YYYY-MM-DD (local), ``back`` days ago. */
const day = (back = 0) => {
  const d = new Date();
  d.setDate(d.getDate() - back);
  return d.toLocaleDateString("sv");
};
const fileOf = (id: string) => id.split("/")[0];
const size = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${(b / 1e6).toFixed(b < 1e7 ? 1 : 0)} MB`);

interface Props {
  opened: boolean;
  onClose: () => void;
  /** Recipe id chosen when the window opens (検査: the selected part). */
  part?: string;
}

export function ImageExportModal({ opened, onClose, part: initial }: Props) {
  const { t, i18n } = useTranslation();
  const lang = uiLang(i18n.language);
  const [part, setPart] = useState<string | null>(initial ?? null);
  const [variants, setVariants] = useState(false);
  const [period, setPeriod] = useState<Period>("today");
  const [from, setFrom] = useState(() => day(6));
  const [to, setTo] = useState(() => day());
  const [want, setWant] = useState({ ok: true, ng: true, recheck: false, raw: true, result: false });
  const [started, setStarted] = useState("");
  useEffect(() => {
    if (opened && initial) setPart(initial);
    if (opened) setStarted("");
  }, [opened, initial]);

  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts, enabled: opened });
  const siblings = (parts.data ?? []).filter((p) => part && fileOf(p.id) === fileOf(part)).map((p) => p.id);
  const days: Record<Period, [string?, string?]> = {
    today: [day(), day()],
    week: [day(6), day()],
    all: [],
    range: [from || undefined, to || undefined],
  };
  const chosen = (want.ok || want.ng || want.recheck) && (want.raw || want.result);
  const query: ImageExportQuery = {
    ...want,
    recipe_id: part ?? "",
    variants: variants && siblings.length > 1,
    day_from: days[period][0],
    day_to: days[period][1],
  };
  const contents = useQuery({
    queryKey: ["image-export", query],
    queryFn: () => imageExport.contents(query),
    enabled: opened && !!part && chosen,
    staleTime: 0,
    placeholderData: keepPreviousData, // the window does not jump while the new choice is counted
  });
  const c = contents.isError || !part || !chosen ? undefined : contents.data;
  const counting = contents.isPlaceholderData;
  const url = imageExport.url(query, lang);
  const check = (key: keyof typeof want, label: string, n?: number) => (
    <Checkbox
      size="md"
      label={n === undefined ? label : `${label} (${n})`}
      checked={want[key]}
      onChange={(e) => {
        const on = e.currentTarget.checked;
        setWant((w) => ({ ...w, [key]: on }));
      }}
    />
  );

  return (
    <Modal opened={opened} onClose={onClose} size="lg" title={t("imageExport.title")}>
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          {t("imageExport.help")}
        </Text>
        <Stack gap="xs">
          <PartSelect
            label={t("imageExport.part")}
            placeholder={t("imageExport.choosePart")}
            data={partOptions((parts.data ?? []).filter((p) => p.valid || p.id === initial), t("nav.dailyCheck"), lang)}
            value={part}
            onChange={setPart}
          />
          {siblings.length > 1 && (
            <Checkbox
              label={t("imageExport.variants", { list: siblings.map((id) => variantOf(id) ?? id).join(", ") })}
              checked={variants}
              onChange={(e) => setVariants(e.currentTarget.checked)}
            />
          )}
        </Stack>
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t("imageExport.period")}
          </Text>
          <SegmentedControl
            value={period}
            onChange={(v) => setPeriod(v as Period)}
            data={(["today", "week", "all", "range"] as const).map((p) => ({
              value: p,
              label: t(`imageExport.periods.${p}`),
            }))}
          />
          {period === "range" && (
            <Group grow>
              <TextInput
                type="date"
                label={t("imageExport.from")}
                value={from}
                onChange={(e) => setFrom(e.currentTarget.value)}
              />
              <TextInput
                type="date"
                label={t("imageExport.to")}
                value={to}
                onChange={(e) => setTo(e.currentTarget.value)}
              />
            </Group>
          )}
        </Stack>
        <Group align="start" grow>
          <Stack gap="xs">
            <Text size="sm" fw={500}>
              {t("imageExport.verdicts")}
            </Text>
            {check("ok", "OK", c?.by_verdict.OK)}
            {check("ng", "NG", c?.by_verdict.NG)}
            {check("recheck", t("imageExport.recheck"), c?.by_verdict.RECHECK)}
          </Stack>
          <Stack gap="xs">
            <Text size="sm" fw={500}>
              {t("imageExport.pictures")}
            </Text>
            {check("raw", t("imageExport.raw"))}
            {check("result", t("imageExport.result"))}
          </Stack>
        </Group>

        {!chosen ? (
          <Alert color="yellow" variant="light" icon={<IconAlertTriangle size={18} />}>
            {t("imageExport.chooseOne")}
          </Alert>
        ) : contents.isError ? (
          <Alert color="red" icon={<IconAlertTriangle size={18} />}>
            {contents.error.message}
          </Alert>
        ) : c ? (
          <Summary c={c} counting={counting} />
        ) : part ? (
          <Loader size="sm" />
        ) : null}

        <Group justify="space-between" wrap="nowrap">
          <Text size="xs" c="dimmed">
            {t("imageExport.wait")}
          </Text>
          {c && c.pictures > 0 && !counting ? (
            <Button
              component="a"
              href={url}
              download={c.file_name}
              onClick={() => setStarted(url)}
              leftSection={<IconDownload size={18} />}
              style={{ flex: "none" }}
            >
              {t("imageExport.download")}
            </Button>
          ) : (
            <Button disabled leftSection={<IconDownload size={18} />} style={{ flex: "none" }}>
              {t("imageExport.download")}
            </Button>
          )}
        </Group>
        {started === url && (
          <Alert color="green" variant="light" py={6}>
            {t("imageExport.started")}
          </Alert>
        )}
      </Stack>
    </Modal>
  );
}

/** What the .zip would contain, or why there is nothing to export. */
function Summary({ c, counting }: { c: ImageExportContents; counting: boolean }) {
  const { t } = useTranslation();
  const dim = counting ? { opacity: 0.5 } : undefined; // the numbers of the choice before
  const gone = c.missing > 0 ? t("imageExport.missing", { n: c.missing }) : null;
  if (c.pictures === 0) {
    const any = Object.values(c.by_verdict).some((n) => n > 0);
    return (
      <Alert color="yellow" variant="light" icon={<IconAlertTriangle size={18} />} style={dim}>
        <Text size="sm">{t(any ? "imageExport.noPictures" : "imageExport.noResults")}</Text>
        {gone && <Text size="sm">{gone}</Text>}
      </Alert>
    );
  }
  return (
    <Alert color="blue" variant="light" icon={<IconInfoCircle size={18} />} style={dim}>
      <Text fw={600}>{t("imageExport.summary", { inspections: c.inspections, pictures: c.pictures, size: size(c.bytes) })}</Text>
      {gone && <Text size="sm">{gone}</Text>}
    </Alert>
  );
}
