import {
  Alert,
  Box,
  Button,
  Group,
  Modal,
  Portal,
  Stack,
  Text,
  Title,
} from "@mantine/core";
import { IconPower } from "@tabler/icons-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError } from "@/api/client";
import { AikensaMark } from "@/components/Brand";

/** The station window (pywebview) exposes ``close()``; a normal browser tab has no such API. */
declare global {
  interface Window {
    pywebview?: { api?: { close?: () => Promise<void> } };
  }
}

const ERROR_KEY: Record<number, string> = {
  409: "quit.busy",
  403: "quit.remote",
  501: "quit.dev",
};

/** 終了: stops the AIKENSA server (cameras, PLC) and closes the station window. Shown only where quitting
 *  is possible: on the station PC itself, not on office PCs on the LAN or with `serve --reload`. */
export function QuitButton() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(false);
  const info = useQuery({
    queryKey: ["system", "quit"],
    queryFn: api.quitInfo,
    staleTime: Infinity,
    retry: false,
  });
  const quit = useMutation({
    mutationFn: api.quit,
    onSuccess: () => {
      setOpen(false);
      setDone(true);
      window.setTimeout(() => void window.pywebview?.api?.close?.(), 1500);
    },
  });

  if (!info.data?.available) return null;
  const err = quit.error;
  const errText =
    err instanceof ApiError && ERROR_KEY[err.status]
      ? t(ERROR_KEY[err.status]!)
      : err
        ? String(err.message)
        : null;

  return (
    <>
      {/* solid red with white text: stands out on the dark and the light header alike */}
      <Button
        size="sm"
        variant="filled"
        color="red.7"
        fw={700}
        leftSection={<IconPower size={18} stroke={2.4} />}
        style={{ boxShadow: "0 0 0 2px var(--mantine-color-red-4)" }}
        onClick={() => {
          quit.reset();
          setOpen(true);
        }}
      >
        {t("quit.button")}
      </Button>

      <Modal
        opened={open}
        onClose={() => setOpen(false)}
        title={t("quit.title")}
        centered
      >
        <Stack>
          <Text>{t("quit.body")}</Text>
          <Text size="sm" c="dimmed">
            {t("quit.restart")}
          </Text>
          {errText && (
            <Alert color="red" variant="light">
              {errText}
            </Alert>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setOpen(false)}>
              {t("quit.cancel")}
            </Button>
            <Button
              color="red"
              leftSection={<IconPower size={16} />}
              loading={quit.isPending}
              onClick={() => quit.mutate()}
            >
              {t("quit.confirm")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      {done && (
        <Portal>
          <Box
            pos="fixed"
            style={{
              inset: 0,
              zIndex: 10000,
              background: "#101418",
              color: "#cfd8dc",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <Stack align="center" gap="md">
              <AikensaMark size={96} />
              <Title order={2}>{t("quit.doneTitle")}</Title>
              <Text>
                {window.pywebview?.api?.close
                  ? t("quit.doneWindow")
                  : t("quit.doneBrowser")}
              </Text>
              <Text size="sm" opacity={0.7}>
                {t("quit.restart")}
              </Text>
            </Stack>
          </Box>
        </Portal>
      )}
    </>
  );
}
