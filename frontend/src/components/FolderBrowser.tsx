import { Alert, Button, Group, Loader, Modal, NavLink, ScrollArea, Stack, Text, TextInput } from "@mantine/core";
import { IconArrowUp, IconDeviceFloppy, IconFolder } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";

/** 参照 dialog: walk the folders of the station PC (where the images are saved, also when this page is
 * opened from another PC) and pick one. Folder names only. */
export function FolderBrowser({
  opened,
  start,
  onClose,
  onPick,
}: {
  opened: boolean;
  start: string | null;
  onClose: () => void;
  onPick: (path: string) => void;
}) {
  const { t } = useTranslation();
  const [path, setPath] = useState<string | null>(start);
  const [typed, setTyped] = useState(start ?? "");
  useEffect(() => {
    if (opened) {
      setPath(start);
      setTyped(start ?? "");
    }
  }, [opened, start]);
  const q = useQuery({
    queryKey: ["acquisition-browse", path],
    queryFn: () => api.browseFolders(path),
    enabled: opened,
    retry: false,
  });
  const go = (p: string | null) => {
    setPath(p);
    setTyped(p ?? "");
  };
  const join = (name: string) => (path ? `${path.replace(/[\\/]+$/, "")}\\${name}` : name);
  const d = q.data;
  return (
    <Modal opened={opened} onClose={onClose} title={t("acq.browseTitle")} size="lg">
      <Stack gap="sm">
        <Group gap="xs" wrap="nowrap">
          <Button
            variant="default"
            leftSection={<IconArrowUp size={16} />}
            disabled={!d || d.parent === null}
            onClick={() => go(d?.parent ? d.parent : null)}
          >
            {t("acq.browseUp")}
          </Button>
          <TextInput
            style={{ flex: 1 }}
            value={typed}
            placeholder={t("acq.browseDrives")}
            onChange={(e) => setTyped(e.currentTarget.value)}
            onKeyDown={(e) => e.key === "Enter" && go(typed.trim() || null)}
            styles={{ input: { fontFamily: "monospace" } }}
          />
        </Group>
        {q.error && <Alert color="red">{q.error.message}</Alert>}
        <ScrollArea h={360} type="auto">
          {q.isLoading && <Loader size="sm" m="md" />}
          {d && d.dirs.length === 0 && (
            <Text c="dimmed" size="sm" m="md">
              {t("acq.browseEmpty")}
            </Text>
          )}
          {d?.dirs.map((name) => (
            <NavLink
              key={name}
              label={name}
              leftSection={<IconFolder size={18} />}
              onClick={() => go(d.path === null ? name : join(name))}
              styles={{ label: { fontFamily: "monospace" } }}
            />
          ))}
        </ScrollArea>
        <Group justify="space-between">
          <Text size="sm" c="dimmed" style={{ fontFamily: "monospace" }} truncate>
            {d?.path ?? ""}
          </Text>
          <Group gap="xs">
            <Button variant="default" onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button
              leftSection={<IconDeviceFloppy size={16} />}
              disabled={!d?.path}
              onClick={() => d?.path && onPick(d.path)}
            >
              {t("acq.browsePick")}
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}
