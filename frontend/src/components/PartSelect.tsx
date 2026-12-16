// The box to choose a part, everywhere the same: a click empties it for a search (the part chosen now stays until
// another one is picked), and every word typed must be in the part's number, name, vehicle or file id, in any order.
import { type ComboboxItem, type OptionsFilter, Select, type SelectProps } from "@mantine/core";
import { IconSearch } from "@tabler/icons-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

// full-width letters of the Japanese input (８２８) are the same as 828
const plain = (s: string) => s.normalize("NFKC").toLowerCase();

/** Does every word of ``search`` stand in one of the texts? */
export function matches(search: string, ...texts: (string | null | undefined)[]) {
  const all = plain(texts.join(" "));
  return plain(search)
    .split(/\s+/)
    .every((w) => all.includes(w));
}

export const partFilter: OptionsFilter = ({ options, search }) =>
  (options as ComboboxItem[]).filter((o) => matches(search, o.label, o.value));

export function PartSelect({ data, value, placeholder, onFocus, onBlur, ...props }: Omit<SelectProps, "data"> & { data: ComboboxItem[] }) {
  const { t } = useTranslation();
  const label = data.find((o) => o.value === value)?.label ?? "";
  const [search, setSearch] = useState(label);
  const [active, setActive] = useState(false);
  const empty = () => search === label && setSearch("");
  return (
    <Select
      leftSection={<IconSearch size={16} />}
      nothingFoundMessage={t("parts.searchNone")}
      maxDropdownHeight={420}
      allowDeselect={false}
      {...props}
      searchable
      data={data}
      value={value}
      filter={partFilter}
      placeholder={active ? t("parts.search") : (placeholder ?? t("parts.search"))}
      searchValue={search}
      // typed right after a choice, without a click: a new search, not letters behind the part's name
      onSearchChange={(v) => setSearch(label && search === label && v !== label && v.startsWith(label) ? v.slice(label.length) : v)}
      onFocus={(e) => {
        setActive(true);
        empty();
        onFocus?.(e);
      }}
      onClick={empty}
      onOptionSubmit={(v) => setSearch(data.find((o) => o.value === v)?.label ?? "")}
      onBlur={(e) => {
        setActive(false);
        onBlur?.(e);
      }}
    />
  );
}
