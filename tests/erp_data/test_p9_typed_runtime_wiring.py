"""P9: typed ORM tools wired into resolve_orm_tools and LangChain wrappers."""

from unittest.mock import MagicMock

import pytest

from engine.config.settings import ORM_CONFIDENCE_WITH_DATA, ORM_CONFIDENCE_WITHOUT_DATA
from engine.core.evidence import (
    EvidenceSourceType,
    collect_and_clear_evidence,
    make_evidence,
    record_evidence,
    start_evidence_collection,
)
from engine.erp_data.connector.odoo_context import odoo_uid_ctx
from engine.erp_data.agent.orm_agent_helpers import QueryPlan, execute_tool_call, plan_orm_question, resolve_orm_tools
from engine.erp_data.agent.prompts import ORM_AGENT_SYSTEM_PROMPT, build_orm_agent_messages
from engine.erp_data.tools import read_tools


@pytest.fixture(autouse=True)
def _turn_evidence():
    start_evidence_collection()
    yield
    collect_and_clear_evidence()


def _record_read(claim="res.partner.search_count -> 2", method="search_count"):
    record_evidence(make_evidence(
        EvidenceSourceType.ORM, claim=claim, source=f"orm_runtime.{method}", value=2, scope={"method": method},
    ))


def _scripted_invoke(replies, seen):
    def invoke(_llm, messages):
        seen.append(messages[-1].content)
        return next(replies)
    return invoke


def _fake_read_execute(tool_call, _tools, _plan=None):
    _record_read(method=tool_call["name"])
    return tool_call["name"], {}, "observation", True


def test_resolve_orm_tools_exposes_only_generic_read_primitives():
    tools = resolve_orm_tools()
    from engine.erp_data.tools.read_tools import READ_ONLY_ORM_TOOLS

    assert {tool.name for tool in tools} == set(READ_ONLY_ORM_TOOLS)


def test_orm_prompt_requires_instance_schema_and_evidence():
    messages = build_orm_agent_messages("Combien de partenaires ?")
    assert messages[0].content == ORM_AGENT_SYSTEM_PROMPT
    assert "Custom modules" in messages[0].content
    assert "Never assume that a model" in messages[0].content
    assert "only source of facts" in messages[0].content


def test_orm_domain_schema_requires_triplets_and_rejects_object_leaves():
    from pydantic import ValidationError

    from engine.erp_data.tools.langchain_tools import search_count

    schema = search_count.args_schema.model_json_schema()["properties"]["domain"]
    items = next(option["items"] for option in schema["anyOf"] if option.get("type") == "array")
    leaf_schema = next(option for option in items["anyOf"] if option.get("type") == "array")
    assert leaf_schema["prefixItems"][:2] == [{"type": "string"}, {"type": "string"}]
    assert leaf_schema["minItems"] == leaf_schema["maxItems"] == 3

    parsed = search_count.args_schema.model_validate({
        "model": "purchase.order",
        "domain": [["state", "=", "purchase"]],
    })
    assert parsed.domain == [("state", "=", "purchase")]
    with pytest.raises(ValidationError):
        search_count.args_schema.model_validate({
            "model": "purchase.order",
            "domain": [{"field": "state", "operator": "=", "value": "purchase"}],
        })


POSTED = ("state", "=", "posted")
UNPAID = ("payment_state", "=", "not_paid")


def _plan(conditions, subject_scope="model"):
    return QueryPlan(
        subject="customer invoices", subject_scope=subject_scope, conditions=conditions,
        result_kind="count",
    )


def _tool(name):
    from engine.erp_data.tools import langchain_tools

    tool = MagicMock()
    tool.name = name
    tool.args_schema = getattr(langchain_tools, name).args_schema
    tool.invoke = MagicMock(return_value="4 records")
    return tool


def test_domain_covers_the_plan_with_one_filter_per_condition():
    from engine.erp_data.agent.orm_agent_helpers import domain_covers_plan

    plan = _plan(["posted", "unpaid"])

    assert domain_covers_plan(plan, "search_count", {"domain": [POSTED, UNPAID]}) is True
    assert domain_covers_plan(plan, "search_count", {"domain": ["|", POSTED, UNPAID]}) is True
    assert domain_covers_plan(plan, "search_count", {"domain": [POSTED]}) is False
    assert domain_covers_plan(_plan(["posted"]), "search_count", {"domain": ["|"]}) is False
    assert domain_covers_plan(plan, "search_count", {}) is False


def test_a_subset_subject_needs_one_more_filter():
    from engine.erp_data.agent.orm_agent_helpers import domain_covers_plan

    plan = _plan(["posted"], subject_scope="subset")
    subject = ("move_type", "=", "out_invoice")

    assert domain_covers_plan(plan, "search_count", {"domain": [POSTED]}) is False
    assert domain_covers_plan(plan, "search_count", {"domain": [subject, POSTED]}) is True


def test_domain_coverage_is_not_measured_without_a_plan_or_for_schema_tools():
    from engine.erp_data.agent.orm_agent_helpers import domain_covers_plan

    assert domain_covers_plan(None, "search_count", {}) is False
    assert domain_covers_plan(_plan(["posted"]), "fields_get", {}) is False
    assert domain_covers_plan(_plan([]), "search_count", {"domain": []}) is True


def test_domain_schema_flattens_nested_fragments():
    from engine.erp_data.tools.langchain_tools import search_count

    parsed = search_count.args_schema.model_validate({
        "model": "account.move",
        "domain": [
            [["move_type", "=", "out_invoice"], ["payment_state", "=", "not_paid"]],
            [["state", "=", "posted"]],
        ],
    }).model_dump(exclude_none=True)

    assert parsed["domain"] == [("move_type", "=", "out_invoice"), UNPAID, POSTED]


def test_domain_schema_turns_boolean_words_and_empty_strings_into_odoo_values():
    from engine.erp_data.tools.langchain_tools import search_count

    parsed = search_count.args_schema.model_validate({
        "model": "crm.lead",
        "domain": [["active", "=", "true"], ["lost_reason_id", "=", ""], ["name", "=", "True Lead"]],
    }).model_dump(exclude_none=True)

    assert parsed["domain"] == [("active", "=", True), ("lost_reason_id", "=", False), ("name", "=", "True Lead")]


def test_execute_tool_call_runs_a_domain_that_misses_a_condition_and_reports_it():
    from engine.erp_data.agent.orm_agent_helpers import execute_tool_call

    tool = _tool("search_count")
    name, arguments, observation, covers_plan = execute_tool_call(
        {"name": "search_count", "args": {"model": "account.move", "domain": [list(POSTED)]}},
        [tool], _plan(["posted", "unpaid"]),
    )

    assert name == "search_count"
    assert observation == "4 records"
    assert covers_plan is False
    tool.invoke.assert_called_once_with(arguments)


def test_execute_tool_call_runs_a_domain_that_covers_the_plan():
    from engine.erp_data.agent.orm_agent_helpers import execute_tool_call

    tool = _tool("search_count")
    raw_args = {"model": "account.move", "domain": [list(POSTED), list(UNPAID)]}

    _name, arguments, observation, covers_plan = execute_tool_call(
        {"name": "search_count", "args": raw_args}, [tool], _plan(["posted", "unpaid"]),
    )

    assert observation == "4 records"
    assert covers_plan is True
    assert arguments["domain"] == [POSTED, UNPAID]
    tool.invoke.assert_called_once_with(arguments)


def test_execute_tool_call_tells_the_model_why_its_arguments_were_rejected():
    from engine.erp_data.agent.orm_agent_helpers import execute_tool_call

    tool = _tool("list_models")
    _name, _arguments, observation, covers_plan = execute_tool_call(
        {"name": "list_models", "args": {"filter": "fiscal"}}, [tool],
    )

    assert observation == "Query refused: invalid arguments for list_models: query: Field required"
    assert covers_plan is False
    tool.invoke.assert_not_called()


def test_condition_filters_is_no_longer_part_of_the_tool_contract():
    from engine.erp_data.tools.langchain_tools import TYPED_ORM_LANGCHAIN_TOOLS

    assert all("condition_filters" not in tool.args for tool in TYPED_ORM_LANGCHAIN_TOOLS)


def test_orm_prompt_documents_the_odoo_domain_shape():
    from engine.erp_data.agent.orm_agent_helpers import format_query_plan

    assert "list of triplets [field, operator, value]" in ORM_AGENT_SYSTEM_PROMPT
    assert "Never send a condition as an object" in ORM_AGENT_SYSTEM_PROMPT
    assert "condition_filters" not in ORM_AGENT_SYSTEM_PROMPT
    assert "subject_scope" in ORM_AGENT_SYSTEM_PROMPT
    assert "needs no filter" in ORM_AGENT_SYSTEM_PROMPT
    text = format_query_plan(QueryPlan(
        subject="opportunités", subject_scope="subset", conditions=["perdues", "sans motif de perte"],
        result_kind="count",
    ))
    assert "Mandatory subject: opportunités" in text
    assert "Scope of the subject: subset" in text
    assert "au moins" not in text


def test_orm_messages_carry_the_business_plan():
    messages = build_orm_agent_messages("Combien d'opportunités ouvertes ?", query_plan="Conditions: active")
    assert messages[3].content == "Conditions: active"


def test_orm_messages_carry_the_current_date():
    from datetime import datetime, timezone

    messages = build_orm_agent_messages("Combien a-t-on dépensé le mois dernier ?")
    assert messages[2].content == f"Date of the day (UTC): {datetime.now(timezone.utc).date().isoformat()}."


def test_orm_messages_state_the_active_company_only_when_known():
    named = build_orm_agent_messages("Combien de ventes ?", company_name="My Company (Chicago)")
    assert "Active company: My Company (Chicago)." in [message.content for message in named]
    unnamed = build_orm_agent_messages("Combien de ventes ?")
    assert not any(str(message.content).startswith("Active company") for message in unnamed)


def test_react_loop_tells_the_model_which_company_it_reads(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    seen = []
    monkeypatch.setattr(node, "_build_llm", lambda **_kwargs: FakeLlm())
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "active_company_name", lambda: "My Company (Chicago)")
    monkeypatch.setattr(node, "invoke_llm", lambda _llm, messages: seen.extend(messages) or AIMessage(content="Aucune vente."))

    node._run_react("Combien de ventes ?", [], MagicMock(), "trace")

    assert "Active company: My Company (Chicago)." in [message.content for message in seen]


def test_query_planner_returns_structured_business_constraints(monkeypatch):
    class StructuredPlanner:
        def with_structured_output(self, _schema, method):
            assert method == "json_schema"
            return self

    expected = QueryPlan(
        subject="opportunités",
        conditions=["type opportunité", "actives", "ni gagnées ni perdues"],
        result_kind="count",
    )
    monkeypatch.setattr("engine.erp_data.agent.orm_agent_helpers.invoke_llm", lambda *_args: expected)
    plan, calls = plan_orm_question("Combien d'opportunités ouvertes ?", lambda **_kwargs: StructuredPlanner())
    assert plan == expected
    assert calls == 1


def test_query_planner_keeps_the_compound_subject_available_for_domain_mapping(monkeypatch):
    class StructuredPlanner:
        def with_structured_output(self, _schema, method):
            assert method == "json_schema"
            return self

    raw_plan = QueryPlan(
        subject="factures clients",
        subject_scope="subset",
        conditions=["publiées"],
        result_kind="count",
    )
    monkeypatch.setattr("engine.erp_data.agent.orm_agent_helpers.invoke_llm", lambda *_args: raw_plan)
    plan, calls = plan_orm_question(
        "Combien de factures clients sont publiées ?", lambda **_kwargs: StructuredPlanner()
    )

    assert plan is not None
    assert plan.subject == "factures clients"
    assert plan.subject_scope == "subset"
    assert plan.conditions == ["publiées"]
    assert calls == 1


def test_query_planner_keeps_an_explicit_subject_condition(monkeypatch):
    class StructuredPlanner:
        def with_structured_output(self, _schema, method):
            assert method == "json_schema"
            return self

    raw_plan = QueryPlan(
        subject="customer invoices",
        conditions=["customer invoices", "posted"],
        result_kind="count",
    )
    monkeypatch.setattr("engine.erp_data.agent.orm_agent_helpers.invoke_llm", lambda *_args: raw_plan)
    plan, _calls = plan_orm_question(
        "How many posted customer invoices?", lambda **_kwargs: StructuredPlanner()
    )

    assert plan is not None
    assert plan.conditions == ["customer invoices", "posted"]


def test_search_count_wrapper_records_evidence_and_returns_json():
    from engine.erp_data.tools.langchain_tools import search_count

    connector = MagicMock()
    connector.search_count.return_value = 42
    read_tools._connector = connector
    token = odoo_uid_ctx.set(11)
    start_evidence_collection()
    try:
        text = search_count.invoke({"model": "res.partner", "domain": []})
    finally:
        odoo_uid_ctx.reset(token)
    dossier = collect_and_clear_evidence()

    assert "search_count -> 42" in text
    assert '"value": 42' in text or '"value":42' in text
    assert len(dossier) == 1
    assert dossier[0].value == 42
    assert dossier[0].scope["execution_identity"] == 11


def test_name_search_wrapper_refuses_invalid_model():
    from engine.erp_data.tools.langchain_tools import name_search

    token = odoo_uid_ctx.set(1)
    try:
        text = name_search.invoke({"model": "BAD", "name": "x"})
    finally:
        odoo_uid_ctx.reset(token)
    assert text.startswith("ORM read refused:")


def test_orm_agent_loop_allows_second_hop_after_tool_observation(monkeypatch):
    """Multi-hop: after a tool result, the LLM must get another turn (typed tools need it)."""
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    calls = {"n": 0}

    def fake_invoke(_llm, _messages):
        calls["n"] += 1
        if calls["n"] == 1:
            return AIMessage(
                content="",
                tool_calls=[{
                    "name": "search_count",
                    "args": {"model": "res.partner", "domain": []},
                    "id": "tc1",
                }],
            )
        return AIMessage(content="Il y a 2 partenaires.")

    def fake_execute(_tc, _tools, _plan=None):
        _record_read()
        return "search_count", {}, "res.partner.search_count -> 2", True

    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", fake_invoke)
    monkeypatch.setattr(node, "execute_tool_call", fake_execute)
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock(
        log_hop=MagicMock(), log_summary=MagicMock()
    ))

    result = node.orm_agent_loop({"question": "Combien de partenaires ?"})
    assert calls["n"] == 2
    assert result["response"].answer == "Il y a 2 partenaires."
    assert [source.snippet for source in result["response"].sources] == ["res.partner.search_count -> 2"]
    assert result["response"].confidence == ORM_CONFIDENCE_WITH_DATA


def _run_loop_with_tool_outcome(
    monkeypatch, answer, record_read, explanation="Le modèle demandé est introuvable.", method="search_count",
    plan=None, covers_plan=True, observation="observation",
):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    replies = iter([
        AIMessage(content="", tool_calls=[{"name": "search_read", "args": {}, "id": "tc1"}]),
        AIMessage(content=answer),
    ])

    def fake_execute(_tc, _tools, _plan=None):
        if record_read:
            _record_read(method=method)
        return "search_read", {}, observation, covers_plan

    monkeypatch.setattr(node, "plan_orm_question", lambda *_args: (plan, 0))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", lambda *_a: next(replies))
    monkeypatch.setattr(node, "execute_tool_call", fake_execute)
    monkeypatch.setattr(node, "explain_refusals", lambda _question, _observations: (explanation, 1))
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())
    return node.orm_agent_loop({"question": "Rapport des ventes ?"})


REFUSED = "ORM read refused: model missing"


def test_an_answer_after_only_refused_reads_is_replaced_by_the_explanation_and_cites_no_source(monkeypatch):
    out = _run_loop_with_tool_outcome(
        monkeypatch, "Ventes : ABC Corp 5000 EUR.", record_read=False, observation=REFUSED,
    )
    response = out["response"]
    assert response.answer == "Le modèle demandé est introuvable."
    assert response.sources == []
    assert response.confidence == ORM_CONFIDENCE_WITHOUT_DATA
    assert out["timing"]["llm_call_count"] == 3


def test_the_fixed_message_replaces_the_answer_when_the_explanation_fails(monkeypatch):
    from engine.core.messages import NO_READ_ANSWER

    out = _run_loop_with_tool_outcome(
        monkeypatch, "Ventes : ABC Corp 5000 EUR.", record_read=False, explanation="", observation=REFUSED,
    )
    assert out["response"].answer == NO_READ_ANSWER


@pytest.mark.parametrize("method", ["get_available_models", "fields_get"])
def test_a_schema_read_alone_does_not_count_as_data(monkeypatch, method):
    out = _run_loop_with_tool_outcome(
        monkeypatch, "Il y a 14 employés actifs.", record_read=True, method=method, observation=REFUSED,
    )
    response = out["response"]
    assert response.answer == "Le modèle demandé est introuvable."
    assert response.sources == []
    assert response.confidence == ORM_CONFIDENCE_WITHOUT_DATA


@pytest.mark.parametrize("method", ["get_available_models", "fields_get"])
def test_the_answer_is_kept_without_explanation_when_no_tool_failed_and_no_data_was_read(monkeypatch, method):
    out = _run_loop_with_tool_outcome(
        monkeypatch, "Aucun modèle ne correspond à votre question.", record_read=True, method=method,
    )
    response = out["response"]
    assert response.answer == "Aucun modèle ne correspond à votre question."
    assert response.sources == []
    assert response.confidence == ORM_CONFIDENCE_WITHOUT_DATA
    assert out["timing"]["llm_call_count"] == 2


def test_an_answer_after_a_successful_read_is_kept(monkeypatch):
    response = _run_loop_with_tool_outcome(monkeypatch, "Il y a 2 partenaires.", record_read=True)["response"]
    assert response.answer == "Il y a 2 partenaires."
    assert len(response.sources) == 1


def test_a_clarifying_question_without_any_tool_call_is_kept(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", lambda *_a: AIMessage(content="Sur quelle période ?"))
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())
    response = node.orm_agent_loop({"question": "Rapport des ventes ?"})["response"]
    assert response.answer == "Sur quelle période ?"
    assert response.sources == []


def test_an_answer_is_kept_when_the_read_domain_misses_a_plan_condition(monkeypatch):
    from engine.erp_data.agent.orm_agent_helpers import QueryPlan

    plan = QueryPlan(
        subject="customer invoices", conditions=["posted", "unpaid"],
        result_kind="count",
    )
    response = _run_loop_with_tool_outcome(
        monkeypatch, "Il y a 31 factures.", record_read=True, plan=plan, covers_plan=False,
    )["response"]

    assert response.answer == "Il y a 31 factures."
    assert len(response.sources) == 1


def test_repeated_query_refusals_stop_the_react_loop(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node
    from engine.erp_data.agent.orm_agent_helpers import QueryPlan
    from engine.core.messages import NO_READ_ANSWER

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    calls = {"llm": 0, "tool": 0}

    def fake_invoke(_llm, _messages):
        calls["llm"] += 1
        return AIMessage(content="", tool_calls=[{
            "name": "search_count", "args": {"model": "account.move"}, "id": f"tc{calls['llm']}",
        }])

    def fake_execute(_tool_call, _tools, _plan=None):
        calls["tool"] += 1
        return "search_count", {}, "Query refused: invalid arguments for search_count.", False

    plan = QueryPlan(
        subject="customer invoices", conditions=["posted"],
        result_kind="count",
    )
    monkeypatch.setattr(node, "plan_orm_question", lambda *_args: (plan, 1))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_kwargs: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", fake_invoke)
    monkeypatch.setattr(node, "execute_tool_call", fake_execute)
    monkeypatch.setattr(node, "explain_refusals", lambda _question, _observations: ("", 1))
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())

    result = node.orm_agent_loop({"question": "How many posted customer invoices?"})

    assert calls == {"llm": 2, "tool": 2}
    assert result["response"].answer == NO_READ_ANSWER
    assert result["timing"]["hop_count"] == 2


def test_contract_refusal_does_not_consume_backend_correction_attempt(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node
    from engine.erp_data.agent.orm_agent_helpers import QueryPlan

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    replies = iter([
        AIMessage(content="", tool_calls=[{"name": "search_count", "args": {}, "id": "tc1"}]),
        AIMessage(content="", tool_calls=[{"name": "search_count", "args": {}, "id": "tc2"}]),
        AIMessage(content="", tool_calls=[{"name": "search_count", "args": {}, "id": "tc3"}]),
        AIMessage(content="Il y a 4 tâches.") ,
    ])
    outcomes = iter([
        ("search_count", {}, "Query refused: missing condition_id", False),
        ("search_count", {}, "ORM read refused: invalid selection value", False),
        ("search_count", {}, "4 records", True),
    ])

    plan = QueryPlan(subject="tâches", conditions=["restantes"], result_kind="count")
    monkeypatch.setattr(node, "_build_llm", lambda **_kwargs: FakeLlm())
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "invoke_llm", lambda *_args: next(replies))
    monkeypatch.setattr(node, "execute_tool_call", lambda *_args, **_kwargs: next(outcomes))

    result = node._run_react("Combien de tâches restantes ?", [], MagicMock(), "trace", plan=plan, planning_calls=1)

    assert result.answer == "Il y a 4 tâches."
    assert result.hops == 3


def test_prompt_asks_the_user_for_a_limit_when_a_result_is_truncated():
    assert "limit" in ORM_AGENT_SYSTEM_PROMPT and "display_truncated" in ORM_AGENT_SYSTEM_PROMPT
    assert "fictitious values" in ORM_AGENT_SYSTEM_PROMPT


def test_prompt_sends_an_unknown_model_to_list_models_but_a_known_one_to_fields_get():
    assert "Never guess the technical name of an unknown or refused model" in ORM_AGENT_SYSTEM_PROMPT
    assert "A standard Odoo model you know is read directly with fields_get" in ORM_AGENT_SYSTEM_PROMPT
    assert "report, statistics or analysis labels" in ORM_AGENT_SYSTEM_PROMPT


def test_prompt_asks_for_business_language_in_the_answer():
    assert "business language" in ORM_AGENT_SYSTEM_PROMPT
    assert "contains no tool name" in ORM_AGENT_SYSTEM_PROMPT
    assert "cite the" not in ORM_AGENT_SYSTEM_PROMPT


def test_prompt_names_fields_and_selection_values_by_the_labels_odoo_returns_in_the_user_language():
    assert "selection values (statuses, types) by their exact label as returned by Odoo" in ORM_AGENT_SYSTEM_PROMPT
    assert "in the language of the user" in ORM_AGENT_SYSTEM_PROMPT


def test_prompt_does_not_equate_related_display_names_with_business_state():
    assert "explicit boolean, selection or percentage field" in ORM_AGENT_SYSTEM_PROMPT
    assert "Never replace this state with display names" in ORM_AGENT_SYSTEM_PROMPT


def test_prompt_requires_a_read_for_existence_and_count_questions():
    assert "A question of existence or count" in ORM_AGENT_SYSTEM_PROMPT
    assert "never from the schema alone" in ORM_AGENT_SYSTEM_PROMPT


def test_prompt_lists_every_parent_for_a_for_each_question():
    assert "for each X, which Y" in ORM_AGENT_SYSTEM_PROMPT
    assert "Do not start from Y" in ORM_AGENT_SYSTEM_PROMPT


def test_query_planner_prompt_makes_the_parent_of_a_for_each_question_the_subject(monkeypatch):
    class StructuredPlanner:
        def with_structured_output(self, _schema, method):
            return self

    sent = []
    monkeypatch.setattr(
        "engine.erp_data.agent.orm_agent_helpers.invoke_llm",
        lambda _llm, messages: sent.extend(messages) or QueryPlan(
            subject="commandes", result_kind="list"
        ),
    )
    plan_orm_question("Pour chaque commande, quels transferts ?", lambda **_kwargs: StructuredPlanner())
    assert "the subject is X; Y is the value requested, not a condition" in sent[0].content


def test_refusal_prompt_forbids_data_and_technical_terms():
    from engine.erp_data.agent.prompts import build_orm_refusal_prompt

    prompt = build_orm_refusal_prompt("Combien de biens ?", ["ORM read refused: model missing"])
    assert "Combien de biens ?" in prompt and "ORM read refused: model missing" in prompt
    assert "Give no data" in prompt


def test_explain_refusals_returns_the_text_or_an_empty_string_on_llm_failure(monkeypatch):
    import engine.erp_data.agent.orm_agent_helpers as helpers

    monkeypatch.setattr(helpers, "_single_answer", lambda _prompt: "  Le modèle est introuvable.  ")
    assert helpers.explain_refusals("q", ["refused"]) == ("Le modèle est introuvable.", 1)

    def failing(_prompt):
        raise RuntimeError("llm down")

    monkeypatch.setattr(helpers, "_single_answer", failing)
    assert helpers.explain_refusals("q", ["refused"]) == ("", 1)


def test_fields_get_wrapper_shows_every_field_of_a_large_model():
    from engine.erp_data.tools.langchain_tools import fields_get

    connector = MagicMock()
    connector.fields_get.return_value = {
        **{f"field_{number:03d}": {"type": "char", "string": f"Label {number}"} for number in range(170)},
        "state": {"type": "selection", "string": "Status"},
    }
    read_tools._connector = connector
    token = odoo_uid_ctx.set(11)
    start_evidence_collection()
    try:
        text = fields_get.invoke({"model": "sale.order"})
    finally:
        odoo_uid_ctx.reset(token)
    collect_and_clear_evidence()

    assert "display_truncated" not in text
    assert "field_169" in text and "state" in text
    assert "field_names" in fields_get.args


def test_an_empty_reply_is_sent_back_to_the_model_instead_of_becoming_the_answer(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node
    from engine.erp_data.agent.prompts import EMPTY_REPLY_REMINDER

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    replies = iter([AIMessage(content="  "), AIMessage(content="Il y a 2 partenaires.")])
    seen = []

    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", _scripted_invoke(replies, seen))
    result = node.orm_agent_loop({"question": "Combien de partenaires ?"})
    assert result["response"].answer == "Il y a 2 partenaires."
    assert seen[1] == EMPTY_REPLY_REMINDER
    assert result["timing"]["llm_call_count"] == 2


def test_consecutive_empty_replies_stop_the_loop_and_trigger_the_synthesis(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node
    from engine.config.settings import ORM_MAX_EMPTY_REPLIES

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    calls = {"llm": 0}

    def fake_invoke(_llm, _messages):
        calls["llm"] += 1
        return AIMessage(content="")

    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "invoke_llm", fake_invoke)
    monkeypatch.setattr(node, "force_final_synthesis", lambda _q, _o: ("synthèse", 1))
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())

    node.orm_agent_loop({"question": "Combien de partenaires ?"})

    assert calls["llm"] == ORM_MAX_EMPTY_REPLIES


def test_only_the_retry_after_an_empty_reply_runs_warmer_than_the_deterministic_loop(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node
    from engine.config.settings import ORM_EMPTY_REPLY_RETRY_TEMPERATURE

    class FakeLlm:
        def __init__(self, temperature):
            self.temperature = temperature

        def bind_tools(self, _tools):
            return self

    replies = iter([
        AIMessage(content=""),
        AIMessage(content="", tool_calls=[{"name": "search_count", "args": {}, "id": "tc1"}]),
        AIMessage(content="Il y a 2 partenaires."),
    ])
    temperatures = []
    monkeypatch.setattr(node, "_build_llm", lambda **kwargs: FakeLlm(kwargs.get("temperature")))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "execute_tool_call", lambda *_a, **_k: ("search_count", {}, "2 records", True))
    monkeypatch.setattr(node, "invoke_llm", lambda llm, _messages: temperatures.append(llm.temperature) or next(replies))

    node.orm_agent_loop({"question": "Combien de partenaires ?"})

    assert temperatures == [0.0, ORM_EMPTY_REPLY_RETRY_TEMPERATURE, 0.0]


@pytest.mark.parametrize(
    ("kind", "tools", "expected"),
    [
        ("aggregate", ["fields_get", "search_count"], True),
        ("aggregate", ["search_count", "read_group"], False),
        ("aggregate", [], False),
        ("count", ["search_count"], False),
    ],
)
def test_counting_rows_does_not_answer_a_question_about_a_total(kind, tools, expected):
    from engine.erp_data.agent.orm_agent_helpers import counted_instead_of_measured

    plan = QueryPlan(subject="dépenses", result_kind=kind)
    assert counted_instead_of_measured(plan, tools) is expected
    assert counted_instead_of_measured(None, tools) is False


@pytest.mark.parametrize(
    ("kind", "tools", "expected"),
    [
        ("list", ["fields_get", "search_count"], True),
        ("list", ["search_count", "search_read"], False),
        ("list", [], False),
        ("aggregate", ["search_count"], False),
    ],
)
def test_counting_rows_does_not_answer_a_question_about_a_list(kind, tools, expected):
    from engine.erp_data.agent.orm_agent_helpers import counted_instead_of_listed

    plan = QueryPlan(subject="commandes", result_kind=kind)
    assert counted_instead_of_listed(plan, tools) is expected
    assert counted_instead_of_listed(None, tools) is False


@pytest.mark.parametrize(
    ("kind", "read_tool", "reminder_name"),
    [("aggregate", "read_group", "MEASURE_READ_REMINDER"), ("list", "search_read", "LIST_READ_REMINDER")],
)
def test_a_count_answer_is_sent_back_once_to_read_the_measure_or_the_rows(monkeypatch, kind, read_tool, reminder_name):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node
    import engine.erp_data.agent.prompts as prompts
    from engine.erp_data.agent.prompts import build_read_reminder_message

    reminder = getattr(prompts, reminder_name)

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    replies = iter([
        AIMessage(content="", tool_calls=[{"name": "search_count", "args": {}, "id": "tc1"}]),
        AIMessage(content="Aucune dépense."),
        AIMessage(content="", tool_calls=[{"name": read_tool, "args": {}, "id": "tc2"}]),
        AIMessage(content="Total : 1200."),
    ])
    seen = []

    plan = QueryPlan(subject="dépenses", result_kind=kind)
    monkeypatch.setattr(node, "plan_orm_question", lambda *_a: (plan, 1))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", _scripted_invoke(replies, seen))
    monkeypatch.setattr(node, "execute_tool_call", _fake_read_execute)
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())

    result = node.orm_agent_loop({"question": "Combien a-t-on dépensé le mois dernier ?"})
    assert result["response"].answer == "Total : 1200."
    assert seen[2] == build_read_reminder_message("Combien a-t-on dépensé le mois dernier ?", reminder)


@pytest.mark.parametrize(
    ("kind", "tools", "expected"),
    [
        ("count", ["list_models", "fields_get"], True),
        ("list", [], True),
        ("detail", ["fields_get"], True),
        ("count", ["fields_get", "search_count"], False),
        ("detail", ["read"], False),
        ("unknown", ["fields_get"], False),
    ],
)
def test_a_plan_expecting_data_needs_a_record_read(kind, tools, expected):
    from engine.erp_data.agent.orm_agent_helpers import answered_without_reading

    plan = QueryPlan(subject="factures", result_kind=kind)
    assert answered_without_reading(plan, tools) is expected
    assert answered_without_reading(None, tools) is False


def test_an_answer_without_any_read_is_sent_back_once_to_read(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node
    from engine.erp_data.agent.prompts import NO_READ_REMINDER, build_read_reminder_message

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    replies = iter([
        AIMessage(content="Aucune facture ne peut avoir deux statuts."),
        AIMessage(content="", tool_calls=[{"name": "search_count", "args": {}, "id": "tc1"}]),
        AIMessage(content="Aucune facture."),
    ])
    seen = []

    plan = QueryPlan(subject="factures", result_kind="count")
    monkeypatch.setattr(node, "plan_orm_question", lambda *_a: (plan, 1))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", _scripted_invoke(replies, seen))
    monkeypatch.setattr(node, "execute_tool_call", _fake_read_execute)
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())

    result = node.orm_agent_loop({"question": "Existe-t-il une facture brouillon et publiee ?"})
    assert result["response"].answer == "Aucune facture."
    assert seen[1] == build_read_reminder_message("Existe-t-il une facture brouillon et publiee ?", NO_READ_REMINDER)
    assert result["timing"]["llm_call_count"] == 4


def test_a_concept_without_model_is_answered_as_unavailable_without_source(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    absent = "Cette fonction n'est pas disponible pour vous sur cette instance."
    replies = iter([
        AIMessage(content="", tool_calls=[{"name": "list_models", "args": {"query": "x"}, "id": "tc1"}]),
        AIMessage(content="", tool_calls=[{"name": "list_models", "args": {"query": "y"}, "id": "tc2"}]),
        AIMessage(content=absent),
        AIMessage(content=absent),
    ])
    seen = []

    def fake_execute(tool_call, _tools, _plan=None):
        _record_read(method="get_available_models")
        return tool_call["name"], {}, "models matching -> 0 models", False

    plan = QueryPlan(subject="mise a disposition", result_kind="count")
    monkeypatch.setattr(node, "plan_orm_question", lambda *_a: (plan, 1))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", _scripted_invoke(replies, seen))
    monkeypatch.setattr(node, "execute_tool_call", fake_execute)
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())

    result = node.orm_agent_loop({"question": "Ai-je des demandes de mise a disposition ?"})
    response = result["response"]
    assert response.answer == absent
    assert response.sources == []
    assert response.confidence == ORM_CONFIDENCE_WITHOUT_DATA
    reminders = [item for item in seen if "You are answering without having read any data" in item]
    assert len(reminders) == 1
    assert "Ai-je des demandes de mise a disposition ?" in reminders[0]
    assert result["timing"]["hop_count"] == 2

def test_the_reminder_carries_the_question_so_it_is_not_taken_for_a_standing_instruction():
    from engine.erp_data.agent.prompts import NO_READ_REMINDER, build_read_reminder_message

    message = build_read_reminder_message("Quel est le dividende ?", NO_READ_REMINDER)
    assert message.startswith("Question of the user: Quel est le dividende ?")
    assert NO_READ_REMINDER in message


def test_the_reminder_to_read_is_sent_only_once(monkeypatch):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    replies = iter([AIMessage(content="Sur quelle période ?"), AIMessage(content="Précisez la période.")])
    plan = QueryPlan(subject="factures", result_kind="list")
    monkeypatch.setattr(node, "plan_orm_question", lambda *_a: (plan, 1))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", lambda *_a: next(replies))
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())

    result = node.orm_agent_loop({"question": "Liste des factures ?"})
    assert result["response"].answer == "Précisez la période."


def test_the_plan_does_not_choose_the_answer_language():
    from engine.erp_data.agent.orm_agent_helpers import format_query_plan

    assert "answer_language" not in QueryPlan.model_fields
    assert "ambiguity" not in QueryPlan.model_fields
    assert "language" not in format_query_plan(QueryPlan(subject="expenses", result_kind="aggregate")).lower()


def test_prompt_forbids_a_currency_that_the_data_does_not_show():
    assert "Add no currency or unit absent from the observations" in ORM_AGENT_SYSTEM_PROMPT


def test_domain_leaves_written_as_strings_are_parsed():
    from engine.erp_data.tools.langchain_tools import _coerce_domain

    assert _coerce_domain(["['payment_type', '=', 'inbound']"]) == [["payment_type", "=", "inbound"]]
    assert _coerce_domain(["('state', '=', 'posted')"]) == [["state", "=", "posted"]]
    assert _coerce_domain(["[('move_type', '=', 'in_invoice'), ('state', '=', 'posted')]"]) == [
        ("move_type", "=", "in_invoice"), ("state", "=", "posted"),
    ]
    assert _coerce_domain(["|", ["a", "=", 1], "['b', '=', 2]"]) == ["|", ["a", "=", 1], ["b", "=", 2]]


def test_a_list_of_three_string_leaves_is_not_read_as_one_leaf():
    from engine.erp_data.tools.langchain_tools import _coerce_domain

    leaves = ["['a', '<', 1]", "['b', '!=', 'x']", "['c', 'in', ['y']]"]
    assert _coerce_domain(leaves) == [["a", "<", 1], ["b", "!=", "x"], ["c", "in", ["y"]]]


def test_a_string_leaf_may_spell_its_constants_the_json_way():
    from engine.erp_data.tools.langchain_tools import _coerce_domain

    assert _coerce_domain(["['sale_id', '!=', false]"]) == [["sale_id", "!=", False]]
    assert _coerce_domain("[('a', '=', true), ('b', '=', null), ('c', '=', 'false positive')]") == [
        ("a", "=", True), ("b", "=", None), ("c", "=", "false positive"),
    ]


def test_fields_get_exposes_the_currency_field_and_the_prompt_uses_it():
    from engine.erp_data.connector.odoo_connector import FIELD_ATTRIBUTES

    assert "currency_field" in FIELD_ATTRIBUTES
    assert "currency_field" in ORM_AGENT_SYSTEM_PROMPT
    assert "when it is stored" in ORM_AGENT_SYSTEM_PROMPT
    assert "several kinds of records" in ORM_AGENT_SYSTEM_PROMPT


def test_domain_leaves_written_as_flat_items_are_grouped():
    from engine.erp_data.tools.langchain_tools import _coerce_domain

    assert _coerce_domain(["|", "state", "=", "draft", "state", "=", "sent"]) == [
        "|", ["state", "=", "draft"], ["state", "=", "sent"],
    ]
    assert _coerce_domain(["&", "state", "=", "refuse", ["state", "in", ["a", "b"]]]) == [
        "&", ["state", "=", "refuse"], ["state", "in", ["a", "b"]],
    ]
    assert _coerce_domain(["move_type", "in", ["out_invoice", "out_refund"], "state", "=", "posted"]) == [
        ["move_type", "in", ["out_invoice", "out_refund"]], ["state", "=", "posted"],
    ]
    assert _coerce_domain(["|", ["a", "=", 1], ["b", "=", 2]]) == ["|", ["a", "=", 1], ["b", "=", 2]]


def test_prompt_asks_for_the_record_name_in_every_list_row():
    assert "each line starts with its name or reference" in ORM_AGENT_SYSTEM_PROMPT


def test_prompt_reads_whole_lists_and_the_observation_limit_holds_them():
    from engine.config import settings

    assert "read all the lines" in ORM_AGENT_SYSTEM_PROMPT
    assert "reasonable number" not in ORM_AGENT_SYSTEM_PROMPT
    assert settings.ORM_OBSERVATION_MAX_CHARS >= 16000


def _run_loop_with_unreachable_llm(monkeypatch, first_replies=()):
    from langchain_core.messages import AIMessage

    import engine.erp_data.agent.orm_agent_node as node

    class FakeLlm:
        def bind_tools(self, _tools):
            return self

    replies = iter(first_replies)

    def fake_invoke(*_args):
        try:
            return next(replies)
        except StopIteration:
            raise ConnectionError("Ollama unreachable") from None

    def fake_execute(_tc, _tools, _plan=None):
        _record_read()
        return "search_read", {}, "observation", True

    monkeypatch.setattr(node, "plan_orm_question", lambda *_args: (None, 0))
    monkeypatch.setattr(node, "resolve_orm_tools", lambda: [])
    monkeypatch.setattr(node, "_build_llm", lambda **_k: FakeLlm())
    monkeypatch.setattr(node, "invoke_llm", fake_invoke)
    monkeypatch.setattr(node, "execute_tool_call", fake_execute)
    monkeypatch.setattr(node, "ReasoningTraceLogger", lambda: MagicMock())
    return node.orm_agent_loop({"question": "Combien de commandes de vente ?"}), AIMessage


def test_an_unreachable_model_gets_its_own_message_not_the_no_data_one(monkeypatch):
    from engine.core.messages import LLM_UNAVAILABLE_ANSWER, NO_DATA_ANSWER

    out, _ = _run_loop_with_unreachable_llm(monkeypatch)
    response = out["response"]
    assert response.answer == LLM_UNAVAILABLE_ANSWER
    assert response.answer != NO_DATA_ANSWER
    assert "unreachable" in response.answer
    assert response.sources == []
    assert response.confidence == ORM_CONFIDENCE_WITHOUT_DATA
    assert out["timing"]["hop_count"] == 0


def test_a_model_lost_after_a_successful_read_cites_no_source_and_says_so(monkeypatch):
    from langchain_core.messages import AIMessage

    from engine.core.messages import LLM_UNAVAILABLE_ANSWER

    first = [AIMessage(content="", tool_calls=[{"name": "search_read", "args": {}, "id": "tc1"}])]
    out, _ = _run_loop_with_unreachable_llm(monkeypatch, first_replies=first)
    response = out["response"]
    assert response.answer == LLM_UNAVAILABLE_ANSWER
    assert response.sources == []
    assert response.confidence == ORM_CONFIDENCE_WITHOUT_DATA
    assert out["timing"]["hop_count"] == 1


def test_orm_messages_state_the_requester_only_when_known():
    requester = {"user_id": 7, "name": "Marc Demo", "partner_id": 12}
    known = [m.content for m in build_orm_agent_messages("Mon dernier message ?", requester=requester)]
    assert any("Requester: Marc Demo (res.users id 7, res.partner id 12)" in text for text in known)
    unknown = [m.content for m in build_orm_agent_messages("Mon dernier message ?")]
    assert not any(text.startswith("Requester:") for text in unknown)


@pytest.mark.parametrize("domain, message", [
    ([["reconciled", True]], 'has no operator: write [field, operator, value], for example ["reconciled", "=", true]'),
    ([["state", "in"]], 'condition ["state", "in"] has no value'),
    (["state"], '"state" is not a condition'),
])
def test_a_malformed_condition_is_refused_whole_with_the_form_to_write(domain, message):
    """Bench 2140: the model resent ["reconciled", true] twice, because the refusal did not say what was wrong."""
    from engine.erp_data.tools.langchain_tools import search_count

    _name, _args, observation, _covered = execute_tool_call(
        {"name": "search_count", "args": {"model": "account.move.line", "domain": domain}, "id": "1"}, [search_count])

    assert observation.startswith("Query refused: invalid arguments for search_count: domain:")
    assert message in observation
