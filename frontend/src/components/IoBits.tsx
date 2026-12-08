import { Badge, Group, Tooltip, UnstyledButton } from "@mantine/core";

interface Props {
  bits: boolean[];
  prefix: string;
  highlight?: number;
  onToggle?: (bit: number, value: boolean) => void;
}

/** Row of LED-style indicators, one per I/O bit. Clickable when `onToggle` is given (simulated I/O). */
export function IoBits({ bits, prefix, highlight, onToggle }: Props) {
  return (
    <Group gap={6}>
      {bits.map((on, i) => {
        const led = (
          <Badge
            size="lg"
            radius="sm"
            variant={on ? "filled" : "outline"}
            color={on ? "green" : i === highlight ? "blue" : "gray"}
            style={{ minWidth: 46, cursor: onToggle ? "pointer" : "default" }}
          >
            {prefix}
            {i}
          </Badge>
        );
        return onToggle ? (
          <Tooltip key={i} label={i === highlight ? "trigger" : `${prefix}${i}`}>
            <UnstyledButton onClick={() => onToggle(i, !on)}>{led}</UnstyledButton>
          </Tooltip>
        ) : (
          <span key={i}>{led}</span>
        );
      })}
    </Group>
  );
}
