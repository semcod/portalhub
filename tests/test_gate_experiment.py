"""Deliberately failing test: proves the required `gate` check blocks a merge."""


def test_the_gate_must_be_red_for_this_experiment():
    assert False, "experiment: the required gate check must catch this"
