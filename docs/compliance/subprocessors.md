# Subprocessors: who receives what, and who may train on it

ADR-0059 lets providers train on what Athena sends them. Athena keeps no training control
(ADR-0077): the people who connect providers choose the accounts, plans and models, and Athena cannot
see an account's data settings. This page is information for staff and for the agency's client
agreements. The provider list is `services/core/config/providers.yaml` (`free_tier`, `terms_checked`,
and a comment on each provider's terms). Vendor terms change: each row says when it was last read.

| Provider (credential) | What Athena sends | Trains on inputs? | Terms last read |
|---|---|---|---|
| Google AI Studio, free tier (`google_ai_free`) | Prompts and pictures for analysis work (the V tier first, ADR-0059) | **Yes**: Google uses unpaid-quota content to improve its products, and people may review it (Gemini API Additional Terms, "Unpaid Services") | 2026-11-08 |
| Google AI Studio, paid (`google_ai`) | Prompts, pictures, image generation | No: paid-quota prompts and responses are not used to improve products (same terms, "Paid Services") | 2026-11-08 |
| Anthropic API (`anthropic`) | Prompts and pictures | No: the Commercial Terms say Anthropic may not train models on customer content | 2026-11-08 |
| OpenAI API (`openai`) | Prompts, pictures, image generation | No: API Platform data is not used for training unless the organisation opts in | 2026-11-08 |
| ChatGPT plan (`openai_codex`) | Prompts and pictures, on the agency's own ChatGPT membership | **Possibly**: individual plans may train unless "Improve the model for everyone" is off, which Athena cannot see | 2026-11-08 |
| Firecrawl (`firecrawl`) | Public web pages to read (client sites, public social pages) | No clause on training in its privacy policy (rev. 2024-12-26); zero data retention is enterprise-only and data is stored in the US. Athena sends public pages only | 2026-11-08 |
| Parallel (`parallel`) | Search queries and public pages | **Yes**: the Customer Terms (effective 2026-10-17) let Parallel train its models on customer content, not linked to any individual, except on enterprise or zero-retention plans | 2026-11-08 |
| Higgsfield (`higgsfield`) | Finished pictures to animate, video prompts | **Yes, unless opted out**: API Terms 7.2 allow training unless the workspace switches it off in its settings (up to 10 business days to apply). The agency leaves training on (ADR-0077) | 2026-11-08 |

Unchanged by ADR-0059: credentials never go into prompts (ADR-0028), web content stays untrusted input
(ADR-0023), photos of people need recorded consent (ADR-0024), and PDPA cross-border transfer
disclosures still apply.
