// A page that throws while drawing must never leave the station window blank: the error is shown with a reload
// button, the header and menu stay usable (the boundary sits around the page only), and moving to another page
// clears it (the layout keys it by the URL).
import { Alert, Button, Code, Group, Stack, Text } from "@mantine/core";
import { IconAlertTriangle, IconRefresh } from "@tabler/icons-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

import i18n from "@/i18n";

type Props = { children: ReactNode };
type State = { error: Error | null; stack: string };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, stack: "" };

  static getDerivedStateFromError(error: unknown): Partial<State> {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    this.setState({ stack: info.componentStack ?? "" });
    console.error("AIKENSA page error", error, info.componentStack); // eslint-disable-line no-console
  }

  render(): ReactNode {
    const { error, stack } = this.state;
    if (!error) return this.props.children;
    const t = i18n.t.bind(i18n);
    return (
      <Alert
        color="red"
        variant="light"
        icon={<IconAlertTriangle />}
        title={t("pageError.title")}
        m="md"
      >
        <Stack gap="sm">
          <Text size="sm">{t("pageError.help")}</Text>
          <Code
            block
            fz="xs"
            style={{ maxHeight: 260, overflow: "auto", whiteSpace: "pre-wrap" }}
          >
            {`${error.name}: ${error.message}${stack ? `\n${stack.trim().split("\n").slice(0, 8).join("\n")}` : ""}`}
          </Code>
          <Group>
            <Button
              leftSection={<IconRefresh size={16} />}
              onClick={() => window.location.reload()}
            >
              {t("pageError.reload")}
            </Button>
            <Button
              variant="default"
              onClick={() => this.setState({ error: null, stack: "" })}
            >
              {t("pageError.retry")}
            </Button>
          </Group>
        </Stack>
      </Alert>
    );
  }
}
