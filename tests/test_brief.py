from dr.brief import parse_brief, requested_areas

BRIEF = """Evaluate whether India's battery energy storage industry can realistically achieve its projected growth by 2030.

Research period: 2020\u20132030

Geographical scope: India, with comparisons to China, the USA and Europe.
Investigate these areas:
1. Market reality: India's installed BESS capacity versus announced and planned capacity.
2. Government policies: incentives and VGF.
1. The most important question:
Are India's projected battery storage targets achievable in reality?
"""


def test_core_question_is_used_for_the_header():
    brief = parse_brief(BRIEF)
    assert brief.question == "Are India's projected battery storage targets achievable in reality?"
    assert len(brief.areas) == 2
    assert brief.scope == [
        "Research period: 2020\u20132030",
        "Geographical scope: India, with comparisons to China, the USA and Europe.",
    ]


def test_simple_question_passes_through_unchanged():
    assert parse_brief("How are solid-state batteries scaling in 2026?").question == (
        "How are solid-state batteries scaling in 2026?"
    )


def test_first_paragraph_is_used_without_a_core_marker():
    brief = parse_brief("Compare grid storage costs.\n\nInvestigate these areas:\n1. Costs.\n2. Policy.")
    assert brief.question == "Compare grid storage costs."
    assert brief.areas == ["Costs.", "Policy."]


def test_empty_brief_has_no_question():
    assert parse_brief("   \n  ").question == ""


def test_requested_areas_ignores_the_core_question_line():
    assert requested_areas(BRIEF) == [
        "Market reality: India's installed BESS capacity versus announced and planned capacity.",
        "Government policies: incentives and VGF.",
    ]
