// エンジニアモード: the unlock screen in front of every engineering page, the ロック button of the header, and
// 設定 → ロック (set / change / remove the password, the time after which it locks by itself).
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Center,
  Group,
  Loader,
  Modal,
  PasswordInput,
  Select,
  Stack,
  Text,
  ThemeIcon,
  Title,
} from "@mantine/core";
import { IconAlertTriangle, IconLock, IconLockOpen } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Outlet } from "react-router-dom";

import { api, ApiError, type Engineering } from "@/api/client";
import { useAgc } from "@/hooks/useAgc";
import { useEngineering, useLockNow, useSetEngineering } from "@/hooks/useEngineering";

const KNOWN = ["lock_wrong", "lock_wait", "lock_short", "lock_damaged"];

function LockErrorText({ error, min }: { error: Error | null; min: number }) {
  const { t } = useTranslation();
  if (!error) return null;
  const code = error instanceof ApiError ? error.code : undefined;
  return (
    <Alert color="red" py={6} icon={<IconAlertTriangle size={18} />}>
      {code && KNOWN.includes(code) ? t(`lock.error.${code}`, { n: min }) : error.message}
    </Alert>
  );
}

/** Routes under it are shown only while engineering is unlocked; the address stays, so the page opens after it. */
export function EngineeringGate() {
  const { data, unlocked } = useEngineering();
  if (!data) return <Loader />;
  return unlocked ? <Outlet /> : <UnlockScreen data={data} />;
}

function UnlockScreen({ data }: { data: Engineering }) {
  const { t } = useTranslation();
  const agc = useAgc();
  const set = useSetEngineering();
  const [password, setPassword] = useState("");
  const unlock = useMutation({
    mutationFn: () => api.unlockEngineering(password),
    onSuccess: set,
    onError: () => setPassword(""),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password && !unlock.isPending) unlock.mutate();
  };
  return (
    <Center mih="60vh">
      <Card withBorder padding="xl" w={460} maw="100%" data-unlock-screen>
        <form onSubmit={submit}>
          <Stack align="stretch">
            <Group gap="md" wrap="nowrap">
              <ThemeIcon size={52} radius="xl" variant="light">
                <IconLock size={28} />
              </ThemeIcon>
              <Title order={2}>{t("lock.mode")}</Title>
            </Group>
            {data.damaged ? (
              <Alert color="red" icon={<IconAlertTriangle size={18} />}>
                {t("lock.damaged")}
              </Alert>
            ) : (
              <>
                <Text>{t("lock.enter")}</Text>
                <PasswordInput
                  size="lg"
                  label={t("lock.password")}
                  value={password}
                  onChange={(e) => setPassword(e.currentTarget.value)}
                  autoComplete="off"
                  data-autofocus
                  autoFocus
                />
                <LockErrorText error={unlock.error} min={data.min_length} />
                <Button
                  type="submit"
                  size="lg"
                  leftSection={<IconLockOpen size={20} />}
                  disabled={!password}
                  loading={unlock.isPending}
                >
                  {t("lock.unlock")}
                </Button>
                <Text size="sm" c="dimmed">
                  {t(agc ? "lock.forgotAgc" : "lock.forgot")}
                </Text>
              </>
            )}
          </Stack>
        </form>
      </Card>
    </Center>
  );
}

/** Header: lock engineering again. Only there while a password is set and this browser is unlocked. */
export function LockButton() {
  const { t } = useTranslation();
  const { data } = useEngineering();
  const lock = useMutation({ mutationFn: useLockNow() });
  if (!data?.password_set || !data.unlocked) return null;
  return (
    <>
      <Button
        visibleFrom="xl"
        size="xs"
        color="orange"
        variant="filled"
        leftSection={<IconLockOpen size={16} />}
        title={t("lock.lockHint")}
        loading={lock.isPending}
        onClick={() => lock.mutate()}
      >
        {t("lock.lock")}
      </Button>
      <ActionIcon
        hiddenFrom="xl"
        color="orange"
        variant="filled"
        title={t("lock.lockHint")}
        aria-label={t("lock.lock")}
        loading={lock.isPending}
        onClick={() => lock.mutate()}
      >
        <IconLockOpen size={16} />
      </ActionIcon>
    </>
  );
}

/** 設定 → ロック */
export function LockSettingsCard() {
  const { data } = useEngineering();
  if (!data) return null;
  return (
    <Stack maw={900}>
      <PasswordCard key={String(data.password_set)} data={data} />
      {data.password_set && <LockAfterCard data={data} />}
    </Stack>
  );
}

function PasswordCard({ data }: { data: Engineering }) {
  const { t } = useTranslation();
  const agc = useAgc();
  const set = useSetEngineering();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [removing, setRemoving] = useState(false);
  const has = data.password_set;
  const clear = () => {
    setCurrent("");
    setNext("");
    setAgain("");
  };
  const save = useMutation({
    mutationFn: () => api.setEngineeringPassword(next, has ? current : null),
    onSuccess: (out) => {
      clear();
      set(out);
    },
  });
  const short = next !== "" && next.length < data.min_length;
  const differs = again !== "" && again !== next;
  const ready = next.length >= data.min_length && again === next && (!has || current !== "");
  const field = { autoComplete: "off", maw: 420 } as const;
  return (
    <Card withBorder>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (ready && !save.isPending) save.mutate();
        }}
      >
        <Stack>
          <Group>
            <Title order={4}>{t("lock.title")}</Title>
            <Badge color={has ? "green" : "yellow"} leftSection={has ? <IconLock size={14} /> : <IconLockOpen size={14} />}>
              {t(has ? "lock.isSet" : "lock.isOpen")}
            </Badge>
          </Group>
          <Text size="sm" c="dimmed">
            {t(agc ? "lock.helpAgc" : "lock.help")}
          </Text>
          {!has && !data.here ? (
            <Alert color="blue">{t("lock.onlyHere")}</Alert>
          ) : (
            <>
              {has && (
                <PasswordInput
                  {...field}
                  label={t("lock.current")}
                  value={current}
                  onChange={(e) => setCurrent(e.currentTarget.value)}
                />
              )}
              <PasswordInput
                {...field}
                label={t(has ? "lock.new" : "lock.password")}
                description={t("lock.rule", { n: data.min_length })}
                value={next}
                error={short ? t("lock.error.lock_short", { n: data.min_length }) : undefined}
                onChange={(e) => setNext(e.currentTarget.value)}
              />
              <PasswordInput
                {...field}
                label={t("lock.again")}
                value={again}
                error={differs ? t("lock.differs") : undefined}
                onChange={(e) => setAgain(e.currentTarget.value)}
              />
              <Text size="sm">{t("lock.forgotHelp")}</Text>
              <LockErrorText error={save.error} min={data.min_length} />
              <Group>
                <Button type="submit" leftSection={<IconLock size={16} />} disabled={!ready} loading={save.isPending}>
                  {t(has ? "lock.change" : "lock.set")}
                </Button>
                {has && (
                  <Button variant="default" color="red" onClick={() => setRemoving(true)}>
                    {t("lock.remove")}
                  </Button>
                )}
                {save.isSuccess && !next && <Text c="green">{t("settings.saved")}</Text>}
              </Group>
            </>
          )}
        </Stack>
      </form>
      <RemoveModal opened={removing} onClose={() => setRemoving(false)} min={data.min_length} />
    </Card>
  );
}

function RemoveModal({ opened, onClose, min }: { opened: boolean; onClose: () => void; min: number }) {
  const { t } = useTranslation();
  const set = useSetEngineering();
  const [current, setCurrent] = useState("");
  const remove = useMutation({
    mutationFn: () => api.removeEngineeringPassword(current),
    onSuccess: (out) => {
      setCurrent("");
      onClose();
      set(out);
    },
  });
  const close = () => {
    setCurrent("");
    remove.reset();
    onClose();
  };
  return (
    <Modal opened={opened} onClose={close} title={t("lock.remove")} centered>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (current) remove.mutate();
        }}
      >
        <Stack>
          <Text>{t("lock.removeHelp")}</Text>
          <PasswordInput
            label={t("lock.current")}
            value={current}
            autoComplete="off"
            data-autofocus
            onChange={(e) => setCurrent(e.currentTarget.value)}
          />
          <LockErrorText error={remove.error} min={min} />
          <Group justify="flex-end">
            <Button variant="default" onClick={close}>
              {t("quit.cancel")}
            </Button>
            <Button type="submit" color="red" disabled={!current} loading={remove.isPending}>
              {t("lock.remove")}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

const MINUTES = [5, 10, 15, 30, 60, 120, 240, 480];

function LockAfterCard({ data }: { data: Engineering }) {
  const { t } = useTranslation();
  const set = useSetEngineering();
  const save = useMutation({ mutationFn: api.setEngineeringLockAfter, onSuccess: set });
  const minutes = [...new Set([...MINUTES, data.lock_after_min])].filter((m) => m > 0).sort((a, b) => a - b);
  return (
    <Card withBorder>
      <Stack>
        <Title order={4}>{t("lock.afterTitle")}</Title>
        <Text size="sm" c="dimmed">
          {t("lock.afterHelp")}
        </Text>
        <Group align="center">
          <Select
            w={260}
            aria-label={t("lock.afterTitle")}
            allowDeselect={false}
            value={String(data.lock_after_min)}
            disabled={save.isPending}
            data={[
              ...minutes.map((m) => ({ value: String(m), label: t("lock.minutes", { n: m }) })),
              { value: "0", label: t("lock.never") },
            ]}
            onChange={(v) => v !== null && save.mutate(Number(v))}
          />
          {save.isSuccess && <Text c="green">{t("settings.saved")}</Text>}
        </Group>
        <LockErrorText error={save.error} min={data.min_length} />
      </Stack>
    </Card>
  );
}
