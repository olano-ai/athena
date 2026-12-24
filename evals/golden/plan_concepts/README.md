# plan_concepts: planned posts, reel proposals and shot lists (ADR-0038, ADR-0061)

Six frozen batches for fictional clients, made by `make_cases.py`: a strategy, calendar slots (story and feed), the client's photos and the default layout kit. `expected.reel_slots` are story slots whose theme runs as a sequence, where a reel cut from the post's frames fits; `expected.no_reel_slots` are feed slots and single-message stories. `expected.film_slots` are posts the client should film themselves (a shot list, frames marked `film`): the barber case, whose notes say they film their own reels and have no footage of a cut.

The suite calls `plan.concepts` through `athena.steps.planning.plan_batch`, the same function the step uses, then grades the checked concepts: every slot planned, photo ids real, templates from the kit, reels proposed where expected and nowhere else, frames to film where expected and nowhere else, and no invented numbers. Version 1.0 cannot propose a reel, so it fails `reel_proposed`; that is the gap a new version has to close. Version 2.0 was written before frames could be filmed, yet passed the barber case from the schema and the team's notes alone (6/6); 3.0 says when to film in so many words and was promoted on 6/6 with the judge non-inferior.

Run on demand only (ADR-0076): `python -m athena.evals.run plan_concepts --spend`, or the manual `evals` workflow.
