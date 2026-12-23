import { Box, Button, Group, Image, Modal, ScrollArea, SegmentedControl, Stack, Text, Title } from "@mantine/core";
import { IconBook2, IconFileTypePdf, IconPrinter, IconTool, IconUser } from "@tabler/icons-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useSearchParams } from "react-router-dom";
import { asDoc, asLang, manualImages, manualPdf, manualText, type ManualDoc } from "@/help/content";
import { headings, Markdown } from "@/help/markdown";
import { useStatus } from "@/hooks/useStatus";
import "@/help/manual.css";

/** 取扱説明書: the manual for workers (作業者向け) and engineers (エンジニア向け), in the UI language.
 * `?doc=engineer#calibration` opens a part at a section. */
export function HelpPage() {
  const { t, i18n } = useTranslation();
  const [params, setParams] = useSearchParams();
  const { hash } = useLocation();
  const doc = asDoc(params.get("doc"));
  const lang = asLang(i18n.language);
  const agc = !!useStatus().data?.agc; // its own worker manual, pictures and PDFs
  const md = manualText(doc, lang, agc);
  const toc = useMemo(() => headings(md).filter((h) => h.level === 2 || h.level === 3), [md]);
  const [zoom, setZoom] = useState<{ src: string; caption: string } | null>(null);
  const [active, setActive] = useState<string | null>(null);

  // a link with #section: scroll there once the text is on the page
  useEffect(() => {
    const id = decodeURIComponent(hash.replace(/^#/, ""));
    if (!id) {
      window.scrollTo({ top: 0 });
      return;
    }
    const timer = window.setTimeout(() => document.getElementById(id)?.scrollIntoView({ block: "start" }), 50);
    return () => window.clearTimeout(timer);
  }, [hash, doc, lang, agc]);

  // the section being read is marked in the table of contents
  useEffect(() => {
    const ids = toc.filter((h) => h.level === 2).map((h) => h.id);
    const onScroll = () => {
      let cur: string | null = ids[0] ?? null;
      for (const id of ids) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top < 140) cur = id;
      }
      setActive(cur);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [toc]);

  const setDoc = (d: ManualDoc) => setParams({ doc: d }, { replace: false });
  const go = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ block: "start", behavior: "smooth" });
    window.history.replaceState(null, "", `?doc=${doc}#${id}`);
  };

  return (
    <Stack gap="md">
      <Group justify="space-between" wrap="wrap" gap="sm">
        <Group gap="sm">
          <IconBook2 size={28} />
          <Title order={2}>{t("help.title")}</Title>
        </Group>
        <Group gap="sm">
          <SegmentedControl
            size="md"
            value={doc}
            onChange={(v) => setDoc(v as ManualDoc)}
            data={[
              {
                value: "worker",
                label: (
                  <Group gap={6} wrap="nowrap" justify="center">
                    <IconUser size={18} />
                    {t("help.worker")}
                  </Group>
                ),
              },
              {
                value: "engineer",
                label: (
                  <Group gap={6} wrap="nowrap" justify="center">
                    <IconTool size={18} />
                    {t("help.engineer")}
                  </Group>
                ),
              },
            ]}
          />
          <Button
            component="a"
            href={manualPdf(doc, lang, agc)}
            target="_blank"
            variant="light"
            leftSection={<IconFileTypePdf size={18} />}
          >
            {t("help.pdf")}
          </Button>
          <Button
            component="a"
            href={`/manual-print?doc=${doc}&lang=${lang}`}
            target="_blank"
            variant="default"
            leftSection={<IconPrinter size={18} />}
          >
            {t("help.print")}
          </Button>
        </Group>
      </Group>
      <Text c="dimmed" size="sm">
        {t(doc === "engineer" ? "help.engineerHelp" : agc ? "help.workerHelpAgc" : "help.workerHelp")}
      </Text>

      <Group align="flex-start" wrap="nowrap" gap="xl">
        <Box
          w={250}
          visibleFrom="md"
          style={{ position: "sticky", top: 76, flexShrink: 0, alignSelf: "flex-start" }}
        >
          <Text fw={700} size="sm" mb={6}>
            {t("help.contents")}
          </Text>
          <ScrollArea.Autosize mah="calc(100vh - 140px)" offsetScrollbars>
            <nav className="manual-toc">
              {toc.map((h) => (
                <a
                  key={h.id}
                  href={`#${h.id}`}
                  className={[h.level === 3 ? "sub" : "", active === h.id ? "active" : ""].join(" ")}
                  onClick={(e) => {
                    e.preventDefault();
                    go(h.id);
                  }}
                >
                  {h.text.replace(/\*\*|`/g, "")}
                </a>
              ))}
            </nav>
          </ScrollArea.Autosize>
        </Box>
        <Box className="manual" style={{ flex: 1, minWidth: 0 }} pb={120}>
          <Markdown
            md={md}
            imageBase={manualImages(lang, agc)}
            onImage={(src, caption) => setZoom({ src, caption })}
            labels={{
              note: t("help.note"),
              tip: t("help.tip"),
              warning: t("help.warning"),
              important: t("help.important"),
              caution: t("help.warning"),
            }}
          />
        </Box>
      </Group>

      <Modal opened={!!zoom} onClose={() => setZoom(null)} size="95%" title={zoom?.caption} centered>
        {zoom && <Image src={zoom.src} alt={zoom.caption} />}
      </Modal>
    </Stack>
  );
}
