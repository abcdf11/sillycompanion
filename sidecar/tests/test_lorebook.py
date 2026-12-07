import random

from phoebe_sidecar.lorebook import (
    Logic,
    LoreEntry,
    Position,
    ScanContext,
    _estimate_tokens,
    evaluate_lorebooks,
    normalize_book_entries,
)


def test_disabled_constant_and_scan_depth():
    entries = [
        LoreEntry(uid="1", keys=["dragon"], content="Disabled dragon", enabled=False),
        LoreEntry(uid="2", keys=[], content="Always present", constant=True),
        LoreEntry(uid="3", keys=["secret"], content="Recent secret", scan_depth=1),
        LoreEntry(uid="4", keys=["ancient"], content="Old lore", scan_depth=1),
    ]
    ctx = ScanContext(chat_messages=["ancient ruins", "hello there"], budget_tokens=500)
    res = evaluate_lorebooks(entries, ctx)
    activated_uids = {d.uid for d in res.activated}
    assert activated_uids == {"2"}
    assert "Always present" in res.before_char
    assert any(d.uid == "1" and d.reason == "disabled" for d in res.rejected)

    # Matching in newest turn activates depth=1 entry
    ctx2 = ScanContext(chat_messages=["ancient ruins", "tell me the secret"], budget_tokens=500)
    res2 = evaluate_lorebooks(entries, ctx2)
    assert {d.uid for d in res2.activated} == {"2", "3"}


def test_all_four_secondary_key_logics():
    def make_entry(uid: str, logic: Logic) -> LoreEntry:
        return LoreEntry(
            uid=uid,
            keys=["castle"],
            secondary_keys=["king", "queen"],
            selective=True,
            selective_logic=logic,
            content=f"entry:{uid}",
        )

    entries = [
        make_entry("and_any", Logic.AND_ANY),
        make_entry("not_all", Logic.NOT_ALL),
        make_entry("not_any", Logic.NOT_ANY),
        make_entry("and_all", Logic.AND_ALL),
    ]

    # Neither secondary key present
    r_none = evaluate_lorebooks(entries, ScanContext(chat_messages=["The castle stands tall."], budget_tokens=500))
    assert {d.uid for d in r_none.activated} == {"not_all", "not_any"}

    # Only one secondary key present ("king")
    r_one = evaluate_lorebooks(entries, ScanContext(chat_messages=["The king entered the castle."], budget_tokens=500))
    assert {d.uid for d in r_one.activated} == {"and_any", "not_all"}

    # Both secondary keys present ("king" and "queen")
    r_both = evaluate_lorebooks(entries, ScanContext(chat_messages=["The king and queen rule the castle."], budget_tokens=500))
    assert {d.uid for d in r_both.activated} == {"and_any", "and_all"}


def test_regex_whole_words_and_invalid_regex_safety():
    entries = [
        LoreEntry(uid="re", keys=[r"/fire\s+breath/i"], content="Dragon fire"),
        LoreEntry(uid="bad_re", keys=["/[unclosed/"], content="Should not crash"),
        LoreEntry(uid="long_re", keys=["/" + ("a" * 600) + "/"], content="Too long"),
        LoreEntry(uid="word", keys=["cat"], content="Feline", match_whole_words=True),
    ]
    res = evaluate_lorebooks(
        entries,
        ScanContext(chat_messages=["That caterpillar avoided fire   breath."], budget_tokens=500),
    )
    assert {d.uid for d in res.activated} == {"re"}
    reasons = {d.uid: d.reason for d in res.rejected}
    assert reasons["bad_re"] == "invalid_regex"
    assert reasons["long_re"] == "regex_too_long"

    res_word = evaluate_lorebooks(entries, ScanContext(chat_messages=["A cat sat."], budget_tokens=500))
    assert "word" in {d.uid for d in res_word.activated}


def test_priority_exact_budget_boundary_and_ignore_budget():
    high = LoreEntry(uid="high", keys=["go"], order=200, content="A" * 20)
    exact = LoreEntry(uid="exact", keys=["go"], order=100, content="B" * 20)
    ignored = LoreEntry(uid="ignored", keys=["go"], order=50, content="C" * 40, ignore_budget=True)

    tok_high = _estimate_tokens(high.content)
    tok_exact = _estimate_tokens(exact.content)
    # SillyTavern uses >= for budget overflow: budget == tok_high + tok_exact must reject `exact`!
    res = evaluate_lorebooks(
        [ignored, exact, high],
        ScanContext(chat_messages=["go now"], budget_tokens=tok_high + tok_exact),
    )
    assert [d.uid for d in res.activated] == ["high", "ignored"]
    assert res.budget_overflowed is True
    assert any(d.uid == "exact" and d.reason == "budget" for d in res.rejected)


def test_recursion_cycles_and_recursion_flags():
    entries = [
        LoreEntry(uid="a", keys=["start"], content="Mentions beta", order=300),
        LoreEntry(uid="b", keys=["beta"], content="Mentions start and gamma", order=200),  # cycle back to a
        LoreEntry(uid="c", keys=["gamma"], content="Terminal lore", order=100, prevent_recursion=True),
        LoreEntry(uid="d", keys=["gamma"], content="Excluded from recursion", order=90, exclude_recursion=True),
        LoreEntry(uid="e", keys=["beta"], content="Delayed until rec 1", order=80, delay_until_recursion=1),
    ]
    res = evaluate_lorebooks(entries, ScanContext(chat_messages=["start here"], recursive=True, budget_tokens=500))
    assert {d.uid for d in res.activated} == {"a", "b", "c", "e"}
    assert "d" not in {d.uid for d in res.activated}


def test_sticky_cooldown_delay_and_probability():
    entries = [
        LoreEntry(uid="delayed", keys=["hi"], content="Too early", delay=3),
        LoreEntry(uid="timed", keys=["hi"], content="Timed lore", sticky=2, cooldown=2, probability=50.0),
    ]
    # Turn 1: delay=3 skips `delayed`; RNG seeded so probability=50% passes
    rng = random.Random(42)  # random() = 0.639 -> fails at 50%; find seed that passes
    for seed in range(20):
        if random.Random(seed).random() * 100 <= 50.0:
            rng = random.Random(seed)
            break

    r1 = evaluate_lorebooks(entries, ScanContext(chat_messages=["hi"], turn_index=1, rng=rng, budget_tokens=500))
    assert {d.uid for d in r1.activated} == {"timed"}
    assert any(d.uid == "delayed" and d.reason == "delay" for d in r1.rejected)

    # Turn 2: `timed` stays active via sticky even without keyword AND without re-rolling probability=0
    entries_zero_prob = [
        LoreEntry(uid="timed", keys=["hi"], content="Timed lore", sticky=2, cooldown=2, probability=0.0),
    ]
    r2 = evaluate_lorebooks(
        entries_zero_prob,
        ScanContext(chat_messages=["unrelated"], turn_index=2, timed_state=r1.next_timed_state, budget_tokens=500),
    )
    assert {d.uid for d in r2.activated} == {"timed"}

    # Turn 3: sticky expired (1+2 == 3), now on cooldown until 1+2+2 == 5
    r3 = evaluate_lorebooks(
        entries,
        ScanContext(chat_messages=["hi"], turn_index=3, timed_state=r2.next_timed_state, budget_tokens=500),
    )
    assert "timed" not in {d.uid for d in r3.activated}
    assert any(d.uid == "timed" and d.reason == "cooldown" for d in r3.rejected)

    # Turn 5: cooldown ended, `delayed` (delay=3) is also eligible
    r5 = evaluate_lorebooks(
        entries,
        ScanContext(chat_messages=["hi"], turn_index=5, timed_state=r3.next_timed_state, rng=random.Random(seed), budget_tokens=500),
    )
    assert {"delayed", "timed"} <= {d.uid for d in r5.activated}


def test_all_positions_and_st_normalization():
    raw_book = {
        "name": "GlobalBook",
        "entries": {
            "0": {"uid": 0, "key": ["k"], "content": "before", "position": 0, "order": 100},
            "1": {"uid": 1, "key": ["k"], "content": "after", "position": 1, "order": 99},
            "2": {"uid": 2, "key": ["k"], "content": "antop", "position": 2, "order": 98},
            "3": {"uid": 3, "key": ["k"], "content": "anbot", "position": 3, "order": 97},
            "4": {"uid": 4, "key": ["k"], "content": "depth_msg", "position": 4, "depth": 2, "role": 2, "order": 96},
            "5": {"uid": 5, "key": ["k"], "content": "emtop", "position": 5, "order": 95},
            "6": {"uid": 6, "key": ["k"], "content": "embot", "position": 6, "order": 94},
            "7": {"uid": 7, "key": ["k"], "content": "outlet_txt", "position": 7, "outletName": "LoreBox", "order": 93},
        },
    }
    entries = normalize_book_entries(raw_book, world_name="GlobalBook")
    assert len(entries) == 8
    res = evaluate_lorebooks(entries, ScanContext(chat_messages=["k"], budget_tokens=2000))
    assert res.before_char == "before"
    assert res.after_char == "after"
    assert res.an_top == "antop"
    assert res.an_bottom == "anbot"
    assert res.em_top == "emtop"
    assert res.em_bottom == "embot"
    assert res.at_depth == [(2, "assistant", "depth_msg")]
    assert res.outlets == {"LoreBox": "outlet_txt"}
