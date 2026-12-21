// 日常点検 before inspecting: the notice on 検査 / 品番選択 (what to do when the 日常点検 is too old) and its switch on
// 設定 → 検査画面. Off by default; when on, every gauge position needs an OK result from the last N hours (default 24).
import { Alert, Badge, Button, Card, Group, List, NumberInput, Stack, Switch, Text, Title } from "@mantine/core";
import { IconAlertTriangle, IconCircleCheck, IconClipboardCheck, IconDeviceFloppy } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { api, type DailyGate } from "@/api/client";
import { localText, uiLang } from "@/i18n";

const KEY = ["dailyGate"];
const hhmm = (iso: string) => iso.replace("T", " ").slice(0, 16);

export function useDailyGate() {
  return useQuery({ queryKey: KEY, queryFn: api.dailyGate, refetchInterval: 15000 });
}

/** On 検査 / 品番選択: a large notice with the steps while the 日常点検 is missing; a small badge while it is valid. */
export function DailyCheckNotice({ small = false }: { small?: boolean }) {
  const { t, i18n } = useTranslation();
  const q = useDailyGate();
  const d = q.data;
  if (!d || !d.required) return null;
  if (d.state === "no_gauge") {
    return (
      <Alert color="orange" variant="light" py="xs" icon={<IconAlertTriangle size={18} />}>
        {t("dailyGate.noGauge")}
      </Alert>
    );
  }
  if (!d.blocking) {
    if (!d.valid_until) return null;
    const left = (new Date(d.valid_until).getTime() - Date.now()) / 3600000;
    return (
      <Group gap="xs">
        <Badge
          size="lg"
          color={left < 1 ? "yellow" : "green"}
          variant="light"
          leftSection={<IconCircleCheck size={16} />}
          tt="none"
        >
          {t(left < 1 ? "dailyGate.okSoon" : "dailyGate.ok", { until: hhmm(d.valid_until) })}
        </Badge>
      </Group>
    );
  }
  const lang = uiLang(i18n.language);
  const missing = d.positions.filter((p: DailyGate["positions"][number]) => !p.ok).map((p: DailyGate["positions"][number]) => localText(p.name, lang) ?? p.recipe_id);
  return (
    <Alert
      color="red"
      variant="filled"
      radius="md"
      icon={<IconClipboardCheck size={small ? 28 : 40} />}
      title={
        <Text fw={800} size={small ? "lg" : "xl"}>
          {t("dailyGate.needTitle")}
        </Text>
      }
    >
      <Stack gap="xs">
        <Text size={small ? "md" : "lg"} fw={600}>
          {t(`dailyGate.why.${d.state}`, { hours: d.hours, at: d.last_ok_at ? hhmm(d.last_ok_at) : "—" })}
        </Text>
        {!small && (
          <List type="ordered" size="lg" spacing={2}>
            <List.Item>{t("dailyGate.step1")}</List.Item>
            <List.Item>{t("dailyGate.step2")}</List.Item>
            <List.Item>{t("dailyGate.step3")}</List.Item>
          </List>
        )}
        {missing.length > 0 && missing.length < d.positions.length && (
          <Text size="sm">{t("dailyGate.missing", { list: missing.join("、") })}</Text>
        )}
        <Group>
          <Button
            component={Link}
            to="/daily-check"
            size={small ? "md" : "lg"}
            variant="white"
            color="red"
            leftSection={<IconClipboardCheck size={20} />}
          >
            {t("dailyGate.go")}
          </Button>
        </Group>
      </Stack>
    </Alert>
  );
}

/** 設定 → 検査画面: 日常点検 before inspecting, on / off and how long an OK counts. */
export function DailyRuleCard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useDailyGate();
  const [required, setRequired] = useState(false);
  const [hours, setHours] = useState(24);
  useEffect(() => {
    if (q.data) {
      setRequired(q.data.required);
      setHours(q.data.hours);
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api.setDailyRule(required, hours),
    onSuccess: (d: DailyGate) => {
      qc.setQueryData(KEY, d);
      void qc.invalidateQueries({ queryKey: ["production"] });
    },
  });
  const d = q.data;
  if (!d) return null;
  const dirty = required !== d.required || hours !== d.hours;
  return (
    <Card withBorder maw={900}>
      <Stack>
        <Title order={4}>{t("dailyGate.ruleTitle")}</Title>
        <Text size="sm" c="dimmed">
          {t("dailyGate.ruleHelp")}
        </Text>
        <Switch
          size="md"
          label={t("dailyGate.ruleOn")}
          checked={required}
          onChange={(e) => setRequired(e.currentTarget.checked)}
        />
        <NumberInput
          maw={260}
          label={t("dailyGate.ruleHours")}
          min={1}
          max={168}
          allowDecimal={false}
          suffix={t("dailyGate.hoursSuffix")}
          value={hours}
          onChange={(v) => setHours(Math.min(168, Math.max(1, Math.round(Number(v) || 1))))}
        />
        <Text size="sm">
          {t(`dailyGate.now.${d.state}`, {
            until: d.valid_until ? hhmm(d.valid_until) : "—",
            at: d.last_ok_at ? hhmm(d.last_ok_at) : "—",
          })}
        </Text>
        <Group>
          <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>
            {t("settings.save")}
          </Button>
          {save.isSuccess && !dirty && <Text c="green">{t("settings.saved")}</Text>}
        </Group>
        {save.error && <Alert color="red">{String(save.error)}</Alert>}
      </Stack>
    </Card>
  );
}
