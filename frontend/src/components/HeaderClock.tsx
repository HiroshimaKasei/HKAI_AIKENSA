// Date and time in the header of every page: 2026/12/21 (月) 14:05:32, this PC's clock, weekday in the UI language.
import { Stack, Text } from "@mantine/core";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

const two = (n: number) => String(n).padStart(2, "0");

export function HeaderClock() {
  const { i18n } = useTranslation();
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    let timer = 0;
    const tick = () => {
      const d = new Date();
      setNow(d);
      timer = window.setTimeout(tick, 1000 - d.getMilliseconds() + 5); // on the second
    };
    tick();
    return () => window.clearTimeout(timer);
  }, []);
  const weekday = new Intl.DateTimeFormat(i18n.language, { weekday: "short" }).format(now);
  const date = `${now.getFullYear()}/${two(now.getMonth() + 1)}/${two(now.getDate())} (${weekday})`;
  const time = `${two(now.getHours())}:${two(now.getMinutes())}:${two(now.getSeconds())}`;
  return (
    <Stack
      gap={0}
      align="center"
      data-clock
      style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}
      title={now.toLocaleString(i18n.language)}
    >
      <Text size="xs" c="dimmed" lh={1.2}>
        {date}
      </Text>
      <Text fw={700} size="lg" lh={1.15}>
        {time}
      </Text>
    </Stack>
  );
}
