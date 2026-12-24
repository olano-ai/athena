"use client";

import { ApiContext, ApiError, createApi } from "@athena/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";

import { isUnreachable, ServerStatusProvider } from "@/components/server-status";
import { viewFetch } from "@/components/view-mode";

export function Providers({ children }: { children: React.ReactNode }) {
  const [api] = useState(() => createApi("", viewFetch));
  const [queryClient] = useState(() => new QueryClient({
        defaultOptions: {
          // A 4xx answer (not found, not allowed) will not change on a retry; show it at once.
          // While the server is away (a deploy), the banner takes over: one quick retry, then wait for it.
          queries: {
            staleTime: 30_000,
            retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < (isUnreachable(e) ? 1 : 3),
          },
        },
      }),);
  return (
    <ApiContext.Provider value={api}>
      <QueryClientProvider client={queryClient}>
        <ServerStatusProvider>{children}</ServerStatusProvider>
      </QueryClientProvider>
    </ApiContext.Provider>
  );
}
