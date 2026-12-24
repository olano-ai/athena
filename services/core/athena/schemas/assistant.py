"""The AI assistant (ADR-0035): a bounded loop of typed turns.

Each turn the model returns one `AssistantTurn`: a read tool to call, a proposal for the user to
confirm, or a reply. Reads run at once as the signed-in user. Writes never run here: a proposal is
shown as a card in the panel, and only when the user confirms does the web app call the same API
the screens use (ADR-0054's parity rule). At most 8 tool calls per message.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ToolName = Literal[
    "list_clients",
    "get_client",
    "get_brand_library",
    "list_campaigns",
    "get_campaign",
    "list_files",
    "list_posts",
    "get_overview",
    "web_search",
    "read_page",
    "get_spend",
    "get_generation",
    "get_schedule",
    "price_video",
    "higgsfield_tools",  # ADR-0074: the user's own Higgsfield account
    "higgsfield_read",
    "get_competitors",
    "get_next_steps",
    "api_read",  # ADR-0079: any GET in Athena's API, as the signed-in user
    "api_describe",
    "search_demand",  # DataForSEO (ADR-0010), metered to the agency
    "google_results",
    "google_trends",
]
ActionName = Literal[
    "api_call",  # ADR-0079: any other API change, proposed; secrets are typed on the card
    "fill_form",  # change fields on the form that is open (applied on screen, saved when the user saves)
    "create_client",  # POST /api/clients
    "make_posts",  # POST /api/clients/{id}/posts
    "generate_image",  # POST /api/studio/images
    "generate_video",  # POST /api/studio/videos
    "update_client",  # PATCH /api/clients/{id}
    "create_campaign_from_brief",  # POST /api/clients/{id}/campaigns/from-brief
    "build_brand_library",  # POST /api/clients/{id}/brand-library/build
    "add_pasted_text",  # POST /api/clients/{id}/files/text
    "delete_campaign",  # DELETE /api/campaigns/{id}
    "approve_posts",  # POST /api/posts/{id}/approve
    "plan_campaign",  # POST /api/campaigns/{id}/plan
    "pick_direction",  # POST /api/campaigns/{id}/strategy-pick
    "decide_post",  # POST /api/campaigns/{id}/concepts/{concept_id}/decision
    "approve_gate1",  # POST /api/campaigns/{id}/gate1/approve
    "record_client_feedback",  # POST /api/campaigns/{id}/feedback
    "split_round",  # POST /api/campaigns/{id}/rounds/{number}/split (ADR-0054)
    "close_round",  # POST /api/campaigns/{id}/rounds/{number}/close
    "export_campaign",  # POST /api/campaigns/{id}/export
    "edit_picture",  # POST /api/items/{id}/edit/apply
    "set_budget",  # PUT /api/clients/{id}/budget
    "mark_post",  # POST /api/scheduled-posts/{id}/state
    "reopen_post",  # POST /api/campaigns/{id}/concepts/{concept_id}/reopen
    "localise_post",  # POST /api/campaigns/{id}/concepts/{concept_id}/localise
    "higgsfield_call",  # POST /api/me/higgsfield/call (ADR-0074): spends the user's own credits
    "add_competitors",  # PUT /api/clients/{id}/competitors (adds to the list)
    "read_competitors",  # POST /api/clients/{id}/competitors/collect
]


class ToolCall(BaseModel):
    name: ToolName
    args: dict[str, Any] = Field(default_factory=dict[str, Any])
    why: str = Field(max_length=200, description="One line the user sees while it runs.")


class Proposal(BaseModel):
    """A write the user must confirm. The card shows `summary` and the changes; `args` go to the API."""

    action: ActionName
    summary: str = Field(max_length=300)
    changes: list[str] = Field(default_factory=list[str], max_length=20, description="One line per change.")
    args: dict[str, Any] = Field(default_factory=dict[str, Any])
    cost_note: str = Field(default="No cost.", max_length=120)


class Choice(BaseModel):
    """A button under a reply (ADR-0073): clicking it sends `message` as if the user typed it."""

    label: str = Field(min_length=1, max_length=40)
    message: str = Field(min_length=1, max_length=300)


class AssistantTurn(BaseModel):
    kind: Literal["tool", "proposal", "reply"]
    tool: ToolCall | None = None
    proposal: Proposal | None = None
    reply: str | None = Field(default=None, max_length=4000, description="Markdown, brief, British English.")
    choices: list[Choice] = Field(
        default_factory=list[Choice], max_length=4, description="Buttons offering the likely next steps."
    )


class PageContext(BaseModel):
    """What the user is looking at, sent with every message."""

    path: str = Field(max_length=300)
    client_id: str | None = None
    campaign_id: str | None = None
    form: dict[str, Any] | None = Field(default=None, description="The open form's current values, if any.")
    selection: str | None = Field(default=None, max_length=2000, description="Text the user selected.")


Autonomy = Literal["manual", "auto", "plan"]

# Actions that need the user's Apply even in Auto mode (ADR-0056): deleting, approving, decisions on
# posts, what the client said, publishing states, exports and money limits.
ALWAYS_CONFIRM: frozenset[str] = frozenset(
    {
        "delete_campaign",
        "approve_posts",
        "approve_gate1",
        "pick_direction",
        "decide_post",
        "record_client_feedback",
        "split_round",  # a new round beyond the allowance may be billable (ADR-0054)
        "export_campaign",
        "mark_post",
        "reopen_post",
        "set_budget",
        "higgsfield_call",  # spends the person's own Higgsfield credits (ADR-0074)
    }
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    context: PageContext
    file_ids: list[str] = Field(
        default_factory=list[str],
        max_length=10,
        description="Attachments uploaded to /api/assistant/attachments.",
    )
    replace_from: str | None = Field(
        default=None,
        description="Retry or edit: this earlier message of the user's and everything after it are replaced.",
    )
    # The panel's switch (ADR-0055): which Settings row answers, CHAT_FAST or CHAT.
    mode: Literal["fast", "thorough"] = "thorough"
    # How changes are made (ADR-0056): manual waits for Apply; auto applies all but the always-confirm
    # actions as soon as they are proposed; plan only reads and lays out the steps.
    autonomy: Autonomy = "manual"
    automatic: bool = Field(
        default=False, description="Sent by the panel itself in Auto mode to carry on after a change."
    )
    thread_id: str | None = Field(
        default=None, description="The conversation to continue; the latest one when not given (ADR-0066)."
    )


AttachmentKind = Literal["image", "audio", "video", "document", "file"]


class ChatAttachment(BaseModel):
    id: str
    filename: str
    kind: AttachmentKind
    mime: str
    size: int
    url: str | None = Field(default=None, description="A short-lived link to show or download the file.")
    readable: bool = Field(default=False, description="Athena could read it: an image, or a document's text.")


class ProposalOutcome(BaseModel):
    """Recorded by the panel after Apply (by hand or in Auto mode) or Cancel, so it shows after a reload."""

    status: Literal["applied", "dismissed", "failed"]
    note: str = Field(default="", max_length=300, description="What happened, e.g. the new client's name.")
    href: str | None = Field(
        default=None, max_length=300, pattern=r"^/[^\s]*$", description="Where to open it."
    )
    label: str | None = Field(default=None, max_length=80)
    automatic: bool = False
    media_ids: list[str] = Field(
        default_factory=list[str], max_length=10, description="Pictures or videos it made (studio results)."
    )
    job_id: str | None = Field(default=None, description="A studio video still being made.")


class ToolRun(BaseModel):
    name: ToolName
    why: str
    ok: bool
    summary: str


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    tools: list[ToolRun] = Field(default_factory=list[ToolRun])
    proposal: Proposal | None = None
    attachments: list[ChatAttachment] = Field(default_factory=list[ChatAttachment])
    automatic: bool = False
    auto_apply: bool = Field(
        default=False, description="Auto mode: the panel applies this proposal without waiting for Apply."
    )
    outcome: ProposalOutcome | None = Field(default=None, description="What became of the proposal.")
    outcome_media: list[ChatAttachment] = Field(
        default_factory=list[ChatAttachment], description="The pictures or videos the proposal made."
    )
    cost_usd: float = 0
    input_tokens: int | None = Field(default=None, description="The context this answer used, in tokens.")
    choices: list[Choice] = Field(
        default_factory=list[Choice], description="Buttons under a reply (ADR-0073)."
    )
    created_at: str


class ContextUse(BaseModel):
    """How much the assistant reads each turn (ADR-0066): the latest answer's prompt, as metered."""

    last_input_tokens: int | None = Field(
        default=None,
        description="Tokens the model read for the latest answer (prompt, history, tool results).",
    )
    history_messages: int = Field(description="How many recent messages go to the model each turn.")
    messages: int = Field(description="Messages in this conversation.")
    remembered: int = Field(description="Of those, how many the assistant still sees.")


class Thread(BaseModel):
    id: str
    client_id: str | None
    title: str = "New chat"
    messages: list[ChatMessage]
    context: ContextUse | None = None


class ThreadSummary(BaseModel):
    id: str
    title: str
    messages: int
    preview: str = ""
    updated_at: str
    created_at: str


class ThreadPatch(BaseModel):
    title: str = Field(min_length=1, max_length=120)
