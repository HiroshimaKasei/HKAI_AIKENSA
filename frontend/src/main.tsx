import "@mantine/core/styles.css";
import "./i18n";

import { MantineProvider, createTheme } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { hkBlue, hkRed } from "@/brand";
import { AppLayout } from "@/components/AppLayout";
import { EventsProvider } from "@/hooks/useEvents";
import { CalibrationPage } from "@/pages/CalibrationPage";
import { CamerasPage } from "@/pages/CamerasPage";
import { AcquisitionPage } from "@/pages/AcquisitionPage";
import { CropToolPage } from "@/pages/CropToolPage";
import { ResultsPage } from "@/pages/ResultsPage";
import { DailyCheckPage } from "@/pages/DailyCheckPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { InspectionPage } from "@/pages/InspectionPage";
import { IoPage } from "@/pages/IoPage";
import { PartSelectPage } from "@/pages/PartSelectPage";
import { PlaceholderPage } from "@/pages/PlaceholderPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { PartsEditorPage } from "@/pages/PartsEditorPage";
import { ModelsPage } from "@/pages/ModelsPage";
import { SystemPage } from "@/pages/SystemPage";

// HIROSHIMA KASEI brand blue is the primary colour (src/brand.ts); OK / NG keep green / red.
const theme = createTheme({
  colors: { hkBlue, hkRed },
  primaryColor: "hkBlue",
  primaryShade: { light: 6, dark: 5 },
  fontFamily: "'Segoe UI', 'Yu Gothic UI', 'Meiryo', system-ui, sans-serif",
  defaultRadius: "md",
});

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

// Future screens (see PROPOSAL.md §7): route exists so navigation and deep links work already.
const PLANNED: { path: string; titleKey: string; phase: string }[] = [
  {
    path: "/engineering/detection",
    titleKey: "nav.detection",
    phase: "Phase 3",
  },
];

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <MantineProvider theme={theme} defaultColorScheme="dark">
      <QueryClientProvider client={queryClient}>
        <EventsProvider>
          <BrowserRouter>
            <Routes>
              <Route element={<AppLayout />}>
                <Route index element={<DashboardPage />} />
                <Route path="/parts" element={<PartSelectPage />} />
                <Route path="/inspection" element={<InspectionPage />} />
                <Route path="/daily-check" element={<DailyCheckPage />} />
                <Route
                  path="/engineering/acquisition"
                  element={<AcquisitionPage />}
                />
                <Route path="/cameras" element={<CamerasPage />} />
                <Route
                  path="/engineering/calibration"
                  element={<CalibrationPage />}
                />
                <Route path="/io" element={<IoPage />} />
                <Route path="/system" element={<SystemPage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="/engineering/models" element={<ModelsPage />} />
                <Route path="/engineering/crop" element={<CropToolPage />} />
                <Route path="/results" element={<ResultsPage />} />
                <Route
                  path="/engineering/parts"
                  element={<PartsEditorPage />}
                />
                {PLANNED.map((p) => (
                  <Route
                    key={p.path}
                    path={p.path}
                    element={
                      <PlaceholderPage titleKey={p.titleKey} phase={p.phase} />
                    }
                  />
                ))}
                <Route path="*" element={<DashboardPage />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </EventsProvider>
      </QueryClientProvider>
    </MantineProvider>
  </StrictMode>,
);
