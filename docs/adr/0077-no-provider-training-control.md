---
status: Accepted
date: 2026-11-09
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0023, ADR-0028, ADR-0047, ADR-0053, ADR-0057, ADR-0059]
---

# ADR-0077: Athena keeps no provider training control (amends 0059)

> **Implementation:** ✅ Completed: the per-client `provider_training` switch, its column (dropped by migration 0041), the `trains_on_inputs` flag and every guard built on them (model routing, assistant turns, Parallel search, Higgsfield video, the Settings choice) are gone; `free_tier` stays because routing uses it; which providers train is recorded as information in `config/providers.yaml` comments and `docs/compliance/subprocessors.md` (checked 2026-11-09; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0059 let providers train on what Athena sends them, and added a per-client switch that kept a client's calls off free tiers and providers recorded as training. The owner reviewed it on 2026-11-09. People connect the providers and accounts themselves, choose the models in Settings and connect their own Higgsfield accounts. Athena cannot see those accounts' data settings, so it cannot honour a promise it makes in their name. athena-dev already runs on free tiers that train. Should Athena keep a training control at all?

## Decision drivers

- A setting Athena cannot enforce is a false promise to a client.
- The user who connects a provider decides which account, plan and model it uses.
- Fewer switches and guards mean fewer runs stopped for reasons staff cannot fix in Athena.

## Considered options

1. Remove the control: no per-client switch, no training flag, no guards. Record training terms as information only.
2. Keep ADR-0059's per-client switch and its guards.
3. Keep the switch but only as a label shown at the gates, with no routing effect.

## Decision outcome

**Chosen option 1**, because Athena cannot guarantee what a connected account does with its inputs, and the owner accepts training on the agency's and its clients' material.

- The workspace field `provider_training`, its API field and the Settings choice are removed. Migration 0041 drops the column (its downgrade restores it, defaulting to `allowed`).
- `trains_on_inputs` is removed from `config/providers.yaml` and the provider catalogue. `free_tier` stays: routing still lets a free-tier model be tried without a saved key (ADR-0059).
- Nothing refuses a call because of training: model routing, assistant turns, Parallel web search (ADR-0057) and Higgsfield video (ADR-0047) run for every client.
- Higgsfield's training opt-out is not needed and is no longer an owner item.
- Each provider's training terms stay in the comments in `config/providers.yaml` and in `docs/compliance/subprocessors.md`, as information for staff and for the agency's client agreements.
- Unchanged from ADR-0059: free tiers first, free calls metered at US$0, rate limits fall through to the next model, credentials never in prompts (ADR-0028), web content still untrusted (ADR-0023).

### Consequences

- Good, because Athena promises nothing it cannot check.
- Good, because no run, search or video stops on a training rule.
- Bad, because a client who objects to training cannot be protected inside Athena. The agency has to choose paid accounts that do not train for that client's work, outside Athena.
- Neutral, the agency's client agreements should say that AI providers may process and learn from campaign material (as ADR-0059 already noted).

### Confirmation

- No code reads a training flag: a search for `provider_training`, `trains_on_inputs` or `training_forbidden` finds only this ADR, ADR-0059's history and migrations 0031 and 0041.
- Tests: a client has no training field and a PATCH carrying one changes nothing; a free-tier model is tried first and metered at US$0; Parallel searches never refuse on training.

## Pros and cons of the options

### Remove the control (chosen)

- Good, because it matches what Athena can actually enforce.
- Bad, because there is no in-app protection for a client who objects.

### Keep the switch and guards

- Good, because a client who objects is protected for the providers Athena knows about.
- Bad, because it depends on Athena knowing each connected account's data settings, which it cannot see, and it blocked Parallel search and Higgsfield video outright.

### A label only

- Good, because it reminds staff of a client's wish.
- Bad, because a setting that does nothing reads like a guarantee.

## Challenges to the brief

None.

## Revisit triggers

- A client contract or a regulator requires that client material is never used for training.
- `athena-prod` opens to paying clients (ADR-0051) and their agreements need a stated policy.

## More information

- ADR-0059 for free tiers first; `docs/compliance/subprocessors.md` for each provider's terms.
