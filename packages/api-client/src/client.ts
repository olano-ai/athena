import type { paths } from "@athena/schemas-ts";
import { schemas } from "@athena/schemas-ts";
import createClient from "openapi-fetch";

export type Me = schemas.Me;
export type AuthMethods = schemas.AuthMethods;
export type AccountLinkInfo = schemas.AccountLinkInfo;
export type MemberLink = schemas.MemberLink;
export type NewMember = schemas.NewMember;
export type MemberChange = schemas.MemberChange;
export type ProviderStatus = schemas.ProviderStatus;
export type KeyCheck = schemas.KeyCheck;
export type DeviceLogin = schemas.DeviceLogin;
export type ModelSettings = schemas.ModelSettings;
export type Client = schemas.Client;
export type ClientIn = schemas.ClientIn;
export type ClientPatch = schemas.ClientPatch;
export type FileInfo = schemas.FileInfo;
export type FilePurpose = FileInfo["purpose"];
export type CampaignInfo = schemas.CampaignInfo;
export type CampaignDetail = schemas.CampaignDetail;
export type PlanView = schemas.PlanView;
export type PlanStart = schemas.PlanStart;
export type PickRequest = schemas.PickRequest;
export type RerunRequest = schemas.RerunRequest;
export type DecisionIn = schemas.DecisionIn;
export type ReopenIn = schemas.ReopenIn;
export type SpendView = schemas.SpendView;
export type StudioJob = schemas.StudioJobView;
export type StudioInfo = schemas.StudioInfo;
export type StudioImageIn = schemas.StudioImageIn;
export type StudioVideoIn = schemas.StudioVideoIn;
export type OutOfDateView = schemas.OutOfDateView;
export type ScheduleView = schemas.ScheduleView;
export type AutoDigest = schemas.AutoDigest;
export type OpsHealth = schemas.OpsHealth;
export type ActionView = schemas.ActionView;
export type RunInspect = schemas.RunInspect;
export type RunListItem = schemas.RunListItem;
export type Attention = schemas.Attention;
export type VideoInfo = schemas.VideoInfo;
export type ReelAvailability = schemas.ReelAvailability;
export type ReelIn = schemas.ReelIn;
export type ReelPrice = schemas.ReelPrice;
export type ReelInfo = schemas.ReelInfo;
/** Where a reel is cut from: the frames of a standalone post, or of one concept of a campaign (ADR-0038). */
export type ReelScope = { post: string } | { campaign: string; concept: string };
export type ShotRetryPrice = schemas.ShotRetryPrice;
export type PresetsAvailability = schemas.PresetsAvailability;
export type BatchIn = schemas.BatchIn;
export type BatchPrice = schemas.BatchPrice;
export type BatchInfo = schemas.BatchInfo;
export type FundingOptions = schemas.FundingOptions;
export type Gate1Approve = schemas.Gate1Approve;
export type TeamMember = schemas.TeamMember;
export type Person = schemas.Person;
export type StrategyAlignment = schemas.StrategyAlignment;
export type StepVersion = schemas.StepVersion;
export type CompetitorsView = schemas.CompetitorsView;
export type NextStep = schemas.NextStep;
export type CompetitorSet = schemas.CompetitorSet;
export type CompetitorSuggestions = schemas.CompetitorSuggestions;
export type HandEntered = schemas.HandEntered;
export type HandPost = schemas.HandPost;
export type ManualAd = schemas.ManualAd;
export type CompetitorAds = schemas.CompetitorAds;
export type ReelBreakdowns = schemas.ReelBreakdowns;
export type CompetitorEvidence = schemas.CompetitorEvidence;
export type ResearchRead = schemas.ResearchRead;
export type ResearchSnapshot = schemas.ResearchSnapshot;
export type AnalysisView = schemas.AnalysisView;
export type CampaignCompetitorsView = schemas.CampaignCompetitorsView;
export type PhotoSuggestion = schemas.PhotoSuggestion;
export type PhotoImportIn = schemas.PhotoImportIn;
export type PhotoImportOut = schemas.PhotoImportOut;
export type MetaConnection = schemas.MetaConnection;
export type HiggsfieldStatus = schemas.HiggsfieldStatus;
export type HiggsfieldTool = schemas.HiggsfieldTool;
export type HiggsfieldCallOut = schemas.HiggsfieldCallOut;
export type MetaConnectionIn = schemas.MetaConnectionIn;
export type VideoIn = schemas.VideoIn;
export type VideoPriceIn = schemas.VideoPriceIn;
export type VideoPrice = schemas.VideoPrice;
export type StudioVideoPrice = schemas.StudioVideoPrice;
export type VideoClip = schemas.VideoClip;
export type LayoutKitView = schemas.LayoutKitView;
export type LayoutKit = schemas.LayoutKit;
export type ScheduledPostView = schemas.ScheduledPostView;
export type PostStateIn = schemas.PostStateIn;
export type RegenerateResult = schemas.RegenerateResult;
export type FeedbackReading = schemas.FeedbackReading;
export type FeedbackConfirm = schemas.FeedbackConfirm;
export type EditProposal = schemas.EditProposal;
export type AssetEditPlan = schemas.AssetEditPlan;
export type EditResult = schemas.EditResult;
export type BriefDraft = schemas.BriefDraft;
export type Brief = schemas.Brief;
export type BriefRequest = schemas.BriefRequest;
export type ConfirmBrief = schemas.ConfirmBrief;
export type BrandLibraryView = schemas.BrandLibraryView;
export type RunStep = schemas.StepView;
export type Library = schemas.Library;
export type LayoutFamily = schemas.LayoutFamily;
export type PostSet = schemas.PostSet;
export type PostSetRequest = schemas.PostSetRequest;
export type GenerationInfo = schemas.GenerationInfo;
export type BriefSuggestions = schemas.BriefSuggestions;
export type TidiedText = schemas.TidiedText;
export type Overview = schemas.Overview;
export type AssistantThread = schemas.Thread;
export type AssistantThreadSummary = schemas.ThreadSummary;
export type AssistantMessage = schemas.ChatMessage;
export type AssistantProposal = schemas.Proposal;
/** The panel's switch (ADR-0055): which Settings row answers. */
export type AssistantMode = schemas.ChatRequest["mode"];
export type AssistantAttachment = schemas.ChatAttachment;
/** Options for one message: the switch, attachments, and a retry or edit of an earlier message. */
export type AssistantAutonomy = schemas.ChatRequest["autonomy"];
export type WebSearchSettings = schemas.WebSearchSettings;
export type IntegrationsStatus = schemas.IntegrationsStatus;
export type ClientLinksSettings = schemas.ClientLinksSettings;
export type ReviewLinkIn = schemas.ReviewLinkIn;
export type ReviewLink = schemas.ReviewLinkOut;
export type ReviewLinks = schemas.ReviewLinks;
export type ReviewPage = schemas.ReviewPage;
export type ReviewItem = ReviewPage["items"][number];
export type ReviewDecisionIn = schemas.ReviewDecisionIn;
export type WebhookEndpoint = schemas.WebhookEndpointOut;
export type WebhookEndpointCreated = schemas.WebhookEndpointCreated;
export type WebhookEndpointIn = schemas.WebhookEndpointIn;
export type WebhookEndpointPatch = schemas.WebhookEndpointPatch;
export type WebhookDelivery = schemas.WebhookDeliveryOut;
export type ApiKey = schemas.ApiKeyOut;
export type ApiKeyCreated = schemas.ApiKeyCreated;
export type ApiKeyIn = schemas.ApiKeyIn;
export type AssistantOutcome = schemas.ProposalOutcome;
export type AssistantSend = {
  mode?: AssistantMode;
  autonomy?: AssistantAutonomy;
  /** Auto mode's "carry on" message, sent by the panel itself. */
  automatic?: boolean;
  fileIds?: string[];
  replaceFrom?: string | null;
  /** The conversation to continue (ADR-0066); the latest when not given. */
  threadId?: string | null;
  /** Not sent: the attachments as uploaded, so the panel can show the message before the answer. */
  attachments?: AssistantAttachment[];
};
export type PageContext = schemas.PageContext;
export type RouteChoice = schemas.RouteChoice;
export type DeviceLoginResult = schemas.DeviceLoginResult;

/** Why a call failed, in words the UI can show. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Messages for statuses whose server text is not meant for people (edge errors), or that mean
// something specific on the sign-in call.
const GATEWAY = "Athena cannot reach its server right now. Try again in a minute.";
const COMMON: Record<number, string> = { 502: GATEWAY, 503: GATEWAY, 504: GATEWAY };
const SIGN_IN: Record<number, string> = {
  ...COMMON,
  401: "That email and password do not match.",
  429: "Too many attempts. Wait 15 minutes, then try again.",
};

function detail(error: unknown): string | undefined {
  if (error && typeof error === "object" && "detail" in error && typeof error.detail === "string") {
    return error.detail;
  }
  return undefined;
}

/** What people read when a request got no answer at all (Safari says only "Load failed"). */
export const CUT_OFF =
  "The connection dropped before Athena answered (switching apps or a weak signal can do this). It reconnects by itself; if something you started does not show, try again.";

function makeApi(baseUrl: string, fetchImpl: typeof fetch) {
  // A request that never got an answer stays a TypeError (so callers can tell it from a refusal),
  // with words people can act on instead of "Load failed" or "Failed to fetch".
  const guarded: typeof fetch = async (...a) => {
    try {
      return await fetchImpl(...a);
    } catch (e) {
      if (e instanceof TypeError) throw new TypeError(CUT_OFF);
      throw e;
    }
  };
  const http = createClient<paths>({ baseUrl, credentials: "include", fetch: guarded });

  const fail = (response: Response, error: unknown, messages: Record<number, string> = COMMON): never => {
    throw new ApiError(response.status, messages[response.status] ?? detail(error) ?? "Something went wrong.");
  };

  return {
    /**
     * ADR-0079: any Athena API call the assistant proposed and the person applied. The path is checked
     * on the server against the API list before the card is shown; this sends it as the person.
     */
    async call(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<unknown> {
      if (!path.startsWith("/api/")) throw new ApiError(400, "Not an Athena API path.");
      const response = await guarded(baseUrl + path, {
        method,
        credentials: "include",
        headers: body === undefined ? {} : { "content-type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const text = await response.text();
      let data: unknown = null;
      try {
        data = text ? JSON.parse(text) : null;
      } catch {
        data = text;
      }
      if (!response.ok) return fail(response, data);
      return data;
    },
    /** The live steps of a tagged request, while it runs and for a few minutes after. */
    async actionView(actionId: string): Promise<ActionView> {
      const { data, error, response } = await http.GET("/api/actions/{action_id}", { params: { path: { action_id: actionId } } });
      if (!data) return fail(response, error);
      return schemas.ActionView.parse(data);
    },
    /** ADR-0060: keep a competitor post's picture as a style reference (one of the client's brand files). */
    async competitorReference(clientId: string, postUrl: string): Promise<FileInfo> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/competitors/reference", {
        params: { path: { client_id: clientId } },
        body: { post_url: postUrl },
      });
      if (!data) return fail(response, error);
      return schemas.FileInfo.parse(data);
    },
    /** The latest runs of any kind, to pick one to look into (the run inspector). */
    async recentRuns(): Promise<RunListItem[]> {
      const { data, error, response } = await http.GET("/api/ops/runs", { params: { query: { limit: 30 } } });
      if (!data) return fail(response, error);
      return data.map((r) => schemas.RunListItem.parse(r));
    },
    /** Everything the engine knows about one run: state changes, every step attempt, logs. */
    async inspectRun(runId: string): Promise<RunInspect> {
      const { data, error, response } = await http.GET("/api/ops/runs/{run_id}", { params: { path: { run_id: runId } } });
      if (!data) return fail(response, error);
      return schemas.RunInspect.parse(data);
    },
    /** Stop a tagged request at its next step; nothing is saved. */
    async cancelAction(actionId: string): Promise<void> {
      const { error, response } = await http.POST("/api/actions/{action_id}/cancel", { params: { path: { action_id: actionId } } });
      if (!response.ok) return fail(response, error);
    },
    /** The signed-in account, or null when signed out. */
    /** Which sign-in methods are set up, and whether the first admin still has to be made (ADR-0080). */
    async authMethods(): Promise<AuthMethods> {
      const { data, error, response } = await http.GET("/api/auth/methods");
      if (!data) return fail(response, error);
      return schemas.AuthMethods.parse(data);
    },
    /** Make the first admin of a fresh install, and sign them in. */
    async setUp(body: { email: string; display_name: string; password: string }): Promise<Me> {
      const { data, error, response } = await http.POST("/api/auth/setup", { body });
      if (!data) return fail(response, error);
      return schemas.Me.parse(data);
    },
    /** Who an invite or reset link is for. */
    async accountLink(token: string): Promise<AccountLinkInfo> {
      const { data, error, response } = await http.GET("/api/auth/link", { params: { query: { token } } });
      if (!data) return fail(response, error);
      return schemas.AccountLinkInfo.parse(data);
    },
    /** Choose a password from an invite or reset link, and sign in. */
    async setPassword(token: string, password: string): Promise<Me> {
      const { data, error, response } = await http.POST("/api/auth/password", { body: { token, password } });
      if (!data) return fail(response, error);
      return schemas.Me.parse(data);
    },
    async me(): Promise<Me | null> {
      const { data, error, response } = await http.GET("/api/auth/me");
      if (response.status === 401) return null;
      if (!data) return fail(response, error);
      return schemas.Me.parse(data);
    },
    async signIn(username: string, password: string): Promise<Me> {
      const { data, error, response } = await http.POST("/api/auth/login", { body: { username, password } });
      if (!data) return fail(response, error, SIGN_IN);
      return schemas.Me.parse(data);
    },
    async signOut(): Promise<void> {
      const { error, response } = await http.POST("/api/auth/logout");
      if (!response.ok) fail(response, error);
    },
    /** Provider credential status. Never includes a key (ADR-0053). */
    async providers(): Promise<ProviderStatus[]> {
      const { data, error, response } = await http.GET("/api/settings/providers");
      if (!data) return fail(response, error);
      return data.map((p) => schemas.ProviderStatus.parse(p));
    },
    async setProviderKey(provider: string, value: string): Promise<ProviderStatus> {
      const { data, error, response } = await http.PUT("/api/settings/providers/{provider}/key", {
        params: { path: { provider } },
        body: { value },
      });
      if (!data) return fail(response, error);
      return schemas.ProviderStatus.parse(data);
    },
    async removeProviderKey(provider: string): Promise<void> {
      const { error, response } = await http.DELETE("/api/settings/providers/{provider}/key", {
        params: { path: { provider } },
      });
      if (!response.ok) fail(response, error);
    },
    /** Check a key with the provider: the one in use, or `which` one when both exist. */
    async testProvider(provider: string, which?: "env" | "console"): Promise<KeyCheck> {
      const { data, error, response } = await http.POST("/api/settings/providers/{provider}/test", {
        params: { path: { provider }, query: which ? { which } : {} },
      });
      if (!data) return fail(response, error);
      return schemas.KeyCheck.parse(data);
    },
    /** When both exist, use DigitalOcean's key ("env") or the one stored in Athena ("console"). */
    async chooseKey(provider: string, use: "env" | "console"): Promise<ProviderStatus> {
      const { data, error, response } = await http.PUT("/api/settings/providers/{provider}/use", {
        params: { path: { provider } },
        body: { use },
      });
      if (!data) return fail(response, error);
      return schemas.ProviderStatus.parse(data);
    },
    /** Start connecting the ChatGPT plan: returns the link and the code to show (ADR-0053). */
    async startCodexLogin(): Promise<DeviceLogin> {
      const { data, error, response } = await http.POST("/api/settings/providers/openai_codex/device-login");
      if (!data) return fail(response, error);
      return schemas.DeviceLogin.parse(data);
    },
    async pollCodexLogin(device_auth_id: string, user_code: string): Promise<DeviceLoginResult> {
      const { data, error, response } = await http.POST("/api/settings/providers/openai_codex/device-login/poll", {
        body: { device_auth_id, user_code },
      });
      if (!data) return fail(response, error);
      return schemas.DeviceLoginResult.parse(data);
    },
    /** Which model serves each task type, the catalogue and the history (ADR-0053). */
    async modelSettings(): Promise<ModelSettings> {
      const { data, error, response } = await http.GET("/api/settings/models");
      if (!data) return fail(response, error);
      return schemas.ModelSettings.parse(data);
    },
    async saveModels(routes: Record<string, RouteChoice>, note?: string): Promise<ModelSettings> {
      const { data, error, response } = await http.PUT("/api/settings/models", {
        body: { routes: routes as schemas.SaveModelsRequest["routes"], note: note ?? null },
      });
      if (!data) return fail(response, error);
      return schemas.ModelSettings.parse(data);
    },
    async restoreModels(versionId: number): Promise<ModelSettings> {
      const { data, error, response } = await http.POST("/api/settings/models/restore/{version_id}", {
        params: { path: { version_id: versionId } },
      });
      if (!data) return fail(response, error);
      return schemas.ModelSettings.parse(data);
    },
    /** Clients (workspaces), each with its brand library, files and campaigns. */
    /** Every client at a glance, for the operations overview (ADR-0044). */
    async overview(): Promise<Overview> {
      const { data, error, response } = await http.GET("/api/overview");
      if (!data) return fail(response, error);
      return schemas.Overview.parse(data);
    },
    /** Add a person to the team; the answer carries their invite link (ADR-0080). Admins only. */
    async addMember(body: NewMember): Promise<MemberLink> {
      const { data, error, response } = await http.POST("/api/team", { body });
      if (!data) return fail(response, error);
      return schemas.MemberLink.parse(data);
    },
    /** Rename a person, change their role, or switch their account off or on. Admins only. */
    async changeMember(userId: string, body: MemberChange): Promise<TeamMember> {
      const { data, error, response } = await http.PATCH("/api/team/{user_id}", { params: { path: { user_id: userId } }, body });
      if (!data) return fail(response, error);
      return schemas.TeamMember.parse(data);
    },
    /** A fresh invite or password-reset link for a person; earlier links stop working. Admins only. */
    async memberLink(userId: string): Promise<MemberLink> {
      const { data, error, response } = await http.POST("/api/team/{user_id}/link", { params: { path: { user_id: userId } } });
      if (!data) return fail(response, error);
      return schemas.MemberLink.parse(data);
    },
    /** Staff and the clients each works on (ADR-0032). Admins only. */
    async team(): Promise<TeamMember[]> {
      const { data, error, response } = await http.GET("/api/team");
      if (!data) return fail(response, error);
      return data.map((m) => schemas.TeamMember.parse(m));
    },
    /** Active staff names, for picking who holds a review stage (ADR-0042). Any signed-in person. */
    async people(): Promise<Person[]> {
      const { data, error, response } = await http.GET("/api/team/people");
      if (!data) return fail(response, error);
      return data.map((m) => schemas.Person.parse(m));
    },
    async assignClients(userId: string, clientIds: string[]): Promise<TeamMember> {
      const { data, error, response } = await http.PUT("/api/team/{user_id}/clients", {
        params: { path: { user_id: userId } },
        body: { client_ids: clientIds },
      });
      if (!data) return fail(response, error);
      return schemas.TeamMember.parse(data);
    },
    /** What a client still needs, by rule, minus what this person put off or turned off (ADR-0073). */
    async suggestions(clientId: string): Promise<NextStep[]> {
      const { data, error, response } = await http.GET("/api/suggestions", { params: { query: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return schemas.NextStep.array().parse(data);
    },
    /** "Not now" (this client, a day) or "Don't ask again" (everywhere) for one kind of next step. */
    async dismissSuggestion(body: { key: string; client_id?: string | null; mode: "later" | "never" }): Promise<void> {
      const { error, response } = await http.POST("/api/suggestions/dismiss", { body });
      if (!response.ok) return fail(response, error);
    },
    /** A client's competitors and what they post (ADR-0061). */
    async competitors(clientId: string): Promise<CompetitorsView> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/competitors", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return schemas.CompetitorsView.parse(data);
    },
    /** The client's competitor reads, newest first (ADR-0061, the social research panel). */
    async competitorReads(clientId: string, campaignId?: string | null): Promise<ResearchRead[]> {
      const query = campaignId ? { campaign_id: campaignId } : {};
      const { data, error, response } = await http.GET("/api/clients/{client_id}/competitors/reads", { params: { path: { client_id: clientId }, query } });
      if (!data) return fail(response, error);
      return schemas.ResearchRead.array().parse(data);
    },
    /** "Analyse patterns with AI": the AI studies one read's posts again (metered, budget-checked). */
    async analyseRead(clientId: string, landscapeId: string): Promise<AnalysisView> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/competitors/reads/{landscape_id}/analyse", { params: { path: { client_id: clientId, landscape_id: landscapeId } } });
      if (!data) return fail(response, error);
      return schemas.AnalysisView.parse(data);
    },
    /** The latest such analysis with its live steps, or null when there has been none. */
    async competitorAnalysis(clientId: string): Promise<AnalysisView | null> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/competitors/analysis", { params: { path: { client_id: clientId } } });
      if (!response.ok) return fail(response, error);
      return data ? schemas.AnalysisView.parse(data) : null;
    },
    /** A campaign's own competitors, beside the client's (ADR-0075). */
    async campaignCompetitors(campaignId: string): Promise<CampaignCompetitorsView> {
      const { data, error, response } = await http.GET("/api/campaigns/{campaign_id}/competitors", { params: { path: { campaign_id: campaignId } } });
      if (!data) return fail(response, error);
      return schemas.CampaignCompetitorsView.parse(data);
    },
    async saveCampaignCompetitors(campaignId: string, body: CompetitorSet): Promise<CampaignCompetitorsView> {
      const { data, error, response } = await http.PUT("/api/campaigns/{campaign_id}/competitors", { params: { path: { campaign_id: campaignId } }, body });
      if (!data) return fail(response, error);
      return schemas.CampaignCompetitorsView.parse(data);
    },
    /** A campaign read: the client's competitors and the campaign's own (metered). */
    async collectCampaignCompetitors(campaignId: string): Promise<CampaignCompetitorsView> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/competitors/collect", { params: { path: { campaign_id: campaignId } } });
      if (!data) return fail(response, error);
      return schemas.CampaignCompetitorsView.parse(data);
    },
    /** One read with its posts, their analysis and the websites, all from the same run. */
    async competitorRead(clientId: string, landscapeId: string): Promise<ResearchSnapshot> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/competitors/reads/{landscape_id}", { params: { path: { client_id: clientId, landscape_id: landscapeId } } });
      if (!data) return fail(response, error);
      return schemas.ResearchSnapshot.parse(data);
    },
    async saveCompetitors(clientId: string, body: CompetitorSet): Promise<CompetitorsView> {
      const { data, error, response } = await http.PUT("/api/clients/{client_id}/competitors", { params: { path: { client_id: clientId } }, body });
      if (!data) return fail(response, error);
      return schemas.CompetitorsView.parse(data);
    },
    /** Read their public pages now (metered); the results are kept and reused. */
    /** Competitors suggested from a few web searches, each citing a result (ADR-0071). */
    async suggestCompetitors(clientId: string): Promise<CompetitorSuggestions> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/competitors/suggest", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return schemas.CompetitorSuggestions.parse(data);
    },
    async collectCompetitors(clientId: string): Promise<CompetitorsView> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/competitors/collect", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return schemas.CompetitorsView.parse(data);
    },
    async clients(): Promise<Client[]> {
      const { data, error, response } = await http.GET("/api/clients");
      if (!data) return fail(response, error);
      return data.map((c) => schemas.Client.parse(c));
    },
    async client(id: string): Promise<Client> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}", { params: { path: { client_id: id } } });
      if (!data) return fail(response, error);
      return schemas.Client.parse(data);
    },
    async createClient(body: ClientIn): Promise<Client> {
      const { data, error, response } = await http.POST("/api/clients", { body });
      if (!data) return fail(response, error);
      return schemas.Client.parse(data);
    },
    async updateClient(id: string, body: ClientPatch): Promise<Client> {
      const { data, error, response } = await http.PATCH("/api/clients/{client_id}", {
        params: { path: { client_id: id } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.Client.parse(data);
    },
    async files(clientId: string, purpose?: FilePurpose): Promise<FileInfo[]> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/files", {
        params: { path: { client_id: clientId }, query: purpose ? { purpose } : {} },
      });
      if (!data) return fail(response, error);
      return data.map((f) => schemas.FileInfo.parse(f));
    },
    /** Upload a file; documents are read into text with page and slide references. */
    async uploadFile(
      clientId: string,
      file: File,
      purpose: FilePurpose,
      opts: { rightsAttested?: boolean; showsPeople?: boolean | null; peopleConsent?: boolean } = {},
    ): Promise<FileInfo> {
      const form = new FormData();
      form.append("file", file);
      form.append("purpose", purpose);
      form.append("rights_attested", String(Boolean(opts.rightsAttested)));
      if (opts.showsPeople !== undefined && opts.showsPeople !== null) form.append("shows_people", String(opts.showsPeople));
      if (opts.peopleConsent) form.append("people_consent", "true");
      const { data, error, response } = await http.POST("/api/clients/{client_id}/files", {
        params: { path: { client_id: clientId } },
        // The generated type describes the form fields; the body is sent as multipart form data.
        body: form as unknown as never,
        bodySerializer: (b: unknown) => b as FormData,
      });
      if (!data) return fail(response, error);
      return schemas.FileInfo.parse(data);
    },
    async fileUrl(fileId: string): Promise<string> {
      const { data, error, response } = await http.GET("/api/files/{file_id}/url", { params: { path: { file_id: fileId } } });
      if (!data) return fail(response, error);
      return data.url;
    },
    /** Describe a photo or clip in the media library: tags, the offering it shows, people, rights. */
    async updateFile(fileId: string, body: schemas.FilePatch): Promise<FileInfo> {
      const { data, error, response } = await http.PATCH("/api/files/{file_id}", { params: { path: { file_id: fileId } }, body });
      if (!data) return fail(response, error);
      return schemas.FileInfo.parse(data);
    },
    /** Photos seen on the client's website and connected Instagram and Facebook (ADR-0069). Costs nothing. */
    async photoSuggestions(clientId: string): Promise<PhotoSuggestion[]> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/media/suggestions", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return data.map((s) => schemas.PhotoSuggestion.parse(s));
    },
    /** Download the ticked photos into the media library, after the rights confirmation. */
    async importPhotos(clientId: string, body: PhotoImportIn): Promise<PhotoImportOut> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/media/import", { params: { path: { client_id: clientId } }, body });
      if (!data) return fail(response, error);
      return schemas.PhotoImportOut.parse(data);
    },
    async deleteFile(fileId: string): Promise<void> {
      const { error, response } = await http.DELETE("/api/files/{file_id}", { params: { path: { file_id: fileId } } });
      if (!response.ok) fail(response, error);
    },
    async campaigns(clientId: string, deleted = false): Promise<CampaignInfo[]> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/campaigns", {
        params: { path: { client_id: clientId }, query: { deleted } },
      });
      if (!data) return fail(response, error);
      return data.map((c) => schemas.CampaignInfo.parse(c));
    },
    async campaign(id: string): Promise<CampaignDetail> {
      const { data, error, response } = await http.GET("/api/campaigns/{campaign_id}", { params: { path: { campaign_id: id } } });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Start planning a briefed campaign: directions, then the strategy pick, then the plan to Gate 1. */
    async planCampaign(id: string, body: PlanStart): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/plan", { params: { path: { campaign_id: id } }, body });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** The strategy pick: a direction, or a blend, with the team's edits and own ideas. */
    /** Save the team's hand-edited strategy or calendar (ADR-0063): a new version; later steps go out of date. */
    async editPlanStep(id: string, step: "directions" | "strategy" | "calendar", body: Record<string, unknown>): Promise<CampaignDetail> {
      const { data, error, response } = await http.PUT("/api/campaigns/{campaign_id}/plan/{step}", {
        params: { path: { campaign_id: id, step } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** A plan step's versions, newest first, with who made each (ADR-0063). */
    async stepVersions(id: string, step: "alignment" | "strategy" | "calendar"): Promise<StepVersion[]> {
      const { data, error, response } = await http.GET("/api/campaigns/{campaign_id}/plan/{step}/versions", { params: { path: { campaign_id: id, step } } });
      if (!data) return fail(response, error);
      return data.map((v) => schemas.StepVersion.parse(v));
    },
    /** Restore an earlier version as a new one (nothing is lost). */
    async restoreStepVersion(id: string, step: "alignment" | "strategy" | "calendar", version: number): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/plan/{step}/restore", { params: { path: { campaign_id: id, step } }, body: { version } });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Regenerate one post's captions with the team's instructions (ADR-0063). */
    async rewriteCaptions(id: string, conceptId: string, instructions: string): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/captions", {
        params: { path: { campaign_id: id, concept_id: conceptId } },
        body: { instructions },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Confirm the alignment (ADR-0062), as written or with the team's edits. */
    async confirmAlignment(id: string, alignment: StrategyAlignment | null): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/alignment", {
        params: { path: { campaign_id: id } },
        body: { alignment },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    async pickStrategy(id: string, body: PickRequest): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/strategy-pick", { params: { path: { campaign_id: id } }, body });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Regenerate one plan step with the team's instructions; it and the steps after it run again up to the next stop (ADR-0063). */
    async rerunStep(id: string, body: RerunRequest): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/plan/rerun", { params: { path: { campaign_id: id } }, body });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** A decision on one planned post at Gate 1 or Gate 2: approve, reject, edit or request changes. */
    async decideConcept(id: string, conceptId: string, body: DecisionIn): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/decision", {
        params: { path: { campaign_id: id, concept_id: conceptId } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Change an approved post's hook, on-picture text or captions (ADR-0054); nothing paid starts. */
    async reopenConcept(id: string, conceptId: string, body: ReopenIn): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/reopen", {
        params: { path: { campaign_id: id, concept_id: conceptId } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Adapt a post into Chinese, Malay or Tamil, with a back-check against the English (ADR-0041). */
    async localiseConcept(id: string, conceptId: string, language: "zh" | "ms" | "ta"): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/localise", {
        params: { path: { campaign_id: id, concept_id: conceptId } },
        body: { language },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Adapt every post that is not yet in this language (ADR-0041), one budget-checked call per post. */
    async localiseAll(id: string, language: "zh" | "ms" | "ta"): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/localise", {
        params: { path: { campaign_id: id } },
        body: { language },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** The post's pictures with the adapted on-picture text: re-laid out, free. */
    async localisedPictures(id: string, conceptId: string, language: "zh" | "ms" | "ta"): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/localise/{language}/pictures", {
        params: { path: { campaign_id: id, concept_id: conceptId, language } },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Plan one month of an always-on campaign with its current strategy (ADR-0029). */
    async planMonth(id: string, month: string): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/months", {
        params: { path: { campaign_id: id } },
        body: { month },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Approve Gate 1: every post not rejected is made, after the budget check. */
    async approveGateOne(id: string, body?: Gate1Approve): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/gate1/approve", { params: { path: { campaign_id: id } }, body });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Package the posts approved at Gate 2 for download. Nothing is published. */
    async exportCampaign(id: string): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/export", { params: { path: { campaign_id: id } } });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Spend for a month (UTC), per client against its budget, by provider and step (ADR-0044). */
    async spend(month?: string): Promise<SpendView> {
      const { data, error, response } = await http.GET("/api/spend", { params: { query: month ? { month } : {} } });
      if (!data) return fail(response, error);
      return schemas.SpendView.parse(data);
    },
    /** Set or clear (null) a client's budget for a month. Admins only. */
    async setClientBudget(clientId: string, month: string, amountUsd: number | null): Promise<SpendView> {
      const { data, error, response } = await http.PUT("/api/clients/{client_id}/budget", {
        params: { path: { client_id: clientId } },
        body: { month, amount_usd: amountUsd, soft_alert_pct: 80 },
      });
      if (!data) return fail(response, error);
      return schemas.SpendView.parse(data);
    },
    /** The agency's own monthly cap on everything spent on its keys; null removes it (ADR-0058). Admins. */
    async setAgencyCap(amountUsd: number | null): Promise<SpendView> {
      const { data, error, response } = await http.PUT("/api/spend/agency-cap", { body: { amount_usd: amountUsd } });
      if (!data) return fail(response, error);
      return schemas.SpendView.parse(data);
    },
    /** Image and video models, prices and the agency's cap, for pictures and videos outside a post. */
    async studioInfo(): Promise<StudioInfo> {
      const { data, error, response } = await http.GET("/api/studio");
      if (!data) return fail(response, error);
      return schemas.StudioInfo.parse(data);
    },
    /** Make one picture now (10 to 60 seconds); spend is the agency's unless a client or campaign is given. */
    async studioImage(body: StudioImageIn): Promise<StudioJob> {
      const { data, error, response } = await http.POST("/api/studio/images", { body });
      if (!data) return fail(response, error);
      return schemas.StudioJobView.parse(data);
    },
    /** Start a clip from one of your pictures; follow it with studioJob until it is done. */
    async studioVideo(body: StudioVideoIn): Promise<StudioJob> {
      const { data, error, response } = await http.POST("/api/studio/videos", { body });
      if (!data) return fail(response, error);
      return schemas.StudioJobView.parse(data);
    },
    /** Higgsfield's own price for a clip from one of your pictures; starts and spends nothing. */
    async studioVideoPrice(body: StudioVideoIn): Promise<StudioVideoPrice> {
      const { data, error, response } = await http.POST("/api/studio/videos/price", { body });
      if (!data) return fail(response, error);
      return schemas.StudioVideoPrice.parse(data);
    },
    async studioJob(id: string): Promise<StudioJob> {
      const { data, error, response } = await http.GET("/api/studio/jobs/{job_id}", { params: { path: { job_id: id } } });
      if (!data) return fail(response, error);
      return schemas.StudioJobView.parse(data);
    },
    async setCampaignBudget(campaignId: string, amountUsd: number | null): Promise<SpendView> {
      const { data, error, response } = await http.PUT("/api/campaigns/{campaign_id}/budget", {
        params: { path: { campaign_id: campaignId } },
        body: { amount_usd: amountUsd },
      });
      if (!data) return fail(response, error);
      return schemas.SpendView.parse(data);
    },
    /** Read the client's feedback (pasted text, files) into proposed decisions. Nothing is saved. */
    async readFeedback(id: string, text: string, fileIds: string[]): Promise<FeedbackReading> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/feedback/read", {
        params: { path: { campaign_id: id } },
        body: { text, file_ids: fileIds },
      });
      if (!data) return fail(response, error);
      return schemas.FeedbackReading.parse(data);
    },
    /** Record the client's decisions as staff confirmed them. */
    async confirmFeedback(id: string, body: FeedbackConfirm): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/feedback", { params: { path: { campaign_id: id } }, body });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** ADR-0054: move some of a round's posts into a round of their own. */
    async splitRound(id: string, n: number, conceptIds: string[], outcome: "include" | "billable" | "admin" | "decline" | null = null): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/rounds/{number}/split", {
        params: { path: { campaign_id: id, number: n } },
        body: { concept_ids: conceptIds, outcome },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    async closeRound(id: string, n: number): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/rounds/{number}/close", { params: { path: { campaign_id: id, number: n } } });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Edit with AI: turn a request into one typed change, with its cost. Nothing changes yet. */
    async proposeEdit(itemId: string, message: string, fileIds: string[]): Promise<EditProposal> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/edit/propose", {
        params: { path: { work_item_id: itemId } },
        body: { message, file_ids: fileIds },
      });
      if (!data) return fail(response, error);
      return schemas.EditProposal.parse(data);
    },
    /** Make the change as a new version of the picture. */
    async applyEdit(itemId: string, plan: AssetEditPlan): Promise<EditResult> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/edit/apply", { params: { path: { work_item_id: itemId } }, body: plan });
      if (!data) return fail(response, error);
      return schemas.EditResult.parse(data);
    },
    /** What auto mode approved, picked and regenerated for a client (ADR-0034). */
    async autoDigest(clientId: string, days = 7): Promise<AutoDigest> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/auto-digest", { params: { path: { client_id: clientId }, query: { days } } });
      if (!data) return fail(response, error);
      return schemas.AutoDigest.parse(data);
    },
    /** Whether short clips can be made here, and the lengths each model takes (ADR-0008). */
    async videoInfo(): Promise<VideoInfo> {
      const { data, error, response } = await http.GET("/api/video");
      if (!data) return fail(response, error);
      return schemas.VideoInfo.parse(data);
    },
    /** Higgsfield's own price for this clip, asked with the request the step will send (ADR-0064). */
    async priceVideo(itemId: string, body: VideoPriceIn): Promise<VideoPrice> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/video/price", { params: { path: { work_item_id: itemId } }, body });
      if (!data) return fail(response, error);
      return schemas.VideoPrice.parse(data);
    },
    /** Bring a finished picture to life as a short clip. */
    async makeVideo(itemId: string, body: VideoIn): Promise<VideoClip> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/video", { params: { path: { work_item_id: itemId } }, body });
      if (!data) return fail(response, error);
      return schemas.VideoClip.parse(data);
    },
    /** Whether reels can be made here (ADR-0038). */
    async reelInfo(): Promise<ReelAvailability> {
      const { data, error, response } = await http.GET("/api/reels");
      if (!data) return fail(response, error);
      return schemas.ReelAvailability.parse(data);
    },
    /** Higgsfield's price for every shot of a reel; joining them is free (ADR-0064). */
    async priceReel(scope: ReelScope, body: ReelIn): Promise<ReelPrice> {
      const { data, error, response } =
        "post" in scope
          ? await http.POST("/api/posts/{post_id}/reel/price", { params: { path: { post_id: scope.post } }, body })
          : await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/reel/price", { params: { path: { campaign_id: scope.campaign, concept_id: scope.concept } }, body });
      if (!data) return fail(response, error);
      return schemas.ReelPrice.parse(data);
    },
    /** Make every shot of a reel and join them (ADR-0038): from a post's frames or a campaign concept's. */
    async makeReel(scope: ReelScope, body: ReelIn): Promise<ReelInfo> {
      const { data, error, response } =
        "post" in scope
          ? await http.POST("/api/posts/{post_id}/reel", { params: { path: { post_id: scope.post } }, body })
          : await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/reel", { params: { path: { campaign_id: scope.campaign, concept_id: scope.concept } }, body });
      if (!data) return fail(response, error);
      return schemas.ReelInfo.parse(data);
    },
    /** Higgsfield's price for making one stopped shot of a reel again (ADR-0064). */
    async priceShotAgain(scope: ReelScope, reelId: string, index: number): Promise<ShotRetryPrice> {
      const { data, error, response } =
        "post" in scope
          ? await http.GET("/api/posts/{post_id}/reels/{reel_id}/shots/{index}/retry/price", { params: { path: { post_id: scope.post, reel_id: reelId, index } } })
          : await http.GET("/api/campaigns/{campaign_id}/concepts/{concept_id}/reels/{reel_id}/shots/{index}/retry/price", { params: { path: { campaign_id: scope.campaign, concept_id: scope.concept, reel_id: reelId, index } } });
      if (!data) return fail(response, error);
      return schemas.ShotRetryPrice.parse(data);
    },
    /** Make one stopped shot again, keeping the other shots; the reel is joined when every shot is done (ADR-0038). */
    async retryShot(scope: ReelScope, reelId: string, index: number): Promise<ReelInfo> {
      const { data, error, response } =
        "post" in scope
          ? await http.POST("/api/posts/{post_id}/reels/{reel_id}/shots/{index}/retry", { params: { path: { post_id: scope.post, reel_id: reelId, index } } })
          : await http.POST("/api/campaigns/{campaign_id}/concepts/{concept_id}/reels/{reel_id}/shots/{index}/retry", { params: { path: { campaign_id: scope.campaign, concept_id: scope.concept, reel_id: reelId, index } } });
      if (!data) return fail(response, error);
      return schemas.ReelInfo.parse(data);
    },
    /** Which Higgsfield templates and batches Athena may use (ADR-0048). */
    async presetsInfo(): Promise<PresetsAvailability> {
      const { data, error, response } = await http.GET("/api/presets");
      if (!data) return fail(response, error);
      return schemas.PresetsAvailability.parse(data);
    },
    /** Higgsfield's price for a batch of options (ADR-0048, ADR-0064). */
    async priceBatch(itemId: string, body: BatchIn): Promise<BatchPrice> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/batch/price", { params: { path: { work_item_id: itemId } }, body });
      if (!data) return fail(response, error);
      return schemas.BatchPrice.parse(data);
    },
    /** Ask for more options for a finished picture. */
    async makeBatch(itemId: string, body: BatchIn): Promise<BatchInfo> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/batch", { params: { path: { work_item_id: itemId } }, body });
      if (!data) return fail(response, error);
      return schemas.BatchInfo.parse(data);
    },
    /** Use one option as the picture's plate: a new version, checked like any plate. */
    async pickBatch(itemId: string, batchId: string, index: number): Promise<EditResult> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/batch/{batch_id}/pick", {
        params: { path: { work_item_id: itemId, batch_id: batchId } },
        body: { index },
      });
      if (!data) return fail(response, error);
      return schemas.EditResult.parse(data);
    },
    /** What each way of paying for a campaign's pictures would spend (ADR-0028). */
    async fundingOptions(campaignId: string): Promise<FundingOptions> {
      const { data, error, response } = await http.GET("/api/campaigns/{campaign_id}/funding", { params: { path: { campaign_id: campaignId } } });
      if (!data) return fail(response, error);
      return schemas.FundingOptions.parse(data);
    },
    /** The same choice for a post made outside a campaign. */
    async myFunding(): Promise<FundingOptions> {
      const { data, error, response } = await http.GET("/api/me/funding");
      if (!data) return fail(response, error);
      return schemas.FundingOptions.parse(data);
    },
    /** A picture that stopped on a Higgsfield plan continues on the agency's account: only when a person presses it. */
    async continueOnAgency(itemId: string): Promise<EditResult> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/funding", {
        params: { path: { work_item_id: itemId } },
        body: { confirm: true },
      });
      if (!data) return fail(response, error);
      return schemas.EditResult.parse(data);
    },
    /** Step failure rates, timings and stuck steps over the last hours (ADR-0021). */
    async opsHealth(hours = 24): Promise<OpsHealth> {
      const { data, error, response } = await http.GET("/api/ops/health", { params: { query: { hours } } });
      if (!data) return fail(response, error);
      return schemas.OpsHealth.parse(data);
    },
    /** ADR-0044 queue actions: run a stopped plan again from the step that failed. */
    async retryRun(runId: string): Promise<void> {
      const { error, response } = await http.POST("/api/ops/runs/{run_id}/retry", { params: { path: { run_id: runId } } });
      if (!response.ok) return fail(response, error);
    },
    /** Stop a run for good (admins; finished or published work is kept). */
    async cancelRun(runId: string): Promise<void> {
      const { error, response } = await http.POST("/api/ops/runs/{run_id}/cancel", { params: { path: { run_id: runId } } });
      if (!response.ok) return fail(response, error);
    },
    /** Hide one stopped thing from the queue until it changes again. */
    async markHandled(key: string): Promise<void> {
      const { error, response } = await http.POST("/api/ops/attention/handled", { body: { key } });
      if (!response.ok) return fail(response, error);
    },
    /** Exported posts with their time and state, across clients or for one (ADR-0043). */
    async schedule(clientId?: string): Promise<ScheduleView> {
      const { data, error, response } = await http.GET("/api/schedule", { params: { query: clientId ? { client_id: clientId } : {} } });
      if (!data) return fail(response, error);
      return schemas.ScheduleView.parse(data);
    },
    /** Record what happened to a post in the other tool: scheduled, published (with its link), failed, cancelled. */
    /** Publish a post now through the Meta Graph API (ADR-0043). A person pressed Publish. */
    async publishNow(postId: string): Promise<ScheduledPostView> {
      const { data, error, response } = await http.POST("/api/scheduled-posts/{post_id}/publish", {
        params: { path: { post_id: postId } },
        body: { confirm: true },
      });
      if (!data) return fail(response, error);
      return schemas.ScheduledPostView.parse(data);
    },
    /** The signed-in person's own Higgsfield account through MCP (ADR-0074). */
    async higgsfield(): Promise<HiggsfieldStatus> {
      const { data, error, response } = await http.GET("/api/me/higgsfield");
      if (!data) return fail(response, error);
      return schemas.HiggsfieldStatus.parse(data);
    },
    /** Start connecting: returns Higgsfield's sign-in page to send the person to. */
    async connectHiggsfield(): Promise<string> {
      const { data, error, response } = await http.POST("/api/me/higgsfield/connect");
      if (!data) return fail(response, error);
      return schemas.ConnectStart.parse(data).authorize_url;
    },
    async higgsfieldTools(): Promise<HiggsfieldTool[]> {
      const { data, error, response } = await http.GET("/api/me/higgsfield/tools");
      if (!data) return fail(response, error);
      return data.map((x) => schemas.HiggsfieldTool.parse(x));
    },
    /** Run a Higgsfield tool on the person's own plan, after they confirmed it: it spends their credits. */
    async callHiggsfield(body: { tool: string; arguments: Record<string, unknown> }): Promise<HiggsfieldCallOut> {
      const { data, error, response } = await http.POST("/api/me/higgsfield/call", { body: { ...body, confirm: true } });
      if (!data) return fail(response, error);
      return schemas.HiggsfieldCallOut.parse(data);
    },
    async disconnectHiggsfield(): Promise<void> {
      const { error, response } = await http.DELETE("/api/me/higgsfield");
      if (!response.ok) fail(response, error);
    },
    /** ADR-0043: Athena publishes the post at its own time, as the person who pressed Schedule. */
    async scheduleOnMeta(postId: string): Promise<ScheduledPostView> {
      const { data, error, response } = await http.POST("/api/scheduled-posts/{post_id}/schedule", {
        params: { path: { post_id: postId } },
        body: { confirm: true },
      });
      if (!data) return fail(response, error);
      return schemas.ScheduledPostView.parse(data);
    },
    async metaConnection(clientId: string): Promise<MetaConnection> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/meta", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return schemas.MetaConnection.parse(data);
    },
    async connectMeta(clientId: string, body: MetaConnectionIn): Promise<MetaConnection> {
      const { data, error, response } = await http.PUT("/api/clients/{client_id}/meta", { params: { path: { client_id: clientId } }, body });
      if (!data) return fail(response, error);
      return schemas.MetaConnection.parse(data);
    },
    async disconnectMeta(clientId: string): Promise<void> {
      const { error, response } = await http.DELETE("/api/clients/{client_id}/meta", { params: { path: { client_id: clientId } } });
      if (!response.ok) return fail(response, error);
    },
    async setPostState(postId: string, body: PostStateIn): Promise<ScheduledPostView> {
      const { data, error, response } = await http.POST("/api/scheduled-posts/{post_id}/state", { params: { path: { post_id: postId } }, body });
      if (!data) return fail(response, error);
      return schemas.ScheduledPostView.parse(data);
    },
    /** Pictures a brand library change left out of date, with what regenerating would cost (ADR-0031). */
    async outOfDate(clientId: string): Promise<OutOfDateView> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/out-of-date", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return schemas.OutOfDateView.parse(data);
    },
    /** Regenerate the chosen pictures, or all (null), at the total the person confirmed. */
    async regenerate(clientId: string, workItemIds: string[] | null, confirmTotalUsd: number): Promise<RegenerateResult> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/out-of-date/regenerate", {
        params: { path: { client_id: clientId } },
        body: { work_item_ids: workItemIds, confirm_total_usd: confirmTotalUsd },
      });
      if (!data) return fail(response, error);
      return schemas.RegenerateResult.parse(data);
    },
    /** Keep the chosen pictures as they are, with a reason. */
    async keepAsIs(clientId: string, workItemIds: string[], reason: string): Promise<OutOfDateView> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/out-of-date/keep", {
        params: { path: { client_id: clientId } },
        body: { work_item_ids: workItemIds, reason },
      });
      if (!data) return fail(response, error);
      return schemas.OutOfDateView.parse(data);
    },
    /** Make a picture that failed again, as a new version; optionally from another of the client's photos. */
    async retryItem(itemId: string, photoFileId?: string | null): Promise<EditResult> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/retry", {
        params: { path: { work_item_id: itemId } },
        body: { photo_file_id: photoFileId ?? null },
      });
      if (!data) return fail(response, error);
      return schemas.EditResult.parse(data);
    },
    /** Bring back the version this one replaced (free). */
    /** A fresh picture from the post's idea, as a new version; metered (the cost is on the item). */
    async regenerateItem(itemId: string): Promise<EditResult> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/regenerate", { params: { path: { work_item_id: itemId } } });
      if (!data) return fail(response, error);
      return schemas.EditResult.parse(data);
    },
    async restoreVersion(itemId: string): Promise<EditResult> {
      const { data, error, response } = await http.POST("/api/items/{work_item_id}/restore", { params: { path: { work_item_id: itemId } } });
      if (!data) return fail(response, error);
      return schemas.EditResult.parse(data);
    },
    /** Read the client's brief (text and uploaded files) into a draft, with a quote for every value. */
    async campaignFromBrief(clientId: string, body: BriefRequest): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/campaigns/from-brief", {
        params: { path: { client_id: clientId } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    async confirmBrief(id: string, body: ConfirmBrief): Promise<CampaignDetail> {
      const { data, error, response } = await http.PUT("/api/campaigns/{campaign_id}/brief", {
        params: { path: { campaign_id: id } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    async brandLibrary(clientId: string): Promise<BrandLibraryView> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/brand-library", {
        params: { path: { client_id: clientId } },
      });
      if (!data) return fail(response, error);
      return schemas.BrandLibraryView.parse(data);
    },
    /** Start building the brand library from the client's website (crawl, measure, interpret). */
    async buildBrandLibrary(clientId: string): Promise<BrandLibraryView> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/brand-library/build", {
        params: { path: { client_id: clientId } },
      });
      if (!data) return fail(response, error);
      return schemas.BrandLibraryView.parse(data);
    },
    async confirmBrandLibrary(clientId: string, library: Library): Promise<BrandLibraryView> {
      const { data, error, response } = await http.PUT("/api/clients/{client_id}/brand-library", {
        params: { path: { client_id: clientId } },
        body: { library },
      });
      if (!data) return fail(response, error);
      return schemas.BrandLibraryView.parse(data);
    },
    /** The base template families, or a client's layout kit when a client is given (ADR-0040). */
    async layouts(clientId?: string | null): Promise<LayoutFamily[]> {
      const { data, error, response } = await http.GET("/api/layouts", { params: { query: clientId ? { client_id: clientId } : {} } });
      if (!data) return fail(response, error);
      return data.map((f) => schemas.LayoutFamily.parse(f));
    },
    async layoutKit(clientId: string): Promise<LayoutKitView> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/layout-kit", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return schemas.LayoutKitView.parse(data);
    },
    async saveLayoutKit(clientId: string, kit: LayoutKit): Promise<LayoutKitView> {
      const { data, error, response } = await http.PUT("/api/clients/{client_id}/layout-kit", { params: { path: { client_id: clientId } }, body: kit });
      if (!data) return fail(response, error);
      return schemas.LayoutKitView.parse(data);
    },
    /** Whether images can be generated here, with which models and at roughly what price (ADR-0047). */
    async generationInfo(): Promise<GenerationInfo> {
      const { data, error, response } = await http.GET("/api/generation");
      if (!data) return fail(response, error);
      return schemas.GenerationInfo.parse(data);
    },
    /** Make posts from one of the client's photos or from an idea, one per ratio, composited with a template. */
    async createPosts(clientId: string, body: PostSetRequest): Promise<PostSet> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/posts", {
        params: { path: { client_id: clientId } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.PostSet.parse(data);
    },
    async posts(clientId: string): Promise<PostSet[]> {
      const { data, error, response } = await http.GET("/api/clients/{client_id}/posts", { params: { path: { client_id: clientId } } });
      if (!data) return fail(response, error);
      return data.map((p) => schemas.PostSet.parse(p));
    },
    async postSet(id: string): Promise<PostSet> {
      const { data, error, response } = await http.GET("/api/posts/{run_id}", { params: { path: { run_id: id } } });
      if (!data) return fail(response, error);
      return schemas.PostSet.parse(data);
    },
    async approvePosts(id: string): Promise<PostSet> {
      const { data, error, response } = await http.POST("/api/posts/{run_id}/approve", { params: { path: { run_id: id } } });
      if (!data) return fail(response, error);
      return schemas.PostSet.parse(data);
    },
    /** Hide a campaign; it can be restored (its briefs are kept). */
    async deleteCampaign(id: string): Promise<CampaignInfo> {
      const { data, error, response } = await http.DELETE("/api/campaigns/{campaign_id}", { params: { path: { campaign_id: id } } });
      if (!data) return fail(response, error);
      return schemas.CampaignInfo.parse(data);
    },
    /** ADR-0016: an archived campaign goes back to where it was waiting. */
    async resumeCampaign(id: string): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/resume", { params: { path: { campaign_id: id } } });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** ADR-0042: what the client reviews for this campaign; null follows the client's setting. */
    async setCampaignReview(id: string, clientReview: "none" | "gate_2" | "gate_1_and_2" | null): Promise<CampaignDetail> {
      const { data, error, response } = await http.PUT("/api/campaigns/{campaign_id}/client-review", {
        params: { path: { campaign_id: id } },
        body: { client_review: clientReview },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    async restoreCampaign(id: string): Promise<CampaignInfo> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/restore", { params: { path: { campaign_id: id } } });
      if (!data) return fail(response, error);
      return schemas.CampaignInfo.parse(data);
    },
    /** Keep text copied from anywhere (an email thread, a chat) as one of the client's files. */
    async addPastedText(clientId: string, body: schemas.PastedText): Promise<FileInfo> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/files/text", {
        params: { path: { client_id: clientId } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.FileInfo.parse(data);
    },
    /** Clean up pasted text with AI (signatures, quoted replies); nothing is saved. */
    async tidyText(clientId: string, text: string): Promise<TidiedText> {
      const { data, error, response } = await http.POST("/api/clients/{client_id}/tidy", {
        params: { path: { client_id: clientId } },
        body: { text },
      });
      if (!data) return fail(response, error);
      return schemas.TidiedText.parse(data);
    },
    async addCampaignAssets(campaignId: string, body: schemas.AddAssets): Promise<CampaignDetail> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/assets", {
        params: { path: { campaign_id: campaignId } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    async removeCampaignAsset(campaignId: string, fileId: string): Promise<CampaignDetail> {
      const { data, error, response } = await http.DELETE("/api/campaigns/{campaign_id}/assets/{file_id}", {
        params: { path: { campaign_id: campaignId, file_id: fileId } },
      });
      if (!data) return fail(response, error);
      return schemas.CampaignDetail.parse(data);
    },
    /** Suggest answers and field values from the brand library and the brief; nothing is saved. */
    async suggestBrief(campaignId: string, brief: Brief): Promise<BriefSuggestions> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/suggest", {
        params: { path: { campaign_id: campaignId } },
        body: { brief },
      });
      if (!data) return fail(response, error);
      return schemas.BriefSuggestions.parse(data);
    },
    /** A conversation with the assistant: the one asked for, else the latest (ADR-0066). */
    async assistantThread(clientId: string | null, threadId?: string | null): Promise<AssistantThread> {
      const query = { ...(clientId ? { client_id: clientId } : {}), ...(threadId ? { thread_id: threadId } : {}) };
      const { data, error, response } = await http.GET("/api/assistant/thread", { params: { query } });
      if (!data) return fail(response, error);
      return schemas.Thread.parse(data);
    },
    /** The user's conversations, most recent first. */
    async assistantThreads(): Promise<AssistantThreadSummary[]> {
      const { data, error, response } = await http.GET("/api/assistant/threads");
      if (!data) return fail(response, error);
      return schemas.ThreadSummary.array().parse(data);
    },
    async newAssistantThread(): Promise<AssistantThread> {
      const { data, error, response } = await http.POST("/api/assistant/threads");
      if (!data) return fail(response, error);
      return schemas.Thread.parse(data);
    },
    async renameAssistantThread(threadId: string, title: string): Promise<AssistantThreadSummary> {
      const { data, error, response } = await http.PATCH("/api/assistant/threads/{thread_id}", { params: { path: { thread_id: threadId } }, body: { title } });
      if (!data) return fail(response, error);
      return schemas.ThreadSummary.parse(data);
    },
    async deleteAssistantThread(threadId: string): Promise<void> {
      const { error, response } = await http.DELETE("/api/assistant/threads/{thread_id}", { params: { path: { thread_id: threadId } } });
      if (!response.ok) fail(response, error);
    },
    async clearAssistantThread(clientId: string | null): Promise<void> {
      const { error, response } = await http.DELETE("/api/assistant/thread", { params: { query: clientId ? { client_id: clientId } : {} } });
      if (!response.ok) fail(response, error);
    },
    /** How the assistant and research reach the web: Parallel's free server first, or the paid key (ADR-0057). */
    async webSearchSettings(): Promise<WebSearchSettings> {
      const { data, error, response } = await http.GET("/api/settings/web-search");
      if (!data) return fail(response, error);
      return schemas.WebSearchSettings.parse(data);
    },
    async setWebSearchOrder(order: WebSearchSettings["order"] | null): Promise<WebSearchSettings> {
      const { data, error, response } = await http.PUT("/api/settings/web-search", { body: { order } });
      if (!data) return fail(response, error);
      return schemas.WebSearchSettings.parse(data);
    },
    /** Whether webhooks and the read-only public API are switched on, and what can be chosen (ADR-0018). */
    async integrations(): Promise<IntegrationsStatus> {
      const { data, error, response } = await http.GET("/api/settings/integrations");
      if (!data) return fail(response, error);
      return schemas.IntegrationsStatus.parse(data);
    },
    async setIntegrations(body: { webhooks_enabled?: boolean; public_api_enabled?: boolean }): Promise<IntegrationsStatus> {
      const { data, error, response } = await http.PUT("/api/settings/integrations", { body });
      if (!data) return fail(response, error);
      return schemas.IntegrationsStatus.parse(data);
    },
    /** ADR-0042: the switch for the signed client review link (off until an admin switches it on). */
    async clientLinksSettings(): Promise<ClientLinksSettings> {
      const { data, error, response } = await http.GET("/api/settings/client-links");
      if (!data) return fail(response, error);
      return schemas.ClientLinksSettings.parse(data);
    },
    async setClientLinks(enabled: boolean): Promise<ClientLinksSettings> {
      const { data, error, response } = await http.PUT("/api/settings/client-links", { body: { enabled } });
      if (!data) return fail(response, error);
      return schemas.ClientLinksSettings.parse(data);
    },
    /** The review links of a campaign's current gate (ADR-0042), with whether another can be made. */
    async reviewLinks(campaignId: string): Promise<ReviewLinks> {
      const { data, error, response } = await http.GET("/api/campaigns/{campaign_id}/review-links", { params: { path: { campaign_id: campaignId } } });
      if (!data) return fail(response, error);
      return schemas.ReviewLinks.parse(data);
    },
    async createReviewLink(campaignId: string, body: ReviewLinkIn): Promise<ReviewLink> {
      const { data, error, response } = await http.POST("/api/campaigns/{campaign_id}/review-links", { params: { path: { campaign_id: campaignId } }, body });
      if (!data) return fail(response, error);
      return schemas.ReviewLinkOut.parse(data);
    },
    async revokeReviewLink(linkId: string): Promise<ReviewLink> {
      const { data, error, response } = await http.POST("/api/review-links/{link_id}/revoke", { params: { path: { link_id: linkId } } });
      if (!data) return fail(response, error);
      return schemas.ReviewLinkOut.parse(data);
    },
    /** The client's page (no login): the token from the link's address fragment is the only key. */
    async reviewPage(token: string): Promise<ReviewPage> {
      const { data, error, response } = await http.GET("/api/review/page", { params: { header: { "x-review-token": token } } });
      if (!data) return fail(response, error);
      return schemas.ReviewPage.parse(data);
    },
    async reviewDecide(token: string, conceptId: string, body: ReviewDecisionIn): Promise<ReviewPage> {
      const { data, error, response } = await http.POST("/api/review/items/{concept_id}/decision", {
        params: { path: { concept_id: conceptId }, header: { "x-review-token": token } },
        body,
      });
      if (!data) return fail(response, error);
      return schemas.ReviewPage.parse(data);
    },
    async webhookEndpoints(): Promise<WebhookEndpoint[]> {
      const { data, error, response } = await http.GET("/api/settings/webhooks");
      if (!data) return fail(response, error);
      return schemas.WebhookEndpointOut.array().parse(data);
    },
    async createWebhookEndpoint(body: WebhookEndpointIn): Promise<WebhookEndpointCreated> {
      const { data, error, response } = await http.POST("/api/settings/webhooks", { body });
      if (!data) return fail(response, error);
      return schemas.WebhookEndpointCreated.parse(data);
    },
    async updateWebhookEndpoint(id: string, body: WebhookEndpointPatch): Promise<WebhookEndpoint> {
      const { data, error, response } = await http.PATCH("/api/settings/webhooks/{endpoint_id}", { params: { path: { endpoint_id: id } }, body });
      if (!data) return fail(response, error);
      return schemas.WebhookEndpointOut.parse(data);
    },
    async deleteWebhookEndpoint(id: string): Promise<void> {
      const { error, response } = await http.DELETE("/api/settings/webhooks/{endpoint_id}", { params: { path: { endpoint_id: id } } });
      if (!response.ok) fail(response, error);
    },
    async rotateWebhookSecret(id: string): Promise<WebhookEndpointCreated> {
      const { data, error, response } = await http.POST("/api/settings/webhooks/{endpoint_id}/rotate-secret", { params: { path: { endpoint_id: id } } });
      if (!data) return fail(response, error);
      return schemas.WebhookEndpointCreated.parse(data);
    },
    async testWebhookEndpoint(id: string): Promise<WebhookDelivery> {
      const { data, error, response } = await http.POST("/api/settings/webhooks/{endpoint_id}/test", { params: { path: { endpoint_id: id } } });
      if (!data) return fail(response, error);
      return schemas.WebhookDeliveryOut.parse(data);
    },
    async webhookDeliveries(endpointId?: string): Promise<WebhookDelivery[]> {
      const { data, error, response } = await http.GET("/api/settings/webhook-deliveries", { params: { query: endpointId ? { endpoint_id: endpointId } : {} } });
      if (!data) return fail(response, error);
      return schemas.WebhookDeliveryOut.array().parse(data);
    },
    async replayWebhookDelivery(id: string): Promise<WebhookDelivery> {
      const { data, error, response } = await http.POST("/api/settings/webhook-deliveries/{delivery_id}/replay", { params: { path: { delivery_id: id } } });
      if (!data) return fail(response, error);
      return schemas.WebhookDeliveryOut.parse(data);
    },
    async apiKeys(): Promise<ApiKey[]> {
      const { data, error, response } = await http.GET("/api/settings/api-keys");
      if (!data) return fail(response, error);
      return schemas.ApiKeyOut.array().parse(data);
    },
    async createApiKey(body: ApiKeyIn): Promise<ApiKeyCreated> {
      const { data, error, response } = await http.POST("/api/settings/api-keys", { body });
      if (!data) return fail(response, error);
      return schemas.ApiKeyCreated.parse(data);
    },
    async rotateApiKey(id: string): Promise<ApiKeyCreated> {
      const { data, error, response } = await http.POST("/api/settings/api-keys/{key_id}/rotate", { params: { path: { key_id: id } } });
      if (!data) return fail(response, error);
      return schemas.ApiKeyCreated.parse(data);
    },
    async revokeApiKey(id: string): Promise<void> {
      const { error, response } = await http.DELETE("/api/settings/api-keys/{key_id}", { params: { path: { key_id: id } } });
      if (!response.ok) fail(response, error);
    },
    /** What became of a proposal (applied, cancelled, failed), so the card shows it after a reload. */
    async recordAssistantOutcome(messageId: string, outcome: AssistantOutcome): Promise<AssistantMessage> {
      const { data, error, response } = await http.PUT("/api/assistant/messages/{message_id}/outcome", {
        params: { path: { message_id: messageId } },
        body: outcome,
      });
      if (!data) return fail(response, error);
      return schemas.ChatMessage.parse(data);
    },
    /** Keep a file for the next assistant message. Any type; what Athena can read goes to the model. */
    async uploadAssistantAttachment(file: File): Promise<AssistantAttachment> {
      const form = new FormData();
      form.append("file", file);
      const { data, error, response } = await http.POST("/api/assistant/attachments", {
        body: form as unknown as never,
        bodySerializer: (b: unknown) => b as FormData,
      });
      if (!data) return fail(response, error);
      return schemas.ChatAttachment.parse(data);
    },
    /** One message to the assistant, with what is on screen. Reads run; writes come back as proposals. */
    async assistantChat(message: string, context: PageContext, opts: AssistantSend = {}): Promise<AssistantThread> {
      const body = {
        message,
        context,
        mode: opts.mode ?? "thorough",
        autonomy: opts.autonomy ?? "manual",
        automatic: opts.automatic ?? false,
        file_ids: opts.fileIds ?? [],
        replace_from: opts.replaceFrom ?? null,
        thread_id: opts.threadId ?? null,
      };
      const { data, error, response } = await http.POST("/api/assistant/chat", { body });
      if (!data) return fail(response, error);
      return schemas.Thread.parse(data);
    },
  };
}

export type Api = ReturnType<typeof makeApi> & {
  /** This API with its requests tagged by `actionId` (ADR-0067), for a button a person waits on. */
  withAction(actionId: string): Api;
};

/** ADR-0067: the same fetch, with every request tagged so its live steps can be followed. */
const tagged =
  (fetchImpl: typeof fetch, actionId: string): typeof fetch =>
  (input, init) => {
    const req = new Request(input, init);
    req.headers.set("X-Athena-Action", actionId);
    return fetchImpl(req);
  };

export function createApi(baseUrl = "", fetchImpl: typeof fetch = (...a) => fetch(...a)): Api {
  const api = makeApi(baseUrl, fetchImpl) as Api;
  api.withAction = (actionId: string) => createApi(baseUrl, tagged(fetchImpl, actionId));
  return api;
}
