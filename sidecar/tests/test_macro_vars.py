"""SillyTavern variable macros and {{pick}} (reference: variables.js / variable-macros.js)."""

from __future__ import annotations

import json

from phoebe_sidecar.macro_vars import MacroVariables, evaluate_variable_macro, js_string, pick
from phoebe_sidecar.prompt import PromptContext, substitute_macros


def sub(text: str, v: MacroVariables, chat_id: str = "chat-1") -> str:
    return substitute_macros(text, PromptContext(char="Phoebe", user="Tom", variables=v, chat_id=chat_id))


def test_set_get_and_numeric_get() -> None:
    v = MacroVariables()
    assert sub("{{setvar::mood::grumpy}}[{{getvar::mood}}]", v) == "[grumpy]"
    assert sub("{{setvar::n::007}}{{getvar::n}}", v) == "7"  # numeric strings come back as numbers
    assert sub("{{getvar::missing}}", v) == ""
    assert v.local_dirty and not v.global_dirty


def test_space_argument_form() -> None:
    v = MacroVariables.from_state({"count": 3}, {})
    assert sub("{{getvar count}} {{incvar count}}", v) == "3 4"


def test_addvar_number_string_and_array() -> None:
    v = MacroVariables()
    sub("{{addvar::score::5}}{{addvar::score::2.5}}", v)
    assert v.local["score"] == 7.5
    sub("{{setvar::name::Pho}}{{addvar::name::ebe}}", v)
    assert v.local["name"] == "Phoebe"
    sub('{{setvar::list::["a"]}}{{addvar::list::b}}', v)
    assert json.loads(v.local["list"]) == ["a", "b"]
    # adding a non-number to a number concatenates, like JavaScript
    sub("{{setvar::x::1}}{{addvar::x::abc}}", v)
    assert v.local["x"] == "1abc"


def test_inc_dec_return_new_value_and_create() -> None:
    v = MacroVariables()
    assert sub("{{incvar::visits}}{{incvar::visits}}{{decvar::lives}}", v) == "12-1"


def test_has_and_delete_with_aliases() -> None:
    v = MacroVariables()
    assert sub("{{hasvar::a}}{{setvar::a::1}}{{varexists::a}}{{flushvar::a}}{{hasvar::a}}", v) == "falsetruefalse"


def test_global_scope_is_separate() -> None:
    v = MacroVariables()
    assert sub("{{setglobalvar::g::hi}}{{getvar::g}}|{{getglobalvar::g}}", v) == "|hi"
    assert v.global_dirty and v.global_["g"] == "hi"
    assert sub("{{incglobalvar::n}}{{incglobalvar::n}}", v) == "12"


def test_keyed_variables() -> None:
    v = MacroVariables()
    sub("{{setvarkey::inv::sword::1}}{{setvarkey::inv::shield::2}}", v)
    assert json.loads(v.local["inv"]) == {"sword": "1", "shield": "2"}
    assert sub("{{getvarkey::inv::shield}}", v) == "2"
    sub('{{setvar::arr::["x","y"]}}', v)
    assert sub("{{getvarindex::arr::1}}", v) == "y"
    assert sub("{{getvarkey::arr::9}}", v) == ""


def test_nested_macros_inside_arguments() -> None:
    v = MacroVariables()
    assert sub("{{setvar::owner::{{user}}}}{{getvar::owner}}", v) == "Tom"


def test_disabled_without_state_leaves_text() -> None:
    ctx = PromptContext(char="Phoebe")
    assert substitute_macros("{{getvar::x}}", ctx) == "{{getvar::x}}"


def test_malformed_variable_macros_render_empty() -> None:
    v = MacroVariables()
    assert evaluate_variable_macro("setvar", v) == ""
    assert evaluate_variable_macro("getvar::", v) == ""
    assert evaluate_variable_macro("char", v) is None


def test_pick_is_deterministic_per_chat_and_position() -> None:
    v = MacroVariables()
    first = sub("{{pick::a,b,c,d,e,f,g}}", v, chat_id="one")
    assert first in list("abcdefg")
    assert all(sub("{{pick::a,b,c,d,e,f,g}}", v, chat_id="one") == first for _ in range(5))
    picks = {pick("a::b::c::d::e::f::g", f"chat-{i}") for i in range(40)}
    assert len(picks) > 1  # differs between chats


def test_js_string_formatting() -> None:
    assert js_string(3.0) == "3"
    assert js_string(2.5) == "2.5"
    assert js_string(None) == ""
    assert js_string([1, "a"]) == '[1,"a"]'
