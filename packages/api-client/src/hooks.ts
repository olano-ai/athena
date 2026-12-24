import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useState } from "react";

import type { Api, CampaignDetail, Me, ReelScope } from "./client";
import type { CampaignCompetitorsView, CompetitorsView } from "./client";

export const ApiContext = createContext<Api | null>(null);

export function useApi(): Api {
  const api = useContext(ApiContext);
  if (!api) throw new Error("Wrap the app in <ApiContext.Provider value={createApi()}>");
  return api;
}

const ME = ["auth", "me"] as const;

const newActionId = () => (typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `a-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`);

/**
 * A mutation a person waits on (ADR-0067): each run's request carries a fresh action id, returned
 * as `actionId`, so <AiProgress> can show its live steps and offer Cancel.
 */
function useTracked<V, R>(fn: (api: Api, v: V) => Promise<R>, onSuccess?: (r: R) => unknown) {
  const api = useApi();
  const [actionId, setActionId] = useState<string>(newActionId);
  const m = useMutation({
    mutationFn: (v: V) => {
      const id = newActionId();
      setActionId(id);
      return fn(api.withAction(id), v);
    },
    onSuccess,
  });
  return { ...m, actionId };
}

/** ADR-0060: a competitor's picture as a style reference for generated pictures. */
export function useCompetitorReference(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (postUrl: string) => api.competitorReference(clientId, postUrl),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["files", clientId] }),
  });
}

/** The run inspector (System health): recent runs, and one run in full, refreshed while open. */
export function useRunInspector(runId: string | null) {
  const api = useApi();
  return {
    runs: useQuery({ queryKey: ["ops-runs"], queryFn: () => api.recentRuns(), refetchInterval: 15_000 }),
    run: useQuery({ queryKey: ["ops-run", runId], queryFn: () => api.inspectRun(runId as string), enabled: Boolean(runId), refetchInterval: 5_000 }),
  };
}

/** The live steps of a tracked request, polled every second while it runs. */
export function useActionView(actionId: string, running: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ["action", actionId],
    queryFn: () => api.actionView(actionId),
    enabled: running,
    retry: false,
    refetchInterval: running ? 1000 : false,
  });
}

export function useMe() {
  const api = useApi();
  return useQuery({ queryKey: ME, queryFn: () => api.me(), retry: false });
}

export function useSignIn() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { username: string; password: string }) => api.signIn(v.username, v.password),
    onSuccess: (me: Me) => qc.setQueryData(ME, me),
  });
}

export function useSignOut() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.signOut(),
    onSuccess: () => qc.setQueryData(ME, null),
  });
}

/** First-run setup: make the first admin and sign them in (ADR-0080). */
export function useSetUp() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { email: string; display_name: string; password: string }) => api.setUp(b),
    onSuccess: (me: Me) => {
      qc.setQueryData(ME, me);
      void qc.invalidateQueries({ queryKey: ["auth-methods"] });
    },
  });
}

/** An invite or reset link: who it is for, and choosing the password. */
export function useAccountLink(token: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return {
    info: useQuery({ queryKey: ["account-link", token], queryFn: () => api.accountLink(token as string), enabled: !!token, retry: false }),
    choose: useMutation({
      mutationFn: (password: string) => api.setPassword(token as string, password),
      onSuccess: (me: Me) => qc.setQueryData(ME, me),
    }),
  };
}

const PROVIDERS = ["settings", "providers"] as const;

export function useProviders() {
  const api = useApi();
  return useQuery({ queryKey: PROVIDERS, queryFn: () => api.providers() });
}

export function useSetProviderKey() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { provider: string; value: string }) => api.setProviderKey(v.provider, v.value),
    onSuccess: () => {
      // Which models are available depends on keys; refresh that in the background, not before the form resets.
      void qc.invalidateQueries({ queryKey: ["settings", "models"] });
      return qc.invalidateQueries({ queryKey: PROVIDERS });
    },
  });
}

export function useRemoveProviderKey() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (provider: string) => api.removeProviderKey(provider),
    onSuccess: () => qc.invalidateQueries({ queryKey: PROVIDERS }),
  });
}

export function useChooseKey() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { provider: string; use: "env" | "console" }) => api.chooseKey(v.provider, v.use),
    onSuccess: () => qc.invalidateQueries({ queryKey: PROVIDERS }),
  });
}

export function useTestProvider() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { provider: string; which?: "env" | "console" }) => api.testProvider(v.provider, v.which),
    onSettled: () => qc.invalidateQueries({ queryKey: PROVIDERS }),
  });
}

const MODELS = ["settings", "models"] as const;

export function useModelSettings() {
  const api = useApi();
  return useQuery({ queryKey: MODELS, queryFn: () => api.modelSettings() });
}

export function useSaveModels() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { routes: Record<string, { primary: string; fallbacks: string[] }>; note?: string }) =>
      api.saveModels(v.routes, v.note),
    onSuccess: (data) => qc.setQueryData(MODELS, data),
  });
}

export function useRestoreModels() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (versionId: number) => api.restoreModels(versionId),
    onSuccess: (data) => qc.setQueryData(MODELS, data),
  });
}

const CLIENTS = ["clients"] as const;

export function useTeam() {
  const api = useApi();
  const qc = useQueryClient();
  return {
    list: useQuery({ queryKey: ["team"], queryFn: () => api.team() }),
    assign: useMutation({
      mutationFn: (b: { userId: string; clientIds: string[] }) => api.assignClients(b.userId, b.clientIds),
      onSuccess: () => void qc.invalidateQueries({ queryKey: ["team"] }),
    }),
    add: useMutation({
      mutationFn: (b: { email: string; display_name: string; role: "admin" | "approver" | "producer" }) => api.addMember(b),
      onSuccess: () => void qc.invalidateQueries({ queryKey: ["team"] }),
    }),
    change: useMutation({
      mutationFn: (b: { userId: string; body: Parameters<Api["changeMember"]>[1] }) => api.changeMember(b.userId, b.body),
      onSuccess: () => void qc.invalidateQueries({ queryKey: ["team"] }),
    }),
    link: useMutation({
      mutationFn: (userId: string) => api.memberLink(userId),
      onSuccess: () => void qc.invalidateQueries({ queryKey: ["team"] }),
    }),
  };
}

/** Active staff names for the review-stage pickers (ADR-0042). */
export function usePeople() {
  const api = useApi();
  return useQuery({ queryKey: ["team", "people"], queryFn: () => api.people(), staleTime: 60_000 });
}

export function useSuggestions(clientId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["suggestions", clientId],
    queryFn: () => api.suggestions(clientId!),
    enabled: Boolean(clientId),
    refetchInterval: 30_000,
  });
  return {
    list,
    dismiss: useMutation({
      mutationFn: (b: { key: string; mode: "later" | "never" }) => api.dismissSuggestion({ ...b, client_id: clientId }),
      onSuccess: () => qc.invalidateQueries({ queryKey: ["suggestions", clientId] }),
    }),
  };
}

/** ADR-0061: the client's competitor reads, and one read's evidence, for the social research panel. */
export function useCompetitorReads(clientId: string, campaignId?: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ["competitor-reads", clientId, campaignId ?? null],
    queryFn: () => api.competitorReads(clientId, campaignId),
  });
}

/** ADR-0075: a campaign's own competitors (null: none asked for), polled while a campaign read runs. */
export function useCampaignCompetitors(campaignId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  const key = ["campaign-competitors", campaignId];
  const set = (v: CampaignCompetitorsView) => qc.setQueryData(key, v);
  const view = useQuery({
    queryKey: key,
    queryFn: () => api.campaignCompetitors(campaignId!),
    enabled: Boolean(campaignId),
    refetchInterval: (q) => (q.state.data && COMPETITOR_WORKING.has(q.state.data.state ?? "") ? 5000 : false),
  });
  return {
    view,
    save: useMutation({ mutationFn: (b: Parameters<Api["saveCampaignCompetitors"]>[1]) => api.saveCampaignCompetitors(campaignId!, b), onSuccess: set }),
    collect: useMutation({ mutationFn: () => api.collectCampaignCompetitors(campaignId!), onSuccess: set }),
  };
}

const ANALYSING = new Set(["created", "analysing", "breaking_down", "landscaping"]);

/** The latest "Analyse patterns with AI" run, polled while it works; starting one shows its steps at once. */
export function useCompetitorAnalysis(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const view = useQuery({
    queryKey: ["competitor-analysis", clientId],
    queryFn: () => api.competitorAnalysis(clientId),
    refetchInterval: (q) => (q.state.data && ANALYSING.has(q.state.data.state) ? 4000 : false),
  });
  const start = useMutation({
    mutationFn: (landscapeId: string) => api.analyseRead(clientId, landscapeId),
    onSuccess: (v) => qc.setQueryData(["competitor-analysis", clientId], v),
  });
  return { view, start, working: Boolean(view.data && ANALYSING.has(view.data.state)) || start.isPending };
}

export function useCompetitorRead(clientId: string, landscapeId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ["competitor-read", clientId, landscapeId],
    queryFn: () => api.competitorRead(clientId, landscapeId!),
    enabled: Boolean(landscapeId),
    staleTime: Infinity, // a read never changes
  });
}

/** The states of a competitor read while it works (ADR-0061, ADR-0010): the page polls until it is ready. */
const COMPETITOR_WORKING = new Set(["created", "collecting", "reading_sites", "reading_ads", "analysing", "breaking_down", "landscaping"]);

export function useCompetitors(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const set = (v: CompetitorsView) => qc.setQueryData(["competitors", clientId], v);
  const view = useQuery({
    queryKey: ["competitors", clientId],
    queryFn: () => api.competitors(clientId),
    refetchInterval: (q) => (q.state.data && COMPETITOR_WORKING.has(q.state.data.state ?? "") ? 5000 : false),
  });
  return {
    view,
    save: useMutation({ mutationFn: (b: Parameters<Api["saveCompetitors"]>[1]) => api.saveCompetitors(clientId, b), onSuccess: set }),
    collect: useMutation({ mutationFn: () => api.collectCompetitors(clientId), onSuccess: set }),
    suggest: useMutation({ mutationFn: () => api.suggestCompetitors(clientId) }),
  };
}

export function useClients() {
  const api = useApi();
  return useQuery({ queryKey: CLIENTS, queryFn: () => api.clients() });
}

export function useClient(id: string | null) {
  const api = useApi();
  return useQuery({ queryKey: ["clients", id], queryFn: () => api.client(id as string), enabled: Boolean(id) });
}

export function useCreateClient() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["createClient"]>[0]) => api.createClient(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: CLIENTS }),
  });
}

export function useUpdateClient(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["updateClient"]>[1]) => api.updateClient(id, body),
    onSuccess: (c) => {
      qc.setQueryData(["clients", id], c);
      return qc.invalidateQueries({ queryKey: CLIENTS, exact: true });
    },
  });
}

export function useFiles(clientId: string | null) {
  const api = useApi();
  return useQuery({ queryKey: ["files", clientId], queryFn: () => api.files(clientId as string), enabled: Boolean(clientId) });
}

export function useUploadFile(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { file: File; purpose: Parameters<Api["uploadFile"]>[2]; rightsAttested?: boolean; showsPeople?: boolean | null; peopleConsent?: boolean }) =>
      api.uploadFile(clientId, v.file, v.purpose, { rightsAttested: v.rightsAttested, showsPeople: v.showsPeople, peopleConsent: v.peopleConsent }),
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: ["files", clientId] }), qc.invalidateQueries({ queryKey: ["clients", clientId] })]),
  });
}

/** Photo import (ADR-0069): suggestions from the website and connected accounts, and the import. */
export function usePhotoImport(clientId: string, enabled: boolean) {
  const api = useApi();
  const qc = useQueryClient();
  return {
    suggestions: useQuery({ queryKey: ["photo-suggestions", clientId], queryFn: () => api.photoSuggestions(clientId), enabled }),
    importPhotos: useMutation({
      mutationFn: (b: Parameters<Api["importPhotos"]>[1]) => api.importPhotos(clientId, b),
      onSuccess: () =>
        Promise.all([
          qc.invalidateQueries({ queryKey: ["files", clientId] }),
          qc.invalidateQueries({ queryKey: ["photo-suggestions", clientId] }),
          qc.invalidateQueries({ queryKey: ["clients", clientId] }),
        ]),
    }),
  };
}

export function useDeleteFile(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (fileId: string) => api.deleteFile(fileId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["files", clientId] }),
  });
}

export function useCampaigns(clientId: string | null) {
  const api = useApi();
  return useQuery({ queryKey: ["campaigns", clientId], queryFn: () => api.campaigns(clientId as string), enabled: Boolean(clientId) });
}

const SETTLED = new Set(["ready", "needs_attention", "blocked", "cancelled"]);
const PLAN_WORKING = new Set(["researching", "directing", "strategising", "calendaring", "planning", "humanising", "writing_posts", "producing", "assembling", "exporting"]);

/** A campaign; polls every 3 s while its plan is being made. */
export function useCampaign(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ["campaign", id],
    queryFn: () => api.campaign(id as string),
    enabled: Boolean(id),
    refetchInterval: (q) => {
      const plan = q.state.data?.plan;
      if (!plan) return false;
      const making = (plan.concepts ?? []).some((v) => (v.items ?? []).some((i) => !SETTLED.has(i.state)));
      return PLAN_WORKING.has(plan.state) || making ? 3000 : false;
    },
  });
}

export function usePlanCampaign(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["planCampaign"]>[1]) => api.planCampaign(id, body),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

export function useSpend(month: string | null) {
  const api = useApi();
  return useQuery({ queryKey: ["spend", month], queryFn: () => api.spend(month ?? undefined) });
}

export function useSetBudget() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { clientId?: string; campaignId?: string; month: string; amountUsd: number | null }) =>
      b.campaignId ? api.setCampaignBudget(b.campaignId, b.amountUsd) : api.setClientBudget(b.clientId as string, b.month, b.amountUsd),
    onSuccess: (v, b) => {
      qc.setQueryData(["spend", b.month], v);
      void qc.invalidateQueries({ queryKey: ["overview"] });
    },
  });
}

export function useSetAgencyCap() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { month: string; amountUsd: number | null }) => api.setAgencyCap(v.amountUsd),
    onSuccess: (v, b) => qc.setQueryData(["spend", b.month], v),
  });
}

export function useReadFeedback(id: string) {
  return useTracked((a, b: { text: string; fileIds: string[] }) => a.readFeedback(id, b.text, b.fileIds));
}

export function useConfirmFeedback(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({ mutationFn: (b: Parameters<Api["confirmFeedback"]>[1]) => api.confirmFeedback(id, b), onSuccess: (c) => qc.setQueryData(["campaign", c.id], c) });
}

export function useSplitRound(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { number: number; conceptIds: string[]; outcome?: "include" | "billable" | "admin" | "decline" | null }) => api.splitRound(id, b.number, b.conceptIds, b.outcome ?? null),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

export function useCloseRound(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({ mutationFn: (n: number) => api.closeRound(id, n), onSuccess: (c) => qc.setQueryData(["campaign", c.id], c) });
}

export function useProposeEdit(itemId: string) {
  return useTracked((a, b: { message: string; fileIds: string[] }) => a.proposeEdit(itemId, b.message, b.fileIds));
}

/** Apply an edit or restore a version; refreshes the post set or campaign it belongs to. */
export function useVideoInfo() {
  const api = useApi();
  return useQuery({ queryKey: ["video-info"], queryFn: () => api.videoInfo(), staleTime: 300_000 });
}

/** Higgsfield's price for a clip of this length and sound; asked again when either changes. */
export function useVideoPrice(itemId: string, duration: number, sound: boolean, enabled: boolean, purpose: "draft" | "final" = "draft") {
  const api = useApi();
  return useQuery({
    queryKey: ["video-price", itemId, duration, sound, purpose],
    queryFn: () => api.priceVideo(itemId, { duration, sound, purpose, motion: "A slow push in" }),
    enabled,
    staleTime: 600_000,
    retry: false,
  });
}

export function useMakeVideo(itemId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["makeVideo"]>[1]) => api.makeVideo(itemId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["post-set"] });
      void qc.invalidateQueries({ queryKey: ["campaign"] });
    },
  });
}

export function useReelInfo() {
  const api = useApi();
  return useQuery({ queryKey: ["reel-info"], queryFn: () => api.reelInfo(), staleTime: 300_000 });
}

/** Higgsfield's price for each shot of a reel; asked again when the shots change. */
export function useReelPrice(scope: ReelScope, body: Parameters<Api["priceReel"]>[1], enabled: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ["reel-price", scope, body],
    queryFn: () => api.priceReel(scope, body),
    enabled,
    staleTime: 600_000,
    retry: false,
  });
}

/** A reel was started or a shot made again: the page showing its steps looks again. */
function reelsChanged(qc: ReturnType<typeof useQueryClient>) {
  void qc.invalidateQueries({ queryKey: ["post-set"] });
  void qc.invalidateQueries({ queryKey: ["campaign"] });
}

export function useMakeReel(scope: ReelScope) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["makeReel"]>[1]) => api.makeReel(scope, body),
    onSuccess: () => reelsChanged(qc),
  });
}

/** Higgsfield's price for making one stopped shot again; shown before the button starts anything. */
export function useShotAgainPrice(scope: ReelScope, reelId: string, index: number, enabled: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ["shot-again-price", scope, reelId, index],
    queryFn: () => api.priceShotAgain(scope, reelId, index),
    enabled,
    staleTime: 60_000,
    retry: false,
  });
}

/** Make one stopped shot of a reel again; the other shots are kept. */
export function useRetryShot(scope: ReelScope, reelId: string, index: number) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.retryShot(scope, reelId, index),
    onSuccess: () => reelsChanged(qc),
  });
}

export function usePresetsInfo() {
  const api = useApi();
  return useQuery({ queryKey: ["presets-info"], queryFn: () => api.presetsInfo(), staleTime: 300_000 });
}

export function useBatchPrice(itemId: string, count: number, enabled: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ["batch-price", itemId, count],
    queryFn: () => api.priceBatch(itemId, { count, use: "more_options" }),
    enabled,
    staleTime: 600_000,
    retry: false,
  });
}

export function useMakeBatch(itemId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (count: number) => api.makeBatch(itemId, { count, use: "more_options" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["post-set"] }),
  });
}

export function usePickBatch(itemId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { batchId: string; index: number }) => api.pickBatch(itemId, v.batchId, v.index),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["post-set"] }),
  });
}

export function useOpsHealth(hours = 24) {
  const api = useApi();
  return useQuery({ queryKey: ["ops-health", hours], queryFn: () => api.opsHealth(hours), refetchInterval: 60_000 });
}

/** ADR-0044 queue actions on one stopped thing: try again, cancel, handled. */
export function useQueueActions() {
  const api = useApi();
  const qc = useQueryClient();
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["ops-health"] });
    void qc.invalidateQueries({ queryKey: ["campaign"] });
  };
  return {
    retryRun: useMutation({ mutationFn: (runId: string) => api.retryRun(runId), onSuccess: done }),
    retryItem: useMutation({ mutationFn: (itemId: string) => api.retryItem(itemId), onSuccess: done }),
    cancel: useMutation({ mutationFn: (runId: string) => api.cancelRun(runId), onSuccess: done }),
    handled: useMutation({ mutationFn: (key: string) => api.markHandled(key), onSuccess: done }),
  };
}

export function useAutoDigest(clientId: string) {
  const api = useApi();
  return useQuery({ queryKey: ["auto-digest", clientId], queryFn: () => api.autoDigest(clientId) });
}

export function useSchedule(clientId: string | null = null) {
  const api = useApi();
  return useQuery({ queryKey: ["schedule", clientId], queryFn: () => api.schedule(clientId ?? undefined) });
}

export function usePublishNow() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.publishNow(id),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["schedule"] }),
  });
}

/** ADR-0074: the signed-in person's own Higgsfield account through MCP. */
export function useHiggsfield(withTools = false) {
  const api = useApi();
  const qc = useQueryClient();
  const refresh = () => void qc.invalidateQueries({ queryKey: ["higgsfield"] });
  const status = useQuery({ queryKey: ["higgsfield"], queryFn: () => api.higgsfield() });
  return {
    status,
    tools: useQuery({ queryKey: ["higgsfield", "tools"], queryFn: () => api.higgsfieldTools(), enabled: withTools && Boolean(status.data?.connected) }),
    connect: useMutation({ mutationFn: () => api.connectHiggsfield() }),
    disconnect: useMutation({ mutationFn: () => api.disconnectHiggsfield(), onSuccess: refresh }),
  };
}

export function useScheduleOnMeta() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.scheduleOnMeta(id),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["schedule"] }),
  });
}

export function useMetaConnection(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const refresh = () => void qc.invalidateQueries({ queryKey: ["meta", clientId] });
  return {
    status: useQuery({ queryKey: ["meta", clientId], queryFn: () => api.metaConnection(clientId) }),
    connect: useMutation({ mutationFn: (b: Parameters<Api["connectMeta"]>[1]) => api.connectMeta(clientId, b), onSuccess: refresh }),
    disconnect: useMutation({ mutationFn: () => api.disconnectMeta(clientId), onSuccess: refresh }),
  };
}

export function useSetPostState() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { id: string; body: Parameters<Api["setPostState"]>[1] }) => api.setPostState(b.id, b.body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["schedule"] }),
  });
}

export function useOutOfDate(clientId: string | null) {
  const api = useApi();
  return useQuery({ queryKey: ["out-of-date", clientId], queryFn: () => api.outOfDate(clientId as string), enabled: Boolean(clientId) });
}

export function useResolveOutOfDate(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["out-of-date", clientId] });
    void qc.invalidateQueries({ queryKey: ["post-set"] });
    void qc.invalidateQueries({ queryKey: ["campaign"] });
  };
  return {
    regenerate: useMutation({
      mutationFn: (b: { ids: string[] | null; total: number }) => api.regenerate(clientId, b.ids, b.total),
      onSuccess: refresh,
    }),
    keep: useMutation({
      mutationFn: (b: { ids: string[]; reason: string }) => api.keepAsIs(clientId, b.ids, b.reason),
      onSuccess: (v) => {
        qc.setQueryData(["out-of-date", clientId], v);
        refresh();
      },
    }),
  };
}

/** Try a failed picture again (optionally with another photo); refreshes the post set or campaign. */
export function useRetryItem(itemId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (photoFileId?: string | null) => api.retryItem(itemId, photoFileId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["post-set"] });
      void qc.invalidateQueries({ queryKey: ["campaign"] });
    },
  });
}

export function useApplyEdit(itemId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["post-set"] });
    void qc.invalidateQueries({ queryKey: ["campaign"] });
  };
  return {
    apply: useMutation({ mutationFn: (plan: Parameters<Api["applyEdit"]>[1]) => api.applyEdit(itemId, plan), onSuccess: refresh }),
    restore: useMutation({ mutationFn: () => api.restoreVersion(itemId), onSuccess: refresh }),
    regenerate: useMutation({ mutationFn: () => api.regenerateItem(itemId), onSuccess: refresh }),
  };
}

export function useDecideConcept(id: string) {
  const qc = useQueryClient();
  // An "edit" decision asks the AI to revise the post, so it is tracked (ADR-0067).
  return useTracked(
    (a, { conceptId, body }: { conceptId: string; body: Parameters<Api["decideConcept"]>[2] }) => a.decideConcept(id, conceptId, body),
    (c) => qc.setQueryData(["campaign", c.id], c),
  );
}

export function useReopenConcept(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ conceptId, body }: { conceptId: string; body: Parameters<Api["reopenConcept"]>[2] }) => api.reopenConcept(id, conceptId, body),
    onSuccess: (c) => {
      qc.setQueryData(["campaign", c.id], c);
      void qc.invalidateQueries({ queryKey: ["schedule"] });
    },
  });
}

export function useLocalise(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  const done = (c: CampaignDetail) => qc.setQueryData(["campaign", c.id], c);
  return {
    copy: useTracked((a, b: { conceptId: string; language: "zh" | "ms" | "ta" }) => a.localiseConcept(id, b.conceptId, b.language), done),
    pictures: useMutation({ mutationFn: (b: { conceptId: string; language: "zh" | "ms" | "ta" }) => api.localisedPictures(id, b.conceptId, b.language), onSuccess: done }),
    all: useTracked((a, language: "zh" | "ms" | "ta") => a.localiseAll(id, language), done),
  };
}

export function usePlanMonth(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({ mutationFn: (month: string) => api.planMonth(id, month), onSuccess: (c) => qc.setQueryData(["campaign", c.id], c) });
}

export function useApproveGateOne(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({ mutationFn: (body?: Parameters<Api["approveGateOne"]>[1]) => api.approveGateOne(id, body), onSuccess: (c) => qc.setQueryData(["campaign", c.id], c) });
}

/** What each way of paying for a campaign's pictures would spend, before Gate 1 is approved (ADR-0028). */
export function useFundingOptions(campaignId: string, enabled = true) {
  const api = useApi();
  return useQuery({ queryKey: ["funding", campaignId], queryFn: () => api.fundingOptions(campaignId), enabled, staleTime: 30_000 });
}

export function useMyFunding() {
  const api = useApi();
  return useQuery({ queryKey: ["my-funding"], queryFn: () => api.myFunding(), staleTime: 30_000 });
}

/** A picture that stopped on a Higgsfield plan continues on the agency's account, by a person's choice. */
export function useContinueOnAgency(itemId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.continueOnAgency(itemId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["post-set"] });
      void qc.invalidateQueries({ queryKey: ["campaign"] });
    },
  });
}

export function useExportCampaign(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.exportCampaign(id), onSuccess: (c) => qc.setQueryData(["campaign", c.id], c) });
}

export function useStepVersions(id: string, step: "alignment" | "strategy" | "calendar", enabled: boolean) {
  const api = useApi();
  const qc = useQueryClient();
  return {
    list: useQuery({ queryKey: ["versions", id, step], queryFn: () => api.stepVersions(id, step), enabled }),
    restore: useMutation({
      mutationFn: (version: number) => api.restoreStepVersion(id, step, version),
      onSuccess: (c) => {
        qc.setQueryData(["campaign", c.id], c);
        void qc.invalidateQueries({ queryKey: ["versions", id, step] });
      },
    }),
  };
}

export function useRewriteCaptions(id: string) {
  const qc = useQueryClient();
  return useTracked(
    (a, b: { conceptId: string; instructions: string }) => a.rewriteCaptions(id, b.conceptId, b.instructions),
    (c) => qc.setQueryData(["campaign", c.id], c),
  );
}

export function useEditPlanStep(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { step: "directions" | "strategy" | "calendar"; body: Record<string, unknown> }) => api.editPlanStep(id, b.step, b.body),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

export function useConfirmAlignment(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (alignment: Parameters<Api["confirmAlignment"]>[1]) => api.confirmAlignment(id, alignment),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

export function usePickStrategy(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["pickStrategy"]>[1]) => api.pickStrategy(id, body),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

/** Regenerate one plan step (ADR-0063). */
export function useRerunStep(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["rerunStep"]>[1]) => api.rerunStep(id, body),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

export function useCampaignFromBrief(clientId: string) {
  const qc = useQueryClient();
  return useTracked(
    (a, body: Parameters<Api["campaignFromBrief"]>[1]) => a.campaignFromBrief(clientId, body),
    (c) => {
      qc.setQueryData(["campaign", c.id], c);
      void qc.invalidateQueries({ queryKey: ["campaigns", clientId] });
    },
  );
}

export function useConfirmBrief(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["confirmBrief"]>[1]) => api.confirmBrief(id, body),
    onSuccess: (c) => {
      qc.setQueryData(["campaign", c.id], c);
      void qc.invalidateQueries({ queryKey: ["campaigns", c.client_id] });
    },
  });
}

const BUILDING = new Set(["created", "crawling", "measuring", "analysing_social", "interpreting"]);

/** The client's brand library; polls every 3 s while a build is running. */
export function useBrandLibrary(clientId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ["brand-library", clientId],
    queryFn: () => api.brandLibrary(clientId as string),
    enabled: Boolean(clientId),
    refetchInterval: (q) => (q.state.data?.build && BUILDING.has(q.state.data.build.state) ? 3000 : false),
  });
}

export function useBuildBrandLibrary(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.buildBrandLibrary(clientId),
    onSuccess: (v) => qc.setQueryData(["brand-library", clientId], v),
  });
}

export function useConfirmBrandLibrary(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (library: Parameters<Api["confirmBrandLibrary"]>[1]) => api.confirmBrandLibrary(clientId, library),
    onSuccess: (v) => {
      qc.setQueryData(["brand-library", clientId], v);
      void qc.invalidateQueries({ queryKey: ["out-of-date", clientId] });
    },
  });
}

export function useAuthMethods() {
  const api = useApi();
  return useQuery({ queryKey: ["auth-methods"], queryFn: () => api.authMethods(), staleTime: 300_000 });
}

export function useUpdateFile(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; body: Parameters<Api["updateFile"]>[1] }) => api.updateFile(v.id, v.body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["files", clientId] }),
  });
}

export function useLayouts(clientId: string | null = null) {
  const api = useApi();
  return useQuery({ queryKey: ["layouts", clientId], queryFn: () => api.layouts(clientId), staleTime: 60_000 });
}

export function useLayoutKit(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return {
    kit: useQuery({ queryKey: ["layout-kit", clientId], queryFn: () => api.layoutKit(clientId) }),
    save: useMutation({
      mutationFn: (kit: Parameters<Api["saveLayoutKit"]>[1]) => api.saveLayoutKit(clientId, kit),
      onSuccess: (v) => {
        qc.setQueryData(["layout-kit", clientId], v);
        void qc.invalidateQueries({ queryKey: ["layouts"] });
      },
    }),
  };
}

export function useGenerationInfo() {
  const api = useApi();
  return useQuery({ queryKey: ["generation"], queryFn: () => api.generationInfo(), staleTime: 60_000 });
}

export function useCreatePosts(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["createPosts"]>[1]) => api.createPosts(clientId, body),
    onSuccess: (p) => {
      qc.setQueryData(["post-set", p.id], p);
      void qc.invalidateQueries({ queryKey: ["posts", clientId] });
    },
  });
}

export function usePosts(clientId: string | null) {
  const api = useApi();
  return useQuery({ queryKey: ["posts", clientId], queryFn: () => api.posts(clientId as string), enabled: Boolean(clientId) });
}

/** One set of posts; polls every 2 s while its items are being made. */
export function usePostSet(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ["post-set", id],
    queryFn: () => api.postSet(id as string),
    enabled: Boolean(id),
    refetchInterval: (q) => {
      const d = q.state.data;
      if (!d) return false;
      return d.state === "producing" || d.state === "created" || d.state === "assembling" || d.items.some((i) => !SETTLED.has(i.state)) ? 2000 : false;
    },
  });
}

export function useApprovePosts(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.approvePosts(id),
    onSuccess: (p) => {
      qc.setQueryData(["post-set", p.id], p);
      void qc.invalidateQueries({ queryKey: ["posts", p.client_id] });
    },
  });
}

export function useAddPastedText(clientId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<Api["addPastedText"]>[1]) => api.addPastedText(clientId, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["files", clientId] }),
  });
}

export function useTidyText(clientId: string) {
  return useTracked((a, text: string) => a.tidyText(clientId, text));
}

export function useCampaignAssets(campaignId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const done = (c: Awaited<ReturnType<Api["campaign"]>>) => qc.setQueryData(["campaign", c.id], c);
  return {
    add: useMutation({ mutationFn: (body: Parameters<Api["addCampaignAssets"]>[1]) => api.addCampaignAssets(campaignId, body), onSuccess: done }),
    remove: useMutation({ mutationFn: (fileId: string) => api.removeCampaignAsset(campaignId, fileId), onSuccess: done }),
  };
}

export function useSuggestBrief(campaignId: string) {
  return useTracked((a, brief: Parameters<Api["suggestBrief"]>[1]) => a.suggestBrief(campaignId, brief));
}

export function useDeletedCampaigns(clientId: string | null, enabled: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ["campaigns", clientId, "deleted"],
    queryFn: () => api.campaigns(clientId as string, true),
    enabled: Boolean(clientId) && enabled,
  });
}

export function useDeleteCampaign() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteCampaign(id),
    onSuccess: (c) => void qc.invalidateQueries({ queryKey: ["campaigns", c.client_id] }),
  });
}

export function useResumeCampaign() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.resumeCampaign(id),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

export function useCampaignReview(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: "none" | "gate_2" | "gate_1_and_2" | null) => api.setCampaignReview(id, v),
    onSuccess: (c) => qc.setQueryData(["campaign", c.id], c),
  });
}

export function useRestoreCampaign() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.restoreCampaign(id),
    onSuccess: (c) => void qc.invalidateQueries({ queryKey: ["campaigns", c.client_id] }),
  });
}

export function useOverview() {
  const api = useApi();
  return useQuery({ queryKey: ["overview"], queryFn: () => api.overview(), staleTime: 15_000 });
}

export const ASSISTANT = ["assistant"] as const;

/** Save what became of a proposal and update that message in the cached conversation. */
export function useRecordAssistantOutcome() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; outcome: Parameters<Api["recordAssistantOutcome"]>[1] }) => api.recordAssistantOutcome(v.id, v.outcome),
    onSuccess: (m) =>
      qc.setQueryData(ASSISTANT, (t: Awaited<ReturnType<Api["assistantThread"]>> | undefined) =>
        t ? { ...t, messages: t.messages.map((x) => (x.id === m.id ? m : x)) } : t,
      ),
  });
}

const WEB_SEARCH = ["settings", "web-search"] as const;

export function useWebSearchSettings() {
  const api = useApi();
  return useQuery({ queryKey: WEB_SEARCH, queryFn: () => api.webSearchSettings() });
}

export function useSetWebSearchOrder() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (order: Parameters<Api["setWebSearchOrder"]>[0]) => api.setWebSearchOrder(order),
    onSuccess: (s) => qc.setQueryData(WEB_SEARCH, s),
  });
}

const INTEGRATIONS = ["settings", "integrations"] as const;
const HOOKS = ["settings", "webhooks"] as const;
const DELIVERIES = ["settings", "webhook-deliveries"] as const;
const KEYS = ["settings", "api-keys"] as const;

/** Webhooks, API keys and the two switches (ADR-0018). Admin only. */
export function useIntegrations() {
  const api = useApi();
  const qc = useQueryClient();
  return {
    status: useQuery({ queryKey: INTEGRATIONS, queryFn: () => api.integrations() }),
    setSwitch: useMutation({
      mutationFn: (v: Parameters<Api["setIntegrations"]>[0]) => api.setIntegrations(v),
      onSuccess: (s) => qc.setQueryData(INTEGRATIONS, s),
    }),
  };
}

export function useWebhooks(selected: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: HOOKS });
    void qc.invalidateQueries({ queryKey: DELIVERIES });
  };
  return {
    endpoints: useQuery({ queryKey: HOOKS, queryFn: () => api.webhookEndpoints() }),
    deliveries: useQuery({ queryKey: [...DELIVERIES, selected], queryFn: () => api.webhookDeliveries(selected ?? undefined), refetchInterval: 15_000 }),
    create: useMutation({ mutationFn: (v: Parameters<Api["createWebhookEndpoint"]>[0]) => api.createWebhookEndpoint(v), onSuccess: refresh }),
    update: useMutation({ mutationFn: (v: { id: string; body: Parameters<Api["updateWebhookEndpoint"]>[1] }) => api.updateWebhookEndpoint(v.id, v.body), onSuccess: refresh }),
    remove: useMutation({ mutationFn: (id: string) => api.deleteWebhookEndpoint(id), onSuccess: refresh }),
    rotate: useMutation({ mutationFn: (id: string) => api.rotateWebhookSecret(id), onSuccess: refresh }),
    test: useMutation({ mutationFn: (id: string) => api.testWebhookEndpoint(id), onSuccess: refresh }),
    replay: useMutation({ mutationFn: (id: string) => api.replayWebhookDelivery(id), onSuccess: refresh }),
  };
}

export function useApiKeys() {
  const api = useApi();
  const qc = useQueryClient();
  const refresh = () => void qc.invalidateQueries({ queryKey: KEYS });
  return {
    keys: useQuery({ queryKey: KEYS, queryFn: () => api.apiKeys() }),
    create: useMutation({ mutationFn: (v: Parameters<Api["createApiKey"]>[0]) => api.createApiKey(v), onSuccess: refresh }),
    rotate: useMutation({ mutationFn: (id: string) => api.rotateApiKey(id), onSuccess: refresh }),
    revoke: useMutation({ mutationFn: (id: string) => api.revokeApiKey(id), onSuccess: refresh }),
  };
}

export const ASSISTANT_THREADS = ["assistant-threads"] as const;

/**
 * The open conversation (ADR-0066): one cache entry, whatever page is open. `threadId` is the one the
 * panel last had open; if it was deleted elsewhere, the latest conversation opens instead.
 */
export function useAssistantThread(clientId: string | null, enabled: boolean, threadId?: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ASSISTANT,
    queryFn: async () => {
      if (!threadId) return api.assistantThread(clientId);
      try {
        return await api.assistantThread(clientId, threadId);
      } catch {
        return api.assistantThread(clientId);
      }
    },
    enabled,
  });
}

/** The user's conversations, most recent first. */
export function useAssistantThreads(enabled: boolean) {
  const api = useApi();
  return useQuery({ queryKey: ASSISTANT_THREADS, queryFn: () => api.assistantThreads(), enabled });
}

/** Start, open, rename and delete conversations; each keeps the open one in the cache. */
export function useAssistantThreadActions(clientId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  const show = async (t: Awaited<ReturnType<Api["assistantThread"]>>) => {
    await qc.cancelQueries({ queryKey: ASSISTANT });
    qc.setQueryData(ASSISTANT, t);
    void qc.invalidateQueries({ queryKey: ASSISTANT_THREADS });
  };
  return {
    start: useMutation({ mutationFn: () => api.newAssistantThread(), onSuccess: show }),
    open: useMutation({ mutationFn: (id: string) => api.assistantThread(clientId, id), onSuccess: show }),
    rename: useMutation({
      mutationFn: (v: { id: string; title: string }) => api.renameAssistantThread(v.id, v.title),
      onSuccess: (s) => {
        qc.setQueryData(ASSISTANT, (t: Awaited<ReturnType<Api["assistantThread"]>> | undefined) => (t && t.id === s.id ? { ...t, title: s.title } : t));
        void qc.invalidateQueries({ queryKey: ASSISTANT_THREADS });
      },
    }),
    remove: useMutation({
      mutationFn: async (id: string) => {
        await api.deleteAssistantThread(id);
        const open = qc.getQueryData<Awaited<ReturnType<Api["assistantThread"]>>>(ASSISTANT);
        return open?.id === id ? api.assistantThread(clientId) : open;
      },
      onSuccess: async (t) => {
        if (t) await show(t);
        else void qc.invalidateQueries({ queryKey: ASSISTANT_THREADS });
      },
    }),
  };
}

export function useAssistantChat(clientId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { message: string; context: Parameters<Api["assistantChat"]>[1] } & NonNullable<Parameters<Api["assistantChat"]>[2]>) =>
      api.assistantChat(v.message, v.context, v),
    // A thread refetch still in flight was started before this reply; cancel it so it cannot land
    // afterwards and put the older thread back.
    onSuccess: async (t) => {
      await qc.cancelQueries({ queryKey: ASSISTANT });
      qc.setQueryData(ASSISTANT, t);
      void qc.invalidateQueries({ queryKey: ASSISTANT_THREADS });
    },
    // A failed turn keeps the question on the server, so the thread shows it with a Retry button.
    onError: () => void qc.invalidateQueries({ queryKey: ASSISTANT }),
  });
}

export function useClearAssistant(clientId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.clearAssistantThread(clientId),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ASSISTANT }),
  });
}

const CLIENT_LINKS = ["settings", "client-links"] as const;

/** ADR-0042: the switch for client review links. Admin only. */
export function useClientLinksSettings() {
  const api = useApi();
  const qc = useQueryClient();
  return {
    status: useQuery({ queryKey: CLIENT_LINKS, queryFn: () => api.clientLinksSettings() }),
    setEnabled: useMutation({
      mutationFn: (enabled: boolean) => api.setClientLinks(enabled),
      onSuccess: (s) => qc.setQueryData(CLIENT_LINKS, s),
    }),
  };
}

/** ADR-0042: make, copy and revoke the client review link of a campaign's current gate. */
export function useReviewLinks(campaignId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const key = ["review-links", campaignId] as const;
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  return {
    links: useQuery({ queryKey: key, queryFn: () => api.reviewLinks(campaignId), refetchInterval: 15_000 }),
    create: useMutation({ mutationFn: (body: Parameters<Api["createReviewLink"]>[1]) => api.createReviewLink(campaignId, body), onSuccess: refresh }),
    revoke: useMutation({ mutationFn: (linkId: string) => api.revokeReviewLink(linkId), onSuccess: refresh }),
  };
}

/** The client's review page (no login). The token comes from the address fragment. */
export function useReviewPage(token: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  const key = ["review-page", token] as const;
  return {
    page: useQuery({ queryKey: key, queryFn: () => api.reviewPage(token as string), enabled: Boolean(token), retry: false }),
    decide: useMutation({
      mutationFn: (v: { conceptId: string; body: Parameters<Api["reviewDecide"]>[2] }) => api.reviewDecide(token as string, v.conceptId, v.body),
      onSuccess: (page) => qc.setQueryData(key, page),
    }),
  };
}
