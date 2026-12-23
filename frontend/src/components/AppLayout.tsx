import {
  ActionIcon,
  AppShell,
  Badge,
  Button,
  Group,
  NavLink,
  ScrollArea,
  SegmentedControl,
  Text,
  ThemeIcon,
  useMantineColorScheme,
} from "@mantine/core";
import {
  IconAdjustments,
  IconBook2,
  IconBox,
  IconChecklist,
  IconCpu,
  IconCameraPlus,
  IconFocus2,
  IconGauge,
  IconHistory,
  IconInfoCircle,
  IconListDetails,
  IconLock,
  IconMoon,
  IconPlugConnected,
  IconRocket,
  IconScan,
  IconSettings,
  IconSun,
} from "@tabler/icons-react";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, NavLink as RouterLink, Outlet, useLocation } from "react-router-dom";
import { StateBadge } from "./StateBadge";
import { AgentScreen } from "@/components/AgentCard";
import { AssistantButton } from "@/components/AssistantChat";
import { AssistantFloat } from "@/components/AssistantFloat";
import { AikensaLogo, CompanyLogo } from "@/components/Brand";
import { LockButton } from "@/components/EngineeringLock";
import { HeaderClock } from "@/components/HeaderClock";
import { QuitButton } from "@/components/QuitButton";
import { CameraProblems } from "@/components/CameraProblems";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { NoNameBanner } from "@/components/NoNameBanner";
import { NoPartsBanner } from "@/components/NoPartsBanner";
import { useAssistantStatus } from "@/hooks/useConversation";
import { isEngineeringPath, useEngineering, useEngineeringActivity } from "@/hooks/useEngineering";
import { useEvents } from "@/hooks/useEvents";
import { useStatus } from "@/hooks/useStatus";
import { LANGS, setLanguage, type Lang } from "@/i18n";

/** The manual's section about a screen (header button 説明書; section ids are in src/help/*.md). */
const HELP: [string, string][] = [
  ["/daily-check", "worker#daily-check"],
  ["/parts", "worker#select-part"],
  ["/inspection", "worker#inspection"],
  ["/results", "worker#results"],
  ["/engineering/setup", "engineer#setup"],
  ["/engineering/parts", "engineer#parts"],
  ["/engineering/models", "engineer#models"],
  ["/engineering/detection", "engineer#detection"],
  ["/engineering/acquisition", "engineer#acquisition"],
  ["/engineering/calibration", "engineer#calibration"],
  ["/cameras", "engineer#cameras"],
  ["/io", "engineer#io"],
  ["/settings", "engineer#settings"],
  ["/system", "engineer#system"],
];
/** Tabs with a section of their own: settings tabs keep their name, part sections are parts-<ptab>. */
const SETTINGS_TABS = ["pc", "cameras", "image", "plc", "agc", "dio", "display", "metrics", "storage", "share", "mysql", "updates", "sam", "assistant", "agents", "lock"];
const PART_TABS = ["basic", "area", "clips", "detect"];
function helpLink(pathname: string, search: string): string {
  if (pathname.startsWith("/help")) return "/help";
  const hit = HELP.find(([p]) => pathname === p || pathname.startsWith(p + "/"));
  const [doc, base] = (hit?.[1] ?? (pathname === "/" ? "worker#dashboard" : "worker")).split("#");
  let section = base;
  const q = new URLSearchParams(search);
  const tab = q.get("tab") ?? "";
  const ptab = q.get("ptab") ?? "";
  if (pathname === "/settings" && SETTINGS_TABS.includes(tab)) section = tab;
  if (pathname === "/engineering/parts") {
    if (tab === "transfer" || tab === "assets") section = tab;
    else if (PART_TABS.includes(ptab)) section = `parts-${ptab}`;
  }
  if (pathname === "/engineering/models" && tab === "publish") section = "publish";
  return `/help?doc=${doc}${section ? `#${section}` : ""}`;
}

interface NavItem {
  to: string;
  key: string;
  icon: ReactNode;
  phase?: string; // shown as a badge while the screen is not implemented yet
  color?: string; // operator screens: own colour (icon, left bar, active background) to find them at a glance
}

// 日常点検 right after the dashboard: it is done before production starts
const PRODUCTION: NavItem[] = [
  { to: "/", key: "dashboard", icon: <IconGauge size={20} />, color: "blue" },
  { to: "/daily-check", key: "dailyCheck", icon: <IconChecklist size={20} />, color: "orange" },
  { to: "/parts", key: "parts", icon: <IconListDetails size={20} />, color: "violet" },
  { to: "/inspection", key: "inspection", icon: <IconScan size={20} />, color: "green" },
  { to: "/results", key: "results", icon: <IconHistory size={20} />, color: "cyan" },
];

const ENGINEERING: NavItem[] = [
  { to: "/engineering/setup", key: "setup", icon: <IconRocket size={20} /> },
  { to: "/engineering/parts", key: "partsEditor", icon: <IconBox size={20} /> },
  { to: "/engineering/models", key: "models", icon: <IconCpu size={20} /> },
  {
    to: "/engineering/detection",
    key: "detection",
    icon: <IconFocus2 size={20} />,
  },
  {
    to: "/engineering/acquisition",
    key: "acquisition",
    icon: <IconCameraPlus size={20} />,
  },
  {
    to: "/engineering/calibration",
    key: "calibration",
    icon: <IconAdjustments size={20} />,
  },
  { to: "/io", key: "io", icon: <IconPlugConnected size={20} /> },
  { to: "/settings", key: "settings", icon: <IconSettings size={20} /> },
  { to: "/system", key: "system", icon: <IconInfoCircle size={20} /> },
];

/** The AGC line (branch agc) has no 日常点検 and no merged canvas: its positions are cut from the camera picture, and its
 * part editor tests a part itself. */
const NOT_ON_AGC = ["/daily-check", "/engineering/detection", "/engineering/calibration"];

// while engineering is locked: one entry to the unlock screen instead of the section
const LOCKED: NavItem[] = [{ to: "/engineering", key: "engineerMode", icon: <IconLock size={20} /> }];

function NavSection({ title, items }: { title: string; items: NavItem[] }) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  return (
    <>
      <Text size="sm" fw={700} c="dimmed" tt="uppercase" mt="md" mb={4} px="sm">
        {title}
      </Text>
      {items.map((it) => (
        <NavLink
          key={it.to}
          component={RouterLink}
          to={it.to}
          label={t(`nav.${it.key}`)}
          leftSection={
            it.color ? (
              <ThemeIcon variant="light" color={it.color} size={32} radius="md">
                {it.icon}
              </ThemeIcon>
            ) : (
              it.icon
            )
          }
          color={it.color}
          variant={it.color ? "light" : undefined}
          py={it.color ? 6 : 8}
          mb={it.color ? 4 : 0}
          styles={{
            root: it.color
              ? { borderLeft: `4px solid var(--mantine-color-${it.color}-6)`, borderRadius: 6 }
              : undefined,
            label: { fontSize: "var(--mantine-font-size-md)", fontWeight: 500 },
          }}
          active={
            it.to === "/"
              ? pathname === "/"
              : it.to === "/engineering"
                ? isEngineeringPath(pathname)
                : pathname.startsWith(it.to)
          }
          rightSection={
            it.phase ? (
              <Badge size="xs" variant="outline" color="gray">
                {it.phase}
              </Badge>
            ) : undefined
          }
          c={it.phase ? "dimmed" : undefined}
        />
      ))}
    </>
  );
}

export function AppLayout() {
  const { t, i18n } = useTranslation();
  const { state: wsState } = useEvents();
  const { data: status } = useStatus();
  const { pathname, search } = useLocation();
  const { colorScheme, toggleColorScheme } = useMantineColorScheme();
  const assistant = useAssistantStatus();
  const { data: engineering, unlocked } = useEngineering();
  useEngineeringActivity();
  const [chatWanted, setChatWanted] = useState(false);
  const chat = chatWanted && !!assistant?.enabled;
  // not known yet (the page was just loaded): without them, so they never flash up on an AGC machine
  const forLine = (items: NavItem[]) => (status && !status.agc ? items : items.filter((i) => !NOT_ON_AGC.includes(i.to)));

  return (
    <AppShell
      header={{ height: 56 }}
      navbar={{ width: 280, breakpoint: "sm" }}
      padding="md"
    >
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap">
            <AikensaLogo size={30} />
            {/* the program's name; this PC's station name (設定 → この PC) shows on hover. Hidden on a window narrower
                than 1408 px, where the status badges and buttons need the room */}
            <Text fw={600} size="lg" visibleFrom="xl" title={status ? status.station.name || status.station.id : undefined}>
              {t("app.title")}
            </Text>
          </Group>
          <Group gap="sm" wrap="nowrap">
            <HeaderClock />
            <StateBadge
              state={wsState}
              label={`${t("app.backend")}: ${t(`state.${wsState}`)}`}
            />
            {/* the AGC line talks to its PLC over Modbus; its SiO unit (設定 → DIO) is optional */}
            {status?.agc && (
              <StateBadge
                state={status.agc.plc_connected ? "connected" : "disconnected"}
                label={`PLC: ${t(status.agc.plc_connected ? "state.connected" : "state.disconnected")}`}
              />
            )}
            {status?.io && !status.agc && (
              <StateBadge
                state={status.io.connected ? "connected" : "disconnected"}
                label={`I/O: ${t(status.io.connected ? "state.connected" : "state.disconnected")}`}
              />
            )}
            {status?.cameras.map((c) => (
              <StateBadge
                key={c.camera_id}
                state={c.state}
                label={`${c.camera_id}: ${t(`state.${c.state}`)}`}
              />
            ))}
            <Button
              component={Link}
              to={helpLink(pathname, search)}
              size="xs"
              variant="light"
              leftSection={<IconBook2 size={16} />}
              title={t("help.thisScreen")}
            >
              {t("help.open")}
            </Button>
            <SegmentedControl
              size="xs"
              value={i18n.language}
              onChange={(v) => setLanguage(v as Lang)}
              data={LANGS}
            />
            <ActionIcon
              variant="default"
              onClick={toggleColorScheme}
              aria-label={t("common.theme")}
            >
              {colorScheme === "dark" ? (
                <IconSun size={16} />
              ) : (
                <IconMoon size={16} />
              )}
            </ActionIcon>
            <LockButton />
            <QuitButton />
          </Group>
        </Group>
      </AppShell.Header>

      <AppShell.Navbar p="xs">
        <AppShell.Section grow component={ScrollArea}>
          <NavSection title={t("nav.production")} items={forLine(PRODUCTION)} />
          {engineering && <NavSection title={t("nav.engineering")} items={unlocked ? forLine(ENGINEERING) : LOCKED} />}
        </AppShell.Section>
        <AppShell.Section
          pt="sm"
          pb={4}
          px="sm"
          style={{ borderTop: "1px solid var(--mantine-color-default-border)" }}
        >
          {assistant?.enabled && <AssistantButton open={chat} onClick={() => setChatWanted(!chat)} />}
          <CompanyLogo height={22} />
        </AppShell.Section>
      </AppShell.Navbar>

      {/* an agent's question (はい / いいえ), over the menu; nothing while neither an agent nor あい-ちゃん may operate */}
      <AgentScreen aiOperates={!!assistant?.operate} />

      {/* あい-ちゃん, the AI assistant, over the pages: her conversation stays when the page changes */}
      {assistant?.enabled && <AssistantFloat open={chat} setOpen={setChatWanted} />}

      <AppShell.Main>
        <CameraProblems problems={status?.camera_problems ?? []} />
        {/* a new PC has no parts until a part package (.zip) is imported */}
        <NoNameBanner showButton={pathname !== "/engineering/setup"} />
        {!status?.agc && <NoPartsBanner showButton={pathname !== "/engineering/parts"} />}
        {/* a page that crashes shows its error instead of a blank window; another page clears it */}
        <ErrorBoundary key={pathname}>
          <Outlet />
        </ErrorBoundary>
      </AppShell.Main>
    </AppShell>
  );
}
