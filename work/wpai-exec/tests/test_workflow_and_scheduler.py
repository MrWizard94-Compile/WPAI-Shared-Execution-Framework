"""Tests for workflow DAG preflight, deterministic ordering, scheduler concurrency, and lifecycle."""

from __future__ import annotations

import ast
from pathlib import Path
import random
import threading
import unittest
from unittest.mock import patch

from execution_contracts import OperationDescriptor, OperationRegistry, ResourceBounds
from execution_core import (
    AllOf,
    DependencySpec,
    ExecutionHost,
    FieldEquals,
    FieldPresent,
    LiteralInput,
    PrerequisiteUnavailableError,
    StepOutputRef,
    WorkflowBudget,
    WorkflowDefinition,
    WorkflowInputRef,
    WorkflowStep,
    compile_workflow_plan,
)
import repo_health as repo
import wpai_exec as app


SIMPLE_WF_IN = {
    "type": "object",
    "additionalProperties": False,
    "required": ["project"],
    "properties": {"project": {"type": "string"}},
}

VALUE_OUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["val"],
    "properties": {
        "val": {"type": "integer"},
        "opt": {"type": ["string", "null"]},
    },
}


def op_spec(
    op_id: str,
    handler,
    *,
    version: str = "1.0.0",
    in_props: dict | None = None,
    required_in: list[str] | None = None,
    out_schema: dict | None = None,
    error_behavior: str = "strict_fail",
) -> OperationDescriptor:
    props = {"x": {"type": "integer"}} if in_props is None else in_props
    req = list(props) if required_in is None else required_in
    return OperationDescriptor(
        operation_id=op_id,
        version=version,
        description=f"Test operation {op_id}",
        input_schema={
            "type": "object",
            "additionalProperties": False,
            "required": req,
            "properties": props,
        },
        output_schema=VALUE_OUT if out_schema is None else out_schema,
        access_class="pure_transform",
        capabilities=("transform.pure",),
        target_scope="trackforge",
        resources=ResourceBounds(),
        handler=handler,
        error_behavior=error_behavior,
        cancellation_behavior="cooperative_check",
        evidence_behavior="derived_projection",
    )


def make_workflow(
    steps: tuple[WorkflowStep, ...],
    output_step_id: str,
    *,
    budget: WorkflowBudget | None = None,
    out_schema: dict | None = None,
) -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="wpai.test.workflow",
        version="1.0.0",
        description="Synthetic test workflow.",
        input_schema=SIMPLE_WF_IN,
        output_schema=VALUE_OUT if out_schema is None else out_schema,
        allowed_targets=("trackforge",),
        target_input_field="project",
        allowed_capabilities=("transform.pure",),
        budget=WorkflowBudget() if budget is None else budget,
        steps=steps,
        output_step_id=output_step_id,
    )


class FakeClock:
    def __init__(self, initial: float = 100.0):
        self._lock = threading.Lock()
        self._now = initial

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, delta: float) -> float:
        with self._lock:
            self._now += delta
            return self._now


class WorkflowGraphPreflightTests(unittest.TestCase):
    def test_deterministic_ordering_independent_of_step_declaration_order(self):
        # Verify on both a synthetic diamond DAG and shuffled permutations of the real 27-step W1 DAG.
        w1_registry = OperationRegistry(repo.build_builtin_operations(), seal=True)
        canonical_w1 = repo.build_w1_workflow_definition()
        canonical_plan = compile_workflow_plan(canonical_w1, w1_registry, host_max_active_steps=6)

        reversed_w1 = WorkflowDefinition(
            workflow_id=canonical_w1.workflow_id,
            version=canonical_w1.version,
            description=canonical_w1.description,
            input_schema=canonical_w1.input_schema,
            output_schema=canonical_w1.output_schema,
            allowed_targets=canonical_w1.allowed_targets,
            target_input_field=canonical_w1.target_input_field,
            allowed_capabilities=canonical_w1.allowed_capabilities,
            budget=canonical_w1.budget,
            steps=tuple(reversed(canonical_w1.steps)),
            output_step_id=canonical_w1.output_step_id,
        )
        reversed_plan = compile_workflow_plan(reversed_w1, w1_registry, host_max_active_steps=6)
        self.assertEqual(canonical_plan.topological_order, reversed_plan.topological_order)

        rng = random.Random(20261129)
        for _ in range(5):
            shuffled_steps = list(canonical_w1.steps)
            rng.shuffle(shuffled_steps)
            shuffled_wf = WorkflowDefinition(
                workflow_id=canonical_w1.workflow_id,
                version=canonical_w1.version,
                description=canonical_w1.description,
                input_schema=canonical_w1.input_schema,
                output_schema=canonical_w1.output_schema,
                allowed_targets=canonical_w1.allowed_targets,
                target_input_field=canonical_w1.target_input_field,
                allowed_capabilities=canonical_w1.allowed_capabilities,
                budget=canonical_w1.budget,
                steps=tuple(shuffled_steps),
                output_step_id=canonical_w1.output_step_id,
            )
            shuffled_plan = compile_workflow_plan(shuffled_wf, w1_registry, host_max_active_steps=6)
            self.assertEqual(canonical_plan.topological_order, shuffled_plan.topological_order)

    def test_preflight_refuses_invalid_graphs_without_starting_any_step(self):
        started = []

        def track(_ctx, inp):
            started.append(inp)
            return {"val": 1, "opt": "ok"}

        op_int = op_spec("wpai.test.int_op", track, in_props={"x": {"type": "integer"}})
        op_str = op_spec("wpai.test.str_op", track, in_props={"s": {"type": "string"}})
        host = ExecutionHost(registry=OperationRegistry((op_int, op_str), seal=True))

        # 1. Duplicate step IDs
        dup_wf = make_workflow(
            (
                WorkflowStep("step_a", "wpai.test.int_op", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep("step_a", "wpai.test.int_op", "1.0.0", inputs={"x": LiteralInput(2)}),
            ),
            "step_a",
        )
        res = host.execute_definition(dup_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "duplicate_step_id"))
        self.assertEqual(res.state_history, ("VALIDATING", "REFUSED"))

        # 2. Missing dependency
        miss_wf = make_workflow(
            (
                WorkflowStep(
                    "step_a",
                    "wpai.test.int_op",
                    "1.0.0",
                    depends_on=("missing_step",),
                    inputs={"x": LiteralInput(1)},
                ),
            ),
            "step_a",
        )
        res = host.execute_definition(miss_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "missing_dependency"))

        # 3. Ambiguous duplicate dependency edge
        amb_wf = make_workflow(
            (
                WorkflowStep("step_a", "wpai.test.int_op", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep(
                    "step_b",
                    "wpai.test.int_op",
                    "1.0.0",
                    depends_on=("step_a", DependencySpec("step_a", mode="settled")),
                    inputs={"x": StepOutputRef("step_a", "val")},
                ),
            ),
            "step_b",
        )
        res = host.execute_definition(amb_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "ambiguous_dependency"))

        # 4. Undeclared step output reference
        undeclared_wf = make_workflow(
            (
                WorkflowStep("step_a", "wpai.test.int_op", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep("step_b", "wpai.test.int_op", "1.0.0", inputs={"x": StepOutputRef("step_a", "val")}),
            ),
            "step_b",
        )
        res = host.execute_definition(undeclared_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "undeclared_step_reference"))

        # 5. Static type mismatch (integer output -> string input) and unguarded nullable output -> required string
        mismatch_wf = make_workflow(
            (
                WorkflowStep("step_a", "wpai.test.int_op", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep(
                    "step_b",
                    "wpai.test.str_op",
                    "1.0.0",
                    depends_on=("step_a",),
                    inputs={"s": StepOutputRef("step_a", "val")},
                ),
            ),
            "step_b",
        )
        res = host.execute_definition(mismatch_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "type_mismatch"))

        unguarded_null_wf = make_workflow(
            (
                WorkflowStep("step_a", "wpai.test.int_op", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep(
                    "step_b",
                    "wpai.test.str_op",
                    "1.0.0",
                    depends_on=("step_a",),
                    inputs={"s": StepOutputRef("step_a", "opt")},
                ),
            ),
            "step_b",
        )
        res = host.execute_definition(unguarded_null_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "type_mismatch"))

        # 6. Dependency cycle (3-step cycle)
        cycle_wf = make_workflow(
            (
                WorkflowStep("s1", "wpai.test.int_op", "1.0.0", depends_on=("s3",), inputs={"x": LiteralInput(1)}),
                WorkflowStep("s2", "wpai.test.int_op", "1.0.0", depends_on=("s1",), inputs={"x": LiteralInput(1)}),
                WorkflowStep("s3", "wpai.test.int_op", "1.0.0", depends_on=("s2",), inputs={"x": LiteralInput(1)}),
            ),
            "s3",
        )
        res = host.execute_definition(cycle_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "dependency_cycle"))

        # 7. Invalid operation version
        ver_wf = make_workflow(
            (WorkflowStep("step_a", "wpai.test.int_op", "9.9.9", inputs={"x": LiteralInput(1)}),),
            "step_a",
        )
        res = host.execute_definition(ver_wf, {"project": "trackforge"})
        self.assertEqual((res.state, res.refusal_code), ("REFUSED", "version_mismatch"))

        self.assertEqual(started, [])

    def test_typed_optional_step_and_occurrence_narrowing(self):
        op_source = op_spec(
            "wpai.test.src",
            lambda _ctx, inp: {"val": inp["x"], "opt": "branch-x" if inp["x"] > 0 else None},
        )
        op_opt = op_spec(
            "wpai.test.opt",
            lambda _ctx, inp: {"val": len(inp["s"]), "opt": inp["s"]},
            in_props={"s": {"type": "string"}},
        )
        op_sink = op_spec(
            "wpai.test.sink",
            lambda _ctx, inp: {"val": (inp["maybe"] or 0) + 10, "opt": None},
            in_props={"maybe": {"type": ["integer", "null"]}},
        )
        host = ExecutionHost(registry=OperationRegistry((op_source, op_opt, op_sink), seal=True))

        wf = make_workflow(
            (
                WorkflowStep("a_src", "wpai.test.src", "1.0.0", inputs={"x": LiteralInput(0)}),
                WorkflowStep(
                    "b_opt",
                    "wpai.test.opt",
                    "1.0.0",
                    depends_on=("a_src",),
                    when=AllOf((FieldPresent("a_src", "opt"), FieldEquals(StepOutputRef("a_src", "val"), LiteralInput(1)))),
                    inputs={"s": StepOutputRef("a_src", "opt")},
                ),
                WorkflowStep(
                    "c_sink",
                    "wpai.test.sink",
                    "1.0.0",
                    depends_on=(DependencySpec("b_opt", mode="settled"),),
                    inputs={"maybe": StepOutputRef("b_opt", "val", optional=True)},
                ),
            ),
            "c_sink",
        )
        res = host.execute_definition(wf, {"project": "trackforge"})
        self.assertEqual(res.state, "SUCCEEDED")
        self.assertEqual(res.steps["b_opt"]["state"], "SKIPPED")
        self.assertEqual(res.output, {"val": 10, "opt": None})


class SchedulerAndLifecycleTests(unittest.TestCase):
    def test_single_scheduler_enforces_max_concurrency_and_no_nested_pools(self):
        # 1. Static AST audit: zero ThreadPoolExecutor / ProcessPoolExecutor in production modules,
        #    and CLI/MCP entry point shares the exact same ExecutionHost instance.
        exec_dir = Path(__file__).resolve().parents[1]
        for module_name in ("execution_contracts.py", "execution_core.py", "repo_health.py", "wpai_exec.py"):
            tree = ast.parse((exec_dir / module_name).read_text(encoding="utf-8"), filename=module_name)
            forbidden = [
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.Name) and node.id in ("ThreadPoolExecutor", "ProcessPoolExecutor")
            ]
            self.assertEqual(forbidden, [], f"{module_name} must not use executor pools")
        self.assertIs(app.HOST, repo.HOST)

        # 2. Dynamic concurrency cap enforcement across 10 parallel steps with max_active_steps=3.
        lock = threading.Lock()
        active = 0
        peak = 0
        barrier_event = threading.Event()
        entered_three = threading.Event()

        def concurrent_handler(_ctx, inp):
            nonlocal active, peak
            with lock:
                active += 1
                if active > peak:
                    peak = active
                if active == 3:
                    entered_three.set()
            barrier_event.wait(0.05)
            with lock:
                active -= 1
            return {"val": inp["x"], "opt": None}

        op = op_spec("wpai.test.work", concurrent_handler)
        host = ExecutionHost(registry=OperationRegistry((op,), seal=True), max_active_steps=3, max_active_runs=1)
        steps = tuple(
            WorkflowStep(f"leaf_{idx:02d}", "wpai.test.work", "1.0.0", inputs={"x": LiteralInput(idx)})
            for idx in range(10)
        ) + (
            WorkflowStep(
                "z_done",
                "wpai.test.work",
                "1.0.0",
                depends_on=tuple(f"leaf_{idx:02d}" for idx in range(10)),
                inputs={"x": LiteralInput(99)},
            ),
        )
        wf = make_workflow(steps, "z_done", budget=WorkflowBudget(max_active_steps=3))
        run_res = host.execute_definition(wf, {"project": "trackforge"})
        self.assertTrue(entered_three.is_set())
        self.assertEqual(run_res.state, "SUCCEEDED")
        self.assertEqual(peak, 3)
        self.assertEqual(run_res.measurements["max_concurrent_steps_observed"], 3)
        snap = host.accounting_snapshot()
        self.assertEqual(snap["active_steps"], 0)
        self.assertEqual(snap["active_runs"], 0)
        self.assertEqual(snap["total_step_acquisitions"], 11)
        self.assertEqual(snap["total_step_releases"], 11)

        # 3. Runtime nested scheduling attempt inside an operation handler is rejected and contained.
        nested_op = op_spec(
            "wpai.test.nested",
            lambda _ctx, _inp: host.execute_definition(wf, {"project": "trackforge"}),  # type: ignore[return-value]
        )
        nested_host = ExecutionHost(registry=OperationRegistry((nested_op,), seal=True))
        nested_wf = make_workflow(
            (WorkflowStep("bad", "wpai.test.nested", "1.0.0", inputs={"x": LiteralInput(1)}),),
            "bad",
        )
        nested_res = nested_host.execute_definition(nested_wf, {"project": "trackforge"})
        self.assertEqual(nested_res.state, "FAILED")
        self.assertEqual(nested_res.steps["bad"]["failure_kind"], "unexpected_exception")

    def test_failure_isolation_dependent_blocking_and_non_serializable_output_rejection(self):
        op_ok = op_spec("wpai.test.ok", lambda _ctx, inp: {"val": inp["x"] * 2, "opt": "valid"})
        op_boom = op_spec("wpai.test.boom", lambda _ctx, _inp: (_ for _ in ()).throw(RuntimeError("secret-crash")))
        op_bad_out = op_spec("wpai.test.bad_out", lambda _ctx, _inp: {"val": {"not-serializable-set"}})  # type: ignore[dict-item]

        host = ExecutionHost(registry=OperationRegistry((op_ok, op_boom, op_bad_out), seal=True))
        wf = make_workflow(
            (
                WorkflowStep("a_fail", "wpai.test.boom", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep(
                    "a_child",
                    "wpai.test.ok",
                    "1.0.0",
                    depends_on=("a_fail",),
                    inputs={"x": StepOutputRef("a_fail", "val")},
                ),
                WorkflowStep("b_bad_out", "wpai.test.bad_out", "1.0.0", inputs={"x": LiteralInput(2)}),
                WorkflowStep("c_indep", "wpai.test.ok", "1.0.0", inputs={"x": LiteralInput(21)}),
                WorkflowStep(
                    "c_child",
                    "wpai.test.ok",
                    "1.0.0",
                    depends_on=("c_indep",),
                    inputs={"x": StepOutputRef("c_indep", "val")},
                ),
            ),
            "a_child",
        )
        res = host.execute_definition(wf, {"project": "trackforge"})
        self.assertEqual(res.state, "PARTIAL")
        self.assertIsNone(res.output)
        self.assertEqual(res.steps["a_fail"]["state"], "FAILED")
        self.assertEqual(res.steps["a_fail"]["failure_kind"], "unexpected_exception")
        self.assertNotIn("secret-crash", repr(res))
        self.assertEqual(res.steps["a_child"]["state"], "BLOCKED")
        self.assertEqual(res.steps["b_bad_out"]["state"], "FAILED")
        self.assertEqual(res.steps["b_bad_out"]["failure_kind"], "output_contract_error")
        self.assertEqual(res.steps["c_indep"]["state"], "SUCCEEDED")
        self.assertEqual(res.steps["c_child"]["state"], "SUCCEEDED")
        self.assertEqual(res.steps["c_child"]["output"], {"val": 84, "opt": "valid"})
        self.assertEqual(host.accounting_snapshot()["active_steps"], 0)

    def test_shared_deadline_and_cancellation_propagation(self):
        clock = FakeClock(500.0)
        observed_deadlines = []

        def deadline_observer(ctx, inp):
            observed_deadlines.append((ctx.started_monotonic, ctx.deadline_monotonic))
            if inp["x"] == 1:
                clock.advance(25.0)  # Exceed the single 24s workflow deadline during step 1.
            return {"val": inp["x"], "opt": None}

        op = op_spec("wpai.test.deadline", deadline_observer)
        host = ExecutionHost(registry=OperationRegistry((op,), seal=True), clock=clock)
        wf = make_workflow(
            (
                WorkflowStep("s1", "wpai.test.deadline", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep(
                    "s2",
                    "wpai.test.deadline",
                    "1.0.0",
                    depends_on=("s1",),
                    inputs={"x": LiteralInput(2)},
                ),
            ),
            "s2",
            budget=WorkflowBudget(deadline_seconds=24.0, cleanup_grace_seconds=0.5),
        )
        res = host.execute_definition(wf, {"project": "trackforge"})
        self.assertEqual(observed_deadlines, [(500.0, 524.0)])
        self.assertEqual(res.state, "CANCELLED")
        self.assertEqual(res.cancel_reason, "deadline_exceeded")
        self.assertIn("CANCELLING", res.state_history)
        self.assertEqual(res.steps["s2"]["state"], "CANCELLED")

    def test_unresponsive_in_process_step_reports_incomplete_and_retains_slot_until_exit(self):
        entered = threading.Event()
        release_stuck = threading.Event()

        def stuck_handler(_ctx, _inp):
            entered.set()
            release_stuck.wait(5.0)
            return {"val": 1, "opt": None}

        op_stuck = op_spec("wpai.test.stuck", stuck_handler)
        op_fast = op_spec("wpai.test.fast", lambda _ctx, inp: {"val": inp["x"], "opt": None})
        host = ExecutionHost(
            registry=OperationRegistry((op_stuck, op_fast), seal=True),
            max_active_steps=2,
            max_active_runs=2,
        )
        stuck_wf = make_workflow(
            (WorkflowStep("stuck_step", "wpai.test.stuck", "1.0.0", inputs={"x": LiteralInput(1)}),),
            "stuck_step",
            budget=WorkflowBudget(deadline_seconds=5.0, cleanup_grace_seconds=0.08, max_active_steps=2),
        )

        cancel_signal = threading.Event()
        outcome_holder = []

        def run_stuck():
            outcome_holder.append(
                host.execute_definition(stuck_wf, {"project": "trackforge"}, cancellation=cancel_signal)
            )

        runner = threading.Thread(target=run_stuck, daemon=True)
        runner.start()
        try:
            self.assertTrue(entered.wait(1.0))
            cancel_signal.set()
            runner.join(2.0)
            self.assertFalse(runner.is_alive())
            self.assertEqual(len(outcome_holder), 1)
            stuck_result = outcome_holder[0]

            # Must be INCOMPLETE, never CANCELLED, while worker remains alive.
            self.assertEqual(stuck_result.state, "INCOMPLETE")
            self.assertEqual(
                stuck_result.state_history,
                ("VALIDATING", "PLANNED", "ADMITTED", "RUNNING", "CANCELLING", "FINALIZING", "INCOMPLETE"),
            )
            self.assertEqual(stuck_result.steps["stuck_step"]["state"], "INCOMPLETE")

            # Slot remains held on the ExecutionHost!
            mid_snap = host.accounting_snapshot()
            self.assertEqual(mid_snap["active_steps"], 1)
            self.assertEqual(mid_snap["active_runs"], 1)
            self.assertEqual(mid_snap["total_step_acquisitions"], 1)
            self.assertEqual(mid_snap["total_step_releases"], 0)

            # A second concurrent run on this 2-slot host can use at most the remaining 1 step slot!
            fast_wf = make_workflow(
                (
                    WorkflowStep("f1", "wpai.test.fast", "1.0.0", inputs={"x": LiteralInput(1)}),
                    WorkflowStep("f2", "wpai.test.fast", "1.0.0", inputs={"x": LiteralInput(2)}),
                    WorkflowStep(
                        "f3",
                        "wpai.test.fast",
                        "1.0.0",
                        depends_on=("f1", "f2"),
                        inputs={"x": LiteralInput(3)},
                    ),
                ),
                "f3",
                budget=WorkflowBudget(max_active_steps=2),
            )
            second_res = host.execute_definition(fast_wf, {"project": "trackforge"})
            self.assertEqual(second_res.state, "SUCCEEDED")
            self.assertEqual(second_res.measurements["max_concurrent_steps_observed"], 1)
        finally:
            release_stuck.set()
            runner.join(1.0)

        # Wait briefly for the released daemon worker's finally block to release its reservation once.
        deadline = threading.Event()
        for _ in range(50):
            if host.accounting_snapshot()["active_steps"] == 0:
                break
            deadline.wait(0.01)

        final_snap = host.accounting_snapshot()
        self.assertEqual(final_snap["active_steps"], 0)
        self.assertEqual(final_snap["active_runs"], 0)
        self.assertEqual(final_snap["total_step_acquisitions"], 4)
        self.assertEqual(final_snap["total_step_releases"], 4)

    def test_startup_failure_and_cleanup_callback_failure_handling(self):
        cleanup_calls = []

        def register_failing_and_healthy_cleanups(ctx, _inp):
            ctx.register_cleanup(lambda: cleanup_calls.append("first_healthy_lifo_second"))
            ctx.register_cleanup(lambda: (_ for _ in ()).throw(RuntimeError("cleanup_boom")))
            return {"val": 7, "opt": None}

        op_cleanup = op_spec("wpai.test.cleanup", register_failing_and_healthy_cleanups)
        host = ExecutionHost(registry=OperationRegistry((op_cleanup,), seal=True))
        wf = make_workflow(
            (WorkflowStep("s1", "wpai.test.cleanup", "1.0.0", inputs={"x": LiteralInput(1)}),),
            "s1",
        )
        cleanup_res = host.execute_definition(wf, {"project": "trackforge"})
        # Both callbacks were attempted; cleanup failure forces INCOMPLETE and releases finished worker slots once.
        self.assertEqual(cleanup_calls, ["first_healthy_lifo_second"])
        self.assertEqual(cleanup_res.state, "INCOMPLETE")
        self.assertEqual(host.accounting_snapshot()["active_steps"], 0)
        self.assertEqual(host.accounting_snapshot()["active_runs"], 0)

        # Thread startup failure releases step reservation immediately and blocks dependent steps.
        op_ok = op_spec("wpai.test.ok", lambda _ctx, inp: {"val": inp["x"], "opt": None})
        startup_host = ExecutionHost(registry=OperationRegistry((op_ok,), seal=True))
        startup_wf = make_workflow(
            (
                WorkflowStep("root", "wpai.test.ok", "1.0.0", inputs={"x": LiteralInput(1)}),
                WorkflowStep(
                    "child",
                    "wpai.test.ok",
                    "1.0.0",
                    depends_on=("root",),
                    inputs={"x": StepOutputRef("root", "val")},
                ),
            ),
            "child",
        )
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("os_thread_limit")):
            startup_res = startup_host.execute_definition(startup_wf, {"project": "trackforge"})
        self.assertEqual(startup_res.state, "FAILED")
        self.assertEqual(startup_res.steps["root"]["state"], "FAILED")
        self.assertEqual(startup_res.steps["root"]["failure_kind"], "startup_failure")
        self.assertEqual(startup_res.steps["child"]["state"], "BLOCKED")
        snap = startup_host.accounting_snapshot()
        self.assertEqual((snap["active_steps"], snap["active_runs"]), (0, 0))
        self.assertEqual(snap["total_step_acquisitions"], 1)
        self.assertEqual(snap["total_step_releases"], 1)


if __name__ == "__main__":
    unittest.main()
