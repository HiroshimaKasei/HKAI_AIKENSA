// セットアップ: setting up a new station PC, step by step, with the state of each step read from this PC:
// 1 install (GPU), 2 cameras (cam1 / cam2, rotation), 3 lens calibration, 4 homography (merge),
// 5 parts: imported, AI models working, crop set, 6 a password in front of engineering (advised). Each step links to the page where it is done.
// An AGC machine (branch agc) has instead: cameras, PLC (Modbus), AGC part files + models, MySQL.
import { Alert, Badge, Button, Card, Group, Loader, Stack, Text, ThemeIcon, Title } from "@mantine/core";
import { IconAlertTriangle, IconArrowRight, IconCheck, IconCircleDashed, IconRefresh } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import type { TFunction } from "i18next";
import { api, type SetupItem, type SetupStep } from "@/api/client";
import { ThisPcForm } from "@/components/ThisPcCard";

type St = "ok" | "warn" | "todo";
const COLOR: Record<St, string> = { ok: "green", warn: "yellow", todo: "red" };
const ICON: Record<St, typeof IconCheck> = { ok: IconCheck, warn: IconAlertTriangle, todo: IconCircleDashed };

/** Where each step is done (the first link is the main one). */
const LINKS: Record<SetupStep["key"], { to: string; key: string }[]> = {
  pc: [{ to: "/settings?tab=pc", key: "setup.goPc" }],
  install: [{ to: "/system", key: "nav.system" }],
  cameras: [{ to: "/settings?tab=cameras", key: "setup.goCameras" }],
  lens: [{ to: "/engineering/calibration?tab=intrinsics", key: "setup.goLens" }],
  homography: [{ to: "/engineering/calibration?tab=homography", key: "setup.goHomography" }],
  parts: [
    { to: "/engineering/parts?tab=transfer", key: "setup.goImport" },
    { to: "/engineering/models?tab=status", key: "setup.goModels" },
    { to: "/engineering/parts?ptab=area", key: "setup.goCrop" },
    { to: "/engineering/detection", key: "setup.goDetect" },
  ],
  plc: [
    { to: "/settings?tab=agc", key: "setup.goAgc" },
    { to: "/io", key: "nav.io" },
  ],
  agc_parts: [
    { to: "/engineering/parts", key: "nav.partsEditor" },
    { to: "/engineering/models?tab=status", key: "setup.goModels" },
  ],
  agc_mysql: [
    { to: "/settings?tab=mysql", key: "setup.goMysql" },
    { to: "/settings?tab=agc", key: "setup.goAgc" },
  ],
  lock: [{ to: "/settings?tab=lock", key: "setup.goLock" }],
};

/** One line about an item: coded ones in the screen's language (details on the モデル page). */
function itemText(it: SetupItem, t: TFunction): string {
  if (it.code === "leftover") return t("setup.leftover");
  if (it.code === "models") {
    const out: string[] = [];
    if (it.missing.length) out.push(t("setup.missingModels", { names: it.missing.join(", ") }));
    if (it.broken.length) out.push(t("setup.brokenModels", { names: it.broken.join(", ") }));
    if (it.classes) out.push(t("models.classProblems", { n: it.classes }));
    return out.join(" · ");
  }
  const detail = it.detail ?? "";
  return /^[a-z_]+$/.test(detail) ? t(`prod.mysql.${detail}`, { defaultValue: detail }) : detail; // the state of MySQL
}

export function SetupPage() {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["setup"], queryFn: api.setup });
  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>{t("nav.setup")}</Title>
        <Button
          variant="default"
          leftSection={<IconRefresh size={16} />}
          loading={q.isFetching}
          onClick={() => void q.refetch()}
        >
          {t("setup.recheck")}
        </Button>
      </Group>
      <Text c="dimmed" size="sm">
        {t("setup.help")}
      </Text>
      {q.isLoading && <Loader />}
      {q.error && <Alert color="red">{q.error.message}</Alert>}
      {q.data?.done && (
        <Alert color="green" icon={<IconCheck size={18} />}>
          {t("setup.allDone")}
        </Alert>
      )}
      {q.data?.steps.map((s, i) => (
        <StepCard key={s.key} n={i + 1} s={s} agc={!!q.data?.steps.some((x) => x.key === "plc")} />
      ))}
    </Stack>
  );
}

function StepCard({ n, s, agc }: { n: number; s: SetupStep; agc: boolean }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  const Icon = ICON[s.status];
  // many parts: list the ones that need work, the rest only as a count
  const shown = s.key === "parts" && !all ? s.items.filter((i) => i.status !== "ok") : s.items;
  const hidden = s.items.length - shown.length;
  return (
    <Card withBorder style={{ borderLeft: `6px solid var(--mantine-color-${COLOR[s.status]}-filled)` }}>
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <Group align="flex-start" wrap="nowrap" gap="md">
          <ThemeIcon size={40} radius="xl" color={COLOR[s.status]} variant="light">
            <Icon size={22} />
          </ThemeIcon>
          <Stack gap={4}>
            <Group gap="xs">
              <Title order={4}>
                {n}. {t(agc && s.key === "cameras" ? "setup.step.camerasAgc" : `setup.step.${s.key}`)}
              </Title>
              <Badge color={COLOR[s.status]}>{t(`setup.st.${s.status}`)}</Badge>
            </Group>
            <Text size="sm" c="dimmed">
              {t(`setup.stepHelp.${s.key}${agc && ["cameras", "pc", "lock"].includes(s.key) ? "Agc" : ""}`)}
            </Text>
            {s.counts && (
              <Text size="sm" fw={600}>
                {t("setup.partCounts", {
                  enabled: s.counts.enabled ?? 0,
                  ready: s.counts.ready ?? 0,
                  crop: s.counts.crop ?? 0,
                })}
              </Text>
            )}
            {s.items.length === 0 && (
              <Text size="sm" c="red">
                {t(`setup.empty.${s.key}`)}
              </Text>
            )}
            {s.key === "pc" && <ThisPcForm compact />}
            <Stack gap={2} mt={4} display={s.key === "pc" || s.key === "lock" ? "none" : undefined}>
              {shown.map((it) => {
                const I = ICON[it.status];
                return (
                  <Group key={it.label} gap={6} wrap="nowrap" align="flex-start">
                    <I
                      size={16}
                      color={`var(--mantine-color-${COLOR[it.status]}-5)`}
                      style={{ flexShrink: 0, marginTop: 2 }}
                    />
                    <Text size="sm" ff="monospace" fw={600} style={{ flexShrink: 0 }}>
                      {it.label}
                    </Text>
                    {(it.detail || it.code) && (
                      <Text size="sm" c="dimmed">
                        {itemText(it, t)}
                      </Text>
                    )}
                  </Group>
                );
              })}
              {hidden > 0 && (
                <Button variant="subtle" size="compact-sm" w="fit-content" onClick={() => setAll(true)}>
                  {t("setup.showOk", { n: hidden })}
                </Button>
              )}
            </Stack>
          </Stack>
        </Group>
        <Stack gap={6} style={{ flexShrink: 0 }}>
          {LINKS[s.key].map((l, i) => (
            <Button
              key={l.to}
              component={Link}
              to={l.to}
              size="xs"
              variant={i === 0 ? "filled" : "default"}
              rightSection={<IconArrowRight size={14} />}
            >
              {t(l.key)}
            </Button>
          ))}
        </Stack>
      </Group>
    </Card>
  );
}
