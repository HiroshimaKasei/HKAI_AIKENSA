// エンジニアモード: is engineering unlocked in this browser (設定 → ロック)? The server refuses every engineering
// call while it is locked (423); here the screens only hide what would not work.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api, LOCKED_EVENT, type Engineering, USED_EVENT } from "@/api/client";

const KEY = ["engineering"];
const TOUCH_MS = 20_000;
/** Pages behind the password (routes under <EngineeringGate> in main.tsx). */
const ENGINEERING_PATHS = ["/engineering", "/io", "/settings", "/system", "/cameras"];

export const isEngineeringPath = (path: string) =>
  ENGINEERING_PATHS.some((p) => path === p || path.startsWith(`${p}/`));

export function useEngineering() {
  const { data } = useQuery({ queryKey: KEY, queryFn: api.engineering, refetchInterval: 10_000 });
  // not known yet = locked: nothing appears and disappears again while the page loads
  return { data, unlocked: data?.unlocked ?? false };
}

/** Take over what an unlock / lock / password call answered; every other query is asked again. */
export function useSetEngineering() {
  const qc = useQueryClient();
  return (out: Engineering) => {
    qc.setQueryData(KEY, out);
    void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== KEY[0] });
  };
}

/** Lock now (header button). */
export function useLockNow() {
  const set = useSetEngineering();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  return async () => {
    // データ収集 may hold the PLC button: it goes back to inspecting before nothing may be changed any more
    if (pathname.startsWith("/engineering/acquisition")) await api.armAcquisition(false).catch(() => undefined);
    const out = await api.lockEngineering();
    if (isEngineeringPath(pathname)) void navigate("/");
    set(out);
  };
}

/** Tells the server that somebody is using the mouse, the keyboard or a running upload; without that it locks
 * by itself. Also notices at once when the server has locked it. Mounted once (AppLayout). */
export function useEngineeringActivity() {
  const qc = useQueryClient();
  const { data } = useEngineering();
  const on = !!data?.password_set && data.unlocked;
  useEffect(() => {
    const locked = () => void qc.invalidateQueries({ queryKey: KEY });
    window.addEventListener(LOCKED_EVENT, locked);
    return () => window.removeEventListener(LOCKED_EVENT, locked);
  }, [qc]);
  useEffect(() => {
    if (!on) return;
    let used = true;
    const mark = () => {
      used = true;
    };
    const events = ["pointerdown", "pointermove", "keydown", "wheel", USED_EVENT];
    for (const e of events) window.addEventListener(e, mark, { passive: true });
    const id = window.setInterval(() => {
      if (!used) return;
      used = false;
      void api
        .touchEngineering()
        .then((out) => qc.setQueryData(KEY, out))
        .catch(() => undefined);
    }, TOUCH_MS);
    return () => {
      window.clearInterval(id);
      for (const e of events) window.removeEventListener(e, mark);
    };
  }, [on, qc]);
}
