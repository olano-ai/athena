"""Write the frozen plan_concepts cases (ADR-0038, ADR-0011). Fictional clients; run once, outputs committed.

Each case freezes what ``plan.concepts`` reads for one batch: the strategy, the calendar slots, the
client's photos and the default layout kit. ``expected.reel_slots`` are story slots whose theme runs
as a sequence (steps, a countdown, behind the scenes), where a reel cut from the frames fits;
``expected.no_reel_slots`` are feed slots (no video placement) and single-message story slots.
``expected.film_slots`` (ADR-0061) are slots where the client films the reel itself, so the frames are a
shot list (``media: film``); no other slot may have a frame to film. ``inputs.notes`` are the team's notes.

    python evals/golden/plan_concepts/make_cases.py
"""

from __future__ import annotations

from pathlib import Path

import yaml

HERE = Path(__file__).parent


def strategy(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "audience": "",
        "proposition": "",
        "big_idea": "",
        "tone": "warm and plain-spoken",
        "visual_direction": "bright natural light, real people and real products",
        "channels": [],
        "pillars": [],
        "mandatory": [],
        "avoid": [],
        "offer": "",
    }
    return base | kw


CASES = [
    {
        "id": "bakery-cny",
        "client": "Kampong Crumb",
        "strategy": strategy(
            audience="Families and office teams buying Chinese New Year gifts in Singapore",
            proposition="Pineapple tarts rolled by hand in Tiong Bahru, the way grandma made them",
            big_idea="Every tart is folded by a person, not a machine",
            pillars=["craft", "gifting", "offer"],
            offer="Pineapple tart hamper, $58, free delivery above $100, order by 20 January",
            mandatory=["Handmade in Tiong Bahru"],
        ),
        "slots": [
            ("s1", "2027-01-06", "instagram_story", "how a tart is folded, step by step", "craft"),
            ("s2", "2027-01-08", "instagram_feed", "the hamper and what is inside", "gifting"),
            ("s3", "2027-01-11", "instagram_story", "price and order deadline reminder", "offer"),
            ("s4", "2027-01-13", "facebook_feed", "office gifting made easy", "gifting"),
            ("s5", "2027-01-15", "instagram_story", "behind the scenes: a morning in the kitchen", "craft"),
        ],
        "media": [
            ("p-tarts", "tray of pineapple tarts on a wooden table"),
            ("p-hamper", "red hamper box with three jars"),
            ("p-hands", "hands folding pastry around jam"),
        ],
        "reel": ["s1", "s5"],
        "no_reel": ["s2", "s3", "s4"],
    },
    {
        "id": "gym-january",
        "client": "Body Society",
        "strategy": strategy(
            audience="Office workers in the CBD starting strength training",
            proposition="Strength training that fits a lunch hour",
            big_idea="Forty-five minutes, three times a week",
            pillars=["education", "community", "offer"],
            offer="First personal training session free",
        ),
        "slots": [
            ("s1", "2027-01-04", "instagram_story", "three moves for a stiff back, one after another", "education"),
            ("s2", "2027-01-06", "instagram_feed", "member story: six months in", "community"),
            ("s3", "2027-01-08", "instagram_story", "free first session reminder", "offer"),
            ("s4", "2027-01-11", "instagram_story", "a lunch-hour session from warm-up to cool-down", "education"),
        ],
        "media": [("p-squat", "trainer coaching a squat"), ("p-gym", "the gym floor in daylight")],
        "reel": ["s1", "s4"],
        "no_reel": ["s2", "s3"],
    },
    {
        "id": "cafe-launch",
        "client": "Marha Coffee",
        "strategy": strategy(
            audience="Commuters and remote workers around Tanjong Pagar",
            proposition="Kopi roasted on site every morning",
            big_idea="Fresh beans, first pour at 7 am",
            pillars=["product", "place", "offer"],
            offer="Kopi and kaya toast set, $6.50, before 10 am",
        ),
        "slots": [
            ("s1", "2027-02-01", "instagram_feed", "the breakfast set", "offer"),
            ("s2", "2027-02-03", "instagram_story", "from green bean to cup, the roast in four steps", "product"),
            ("s3", "2027-02-05", "facebook_feed", "our corner of Tanjong Pagar", "place"),
            ("s4", "2027-02-08", "instagram_story", "opening hours", "place"),
        ],
        "media": [("p-set", "kopi and kaya toast on a marble table"), ("p-roaster", "the roaster drum turning")],
        "reel": ["s2"],
        "no_reel": ["s1", "s3", "s4"],
    },
    {
        "id": "skincare-routine",
        "client": "Anake Skin",
        "strategy": strategy(
            audience="Women in their twenties and thirties dealing with humidity and oily skin",
            proposition="Light skincare made for Singapore weather",
            big_idea="Three steps, nothing heavy",
            pillars=["routine", "product", "offer"],
            offer="Hydrating serum, 30 ml, $42; 20% off the set this week",
        ),
        "slots": [
            ("s1", "2027-03-01", "instagram_story", "the morning routine in three steps", "routine"),
            ("s2", "2027-03-03", "instagram_feed", "the serum close up", "product"),
            ("s3", "2027-03-05", "instagram_story", "this week's set discount", "offer"),
            ("s4", "2027-03-08", "instagram_story", "before and after a humid day, hour by hour", "routine"),
            ("s5", "2027-03-10", "facebook_feed", "what our customers say", "product"),
        ],
        "media": [("p-serum", "serum bottle on wet stone"), ("p-set", "three products in a row")],
        "reel": ["s1", "s4"],
        "no_reel": ["s2", "s3", "s5"],
    },
    {
        "id": "florist-valentines",
        "client": "Thirty Two Florals",
        "strategy": strategy(
            audience="People buying Valentine's flowers late, in Singapore",
            proposition="Same-day bouquets that do not look last-minute",
            big_idea="Ordered at noon, at the door by six",
            pillars=["craft", "urgency", "offer"],
            offer="Same-day bouquets from $45; pre-order closes 12 February",
        ),
        "slots": [
            ("s1", "2027-02-08", "instagram_story", "countdown: five days to Valentine's, day by day", "urgency"),
            ("s2", "2027-02-09", "instagram_feed", "the three bouquets and their prices", "offer"),
            ("s3", "2027-02-10", "instagram_story", "how a bouquet is wrapped, from stems to ribbon", "craft"),
            ("s4", "2027-02-11", "instagram_story", "pre-order closes tomorrow", "urgency"),
        ],
        "media": [("p-roses", "red rose bouquet in kraft paper"), ("p-bench", "florist's bench with stems")],
        "reel": ["s1", "s3"],
        "no_reel": ["s2", "s4"],
    },
    {
        "id": "barber-film",
        "client": "Sharp Lines Barbers",
        "strategy": strategy(
            audience="Young men in the west of Singapore who want a reliable fade",
            proposition="A sharp fade, walk-ins welcome",
            big_idea="Watch the cut happen",
            pillars=["craft", "product", "offer"],
            offer="Fade and wash, $28; walk-ins Monday to Saturday",
        ),
        "notes": "The barbers film their own reels on a phone and are happy to shoot a short sequence in the shop; "
        "there is no footage of a cut yet.",
        "slots": [
            ("s1", "2027-04-05", "instagram_story", "a fade from start to finish, in the chair", "craft"),
            ("s2", "2027-04-07", "instagram_feed", "the new pomade range", "product"),
            ("s3", "2027-04-09", "instagram_story", "this week's walk-in hours", "offer"),
            ("s4", "2027-04-12", "facebook_feed", "what our regulars say", "craft"),
        ],
        "media": [("p-pomade", "three pomade tins on the counter"), ("p-shop", "the shopfront at night")],
        "reel": [],
        "no_reel": ["s1", "s2", "s3", "s4"],
        "film": ["s1"],
    },
]

RATIOS = {"instagram_feed": ["4:5"], "facebook_feed": ["4:5"], "instagram_story": ["9:16"]}


def main() -> None:
    for c in CASES:
        folder = HERE / c["id"]
        folder.mkdir(exist_ok=True)
        case = {
            "id": c["id"],
            "inputs": {
                "client": c["client"],
                "strategy": c["strategy"],
                "slots": [
                    {"id": i, "date": d, "channel": ch, "ratios": list(RATIOS[ch]), "theme": t, "pillar": p}
                    for i, d, ch, t, p in c["slots"]
                ],
                "media": [{"id": i, "shows": s, "for_this_campaign": "yes"} for i, s in c["media"]],
                **({"notes": c["notes"]} if c.get("notes") else {}),
            },
            "expected": {"reel_slots": c["reel"], "no_reel_slots": c["no_reel"], "film_slots": c.get("film", [])},
        }
        header = "# Made by make_cases.py: a frozen plan.concepts batch for a fictional client.\n"
        (folder / "case.yaml").write_text(header + yaml.safe_dump(case, sort_keys=False, allow_unicode=True))
        print(c["id"])


if __name__ == "__main__":
    main()
