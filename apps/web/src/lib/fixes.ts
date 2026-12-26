/**
 * ADR-0070: every error shown to staff says how to fix it. This table turns the messages the API
 * already sends into numbered steps and, where one place fixes it, a button that goes there. An error
 * not listed here still gets the generic steps and "Ask Athena". Keep entries in step with the
 * messages in services/core (search for the quoted phrase there).
 */

export type FixContext = { clientId?: string | null; campaignId?: string | null };
export type Fix = { steps: string[]; action?: { label: string; href: string } };

const clientPage = (c: FixContext, anchor = "") => (c.clientId ? `/clients/view/?id=${c.clientId}${anchor}` : "/clients/");
const brandLibrary = (c: FixContext) => (c.clientId ? `/clients/brand/?id=${c.clientId}` : "/clients/");
const KEYS = "/settings/#providers-heading";

type Rule = { match: RegExp; fix: (c: FixContext) => Fix };

const RULES: Rule[] = [
  {
    match: /needs? (a )?higgsfield key|higgsfield key \(settings/i,
    fix: () => ({
      steps: [
        "Open Settings, Providers and keys.",
        "An admin adds the agency's Higgsfield key (a key id and secret from Higgsfield's API console).",
        "Come back and try again.",
      ],
      action: { label: "Add the Higgsfield key", href: KEYS },
    }),
  },
  {
    // ADR-0038: one stopped shot of a reel is made again on its own; these are the refusals that button can meet.
    match: /has not stopped, so there is nothing to try again|picture is not finished any more|The reel was not put together because/i,
    fix: () => ({
      steps: [
        "A reel is joined only when every shot is a finished clip. The message says which shot is the problem.",
        "Press Try this shot again on that shot: only it is made again, and the other shots are kept.",
        "If the shot's frame is not finished, finish or make that frame again first, then make a new reel from the frames.",
      ],
    }),
  },
  {
    match: /ffmpeg/i,
    fix: () => ({
      steps: [
        "Reels are joined on the server with ffmpeg, and this server does not have it.",
        "Ask whoever deploys Athena to redeploy the latest backend image, which includes ffmpeg.",
        "Single clips from a picture still work meanwhile.",
      ],
    }),
  },
  {
    match: /switched off: the owner|switched off until the owner|is switched off/i,
    fix: () => ({
      steps: [
        "This route is off on purpose until the owner makes a choice (which Higgsfield presets Athena may use, or which Higgsfield tool makes a picture on a personal plan).",
        "Ask the owner, or press Ask Athena to draft the question.",
        "Meanwhile choose the agency's account, or make the picture another way.",
      ],
    }),
  },
  {
    match: /did not switch accounts/i,
    fix: () => ({
      steps: [
        "Athena never moves a picture to another account by itself, so nothing was spent on the agency's account.",
        "Reconnect your Higgsfield account in Settings, or top up the plan's credits at Higgsfield, then press Try again.",
        "Or press Continue with the agency's account on the picture, which shows the price first.",
      ],
      action: { label: "Open Your Higgsfield account", href: "/settings/#higgsfield" },
    }),
  },
  {
    match: /higgsfield (account is not connected|refused your connection|did not accept)|connect your higgsfield/i,
    fix: () => ({
      steps: [
        "Open Settings, Your Higgsfield account.",
        "Press Connect my Higgsfield account and sign in to Higgsfield (a paid Higgsfield plan is needed).",
        "Come back and ask the assistant again.",
      ],
      action: { label: "Connect Higgsfield", href: "/settings/#higgsfield" },
    }),
  },
  {
    match: /logo('s file)? is missing from file storage|brand logo/i,
    fix: (c) => ({
      steps: [
        "Press Try again first: Athena now fetches a lost logo again from the client's website by itself.",
        "If it fails again, open the client page and, under Files, add the logo as “Brand material” with “logo” in its file name.",
        "Come back here and press Try again on this picture.",
      ],
      action: { label: "Add the logo on the client page", href: clientPage(c, "#files") },
    }),
  },
  {
    match: /missing from file storage/i,
    fix: (c) => ({
      steps: [
        "Press Try again first.",
        "If it fails again, press Use another photo and pick one the client already has.",
        "Or upload the photo again on the client page under Files (as “Photos and videos”), then try again.",
      ],
      action: { label: "Open the client's files", href: clientPage(c, "#files") },
    }),
  },
  {
    match: /firecrawl does not read|does not read (instagram|facebook|tiktok|linkedin) pages|not read: (add|connect)/i,
    fix: () => ({
      steps: [
        "In Settings, under Providers and keys, add the agency's “Instagram research account” token. It reads any business or creator Instagram account.",
        "Or connect the client's own Facebook Page and Instagram on the client page, under Publishing.",
        "Then refresh the brand library or read the competitors again.",
      ],
      action: { label: "Add the Instagram research account", href: KEYS },
    }),
  },
  {
    // ADR-0010: Meta's Ad Library key refused, or its search failed.
    match: /ad library/i,
    fix: () => ({
      steps: [
        "Open Settings, Providers and keys and find Meta Ad Library.",
        "Paste a fresh token from a Meta developer account that has confirmed its identity, then press Check. Without a key the search stays off.",
        "Meta's API shows commercial ads only where they ran in the EU or UK, so for Singapore also search Meta's Ad Library website and paste the ads you find under “Ads you found” on the competitor.",
      ],
      action: { label: "Open Providers and keys", href: KEYS },
    }),
  },
  {
    // ADR-0072: a public page that showed a login wall, an empty page or nothing readable to visitors.
    match: /not read automatically yet|login wall|logged-out visitor|verification page|no public profile data/i,
    fix: (c) => ({
      steps: [
        "Open the link yourself to see whether the page shows anything without signing in. Athena only reads what a visitor sees, in small amounts, and never signs in.",
        "If it does, copy what matters: on the competitor, open Posts by hand and enter a few posts with the counts you see. They are rated and analysed like any others.",
        "Or write what you noticed under What you noticed, and Athena weighs your note.",
      ],
      action: { label: "Open the client page", href: clientPage(c, "#competitors") },
    }),
  },
  {
    match: /no firecrawl key|needs the firecrawl key|firecrawl rejected the key/i,
    fix: () => ({
      steps: ["Open Settings, Providers and keys.", "Add or replace the Firecrawl key, then press Check.", "Run the step again."],
      action: { label: "Open Providers and keys", href: KEYS },
    }),
  },
  {
    match: /no credits left/i,
    fix: () => ({
      steps: ["Top up the provider account named in the message (for Firecrawl: firecrawl.dev, Billing).", "Run the step again."],
      action: { label: "Open Providers and keys", href: KEYS },
    }),
  },
  {
    // ADR-0009: the brand library build could not read the client's website, or has no address to read.
    match: /no website address|add the client's website|website (could not be fetched|answered \d+)|could not read any page of the site/i,
    fix: (c) => ({
      steps: [
        "Open the client page and check the Website field under Details: it needs the full address of the client's own site, such as https://example.com.",
        "Open that address in a private browser window. If it does not load, or asks you to sign in, ask the client for the right address or wait until the site is back.",
        "Correct the address and press Save details, then go back to the brand library and start the build again.",
      ],
      action: { label: "Check the website address", href: clientPage(c, "#p-web") },
    }),
  },
  {
    match: /reconnect the client's page|refused the connection|lacks a permission|connect this client's facebook page/i,
    fix: (c) => ({
      steps: [
        "Open the client page and find Publishing to Facebook and Instagram.",
        "Disconnect, then connect again with a new Page access token that has pages_show_list, pages_read_engagement, instagram_basic and instagram_manage_insights for reading, and instagram_content_publish and pages_manage_posts for publishing (plus business_management if the Page is in a Meta Business portfolio).",
        "Try again.",
      ],
      action: { label: "Open the client's connection", href: clientPage(c) },
    }),
  },
  {
    // ADR-0043: a video Meta would refuse (length or shape), caught before anything is sent.
    match: /need a [\d:]+( or [\d:]+)* video; this one is|take videos between .* seconds; this one is/i,
    fix: (c) => ({
      steps: [
        "Instagram and Facebook only take videos of a certain length and shape. The message says what this one is and what they take.",
        "Open the post's campaign and make the video or reel again: a vertical 9:16 reel, with the shots adding up to a length in the range.",
        "When the new video is finished, export the campaign again. The post is updated and marked as needing to go out again.",
      ],
      action: c.campaignId ? { label: "Open the campaign", href: `/campaigns/view/?id=${c.campaignId}` } : undefined,
    }),
  },
  {
    match: /could not prepare the video/i,
    fix: () => ({
      steps: [
        "Instagram could not open the video file, or its link had stopped working.",
        "Press Publish again: Athena sends a fresh link. Links last seven days, so an old scheduled post may need this.",
        "If it fails again, make the video again (an MP4, vertical 9:16) and export the campaign again.",
      ],
    }),
  },
  {
    // ADR-0038: a reel from a campaign concept is offered after Gate 1 approved the post, from finished frames.
    match: /Reels are made from finished frames|is not finished yet\. Reels/i,
    fix: (c) => ({
      steps: [
        "Approve the post at Gate 1 first: reels are cut from the frames made after that, and only from frames that finished their checks.",
        "If a frame stopped, open it and press Try again (or choose another photo), then wait until it shows ready.",
        "Come back to the post and press Make a reel.",
      ],
      action: c.campaignId ? { label: "Open the campaign", href: `/campaigns/view/?id=${c.campaignId}` } : undefined,
    }),
  },
  {
    match: /Every shot must be in the same (size|language)|is in the reel twice/i,
    fix: () => ({
      steps: [
        "A reel is cut from frames of one size and one language, each used once.",
        "Choose the size (and language) in the reel's size menu, then tick only frames of that kind.",
        "Press Make the reel again.",
      ],
    }),
  },
  {
    match: /consent to (make|a video|animate)|their consent to .* is not on record/i,
    fix: (c) => ({
      steps: [
        "The message names the photo that shows people without their consent on record.",
        'Open the media library and tick "The people shown agreed" on that photo once they have agreed, or use another photo.',
        "Press Make the reel again.",
      ],
      action: { label: "Open the client's media", href: clientPage(c) },
    }),
  },
  {
    match: /budget/i,
    fix: () => ({
      steps: ["Open Spend and check this client's month and campaign budgets.", "Raise the budget if the work is worth it, or wait for next month.", "Try again."],
      action: { label: "Open Spend", href: "/spend/" },
    }),
  },
  {
    match: /cannot keep a signing secret|cannot keep a secret/i,
    fix: () => ({
      steps: [
        "Athena needs its encryption key to seal a webhook's signing secret. Ask whoever manages DigitalOcean to set the secret ATHENA_SECRETS_KEY on the app (32 random bytes, url-safe base64).",
        "Wait for the app to restart, then open Settings, Webhooks and try again.",
      ],
      action: { label: "Open Webhooks", href: "/settings/#integrations-heading" },
    }),
  },
  {
    match: /will not post to that address|address cannot be reached|not an event athena sends/i,
    fix: () => ({
      steps: [
        "Use the public https address of the system that receives the events, for example https://example.com/hooks/athena. Addresses inside a network, localhost and private addresses are refused on purpose.",
        "Check the address opens from outside your network, then press Add again.",
      ],
      action: { label: "Open Webhooks", href: "/settings/#integrations-heading" },
    }),
  },
  {
    match: /endpoint is switched off|endpoint answered|endpoint no longer exists|no answer: /i,
    fix: () => ({
      steps: [
        "Open the delivery in the log: it shows what the receiving system answered.",
        "Fix the receiver (it must answer 200 within 10 seconds), or switch the endpoint on if it is off.",
        "Press Send a test, or Replay on the delivery that failed.",
      ],
      action: { label: "Open Webhooks", href: "/settings/#integrations-heading" },
    }),
  },
  {
    match: /client review links (are switched off|stay off)/i,
    fix: () => ({
      steps: [
        "Client review links are off until an admin switches them on.",
        "Until then, record the client's decisions yourself from their email, call or document under Client feedback.",
        "An admin switches the links on in Settings, Client review links.",
      ],
      action: { label: "Open Client review links", href: "/settings/#client-links-heading" },
    }),
  },
  {
    match: /cannot sign review links/i,
    fix: () => ({
      steps: [
        "Athena signs each link with a key derived from its encryption key. Ask whoever manages DigitalOcean to set the secret ATHENA_SECRETS_KEY on the app (32 random bytes, url-safe base64).",
        "Wait for the app to restart, then try again. Changing that key later ends every link already sent.",
      ],
      action: { label: "Open Client review links", href: "/settings/#client-links-heading" },
    }),
  },
  {
    match: /does not review gate|live links|waits at gate 1 or gate 2/i,
    fix: (c) => ({
      steps: [
        "A link is made for the gate the campaign is waiting at, and only when the client reviews that gate.",
        "To change what the client reviews, open the campaign's client review setting, or the client's page for the default.",
        "If the run already has ten live links, switch one off first.",
      ],
      action: { label: "Open the client", href: clientPage(c) },
    }),
  },
  {
    match: /no .*key is set|rejected (this|the) key|athena_[a-z_]+_key|encryption key/i,
    fix: () => ({
      steps: ["Open Settings, Providers and keys.", "Add the missing key (or ask an admin to set it in DigitalOcean), then press Check.", "Try again."],
      action: { label: "Open Providers and keys", href: KEYS },
    }),
  },
  {
    match: /brand library/i,
    fix: (c) => ({
      steps: ["Open the client's brand library and check it is built and confirmed.", "Fix or confirm what it shows, then try again."],
      action: { label: "Open the brand library", href: brandLibrary(c) },
    }),
  },
  {
    match: /rate limit|could not be reached|timed out|took too long|answered 5\d\d|try again in a minute|overloaded/i,
    fix: () => ({ steps: ["Wait a minute: the provider was busy or unreachable.", "Try again. Nothing extra is charged for a call that did not answer."] }),
  },
];

const GENERIC: Fix = {
  steps: ["Read the message above: it names what went wrong.", "Try again once.", "If it happens again, press Ask Athena: it sees this page and can fix most problems with you."],
};

export function fixFor(message: string, ctx: FixContext = {}): Fix {
  const rule = RULES.find((r) => r.match.test(message));
  return rule ? rule.fix(ctx) : GENERIC;
}

/** The message "Ask Athena" sends: the error, where it happened, and a request for steps. */
export function askAbout(message: string, where?: string): string {
  return `This error appeared${where ? ` (${where})` : ""}: "${message}" What went wrong, and how do I fix it? If you can fix it for me, propose it.`;
}
