from __future__ import annotations

import pytest

from conftest import Api
from kharcha.categorise import Learner, Line, rule_matches
from kharcha.models import Rule


def line(text: str, paise: int = -100, merchant: str | None = None) -> Line:
    return Line(text, merchant or text.title(), paise)


@pytest.mark.parametrize(
    ("rule", "item", "expected"),
    [
        (Rule(match="contains", pattern="swiggy"), line("UPI-SWIGGY-1"), True),
        (Rule(match="contains", pattern="a.c"), line("ABC"), False),
        (Rule(match="regex", pattern=r"^UPI.*GG"), line("upi-swiggy"), True),
        (Rule(match="merchant", pattern="swiggy"), line("X", merchant="Swiggy"), True),
        (Rule(match="merchant", pattern="swig"), line("X", merchant="Swiggy"), False),
        (Rule(match="contains", pattern="X", direction="in"), line("X"), False),
        (Rule(match="contains", pattern="X", direction="out"), line("X"), True),
        (Rule(match="contains", pattern="X", min_paise=101), line("X"), False),
        (Rule(match="contains", pattern="X", min_paise=100, max_paise=100), line("X"), True),
    ],
)
def test_rule_matching(rule: Rule, item: Line, expected: bool) -> None:
    rule.direction = rule.direction or "any"
    assert rule_matches(rule, item) is expected


FOOD, TRAVEL = 1, 2
EXAMPLES = [
    (line("UPI-INDIAN COFFEE HOUSE"), FOOD),
    (line("UPI-CORNER BAKERY"), FOOD),
    (line("INDIGO AIRLINES"), TRAVEL),
    (line("VISTARA AIRLINES"), TRAVEL),
]


def test_learner_uses_shared_words() -> None:
    learner = Learner(EXAMPLES)
    guess = learner.predict(line("UPI-THIRD WAVE COFFEE"))
    assert guess and guess[0] == FOOD and guess[1] > 0.8
    guess = learner.predict(line("AKASA AIRLINES"))
    assert guess and guess[0] == TRAVEL


def test_learner_stays_quiet_about_the_unknown() -> None:
    assert Learner(EXAMPLES).predict(line("ZEBRA CROSSING LTD")) is None
    assert Learner([]).predict(line("INDIGO")) is None
    assert Learner(EXAMPLES[:1]).predict(line("COFFEE")) is None


def test_learner_is_unsure_when_words_disagree() -> None:
    guess = Learner(EXAMPLES).predict(line("AIRLINES COFFEE"))
    assert guess and guess[1] < 0.8


def test_remember_makes_a_rule_and_applies_it(api: Api) -> None:
    bank = api.account()
    first = api.add(bank, "2026-01-02", "UPI-CHAI POINT-a@b-1", -5000)
    api.add(bank, "2026-01-03", "UPI-CHAI POINT-a@b-2", -6000)
    food = api.categories["Eating out"]
    response = api.client.patch(
        f"/api/transactions/{first['id']}", json={"category_id": food, "remember": True}
    )
    assert response.json()["recategorised"] == 1
    assert {r["category_source"] for r in api.rows()} == {"manual", "rule"}
    assert {r["category"] for r in api.rows()} == {"Eating out"}


def test_remembering_a_payee_keeps_its_special_rules(api: Api) -> None:
    bank = api.account()
    gifts, shopping = api.categories["Gifts"], api.categories["Shopping"]
    amazon = {"match": "merchant", "pattern": "Amazon", "category_id": gifts}
    api.client.post("/api/rules", json={**amazon, "min_paise": 5000_00})
    api.client.post("/api/rules", json={**amazon, "direction": "out", "max_paise": 300_00})
    small = api.add(bank, "2026-01-02", "AMAZON", -200_00)
    api.add(bank, "2026-01-03", "AMAZON", -6000_00)
    choice = {"category_id": shopping, "remember": True}
    for _ in range(2):  # The second time finds the rule that the first one made.
        api.client.patch(f"/api/transactions/{small['id']}", json=choice)
        rules = [r for r in api.client.get("/api/rules").json() if r["pattern"] == "Amazon"]
        # The rule for small amounts said otherwise about this very payment, so it now comes last.
        assert [(r["min_paise"], r["max_paise"], r["category_id"]) for r in rules] == [
            (5000_00, None, gifts),
            (None, None, shopping),
            (None, 300_00, gifts),
        ]
    assert [r["category"] for r in api.rows(sort="oldest")] == ["Shopping", "Gifts"]


def test_a_manual_choice_survives_rules_and_can_be_cleared(api: Api) -> None:
    bank = api.account()
    row = api.add(bank, "2026-01-02", "SWIGGY", -5000)
    assert row["category"] == "Eating out"
    for value in (api.categories["Gifts"], None):
        api.client.patch(f"/api/transactions/{row['id']}", json={"category_id": value})
        rule = {"pattern": "SWIGGY", "category_id": api.categories["Fees"]}
        assert api.client.post("/api/rules", json=rule).status_code == 201
        assert api.rows()[0]["category_id"] == value


def test_guesses_do_not_teach(api: Api) -> None:
    """A wrong guess must not become evidence for the next one."""
    bank = api.account()
    api.add(bank, "2026-01-01", "INDIAN COFFEE HOUSE", -5000, "Eating out")
    api.add(bank, "2026-01-01", "INDIGO AIRLINES", -5000)
    guessed = api.add(bank, "2026-01-02", "THIRD WAVE COFFEE", -5000)
    assert guessed["category_source"] == "learned"
    assert api.add(bank, "2026-01-03", "THIRD WAVE SURFING", -5000)["category"] is None


def test_new_rules_win_and_order_can_change(api: Api) -> None:
    bank = api.account()
    api.add(bank, "2026-01-02", "AMAZON FRESH", -5000)
    body = {"pattern": "FRESH", "category_id": api.categories["Groceries"]}
    assert api.client.post("/api/rules", json=body).json()["recategorised"] == 1
    assert api.rows()[0]["category"] == "Groceries"
    ids = [rule["id"] for rule in api.client.get("/api/rules").json()]
    api.client.put("/api/rules/order", json=[*ids[1:], ids[0]])
    assert api.rows()[0]["category"] == "Shopping"
    assert api.client.put("/api/rules/order", json=ids[1:]).status_code == 422


def test_rule_can_be_tried_without_saving(api: Api) -> None:
    api.add(api.account(), "2026-01-02", "AMAZON FRESH", -5000)
    before = api.client.get("/api/rules").json()
    body = {"match": "regex", "pattern": "FR.SH$", "category_id": api.categories["Groceries"]}
    result = api.client.post("/api/rules/test", json=body).json()
    assert (result["matches"], result["examples"][0]["description"]) == (1, "AMAZON FRESH")
    assert api.client.get("/api/rules").json() == before


@pytest.mark.parametrize(
    "change",
    [{"match": "regex", "pattern": "("}, {"pattern": "  "}, {"min_paise": 5, "max_paise": 2}],
)
def test_bad_rules_are_refused(api: Api, change: dict[str, object]) -> None:
    body = {"pattern": "X", "category_id": api.categories["Fees"], **change}
    assert api.client.post("/api/rules", json=body).status_code == 422


def test_edit_and_delete_rule(api: Api) -> None:
    api.add(api.account(), "2026-01-02", "ZEBRA", -5000)
    body = {"pattern": "ZEBRA", "category_id": api.categories["Fees"]}
    rule = api.client.post("/api/rules", json=body).json()["rule"]
    body["category_id"] = api.categories["Gifts"]
    api.client.put(f"/api/rules/{rule['id']}", json=body)
    assert api.rows()[0]["category"] == "Gifts"
    assert api.client.delete(f"/api/rules/{rule['id']}").json() == {"recategorised": 1}
    assert api.rows()[0]["category"] is None
