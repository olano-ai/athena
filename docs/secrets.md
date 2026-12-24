# Secrets and API keys

Every key the app uses is an App Platform variable of type **Secret** on the `backend` component of `athena-dev`. The names are listed in [`infra/do/app.dev.yaml`](../infra/do/app.dev.yaml) with no values; the values live only in DigitalOcean, encrypted. Checked on 2026-11-07.

**Never** paste a key into chat (including with Claude), the repository, an issue or a pull request. The commit hooks and CI scan for keys, but a key that was pasted anywhere counts as leaked.

## Two ways to set a key

- **In the web app (easiest):** sign in, open **Settings**, paste the key under its provider and press **Save key**. Athena checks it with the provider, stores it encrypted, and never shows it again: only its last four characters ([ADR-0053](adr/0053-provider-credentials-and-model-choice-in-the-console.md)).
- **In DigitalOcean:** as below.

A provider can have both. Settings then asks **which key Athena uses**; a key you add in Athena is used until you switch back. **Forget the Athena key** deletes it, and the DigitalOcean key is used from then on. **Test connection** shows a green "Connected", a red "Not connected" or an amber "Not checked" with the reason.

**Parallel works without any key**, through its free server with lower rate limits; a key raises the limits. **Higgsfield keys** come as a key ID and a secret: paste them as `KEY_ID:SECRET`.

If `ATHENA_SECRETS_KEY` is lost or replaced, keys entered in the web app can no longer be read: Settings says so and asks you to enter them again. Editing environment variables in the DigitalOcean console from a page opened before a spec change can drop this variable; Settings then shows a banner, and `scripts/do_apply_spec.py --generate backend.ATHENA_SECRETS_KEY --apply` restores it.

## How to set or change a key in DigitalOcean

1. Get the key from the provider (table below). Where the provider offers a monthly spending limit, set one.
2. In the DigitalOcean console: **Apps → athena-dev → Settings → backend → Environment Variables → Edit**.
3. Find the variable (it is already listed, empty), paste the value, tick **Encrypt**, then **Save**.
4. The app redeploys in about 3–5 minutes. **Apps → athena-dev → Activity** shows a green "Deployed" when it is done.

Applying a new version of the spec with `scripts/do_apply_spec.py` keeps values that are already set.

## Which keys, and when

| Variable | Service | Where to get it | Needed from | Used for |
|---|---|---|---|---|
| `ATHENA_SECRETS_KEY` | Athena | generated once by Claude with `do_apply_spec.py --generate`; nobody types or sees it | now (set) | encrypting keys entered in the web app ([ADR-0053](adr/0053-provider-credentials-and-model-choice-in-the-console.md)) |
| `ATHENA_ANTHROPIC_API_KEY` | Anthropic | Anthropic Console → API keys | Phase 1 | Claude: planning, copy and the vision critic ([ADR-0006](adr/0006-llm-provider-strategy.md)) |
| `ATHENA_GOOGLE_AI_API_KEY` | Google AI Studio | aistudio.google.com → Get API key | Phase 1 | Gemini fast tier and Nano Banana Pro images ([ADR-0047](adr/0047-generation-providers-revised.md)) |
| ChatGPT plan (no key) | OpenAI ChatGPT Plus or Pro | in the web app: Settings → ChatGPT plan → **Sign in with ChatGPT**, then type the code shown at auth.openai.com/codex/device | when you want text work on the plan | text and image checking at no extra cost; everyone's work through Athena counts against that plan ([ADR-0053](adr/0053-provider-credentials-and-model-choice-in-the-console.md)) |
| `ATHENA_OPENAI_API_KEY` | OpenAI | platform.openai.com → API keys | Phase 1 | images, and the fallback text model |
| `ATHENA_FIRECRAWL_API_KEY` | Firecrawl | firecrawl.dev → dashboard → API keys | Phase 1 | crawling client websites for the brand library ([ADR-0052](adr/0052-lean-development-topology.md)) |
| `ATHENA_PARALLEL_API_KEY` | Parallel | optional: Parallel works without a key; for higher limits, platform.parallel.ai → API keys ($5 free credit a month) | Phase 1 | web search and page text ([ADR-0010](adr/0010-research-stack-and-bounded-loop.md)) |
| `ATHENA_RESEND_API_KEY` | Resend | optional: resend.com → API Keys, with sending access for your verified domain; set `ATHENA_EMAIL_FROM` to a sender on that domain. Without both, no reminder emails are sent | Phase 3 | gate reminders after 2 and 7 days, from the `ATHENA_EMAIL_FROM` sender ([ADR-0016](adr/0016-human-gates-and-review-board.md)) |
| `ATHENA_HIGGSFIELD_API_KEY` | Higgsfield | console.higgsfield.ai → API credentials, in the agency's **API** organisation (no training opt-out needed, ADR-0077); enter as `KEY_ID:SECRET` | Phase 2 | video and preset image routes ([ADR-0047](adr/0047-generation-providers-revised.md)) |
| `ATHENA_SPACES_KEY`, `ATHENA_SPACES_SECRET` | DigitalOcean Spaces | DigitalOcean console → Spaces Object Storage → Access Keys → Create Access Key (full access, or limited to a bucket `athena-dev-files` in sgp1 that you create first). Paste both values into the **backend** and the **migrate** job's variables. The migrate job creates the private bucket if it does not exist | before files must survive a redeploy | brief attachments, client photos, logos and generated media; without it, files live on the container's temporary disk |
| `ATHENA_DATAFORSEO_LOGIN`, `ATHENA_DATAFORSEO_PASSWORD` | DataForSEO | app.dataforseo.com → API Access (the API password, not the account password) | Phase 4 | keywords, rankings, trends and Google reviews for research |
| `ATHENA_GOOGLE_CLIENT_ID`, `ATHENA_GOOGLE_CLIENT_SECRET` | Google Cloud | Console → APIs & Services → OAuth consent screen (External; while in testing, add each person's Google account as a test user) → Credentials → Create OAuth client ID → Web application. Authorised redirect URI: `<your app URL>/api/auth/google/callback`. Paste both values into the backend's variables | optional | **Sign in with Google** for people already added in Settings, Team; the button appears once both are set ([ADR-0080](adr/0080-named-accounts-and-first-run-setup.md), [ADR-0052](adr/0052-lean-development-topology.md)) |
| Meta app credentials | Meta | developers.facebook.com, plus app review | Phase 4 | publishing to Facebook and Instagram ([ADR-0043](adr/0043-scheduling-and-publishing.md)) |
| `ATHENA_SENTRY_DSN`, Grafana Cloud token | Sentry, Grafana | free tiers | optional | errors and traces ([ADR-0021](adr/0021-observability.md)) |

Variables for Phase 4 and later are added to the spec when that work starts.

## If a key leaks

1. Revoke it at the provider straight away and create a new one.
2. Paste the new key in App Platform as above.
3. Tell the project owner. Deleting a commit or a message is not enough: copies stay in git history, logs and caches.
