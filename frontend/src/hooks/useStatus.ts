import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";

/** Station status; refreshed by events (see useEvents) and by a slow poll as a safety net. */
export function useStatus() {
  return useQuery({ queryKey: ["status"], queryFn: api.status, refetchInterval: 2000 });
}
