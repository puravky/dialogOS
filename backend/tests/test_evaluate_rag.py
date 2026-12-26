from scripts.evaluate_rag import CASES, PAGES, Case, contains_facts, recall


def test_partial_recall_does_not_reward_duplicates() -> None:
    case = Case("Compare", ("a", "b"), ("42", "90"))
    assert recall(case, ["a", "a", "c"]) == 0.5
    assert recall(case, ["a", "b"]) == 1


def test_facts_require_whole_values_outside_citations() -> None:
    assert contains_facts("**42** days [1]", ("42",))
    assert not contains_facts("142 days [42]", ("42",))
    assert not contains_facts("42 days", ("42", "90"))


def test_case_labels_are_consistent() -> None:
    for case in CASES:
        assert bool(case.pages) == bool(case.facts)
        assert set(case.pages) <= PAGES.keys()
