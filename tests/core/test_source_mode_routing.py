"""The user always chooses the source ('documents' or 'system'); the pipeline never picks it."""

import pytest

from engine.core.graph.graph import build_graph, query_graph


@pytest.mark.parametrize("source_mode", [None, "", "autre"])
def test_query_graph_rejects_an_unknown_source_mode(source_mode):
    with pytest.raises(ValueError):
        query_graph("q", source_mode)


def test_graph_starts_on_the_branch_of_the_chosen_source():
    edges = build_graph().get_graph().edges
    assert {edge.target for edge in edges if edge.source == "contextualize"} == {"retrieve", "orm_agent_loop"}
