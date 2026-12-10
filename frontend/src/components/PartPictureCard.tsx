// Picture of a part on the 品番選択 screen: upload for one variant or for every variant of the part file.
import { Alert, Badge, Box, Button, Card, FileButton, Group, Image, Stack, Text, Title } from "@mantine/core";
import { IconPhotoUp, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api, partPictureUrl, type PictureScope } from "@/api/client";
import { variantOf } from "@/parts";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function PartPictureCard({ recipeId }: { recipeId: string }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const parts = useQuery({ queryKey: ["parts"], queryFn: api.parts });
  const info = parts.data?.find((p) => p.id === recipeId);
  const variant = variantOf(recipeId);
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["parts"] });
    void qc.invalidateQueries({ queryKey: ["production-parts"] });
  };
  const upload = useMutation({
    mutationFn: ({ file, scope }: { file: File; scope: PictureScope }) => api.setPartPicture(recipeId, file, scope),
    onSuccess: done,
  });
  const remove = useMutation({ mutationFn: (scope: PictureScope) => api.deletePartPicture(recipeId, scope), onSuccess: done });
  const source = info?.thumbnail_source ?? null;
  const fromFile = source === "recipe";
  const pick = (scope: PictureScope) => (file: File | null) => file && upload.mutate({ file, scope });

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group gap="md" align="baseline" wrap="nowrap">
          <Title order={4} style={{ whiteSpace: "nowrap" }}>
            {t("parts.pictureTitle")}
          </Title>
          <Text size="sm" c="dimmed" style={{ flex: 1 }}>
            {t("parts.pictureHelp")}
          </Text>
          {source && <Badge variant="light">{t(`parts.pictureSource.${source}`)}</Badge>}
        </Group>
        <Group align="center" gap="lg" wrap="nowrap">
          <Box
            w={160}
            h={160}
            bg="dark.6"
            style={{ borderRadius: 8, overflow: "hidden", border: "1px solid var(--mantine-color-default-border)" }}
          >
            {info?.thumbnail ? (
              <Image src={partPictureUrl(recipeId, info.thumbnail)} w={160} h={160} fit="contain" />
            ) : (
              <Text c="dimmed" ta="center" pt={68} size="sm">
                {t("parts.noPicture")}
              </Text>
            )}
          </Box>
          <Stack gap="xs" style={{ flex: 1 }}>
            {fromFile && (
              <Alert color="blue" variant="light" py={6}>
                {t("parts.pictureInFile")}
              </Alert>
            )}
            <Group gap="xs">
              {variant && (
                <FileButton onChange={pick("variant")} accept="image/png,image/jpeg,image/webp,image/bmp">
                  {(props) => (
                    <Button {...props} leftSection={<IconPhotoUp size={16} />} disabled={fromFile} loading={upload.isPending}>
                      {t("parts.uploadVariant", { v: variant })}
                    </Button>
                  )}
                </FileButton>
              )}
              <FileButton onChange={pick("file")} accept="image/png,image/jpeg,image/webp,image/bmp">
                {(props) => (
                  <Button
                    {...props}
                    variant={variant ? "default" : "filled"}
                    leftSection={<IconPhotoUp size={16} />}
                    disabled={fromFile}
                    loading={upload.isPending}
                  >
                    {t(variant ? "parts.uploadAll" : "parts.upload")}
                  </Button>
                )}
              </FileButton>
              {(source === "variant" || source === "file") && (
                <Button
                  variant="subtle"
                  color="red"
                  leftSection={<IconTrash size={16} />}
                  loading={remove.isPending}
                  onClick={() => remove.mutate(source)}
                >
                  {t(source === "variant" ? "parts.removeVariant" : "parts.removeAll")}
                </Button>
              )}
            </Group>
          </Stack>
        </Group>
        {(upload.error || remove.error) && (
          <Text size="sm" c="red">
            {errText(upload.error ?? remove.error)}
          </Text>
        )}
      </Stack>
    </Card>
  );
}
