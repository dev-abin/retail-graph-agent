"""Offline workflow tests inject a labeled fake model; live Ollama is verified separately."""

import json
import tempfile
import unittest
from pathlib import Path

from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from retail_agent.agent.resources import AgentResources
from retail_agent.agent.tools import compact_retrieval, dates_in_reason
from retail_agent.agent.workflow import build_workflow
from retail_agent.common import write_json
from retail_agent.graph.build import build_graph
from retail_agent.graph.storage import save_graph
from retail_agent.memory.store import DecisionStore
from retail_agent.policy import Recommendation, limits_today, validate_recommendation
from retail_agent.agent.cli import initial_state
from retail_agent.memory.retrieval import current_situation, retrieve
from tests.fixtures import episode_records


def sample_proposal(discount=8):
    return {
        "product_id": "B01",
        "action": "discount",
        "parameters": {"discount_pct": discount, "duration_days": 7},
        "supporting_episode_ids": ["E03"],
        "explanation": "The expiring batch cannot clear at the recent sales rate; a limited discount follows comparable manager experience.",
    }


class FakeModel:
    """Makes real tool requests but supplies authored proposals, never a production fallback."""

    def __init__(self, product="B01", proposals=None, tool_product=None):
        self.product = product
        self.tool_product = tool_product or product
        self.proposals = proposals or [sample_proposal()]
        self.drafts = 0
        self.requests = []

    def bind_tools(self, tools):
        model = self

        class Reader:
            def invoke(self, messages):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "get_product_context",
                            "args": {"product_id": model.tool_product},
                            "id": "ctx",
                        },
                        {
                            "name": "retrieve_similar_decisions",
                            "args": {"product_id": model.tool_product},
                            "id": "hist",
                        },
                        {"name": "get_business_rules", "args": {}, "id": "rules"},
                    ],
                )

        return Reader()

    def with_structured_output(self, schema, **kwargs):
        model = self

        class Drafter:
            def invoke(self, messages):
                model.requests.append(messages)
                proposal = model.proposals[min(model.drafts, len(model.proposals) - 1)]
                model.drafts += 1
                try:
                    return {
                        "parsed": Recommendation.model_validate(proposal),
                        "parsing_error": None,
                    }
                except ValueError as error:
                    raw = AIMessage(content=json.dumps(proposal))
                    return {"raw": raw, "parsed": None, "parsing_error": error}

        return Drafter()


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.graph_path = self.folder / "business.json"
        self.seed_path = self.folder / "episodes.json"
        save_graph(self.graph_path, build_graph())
        write_json(self.seed_path, {"records": episode_records()})
        self.resources = self.load_resources()
        self.config = {
            "configurable": {"thread_id": "test-review"},
            "recursion_limit": 64,
        }

    def load_resources(self, graph_path=None):
        return AgentResources(
            runtime_dir=self.folder,
            graph_path=self.graph_path if graph_path is None else graph_path,
            seed_path=self.seed_path,
        )

    def compile(self, checkpointer, model=None, **kwargs):
        return build_workflow(
            self.resources,
            checkpointer,
            FakeModel() if model is None else model,
            **kwargs,
        )

    def correction(self, percentage=5):
        return {
            "decision": "correct",
            "manager_id": "SYNTHETIC_TEST_MANAGER",
            "reason": "Use a smaller short promotion and reassess.",
            "action": "discount",
            "parameters": {"discount_pct": percentage, "duration_days": 3},
        }

    def test_policy_rejects_limits_margin_citations_and_wrong_product(self):
        context = current_situation(self.resources.graph, "B01")
        history = retrieve(self.resources.graph, "B01")
        rules = self.resources.rules
        self.assertTrue(
            validate_recommendation(sample_proposal(), context, history, rules)["valid"]
        )
        for proposal, expected in [
            (sample_proposal(50), "maximum_discount"),
            (sample_proposal(15), "gross margin"),
            (sample_proposal(99.999), "positive after rounding"),
            ({**sample_proposal(), "supporting_episode_ids": ["E99"]}, "citations"),
            ({**sample_proposal(), "product_id": "B02"}, "product differs"),
        ]:
            with self.subTest(expected=expected):
                result = validate_recommendation(proposal, context, history, rules)
                self.assertFalse(result["valid"])
                self.assertIn(expected, " ".join(result["errors"]))

    def test_figures_in_the_explanation_are_flagged_not_rejected(self):
        context = current_situation(self.resources.graph, "B01")
        history = retrieve(self.resources.graph, "B01")
        for text, flagged in [
            ("The buyer collects on 2026-11-12.", True),
            ("E03 supports a small discount on B01.", False),
        ]:
            with self.subTest(text=text):
                proposal = {**sample_proposal(), "explanation": text}
                result = validate_recommendation(
                    proposal, context, history, self.resources.rules
                )
                self.assertTrue(result["valid"])
                self.assertEqual(bool(result["warnings"]), flagged)

    def test_limits_today_are_exact_and_enforced(self):
        rules = self.resources.rules
        context = {
            **current_situation(self.resources.graph, "B01"),
            "unit_price": 200,
            "unit_cost": 150,
            "last_7d_units_sold": 14,
            "batch_expiry_date": "2026-11-13",
        }
        limits = limits_today(context, rules)
        self.assertEqual(limits["discount"]["discount_pct"], 6.2)
        self.assertEqual(limits["discount"]["duration_days"], 4)
        self.assertEqual(limits["advertise"]["budget_inr"], 700)
        history = retrieve(self.resources.graph, "B01")

        def errors(action, **parameters):
            proposal = {
                **sample_proposal(),
                "action": action,
                "parameters": parameters,
            }
            return validate_recommendation(
                proposal, context, history, rules, manager_decision=True
            )["errors"]

        self.assertEqual(errors("discount", discount_pct=6.2, duration_days=4), [])
        self.assertIn(
            "gross margin", errors("discount", discount_pct=6.3, duration_days=4)[0]
        )
        self.assertIn(
            "outlasts", errors("discount", discount_pct=5, duration_days=5)[0]
        )
        self.assertEqual(errors("advertise", budget_inr=700, duration_days=7), [])
        self.assertIn(
            "gross profit", errors("advertise", budget_inr=701, duration_days=7)[0]
        )

    def test_model_can_tell_a_manager_correction_from_an_old_note(self):
        with SqliteSaver.from_conn_string(
            str(self.folder / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = self.compile(checkpointer)
            workflow.invoke(initial_state("B01", "test-review"), self.config)
            workflow.invoke(Command(resume=self.correction()), self.config)
        matches = compact_retrieval(retrieve(self.resources.load_view(), "B01"))[
            "matches"
        ]
        kinds = {m["episode_id"]: m["source_type"] for m in matches}
        self.assertEqual(kinds["E16"], "manager_correction")
        self.assertEqual(kinds["E03"], "past_decision")
        self.assertEqual(matches[0]["decision_date"], "2026-11-09")

    def test_unrelated_parameter_gets_a_precise_repair_message(self):
        wrong = sample_proposal()
        wrong["parameters"] = {**wrong["parameters"], "review_after_days": 14}
        model = FakeModel(proposals=[wrong, sample_proposal()])
        with SqliteSaver.from_conn_string(
            str(self.folder / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = self.compile(checkpointer, model)
            result = workflow.invoke(initial_state("B01", "test-review"), self.config)
        self.assertEqual(result["status"], "awaiting_review")
        request = json.loads(model.requests[1][-1].content)
        self.assertEqual(
            request["previous_proposal"]["parameters"]["review_after_days"], 14
        )
        self.assertEqual(len(request["validation_errors"]), 1)
        self.assertIn("unrelated parameters", request["validation_errors"][0])

    def test_expired_dates_in_a_reason_are_marked(self):
        reason = "Collected on 2026-10-15; next visit 2026-11-09."
        self.assertEqual(
            dates_in_reason(reason, "2026-11-09"),
            {"2026-10-15": "passed", "2026-11-09": "still ahead"},
        )
        self.assertEqual(dates_in_reason(None, "2026-11-09"), {})

    def test_persistent_review_correction_and_retrieval_after_restart(self):
        database = str(self.folder / "checkpoints.sqlite")
        with SqliteSaver.from_conn_string(database) as checkpointer:
            workflow = self.compile(checkpointer)
            result = workflow.invoke(initial_state("B01", "test-review"), self.config)
            self.assertIn("__interrupt__", result)
            self.assertTrue(result["validation"]["valid"])
            self.assertEqual(self.resources.store.records(), [])
        # New checkpointer and resources reproduce a separate CLI/process invocation.
        self.resources = self.load_resources()
        with SqliteSaver.from_conn_string(database) as checkpointer:
            workflow = self.compile(checkpointer)
            self.assertIn("manager_review", workflow.get_state(self.config).next)
            feedback = self.correction()
            feedback["reason"] = "Use 5% for 3 days, then reassess."
            result = workflow.invoke(Command(resume=feedback), self.config)
            self.assertEqual(result["status"], "saved")
            self.assertEqual(result["saved_episode_id"], "E16")
            self.assertEqual(
                result["final_validation"]["calculations"]["gross_margin_pct"], 26.3158
            )
        records = DecisionStore(self.folder / "episodes.sqlite").records()
        self.assertEqual(len(records), 1)
        self.assertIsNone(records[0]["outcome"])
        self.assertEqual(
            records[0]["original_proposal"]["parameters"]["discount_pct"], 8
        )
        self.assertEqual(records[0]["final_decision"]["parameters"]["discount_pct"], 5)
        rebuilt = self.load_resources().load_view()
        self.assertEqual(retrieve(rebuilt, "B01")["matches"][0]["episode_id"], "E16")
        self.assertEqual(rebuilt.nodes["Product:B01"]["properties"]["price"], 200)
        from retail_agent.evaluation.memory import seed_only_graph

        self.assertEqual(
            retrieve(seed_only_graph(rebuilt), "B01")["matches"][0]["episode_id"], "E03"
        )
        record = records[0]
        # Replaying a committed save (e.g. crash before the next checkpoint) is safe.
        self.resources.store.save(
            "test-review",
            record["context"],
            record["original_proposal"],
            record["final_decision"],
            record["feedback"],
            ["E15"],
            record["validation"],
        )
        self.assertEqual(len(self.resources.store.records()), 1)

    def test_invalid_feedback_reprompts_without_writing(self):
        with SqliteSaver.from_conn_string(
            str(self.folder / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = self.compile(checkpointer)
            workflow.invoke(initial_state("B01", "test-review"), self.config)
            result = workflow.invoke(Command(resume=self.correction(50)), self.config)
            self.assertEqual(result["status"], "invalid_feedback")
            self.assertIn("__interrupt__", result)
            self.assertEqual(self.resources.store.records(), [])
            result = workflow.invoke(Command(resume=self.correction()), self.config)
            self.assertEqual(result["status"], "saved")

    def test_manager_can_override_the_action_and_later_runs_can_use_it(self):
        overrides = {
            "keep_unchanged": {"review_after_days": 3},
            "advertise": {"budget_inr": 500, "duration_days": 3},
        }
        for action, parameters in overrides.items():
            with self.subTest(action=action):
                self.resources = AgentResources(
                    runtime_dir=self.folder / action,
                    graph_path=self.graph_path,
                    seed_path=self.seed_path,
                )
                context = current_situation(self.resources.graph, "B01")
                rules = self.resources.rules
                proposal = {
                    **sample_proposal(),
                    "action": action,
                    "parameters": parameters,
                }
                # The model cannot choose an action no retrieved decision supports.
                history = retrieve(self.resources.graph, "B01")
                self.assertFalse(
                    validate_recommendation(proposal, context, history, rules)["valid"]
                )
                feedback = {
                    "decision": "correct",
                    "manager_id": "SYNTHETIC_TEST_MANAGER",
                    "reason": "Local knowledge favours a different action.",
                    "action": action,
                    "parameters": parameters,
                }
                with SqliteSaver.from_conn_string(
                    str(self.folder / f"{action}.sqlite")
                ) as checkpointer:
                    workflow = self.compile(checkpointer)
                    workflow.invoke(initial_state("B01", "test-review"), self.config)
                    result = workflow.invoke(Command(resume=feedback), self.config)
                self.assertEqual(result["status"], "saved")
                self.assertEqual(result["final_decision"]["action"], action)
                self.assertFalse(
                    result["final_validation"]["supported_by_cited_episode"]
                )
                # Once saved, that decision is evidence a later proposal can cite.
                history = retrieve(self.resources.load_view(), "B01")
                saved_id = result["saved_episode_id"]
                self.assertEqual(history["matches"][0]["episode_id"], saved_id)
                self.assertEqual(history["matches"][0]["action"], action)
                proposal["supporting_episode_ids"] = [saved_id]
                self.assertTrue(
                    validate_recommendation(proposal, context, history, rules)["valid"]
                )

    def test_manager_override_still_obeys_financial_and_stock_limits(self):
        context = current_situation(self.resources.graph, "B01")
        history = retrieve(self.resources.graph, "B01")
        cases = [
            ("discount", {"discount_pct": 15, "duration_days": 3}, {}, "gross margin"),
            (
                "advertise",
                {"budget_inr": 9000, "duration_days": 3},
                {},
                "maximum_ad_budget",
            ),
            (
                "increase_price",
                {"increase_pct": 9, "duration_days": 3},
                {},
                "maximum_price_increase",
            ),
            (
                "advertise",
                {"budget_inr": 500, "duration_days": 3},
                {"available_quantity": 0},
                "available stock",
            ),
        ]
        for action, parameters, changes, expected in cases:
            with self.subTest(expected=expected):
                result = validate_recommendation(
                    {**sample_proposal(), "action": action, "parameters": parameters},
                    {**context, **changes},
                    history,
                    self.resources.rules,
                    manager_decision=True,
                )
                self.assertFalse(result["valid"])
                self.assertIn(expected, " ".join(result["errors"]))

    def test_rejected_proposal_is_not_an_approved_episode(self):
        with SqliteSaver.from_conn_string(
            str(self.folder / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = self.compile(checkpointer)
            workflow.invoke(initial_state("B01", "test-review"), self.config)
            result = workflow.invoke(
                Command(resume={"decision": "reject", "manager_id": "TEST"}),
                self.config,
            )
            self.assertEqual(result["status"], "rejected")
            self.assertEqual(self.resources.store.records(), [])

    def test_validation_repairs_and_bounded_failure(self):
        for repairs_successfully in (True, False):
            with self.subTest(repair=repairs_successfully):
                proposals = (
                    [sample_proposal(50), sample_proposal()]
                    if repairs_successfully
                    else [sample_proposal(50)]
                )
                model = FakeModel(proposals=proposals)
                config = {
                    "configurable": {"thread_id": str(repairs_successfully)},
                    "recursion_limit": 64,
                }
                with SqliteSaver.from_conn_string(
                    str(self.folder / "checkpoints.sqlite")
                ) as checkpointer:
                    workflow = self.compile(checkpointer, model)
                    result = workflow.invoke(
                        initial_state("B01", str(repairs_successfully)), config
                    )
                self.assertEqual(
                    result["status"],
                    "awaiting_review" if repairs_successfully else "failed",
                )
                self.assertEqual(model.drafts, 2 if repairs_successfully else 3)
                self.assertEqual(self.resources.store.records(), [])

    def test_missing_evidence_skips_draft_and_review(self):
        model = FakeModel(product="A04")
        with SqliteSaver.from_conn_string(
            str(self.folder / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = self.compile(checkpointer, model)
            result = workflow.invoke(initial_state("A04", "test-review"), self.config)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertNotIn("__interrupt__", result)
        self.assertEqual(model.drafts, 0)

    def test_wrong_product_tool_requests_are_bounded(self):
        with SqliteSaver.from_conn_string(
            str(self.folder / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = self.compile(
                checkpointer, FakeModel(tool_product="B02"), max_tool_rounds=2
            )
            result = workflow.invoke(initial_state("B01", "test-review"), self.config)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.resources.store.records(), [])

    def test_changed_business_snapshot_blocks_resume(self):
        custom_graph = self.folder / "changed-business.json"
        business = build_graph()
        save_graph(custom_graph, business)
        self.resources = self.load_resources(graph_path=custom_graph)
        with SqliteSaver.from_conn_string(
            str(self.folder / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = self.compile(checkpointer)
            workflow.invoke(initial_state("B01", "test-review"), self.config)
            business.nodes["Product:B01"]["properties"]["price"] = 205
            save_graph(custom_graph, business)
            result = workflow.invoke(Command(resume=self.correction()), self.config)
        self.assertEqual(result["status"], "stale_review")
        self.assertEqual(self.resources.store.records(), [])


if __name__ == "__main__":
    unittest.main()
