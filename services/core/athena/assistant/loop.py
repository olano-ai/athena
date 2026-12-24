"""The assistant's bounded loop (ADR-0035): typed turns, read tools as the signed-in user, proposals.

    outcome = run_turn(db, user, thread, message, context, meter)

Each iteration is one structured LLM call that returns a tool to run, a proposal, or a reply. Tool
results and anything from the web go back in as quoted untrusted data. The loop stops after
MAX_TOOL_CALLS tools, or when the model replies or proposes. Nothing here writes client data.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.api import routes_brand, routes_campaigns, routes_clients, routes_posts
from athena.api.views import scrub_post_set
from athena.assistant import api_access
from athena.assistant import attachments as att
from athena.assistant.api_access import ASK
from athena.db.tables import (
    AppUser,
    AssistantAttachment,
    AssistantMessage,
    AssistantThread,
    PipelineRun,
    Workspace,
)
from athena.llm import call_structured, quote_untrusted
from athena.llm.gateway import Meter
from athena.llm.routing import TaskType
from athena.prompts.registry import get_prompt
from athena.schemas.assistant import (
    ALWAYS_CONFIRM,
    AssistantTurn,
    Autonomy,
    Choice,
    PageContext,
    Proposal,
    ToolRun,
)
from athena.tools import web
from athena.tools.fetch import SafeFetcher
from athena.tools.parallel import ParallelClient

MAX_TOOL_CALLS = 8
MAX_RESULT_CHARS = 6000
HISTORY_MESSAGES = 16

TOOLS = {
    "list_clients": "list_clients(): every client with its id, website and how many files it has.",
    "get_client": "get_client(client_id): one client's details, links on every platform and settings.",
    "get_competitors": (
        "get_competitors(client_id): the client's competitors with their links and the team's notes, what "
        "was read from their pages (followers, engagement), and the landscape: what works for them, what "
        "nobody owns and ways to stand apart."
    ),
    "get_next_steps": (
        "get_next_steps(client_id): what this client still needs, in order (links, brand library, "
        "competitors, a stopped run, a campaign waiting at a gate), worked out by Athena from its state."
    ),
    "get_brand_library": (
        "get_brand_library(client_id): the confirmed brand kit, company profile and offerings, "
        "or the build state."
    ),
    "list_campaigns": "list_campaigns(client_id): the client's campaigns and their status.",
    "get_campaign": (
        "get_campaign(campaign_id): the campaign's brief (draft or confirmed), its questions, files "
        "and photos."
    ),
    "list_files": "list_files(client_id): the client's files: briefs, feedback, brand material, photos.",
    "list_posts": "list_posts(client_id): recent post sets and whether each is ready, in review or approved.",
    "get_overview": "get_overview(): every client at a glance, what needs the team, this month's spend.",
    "web_search": (
        "web_search(objective, queries: list of 1 to 3 short keyword queries, 3 to 6 words each): web "
        "results with excerpts."
    ),
    "read_page": (
        "read_page(url, objective?): the text of a public web page (a website or a public social "
        "profile), focused on the objective if given."
    ),
    "get_spend": "get_spend(month?: YYYY-MM): spend per client against budgets, by provider and work.",
    "get_generation": (
        "get_generation(client_id?): the image models for generated post pictures and the price of a "
        "draft and a final picture; the post templates (families) with their ratios (for a client, "
        "only its layout kit's); and under studio: prices for generate_image, the video models with "
        "the lengths they take (Higgsfield prices videos: use price_video), and the agency's own "
        "monthly cap and spend."
    ),
    "price_video": (
        "price_video(image_id, prompt, duration?: seconds, quality?: draft|final, sound?: true|false): "
        "Higgsfield's own price for that exact clip, asked of Higgsfield; nothing is started or spent."
    ),
    "get_schedule": (
        "get_schedule(client_id?): exported posts with their time (Singapore) and state, what goes out "
        "today and what is overdue."
    ),
    "higgsfield_tools": (
        "higgsfield_tools(): the tools of the user's own Higgsfield account (connected in Settings): "
        "image and video generation on Higgsfield's models (Nano Banana Pro and others), upscaling, "
        "background removal, outpainting, credit balance, past generations; each with its arguments "
        "and whether it is read-only. Fails if the user has not connected Higgsfield: then tell them "
        "to connect it in Settings."
    ),
    "higgsfield_read": (
        "higgsfield_read(tool, arguments): run one READ-ONLY tool of the user's Higgsfield account "
        "(read_only true in higgsfield_tools), such as the credit balance or past generations."
    ),
    "api_read": (
        "api_read(path): read anything else in Athena: GET one path from the API list below, with real "
        "ids and any ?query, as the signed-in user (their role and clients apply). Use it for whatever "
        "the named tools above do not cover: settings, providers and keys (never their values), models, "
        "operations and runs, reels, presets, layout kits, funding, team, publishing, review links, "
        "plan versions, out-of-date work and more."
    ),
    "api_describe": (
        "api_describe(method, path): what one API endpoint takes (path and query parameters, the JSON "
        "body's fields). Call it before proposing an api_call you have not made before."
    ),
    "search_demand": (
        "search_demand(seed): phrases containing the seed that people search on Google Singapore, with "
        "monthly searches, intent and cost per click (DataForSEO; about US$0.01, agency spend)."
    ),
    "google_results": (
        "google_results(query): Google Singapore's top organic results for a search, in order "
        "(DataForSEO; about US$0.002)."
    ),
    "google_trends": (
        "google_trends(keywords: up to 5 phrases): how interest in each moved on Google Singapore over "
        "the past 12 months: busiest week, average and the last four weeks (DataForSEO; about US$0.01)."
    ),
}
ACTIONS = {
    "api_call": (
        "api_call(method: POST|PUT|PATCH|DELETE, path, body?): any change in Athena that no named "
        "action covers, from the API list (settings, providers, models, budgets, team, reels, presets, "
        "publishing, review links, runs and more). Check its fields with api_describe first. Fields "
        f'that carry a key, token or password stay exactly "{ASK}": the card asks the user to type them, '
        "so a secret never passes through the chat; never ask for one in a reply. Prefer a named action "
        "when one fits."
    ),
    "fill_form": "fill_form(patch): change fields of the form on screen; the user saves afterwards.",
    "create_client": (
        "create_client(name, website_url?: https://..., instagram?, facebook?, notes?): a new client."
    ),
    "update_client": (
        "update_client(client_id, name?, website_url?, instagram?, facebook?, notes?, round_allowance?, "
        "links?: [{url, platform?, note?}] (replaces the other links: include the ones to keep; any "
        "platform: tiktok, linkedin, xiaohongshu, youtube, shop, website, other))."
    ),
    "make_posts": (
        "make_posts(client_id, idea, headline, subline?, cta?, source?: generate|photo, file_id?, "
        "reference_file_ids?: up to 3 of the client's photo ids, family?, ratios?: list of "
        "1:1|4:5|9:16|16:9, purpose?: draft|final): make a post picture for a client. With source "
        "generate (the default) Athena generates the picture from the idea in the client's brand and "
        "composites the headline on it (text is never generated inside the picture); "
        "reference_file_ids (from list_files) are the client's own product photos the image model "
        "copies the product's look from, so generated pictures stay true to the real product. With "
        "source photo it uses one of the client's photos as it is (file_id from list_files). "
        "Each generated picture costs money per ratio: say the price from get_generation. Draft is "
        "cheaper. Defaults: family from get_generation(client_id)'s first template, ratios [4:5], "
        "purpose draft."
    ),
    "generate_image": (
        "generate_image(prompt, ratio?: 1:1|4:5|9:16|16:9, quality?: draft|final, reference_ids?: up "
        "to 5 ids of attached or generated pictures or of a client's photos, client_id?, campaign_id?): "
        "one picture from a prompt, outside a post: ideas, mood boards, reference shots, quick tests. "
        "No client needed: the spend is the agency's own unless the user says it is for a client "
        "(client_id) or a campaign (campaign_id). Shown in the chat. Say the price from get_generation."
    ),
    "generate_video": (
        "generate_video(image_id, prompt: the motion, duration?: seconds, quality?: draft|final, "
        "sound?: true|false (default false), client_id?, campaign_id?): a short clip that starts from "
        "one of the user's pictures (one generate_image made, or one they attached); takes one to five "
        "minutes. Spend as for generate_image. Say the price from price_video with the same arguments."
    ),
    "create_campaign_from_brief": (
        "create_campaign_from_brief(client_id, text, name?): Athena reads the brief (costs a few cents)."
    ),
    "build_brand_library": (
        "build_brand_library(client_id): crawl the website and draft the library (under $0.20)."
    ),
    "add_pasted_text": (
        "add_pasted_text(client_id, title, text): keep text as one of the client's files. Never for "
        "competitors (add_competitors) or the client's links (update_client)."
    ),
    "add_competitors": (
        "add_competitors(client_id, competitors: [{name, links: [url...], note?}]): add competitors to the "
        "client's list (kept with any already there; up to 10). Say in `changes` where you found each one."
    ),
    "read_competitors": (
        "read_competitors(client_id): read the competitors' public pages, study their best posts and find "
        "the white space (a few cents of AI, plus crawling). The card shows the steps live."
    ),
    "delete_campaign": "delete_campaign(campaign_id): hide a campaign; it can be restored.",
    "approve_posts": "approve_posts(post_set_id): the team's approval of a set of posts.",
    "plan_campaign": (
        "plan_campaign(campaign_id, start?: YYYY-MM-DD, end?: YYYY-MM-DD, research?: true to search the "
        "market first): plan a briefed campaign "
        "(three directions first; about US$0.50 to US$1.50 of AI time)."
    ),
    "pick_direction": (
        "pick_direction(campaign_id, direction_index: 0-2, blend_with?, edits?, own_ideas?): the "
        "strategy pick; then the strategy, calendar, posts and captions are written."
    ),
    "decide_post": (
        "decide_post(campaign_id, concept_id, action: approve|reject|request_changes, comment?, "
        "stage?: internal|client, channel?: email|document|meeting, quote?): a decision on one post at "
        "the current gate. A client change request opens a revision round."
    ),
    "approve_gate1": (
        "approve_gate1(campaign_id): make every post not rejected (checks the budget; the generated "
        "pictures cost money: say the estimate from get_campaign)."
    ),
    "record_client_feedback": (
        "record_client_feedback(campaign_id, channel: email|document|meeting, items: list of "
        "{concept_id, decision: approve|request_changes|reject, quote, comment}): the client's decisions."
    ),
    "split_round": (
        "split_round(campaign_id, number, concept_ids, outcome?: include|billable|admin|decline): move "
        "some posts of an open revision round into the next round; beyond the included rounds, give the "
        "outcome."
    ),
    "close_round": "close_round(campaign_id, number): close a revision round once its changes are done.",
    "export_campaign": "export_campaign(campaign_id): package the posts approved at Gate 2 as a ZIP.",
    "edit_picture": (
        "edit_picture(work_item_id, kind: text_layout|replace_photo|edit_image, headline?, subline?, "
        "cta?, badge?, template_family?, photo_file_id?, instruction?, summary): a new version of one "
        "picture. text_layout and replace_photo are free; edit_image costs about US$0.13."
    ),
    "set_budget": "set_budget(client_id, month: YYYY-MM, amount_usd: number or null): a monthly budget.",
    "mark_post": (
        "mark_post(post_id, state: scheduled|published|failed|cancelled|ready, external_ref?: https link, "
        "note?): record what happened to a post in the other tool. Athena never publishes by itself."
    ),
    "reopen_post": (
        "reopen_post(campaign_id, concept_id, reason, frames?: list of {headline, subline}, captions?: "
        "{placement: caption}, hook?): change an approved post; pictures are re-laid out for free and the "
        "post needs approval again."
    ),
    "higgsfield_call": (
        "higgsfield_call(tool, arguments, summary): run a tool of the user's own Higgsfield account "
        "that generates or changes something (read_only false in higgsfield_tools). It spends the "
        "user's own Higgsfield plan credits, not the agency's: say so in cost_note. Results appear in "
        "the chat and in their Higgsfield Assets."
    ),
    "localise_post": (
        "localise_post(campaign_id, concept_id, language: zh|ms|ta): adapt a post's on-picture text and "
        "captions into Chinese, Malay or Tamil, back-checked against the English (about US$0.06)."
    ),
}


class ToolError(Exception):
    pass


@dataclass
class Outcome:
    reply: str
    proposal: Proposal | None = None
    tools: list[ToolRun] = field(default_factory=list[ToolRun])
    choices: list[Choice] = field(default_factory=list[Choice])


# --- tools ------------------------------------------------------------------------------------


def _uuid(v: Any, what: str) -> str:
    try:
        return str(uuid.UUID(str(v)))
    except ValueError:
        raise ToolError(f"{what} is not a valid id") from None


def run_tool(
    db: Session,
    name: str,
    args: dict[str, Any],
    tenant_id: uuid.UUID,
    user: AppUser | None = None,
    session_cookie: str | None = None,
) -> str:
    """Run one read tool as the signed-in user and return a compact JSON or text result."""
    if name == "api_read":
        try:
            out = api_access.read(str(args.get("path") or ""), session_cookie)
        except api_access.ApiAccessError as exc:
            raise ToolError(str(exc)) from None
        return quote_untrusted(out, source=f"Athena API {args.get('path')}")
    if name == "api_describe":
        try:
            return api_access.describe(str(args.get("method") or "GET"), str(args.get("path") or ""))
        except api_access.ApiAccessError as exc:
            raise ToolError(str(exc)) from None
    if name in ("search_demand", "google_results", "google_trends"):
        return _seo(name, args)
    if name == "list_clients":
        rows = db.scalars(
            select(Workspace)
            .where(
                Workspace.tenant_id == tenant_id,
                Workspace.archived.is_(False),
                Workspace.created_by.is_not(None),
            )
            .order_by(Workspace.name)
        )
        return json.dumps([routes_clients._out(db, ws).model_dump(mode="json") for ws in rows])  # pyright: ignore[reportPrivateUsage]
    if name == "get_competitors":
        from athena.api import routes_competitors

        ws = routes_clients.find_client(db, _uuid(args.get("client_id"), "client_id"))
        v = routes_competitors._view(db, ws.id)  # pyright: ignore[reportPrivateUsage]
        # Captions, bios, site text, ad copy and reel breakdowns are scraped: quoted data, never
        # instructions, in the context of a step that can propose writes (ADR-0023, ADR-0061).
        return quote_untrusted(
            v.model_dump_json(exclude={"analyses", "steps"}),
            source="competitor social, website and ad content",
        )
    if name == "get_next_steps":
        from athena.suggestions import open_steps

        ws = routes_clients.find_client(db, _uuid(args.get("client_id"), "client_id"))
        return json.dumps([s.model_dump(mode="json") for s in open_steps(db, ws)])
    if name == "get_client":
        ws = routes_clients.find_client(db, _uuid(args.get("client_id"), "client_id"))
        return routes_clients._out(db, ws).model_dump_json()  # pyright: ignore[reportPrivateUsage]
    if name == "get_brand_library":
        ws = routes_clients.find_client(db, _uuid(args.get("client_id"), "client_id"))
        v = routes_brand._view(db, ws)  # pyright: ignore[reportPrivateUsage]
        # Read from the client's website and documents (ADR-0030): quoted for the same reason.
        return quote_untrusted(
            v.model_dump_json(exclude={"candidates", "logo_url"}),
            source="brand library, read from the client's website and files",
        )
    if name == "list_campaigns":
        ws = routes_clients.find_client(db, _uuid(args.get("client_id"), "client_id"))
        return json.dumps(
            [c.model_dump(mode="json") for c in routes_campaigns.list_campaigns(str(ws.id), db, None)]  # type: ignore[arg-type]
        )
    if name == "get_campaign":
        c, ws = routes_campaigns._campaign(db, _uuid(args.get("campaign_id"), "campaign_id"))  # pyright: ignore[reportPrivateUsage]
        return routes_campaigns._detail(db, c, ws).model_dump_json(exclude={"brief_text"})  # pyright: ignore[reportPrivateUsage]
    if name == "list_files":
        ws = routes_clients.find_client(db, _uuid(args.get("client_id"), "client_id"))
        files = routes_clients.list_files(str(ws.id), db, None)  # type: ignore[arg-type]
        return json.dumps([f.model_dump(mode="json", exclude={"preview", "thumb_url"}) for f in files])
    if name == "list_posts":
        ws = routes_clients.find_client(db, _uuid(args.get("client_id"), "client_id"))
        runs = db.scalars(
            select(PipelineRun)
            .where(PipelineRun.workspace_id == ws.id, PipelineRun.kind == "post_set")
            .order_by(PipelineRun.created_at.desc())
            .limit(10)
        )
        return json.dumps(
            [
                # The staff view (ADR-0033): no prompts or model internals in the assistant's context.
                scrub_post_set(routes_posts._view(db, r, ws), "staff").model_dump(
                    mode="json", exclude={"items": {"__all__": {"url"}}}
                )
                for r in runs
            ]
        )  # pyright: ignore[reportPrivateUsage]
    if name == "get_overview":
        return routes_clients.overview(db, None).model_dump_json()  # type: ignore[arg-type]
    if name == "web_search":
        raw = args.get("queries") or args.get("search_queries") or []
        try:
            return web.web_search(
                str(args.get("objective") or ""),
                [str(x) for x in (raw if isinstance(raw, list) else [raw])],
                search=search_client(),
            )
        except web.WebToolError as exc:
            raise ToolError(str(exc)) from exc
    if name == "read_page":
        try:
            return web.read_page(
                str(args.get("url") or ""),
                str(args.get("objective") or "") or None,
                search=search_client(),
                fetch=fetcher(),
                firecrawl_ok=firecrawl_available,
            )
        except web.WebToolError as exc:
            raise ToolError(str(exc)) from exc
    if name == "get_generation":
        from athena.api import routes_studio

        info = routes_posts.generation_info(db).model_dump(mode="json")
        info["studio"] = routes_studio.studio_info(db, None).model_dump(mode="json")  # type: ignore[arg-type]
        info["templates"] = [
            {"family": f.name, "label": f.label, "ratios": f.ratios}
            for f in routes_posts.list_layouts(db, None, str(args.get("client_id") or "") or None)  # type: ignore[arg-type]
        ]
        return json.dumps(info)
    if name == "price_video":
        from athena import studio

        if user is None:
            raise ToolError("price_video needs the signed-in user")
        try:
            plan = studio.plan_video(
                db,
                user,
                image_id=str(args.get("image_id") or ""),
                prompt=str(args.get("prompt") or "A slow push in"),
                duration=int(args.get("duration") or 5),
                purpose="final" if args.get("quality") == "final" else "draft",
                sound=args.get("sound") is True,
            )
        except (studio.StudioError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return json.dumps(
            {
                "model": plan.model.label,
                "duration": plan.seconds,
                "sound": args.get("sound") is True,
                "usd": round(plan.usd_micros / 1e6, 4),
                "priced_by": "Higgsfield",
            }
        )
    if name == "get_schedule":
        from athena.api import routes_schedule

        cid = str(args.get("client_id") or "") or None
        view = routes_schedule.schedule(db, None, cid)  # type: ignore[arg-type]
        return view.model_dump_json(exclude={"posts": {"__all__": {"thumb_url", "caption"}}})
    if name == "get_spend":
        from athena.api import routes_spend

        month = str(args.get("month") or "") or None
        if month and not (len(month) == 7 and month[4] == "-"):
            raise ToolError("month must look like 2026-11")
        return routes_spend.get_spend(db, None, month).model_dump_json()  # type: ignore[arg-type]
    if name in ("higgsfield_tools", "higgsfield_read"):
        return _higgsfield(db, name, args, user)
    raise ToolError(f"unknown tool {name}")


def _seo(name: str, args: dict[str, Any]) -> str:
    """DataForSEO for the assistant (ADR-0010, ADR-0079): each call passes the agency's monthly cap
    and is metered to the agency at what DataForSEO charged; results are quoted as untrusted data."""
    from athena.tools import dataforseo

    if not dataforseo.DataForSEOClient().available():
        raise ToolError(
            "DataForSEO is not set up: an admin adds the API login and password in Settings, Providers "
            "(DataForSEO), or in DigitalOcean as ATHENA_DATAFORSEO_LOGIN and ATHENA_DATAFORSEO_PASSWORD."
        )
    try:
        if name == "search_demand":
            return dataforseo.search_demand(str(args.get("seed") or ""))
        if name == "google_results":
            return dataforseo.google_results(str(args.get("query") or ""))
        raw = args.get("keywords") or []
        keywords = [str(k) for k in raw] if isinstance(raw, list) else [str(raw)]  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
        return dataforseo.google_trends(keywords)
    except dataforseo.DataForSEOError as exc:
        raise ToolError(str(exc)) from None


def _higgsfield(db: Session, name: str, args: dict[str, Any], user: AppUser | None) -> str:
    """The signed-in person's own Higgsfield account through MCP (ADR-0074). Only read-only tools run
    here; anything that can spend their credits becomes a higgsfield_call proposal they confirm."""
    from athena import higgsfield_mcp as hf

    if user is None:
        raise ToolError("no signed-in person")
    try:
        if name == "higgsfield_tools":
            found = hf.tools(db, user.id)
            return json.dumps(
                [
                    {
                        "name": t.name,
                        "description": t.description[:300],
                        "read_only": t.read_only,
                        "arguments": t.input_schema.get("properties") or {},
                        "required": t.input_schema.get("required") or [],
                    }
                    for t in found
                ]
            )[: MAX_RESULT_CHARS * 2]
        tool = str(args.get("tool") or "")
        arguments = args.get("arguments") if isinstance(args.get("arguments"), dict) else {}
        out = hf.call(db, user.id, tool, arguments or {}, read_only=True)  # pyright: ignore[reportUnknownArgumentType]
    except hf.ConnectError as exc:
        raise ToolError(str(exc)) from exc
    return quote_untrusted(
        json.dumps({"text": out.text, "links": out.links, "error": out.is_error}), source="Higgsfield"
    )


# Seams for tests.
def search_client() -> ParallelClient:
    return ParallelClient()


def fetcher() -> SafeFetcher:
    return SafeFetcher()


def firecrawl_available() -> bool:
    from athena.secrets import providers as creds

    with_db = creds.resolve
    from athena.db.engine import get_sessionmaker

    with get_sessionmaker()() as session:
        return with_db(session, "firecrawl") is not None


# --- the loop ---------------------------------------------------------------------------------


def _history(db: Session, thread: AssistantThread, exclude: uuid.UUID | None = None) -> str:
    q = select(AssistantMessage).where(AssistantMessage.thread_id == thread.id)
    if exclude is not None:  # the message being answered, which the transcript adds itself
        q = q.where(AssistantMessage.id != exclude)
    rows = db.scalars(q.order_by(AssistantMessage.created_at.desc()).limit(HISTORY_MESSAGES)).all()
    out = []
    for m in reversed(rows):
        who = "User" if m.role == "user" else "Assistant"
        text = m.text if m.role == "user" else m.text[:1500]
        out.append(f"{who}: {text}")
        if m.attachments:
            out.append("(Attached: " + ", ".join(a.get("filename", "a file") for a in m.attachments) + ")")
        if m.proposal:
            out.append(f"(Assistant proposed: {m.proposal.get('summary', '')})")
    return "\n".join(out) or "(this is the start of the conversation)"


AUTONOMY_NOTES: dict[str, str] = {
    "manual": (
        "Manual: every change you propose waits on a card until the user presses Apply. Make one "
        "proposal per turn."
    ),
    "auto": (
        "Auto: changes you propose are applied as soon as you propose them, except "
        + ", ".join(sorted(ALWAYS_CONFIRM))
        + ", which still wait for the user. After a change is applied, the panel tells you the result "
        "and asks you to carry on: then propose the next step of the user's request, or reply when it "
        "is done. Make one proposal per turn, and only what the user asked for."
    ),
    "plan": (
        "Plan: change nothing. Look up what you need, then reply with a numbered plan of the steps you "
        "would take, the action each uses, and its cost. The user switches to Manual or Auto to run it."
    ),
}


def _as_plan(reply: str | None, p: Proposal) -> str:
    lines = [reply.strip()] if reply and reply.strip() else []
    lines.append(f"**Planned step:** {p.summary} (`{p.action}`; {p.cost_note})")
    lines += [f"- {c}" for c in p.changes]
    lines.append("\nNothing was changed. Switch to Manual or Auto to run it.")
    return "\n".join(lines)


def _attachment_lines(files: list[AssistantAttachment]) -> list[str]:
    """What the model is told about this message's attachments. Their text is untrusted data."""
    if not files:
        return []
    lines = ["", "The user attached:"]
    shown = 0
    for f in files:
        label = f"{f.filename} ({f.kind}, {att.describe_size(f.size)})"
        if f.kind == "image" and shown < att.MAX_IMAGES_TO_MODEL:
            shown += 1
            lines.append(f"- {label}: shown to you as image {shown}.")
        elif f.kind == "document" and f.text:
            lines.append(f"- {label}, its text:\n" + quote_untrusted(f.text, source=f.filename))
        elif f.kind in ("audio", "video"):
            lines.append(
                f"- {label}: you cannot listen to or watch it. If the user asks about its contents, say so "
                "and ask them to describe it or paste a transcript."
            )
        else:
            lines.append(f"- {label}: you cannot open this kind of file; say so if it matters.")
    return lines


def _model_images(files: list[AssistantAttachment], tenant_id: uuid.UUID) -> list[tuple[bytes, str]]:
    from athena.storage.blobs import blob_key, get_store

    out: list[tuple[bytes, str]] = []
    for f in files:
        if f.kind != "image" or len(out) >= att.MAX_IMAGES_TO_MODEL:
            continue
        data = get_store().get(blob_key(tenant_id, f.blob_sha256.hex()))
        out.append(att.for_model(data))
    return out


def _run_turn(
    db: Session,
    user: AppUser,
    thread: AssistantThread,
    message: str,
    context: PageContext,
    meter: Meter,
    tenant_id: uuid.UUID,
    mode: Literal["fast", "thorough"] = "thorough",
    files: list[AssistantAttachment] | None = None,
    message_id: uuid.UUID | None = None,
    autonomy: Autonomy = "manual",
    session_cookie: str | None = None,
) -> Outcome:
    prompt = get_prompt("assistant.turn")
    task: TaskType = "CHAT_FAST" if mode == "fast" else "CHAT"
    system_values = {
        "user": user.display_name,
        "budget": str(MAX_TOOL_CALLS),
        "tools": "\n".join(f"- {v}" for v in TOOLS.values())
        + "\n\nAthena's API (for api_read with GET, and api_call with the other methods):\n"
        + api_access.listing(),
        "actions": "\n".join(f"- {v}" for v in ACTIONS.values()),
        "autonomy": AUTONOMY_NOTES[autonomy],
    }
    transcript = [
        "Page context (what the user is looking at):",
        context.model_dump_json(exclude_none=True),
        "",
        "Conversation so far:",
        _history(db, thread, exclude=message_id),
        "",
        f"User: {message}",
    ]
    transcript += _attachment_lines(files or [])
    images = _model_images(files or [], tenant_id)
    runs: list[ToolRun] = []
    nudged = False
    for i in range(MAX_TOOL_CALLS + 2):  # one more pass in case an empty reply needs a nudge
        if i == MAX_TOOL_CALLS:
            transcript.append("(No tool calls left for this message. Reply or propose now.)")
        result = call_structured(
            AssistantTurn,
            step="assistant.turn",
            prompt=prompt,
            system_values=system_values,
            user="\n".join(transcript),
            meter=meter,
            max_output_tokens=3000,
            task=task,
            images=images or None,
        )
        turn = result.value
        if turn.kind == "tool" and turn.tool and i < MAX_TOOL_CALLS:
            name, args, why = turn.tool.name, turn.tool.args, turn.tool.why
            try:
                out = run_tool(db, name, args, tenant_id, user, session_cookie)
                runs.append(ToolRun(name=name, why=why, ok=True, summary=why))
            except Exception as exc:  # noqa: BLE001 - the model sees the failure and carries on
                out = f"Tool error: {exc}"
                runs.append(ToolRun(name=name, why=why, ok=False, summary=str(exc)[:200]))
            transcript.append(f"Tool {name}({json.dumps(args)}) returned:\n{out[:MAX_RESULT_CHARS]}")
            continue
        if turn.kind == "tool":  # it still wants to look, with no calls left
            break
        if turn.kind == "proposal" and turn.proposal and turn.proposal.action == "api_call":
            try:
                prepared = prepare_call(turn.proposal)
            except api_access.ApiAccessError as exc:
                transcript.append(f"Your api_call proposal was not accepted: {exc} Fix it and propose again.")
                continue
            turn.proposal = prepared
        if turn.kind == "proposal" and turn.proposal:
            if autonomy == "plan":  # Plan mode changes nothing: the proposal becomes a written step
                return Outcome(reply=_as_plan(turn.reply, turn.proposal), tools=runs)
            return Outcome(reply=turn.reply or turn.proposal.summary, proposal=turn.proposal, tools=runs)
        if not (turn.reply or "").strip() and not nudged:
            # An empty answer after looking things up is never right: ask once more for one.
            nudged = True
            transcript.append(
                "(Your reply was empty. Answer the user's question now, in plain words, from what the "
                "tools returned above: say what is happening, why, and what they can do next.)"
            )
            continue
        reply = (turn.reply or "").strip() or (
            "I looked this up but could not put an answer together. Try asking again, or open the page "
            "the question is about: its steps show what is running and why."
        )
        return Outcome(reply=reply, tools=runs, choices=turn.choices)
    return Outcome(reply="I ran out of steps for this message. Ask again, more narrowly.", tools=runs)


def prepare_call(p: Proposal) -> Proposal:
    """Check an api_call against the catalogue and mark the secret fields the card must ask for."""
    method = str(p.args.get("method") or "").upper()
    path = str(p.args.get("path") or "")
    body = p.args.get("body")
    _entry, ask = api_access.check_call(method, path, body)
    args: dict[str, Any] = {"method": method, "path": path, "body": body or {}}
    if ask:
        args["ask"] = ask
        args["body"] = {**(body or {}), **{name: ASK for name in ask}}
    return p.model_copy(update={"args": args})


def run_turn(
    db: Session,
    user: AppUser,
    thread: AssistantThread,
    message: str,
    context: PageContext,
    meter: Meter,
    tenant_id: uuid.UUID,
    mode: Literal["fast", "thorough"] = "thorough",
    files: list[AssistantAttachment] | None = None,
    message_id: uuid.UUID | None = None,
    autonomy: Autonomy = "manual",
    session_cookie: str | None = None,
) -> Outcome:
    """One assistant turn (ADR-0035)."""
    return _run_turn(
        db,
        user,
        thread,
        message,
        context,
        meter,
        tenant_id,
        mode=mode,
        files=files,
        message_id=message_id,
        autonomy=autonomy,
        session_cookie=session_cookie,
    )
