import "@mantine/core/styles.css";
import "./theme.css";
import "./i18n";

import { MantineProvider, createTheme, rem } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { hkBlue, hkRed } from "@/brand";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { AppLayout } from "@/components/AppLayout";
import { EngineeringGate } from "@/components/EngineeringLock";
import { EventsProvider } from "@/hooks/useEvents";
import { CalibrationPage } from "@/pages/CalibrationPage";
import { AcquisitionPage } from "@/pages/AcquisitionPage";
import { ResultsPage } from "@/pages/ResultsPage";
import { DailyCheckPage } from "@/pages/DailyCheckPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { InspectionPage } from "@/pages/InspectionPage";
import { AgcInspectionPage } from "@/pages/AgcInspectionPage";
import { AgcIoPage } from "@/pages/AgcIoPage";
import { AgcPartSelectPage } from "@/pages/AgcPartSelectPage";
import { AgcPartsEditorPage } from "@/pages/AgcPartsEditorPage";
import { AgcResultsPage } from "@/pages/AgcResultsPage";
import { useStatus } from "@/hooks/useStatus";
import { IoPage } from "@/pages/IoPage";
import { PartSelectPage } from "@/pages/PartSelectPage";
import { DetectionPage } from "@/pages/DetectionPage";
import { SetupPage } from "@/pages/SetupPage";
import { PlaceholderPage } from "@/pages/PlaceholderPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { PartsEditorPage } from "@/pages/PartsEditorPage";
import { ModelsPage } from "@/pages/ModelsPage";
import { SystemPage } from "@/pages/SystemPage";
import { HelpPage } from "@/pages/HelpPage";
import { ManualPrintPage } from "@/pages/ManualPrintPage";

// HIROSHIMA KASEI brand blue is the primary colour (src/brand.ts); OK / NG keep green / red.
const theme = createTheme({
  colors: { hkBlue, hkRed },
  primaryColor: "hkBlue",
  primaryShade: { light: 6, dark: 5 },
  fontFamily: "'Segoe UI', 'Yu Gothic UI', 'Meiryo', system-ui, sans-serif",
  defaultRadius: "md",
  // Text is two steps bigger than Mantine's default (xs 12 → 16 px … xl 20 → 24 px) so it reads well on the
  // line PCs; badges follow in theme.css. Controls keep Mantine's heights, which still fit the bigger text.
  fontSizes: {
    xs: rem(16),
    sm: rem(18),
    md: rem(20),
    lg: rem(22),
    xl: rem(24),
  },
  headings: {
    sizes: {
      h1: { fontSize: rem(40) },
      h2: { fontSize: rem(32) },
      h3: { fontSize: rem(27) },
      h4: { fontSize: rem(23) },
      h5: { fontSize: rem(21) },
      h6: { fontSize: rem(19) },
    },
  },
});

/** The AGC machine (branch agc) has its own 検査, 品番選択, 検査結果, I/O and part pages: the PLC drives a tray of 5
 * parts. Every other station gets the usual page. */
function ForStation({ agc, other }: { agc: React.ReactElement; other: React.ReactElement }) {
  const { data } = useStatus();
  if (!data) return null;
  return data.agc ? agc : other;
}

/** A page for both that shows other things on the AGC machine: not before it is known which one this is. */
const known = (page: React.ReactElement) => <ForStation agc={page} other={page} />;

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

// Future screens (see PROPOSAL.md §7): route exists so navigation and deep links work already.
const PLANNED: { path: string; titleKey: string; phase: string }[] = [];

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <MantineProvider theme={theme} defaultColorScheme="dark">
      <QueryClientProvider client={queryClient}>
        <EventsProvider>
          {/* last resort: an error outside a page (header, menu) still shows a message, never a blank window */}
          <ErrorBoundary>
            <BrowserRouter>
              <Routes>
                <Route path="/manual-print" element={<ManualPrintPage />} />
                <Route element={<AppLayout />}>
                  <Route path="/help" element={known(<HelpPage />)} />
                  <Route index element={<DashboardPage />} />
                  <Route path="/parts" element={<ForStation agc={<AgcPartSelectPage />} other={<PartSelectPage />} />} />
                  <Route path="/inspection" element={<ForStation agc={<AgcInspectionPage />} other={<InspectionPage />} />} />
                  <Route path="/daily-check" element={<ForStation agc={<Navigate to="/inspection" replace />} other={<DailyCheckPage />} />} />
                  <Route path="/results" element={<ForStation agc={<AgcResultsPage />} other={<ResultsPage />} />} />
                  {/* エンジニアモード: behind the password of 設定 → ロック */}
                  <Route element={<EngineeringGate />}>
                    <Route path="/engineering" element={<Navigate to="/engineering/setup" replace />} />
                    <Route
                      path="/engineering/acquisition"
                      element={known(<AcquisitionPage />)}
                    />
                    <Route
                      path="/cameras"
                      element={<Navigate to="/settings" replace />}
                    />
                    <Route
                      path="/engineering/calibration"
                      element={<ForStation agc={<Navigate to="/engineering/setup" replace />} other={<CalibrationPage />} />}
                    />
                    <Route path="/io" element={<ForStation agc={<AgcIoPage />} other={<IoPage />} />} />
                    <Route path="/system" element={<SystemPage />} />
                    <Route path="/settings" element={known(<SettingsPage />)} />
                    <Route path="/engineering/models" element={known(<ModelsPage />)} />
                    <Route path="/engineering/crop" element={<Navigate to="/engineering/parts?ptab=area" replace />} />
                    <Route
                      path="/engineering/detection"
                      element={<ForStation agc={<Navigate to="/engineering/setup" replace />} other={<DetectionPage />} />}
                    />
                    <Route path="/engineering/setup" element={<SetupPage />} />
                    <Route
                      path="/engineering/parts"
                      element={<ForStation agc={<AgcPartsEditorPage />} other={<PartsEditorPage />} />}
                    />
                    {PLANNED.map((p) => (
                      <Route
                        key={p.path}
                        path={p.path}
                        element={
                          <PlaceholderPage
                            titleKey={p.titleKey}
                            phase={p.phase}
                          />
                        }
                      />
                    ))}
                  </Route>
                  <Route path="*" element={<DashboardPage />} />
                </Route>
              </Routes>
            </BrowserRouter>
          </ErrorBoundary>
        </EventsProvider>
      </QueryClientProvider>
    </MantineProvider>
  </StrictMode>,
);
