// The part timer on 検査 (part page → 検査タイマー; off = not shown): a thin bar over the picture that empties from
// full to 0, then turns red and grows again with the time over, next to the seconds left (negative when over).
// The server keeps the time (runtime/part_timer.py); between its answers this counts on from the last one.
import { IconPlayerPauseFilled } from "@tabler/icons-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import type { PartTimer } from "@/api/client";
import classes from "./PartTimerBar.module.css";

const TICK_MS = 50;

/** "12.3", "−3.2"; from 100 s on without decimals. */
export function timerText(seconds: number): string {
  const abs = Math.abs(seconds);
  return (seconds < 0 ? "−" : "") + (abs < 99.95 ? abs.toFixed(1) : abs.toFixed(0));
}

export function PartTimerBar({ timer, at }: { timer: PartTimer; /** when the answer came (ms) */ at: number }) {
  const { t } = useTranslation();
  const running = timer.state === "running";
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), TICK_MS);
    return () => window.clearInterval(id);
  }, [running]);

  const left = timer.remaining_s - (running ? Math.max(0, now - at) / 1000 : 0);
  const shown = Math.round(left * 10) / 10 || 0; // never "−0.0"
  const over = shown < 0;
  const part = Math.min(1, Math.abs(shown) / timer.seconds);
  const note = timer.pause ? t(`prod.timerPause.${timer.pause}`) : running ? null : t("prod.timerWaiting");
  return (
    <div
      role="timer"
      aria-label={t("prod.timer")}
      className={[classes.row, over && classes.over, !running && classes.held].filter(Boolean).join(" ")}
    >
      <div className={classes.track}>
        <div className={classes.fill} style={{ transform: `scaleX(${part})` }} />
        {note && (
          <div className={classes.note}>
            <IconPlayerPauseFilled size={14} />
            {note}
          </div>
        )}
      </div>
      <div className={classes.value}>
        {timerText(shown)}
        <span className={classes.unit}>{t("settings.seconds")}</span>
      </div>
    </div>
  );
}
