// 設定 → アシスタント: あい-ちゃん's outfits and animations: see each one, play an animation, put an outfit on her now,
// and the days with an outfit of their own (aichan/calendar.ts). Nothing here is saved.
import {
  Badge,
  Button,
  Card,
  Collapse,
  Group,
  Select,
  SimpleGrid,
  Stack,
  Text,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import { IconChevronDown, IconChevronUp, IconHanger, IconPlayerPlay } from "@tabler/icons-react";
import { useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { AiChan } from "@/components/AiChan";
import { type Action, ACTIONS } from "@/components/aichan/actions";
import { EVENTS, eventOn, seasonOf } from "@/components/aichan/calendar";
import { changeOutfit, useLook } from "@/components/aichan/look";
import { type Outfit, OUTFITS } from "@/components/aichan/outfits";
import { localText } from "@/i18n";

const dayText = (md: string) => md.replace(/^0?(\d+)-0?(\d+)$/, "$1/$2");

export function AiChanLookCard() {
  const { t } = useTranslation();
  const wearing = useLook();
  const [outfitId, setOutfitId] = useState(wearing.outfit.id);
  const [actionId, setActionId] = useState<string | null>(ACTIONS[2]?.id ?? null);
  const [playing, setPlaying] = useState<Action | null>(null);
  const [all, setAll] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const outfit = OUTFITS.find((o) => o.id === outfitId) ?? wearing.outfit;
  const today = eventOn(new Date());
  const eventName = (id?: string) => localText(EVENTS.find((e) => e.id === id)?.name);

  const group = (x: { event?: string; season?: string; random?: boolean }) =>
    x.event
      ? t("assistant.look.groupDay", { day: eventName(x.event) })
      : x.random === false
        ? t("assistant.look.groupWhen")
        : x.season
          ? t(`assistant.look.season.${x.season}`)
          : t("assistant.look.groupAny");
  const options = <T extends { id: string; name: { ja: string; en: string; id: string } }>(
    list: T[],
    by: (x: T) => string,
  ) => {
    const groups = new Map<string, { value: string; label: string }[]>();
    for (const x of list)
      groups.set(by(x), [...(groups.get(by(x)) ?? []), { value: x.id, label: localText(x.name) ?? x.id }]);
    return [...groups].map(([g, items]) => ({ group: g, items }));
  };
  const outfitOptions = useMemo(() => options(OUTFITS, group), [t]); // eslint-disable-line react-hooks/exhaustive-deps
  const actionOptions = useMemo(() => options(ACTIONS, group), [t]); // eslint-disable-line react-hooks/exhaustive-deps

  const play = (id = actionId) => {
    const a = ACTIONS.find((x) => x.id === id);
    if (!a) return;
    clearTimeout(timer.current);
    setPlaying(null);
    requestAnimationFrame(() => setPlaying(a)); // the same one again starts from its beginning
    timer.current = setTimeout(() => setPlaying(null), a.ms + 50);
  };

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>{t("assistant.look.title")}</Title>
          <Badge variant="light" tt="none">
            {today
              ? t("assistant.look.today", { day: localText(today.name) })
              : t("assistant.look.todayNone", { season: t(`assistant.look.season.${seasonOf(new Date())}`) })}
          </Badge>
        </Group>
        <Text size="sm" c="dimmed">
          {t("assistant.look.help", { outfits: OUTFITS.length, actions: ACTIONS.length })}
        </Text>
        <Group align="flex-start" wrap="nowrap" gap="lg">
          <div style={{ padding: "34px 34px 6px", flex: "none" }}>
            <AiChan size={130} outfit={outfit} action={playing} />
          </div>
          <Stack gap="xs" style={{ flex: 1, minWidth: 0 }}>
            <Select
              label={t("assistant.look.outfit")}
              data={outfitOptions}
              value={outfitId}
              onChange={(v) => v && setOutfitId(v)}
              searchable
              allowDeselect={false}
              maxDropdownHeight={360}
            />
            <Group gap="xs">
              <Button
                variant="light"
                leftSection={<IconHanger size={16} />}
                disabled={wearing.outfit.id === outfit.id}
                onClick={() => changeOutfit(outfit)}
              >
                {wearing.outfit.id === outfit.id ? t("assistant.look.worn") : t("assistant.look.wear")}
              </Button>
            </Group>
            <Text size="xs" c="dimmed">
              {t("assistant.look.wearHelp")}
            </Text>
            <Group align="flex-end" gap="xs" wrap="nowrap">
              <Select
                label={t("assistant.look.action")}
                data={actionOptions}
                value={actionId}
                onChange={(v) => {
                  setActionId(v);
                  play(v);
                }}
                searchable
                allowDeselect={false}
                maxDropdownHeight={360}
                style={{ flex: 1 }}
              />
              <Button leftSection={<IconPlayerPlay size={16} />} onClick={() => play()}>
                {t("assistant.look.play")}
              </Button>
            </Group>
          </Stack>
        </Group>
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t("assistant.look.days")}
          </Text>
          <Group gap={6}>
            {EVENTS.map((e) => (
              <Badge key={e.id} variant={today?.id === e.id ? "filled" : "light"} color="grape" tt="none" size="lg">
                {localText(e.name)} {dayText(e.from)}
                {e.to !== e.from ? `–${dayText(e.to)}` : ""}
              </Badge>
            ))}
          </Group>
        </Stack>
        <Button
          variant="subtle"
          color="gray"
          rightSection={all ? <IconChevronUp size={16} /> : <IconChevronDown size={16} />}
          onClick={() => setAll((v) => !v)}
          style={{ alignSelf: "flex-start" }}
        >
          {t("assistant.look.all", { n: OUTFITS.length })}
        </Button>
        <Collapse in={all}>{all && <OutfitGrid selected={outfitId} onPick={(o) => setOutfitId(o.id)} />}</Collapse>
      </Stack>
    </Card>
  );
}

function OutfitGrid({ selected, onPick }: { selected: string; onPick: (o: Outfit) => void }) {
  return (
    <SimpleGrid cols={{ base: 5, md: 8 }} spacing={6} verticalSpacing={6}>
      {OUTFITS.map((o) => (
        <Tooltip key={o.id} label={localText(o.name)}>
          <UnstyledButton
            onClick={() => onPick(o)}
            aria-label={localText(o.name)}
            style={{
              display: "flex",
              justifyContent: "center",
              padding: "14px 4px 2px",
              borderRadius: 8,
              border: `2px solid ${o.id === selected ? "var(--mantine-primary-color-filled)" : "transparent"}`,
              background: "var(--mantine-color-default-hover)",
            }}
          >
            <AiChan size={46} outfit={o} still />
          </UnstyledButton>
        </Tooltip>
      ))}
    </SimpleGrid>
  );
}
