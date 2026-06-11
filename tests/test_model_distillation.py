import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.model_distillation.deepseek_teacher_baseline import (
    DistillTask,
    collect_teacher_rows,
    collect_local_eval_rows,
    collect_tasks,
    load_completed_teacher_keys,
    load_raw_tasks,
    local_models_for_task,
    parse_teacher_models,
    quantization_profile,
    quantization_profiles,
    resolve_teacher_transport,
    teacher_disable_after_errors,
    strip_opencode_output,
    task_key,
)
from scripts.model_distillation.build_accepted_teacher_dataset import build_accepted_rows
from scripts.model_distillation.build_balanced_31b_dataset import (
    build_balanced_dataset,
    completion_row_to_messages,
    select_core_rows,
)
from scripts.model_distillation.build_31b_preference_dataset_v1 import (
    build_dataset as build_31b_preference_dataset,
)
from scripts.model_distillation.build_27b_main_tool_calling_discipline import (
    TASK as TOOL_CALLING_TASK,
    build_rows as build_tool_calling_rows,
    tool_calling_rows,
)
from scripts.model_distillation.build_27b_zhangjuzheng_wiki_gate_repair import (
    build_rows as build_zhangjuzheng_wiki_repair_rows,
    wiki_gate_repair_rows,
)
from scripts.model_distillation.build_27b_zhangjuzheng_wiki_body_v11 import (
    build_rows as build_zhangjuzheng_wiki_body_v11_rows,
)
from scripts.model_distillation.build_14b_wiki_compile_v3 import template_row
from scripts.model_distillation.build_8b_strict_json_dataset import build_dataset as build_8b_strict_dataset
from scripts.model_distillation.build_8b_strict_json_dataset_v3 import build_dataset as build_8b_strict_dataset_v3
from scripts.model_distillation.build_8b_strict_json_dataset_v8 import keyword_runaway_repair_rows
from scripts.model_distillation.build_8b_strict_json_dataset_v9 import required_key_repair_rows
from scripts.model_distillation.build_8b_strict_json_dataset_v10 import production_canary_rows
from scripts.model_distillation.build_8b_strict_json_dataset_v11 import multicode_repair_rows
from scripts.model_distillation.build_short_31b_dataset import build_dataset as build_short_31b_dataset
from scripts.model_distillation.build_short_31b_dataset_v3 import build_dataset as build_short_31b_dataset_v3
from scripts.model_distillation.eval_8b_crawler_gate import evaluate_output
from scripts.model_distillation.eval_8b_production_preprocess_gate import (
    evaluate_model_output as evaluate_production_preprocess_output,
    run_gate,
    validate_normalized_payload,
)
from scripts.model_distillation.eval_31b_hard_gate import evaluate_gate
from scripts.model_distillation.eval_14b_wiki_body_gate import evaluate_body
from scripts.model_distillation.eval_14b_wiki_gate import evaluate_wiki_output
from scripts.model_distillation.prepare_sft_dataset import build_sft_datasets, normalize_crawler_output, truncate_text
from scripts.model_distillation.session_model_switch import apply_profile, current_main_model, PROFILES
from scripts.model_distillation.train_mlx_lora import build_lora_command, validate_training_inputs
from skills.SupremeFormless.data.crawlers.llm_preprocess import _extract_explicit_a_share_codes, _merge_explicit_source_codes


class ModelDistillationTests(unittest.TestCase):
    def test_session_model_switch_training_profile_uses_deepseek_flash(self):
        config = {
            "models": {
                "providers": {
                    "deepseek": {"models": [{"id": "deepseek-v4-flash"}]},
                    "opencode-go": {"models": [{"id": "deepseek-v4-flash"}]},
                    "ollama": {"models": [{"id": "loyu-gemma4-31b-q5"}]},
                }
            },
            "agents": {
                "list": [
                    {
                        "id": "main",
                        "model": {
                            "primary": "ollama/loyu-gemma4-31b-q5",
                            "fallbacks": ["deepseek/deepseek-v4-flash"],
                        },
                    }
                ]
            },
        }

        result = apply_profile(config, PROFILES["training"])

        self.assertTrue(result["changed"])
        self.assertEqual(
            current_main_model(config),
            {
                "primary": "deepseek/deepseek-v4-flash",
                "fallbacks": ["opencode-go/deepseek-v4-flash"],
            },
        )

    def test_session_model_switch_normal_profile_restores_31b_q5_with_deepseek_fallback(self):
        config = {
            "models": {
                "providers": {
                    "deepseek": {"models": [{"id": "deepseek-v4-flash"}]},
                    "opencode-go": {"models": [{"id": "deepseek-v4-flash"}]},
                    "ollama": {"models": [{"id": "loyu-gemma4-31b-q5"}]},
                }
            },
            "agents": {
                "list": [
                    {
                        "id": "main",
                        "model": {
                            "primary": "deepseek/deepseek-v4-flash",
                            "fallbacks": ["opencode-go/deepseek-v4-flash"],
                        },
                    }
                ]
            },
        }

        result = apply_profile(config, PROFILES["normal"])

        self.assertTrue(result["changed"])
        self.assertEqual(
            current_main_model(config),
            {
                "primary": "ollama/loyu-gemma4-31b-q5",
                "fallbacks": ["deepseek/deepseek-v4-flash"],
            },
        )

    def test_local_model_assignment_matches_distillation_roles(self):
        self.assertEqual(
            local_models_for_task(DistillTask("crawler_preprocess", "i", "x", ["s"])),
            ["loyu-qwen3-8b"],
        )

        for task_name in (
            "main_session_adaptation",
            "main_session_qa",
            "zhangjuzheng_wiki_compile",
            "zhangjuzheng_wiki_health",
        ):
            self.assertEqual(
                local_models_for_task(DistillTask(task_name, "i", "x", ["s"])),
                ["loyu-gemma4-31b-q5"],
            )

    def test_all_excludes_wiki_and_rainevo_training_tasks_by_default(self):
        tasks = collect_tasks(12, "all")

        excluded_tasks = {"wiki_compile"}
        self.assertFalse({task.task for task in tasks} & excluded_tasks)

    def test_wiki_compile_is_not_collected_for_training(self):
        self.assertEqual(collect_tasks(12, "wiki_compile"), [])

    def test_all_collects_main_session_and_zhangjuzheng_tasks_for_27b_distillation(self):
        tasks = collect_tasks(12, "all")
        task_names = {task.task for task in tasks}

        self.assertIn("main_session_adaptation", task_names)
        self.assertTrue(task_names & {"zhangjuzheng_wiki_compile", "zhangjuzheng_wiki_health"})
        self.assertFalse(task_names & {"rainevo_qa", "rainevo_experience", "rainevo_knowledge", "finance_analysis"})

    def test_27b_role_split_collects_no_crawler_or_legacy_eval_tasks(self):
        tasks = collect_tasks(20, "27b_role_split")
        task_names = {task.task for task in tasks}

        self.assertTrue(task_names <= {
            "main_session_adaptation",
            "main_session_qa",
            "zhangjuzheng_wiki_compile",
            "zhangjuzheng_wiki_health",
        })
        self.assertIn("main_session_adaptation", task_names)
        self.assertTrue(task_names & {"zhangjuzheng_wiki_compile", "zhangjuzheng_wiki_health"})

    def test_tool_calling_rows_are_main_session_only_distilled_samples(self):
        rows = tool_calling_rows()

        self.assertGreaterEqual(len(rows), 10)
        self.assertTrue({row["task"] for row in rows} <= {TOOL_CALLING_TASK, "main_session_qa"})
        self.assertTrue(any(row["task"] == TOOL_CALLING_TASK for row in rows))
        self.assertTrue(any(row["task"] == "main_session_qa" for row in rows))
        self.assertTrue(all(row["teacher"] == "manual/tool-calling-rules" for row in rows))
        self.assertFalse(any("# Tool Calling Rules" in row["teacher_output"] for row in rows))

    def test_quantization_profiles_default_to_q5_with_q8_available(self):
        profiles = quantization_profiles()

        self.assertEqual(profiles["q5"]["method"], "Q5_K_M")
        self.assertTrue(profiles["q5"]["default"])
        self.assertEqual(profiles["q8"]["method"], "Q8_0")
        self.assertFalse(profiles["q8"]["default"])
        self.assertEqual(quantization_profile(None)["method"], "Q5_K_M")
        self.assertEqual(quantization_profile("q8")["method"], "Q8_0")

    def test_teacher_models_include_kimi_and_deepseek_by_default(self):
        self.assertEqual(
            parse_teacher_models({}),
            ["kimi/kimi-for-coding", "opencode-go/deepseek-v4-pro"],
        )
        self.assertEqual(
            parse_teacher_models({"DISTILL_TEACHER_MODELS": "kimi/kimi-for-coding, opencode-go/deepseek-v4-pro"}),
            ["kimi/kimi-for-coding", "opencode-go/deepseek-v4-pro"],
        )
        self.assertEqual(
            parse_teacher_models({"DISTILL_TEACHER_MODEL": "opencode-go/deepseek-v4-pro"}),
            ["opencode-go/deepseek-v4-pro"],
        )

    def test_teacher_disable_after_errors_defaults_to_never_disable(self):
        self.assertEqual(teacher_disable_after_errors({}), 0)
        self.assertEqual(teacher_disable_after_errors({"DISTILL_TEACHER_DISABLE_AFTER_ERRORS": "3"}), 3)
        self.assertEqual(teacher_disable_after_errors({"DISTILL_TEACHER_DISABLE_AFTER_ERRORS": "bad"}), 0)

    def test_teacher_row_collection_keeps_retrying_teacher_after_single_failure_by_default(self):
        tasks = [
            DistillTask("main_session_qa", "i", "x", ["s"]),
            DistillTask("finance_analysis", "i", "y", ["s2"]),
        ]
        calls = []
        kimi_calls = 0

        def fake_teacher(current_task, model):
            nonlocal kimi_calls
            calls.append(model)
            if model == "kimi/kimi-for-coding" and kimi_calls == 0:
                kimi_calls += 1
                raise RuntimeError("HTTP 403")
            if model == "kimi/kimi-for-coding":
                kimi_calls += 1
            return "deepseek output"

        rows = collect_teacher_rows(
            tasks,
            ["kimi/kimi-for-coding", "opencode-go/deepseek-v4-pro"],
            fake_teacher,
        )

        self.assertEqual(
            calls,
            [
                "kimi/kimi-for-coding",
                "opencode-go/deepseek-v4-pro",
                "kimi/kimi-for-coding",
                "opencode-go/deepseek-v4-pro",
            ],
        )
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["teacher"], "kimi/kimi-for-coding")
        self.assertEqual(rows[0]["status"], "error")
        self.assertIn("HTTP 403", rows[0]["error"])
        self.assertEqual(rows[1]["teacher"], "opencode-go/deepseek-v4-pro")
        self.assertEqual(rows[1]["status"], "ok")
        self.assertEqual(rows[1]["output"], "deepseek output")
        self.assertEqual(rows[2]["teacher"], "kimi/kimi-for-coding")
        self.assertEqual(rows[2]["status"], "ok")
        self.assertEqual(rows[3]["teacher"], "opencode-go/deepseek-v4-pro")
        self.assertEqual(rows[3]["status"], "ok")

    def test_teacher_row_collection_can_disable_after_configured_failures(self):
        tasks = [
            DistillTask("main_session_qa", "i", "x", ["s"]),
            DistillTask("finance_analysis", "i", "y", ["s2"]),
        ]
        calls = []

        def fake_teacher(current_task, model):
            calls.append(model)
            if model == "kimi/kimi-for-coding":
                raise RuntimeError("HTTP 403")
            return "deepseek output"

        rows = collect_teacher_rows(
            tasks,
            ["kimi/kimi-for-coding", "opencode-go/deepseek-v4-pro"],
            fake_teacher,
            disable_after_errors=1,
        )

        self.assertEqual(calls, ["kimi/kimi-for-coding", "opencode-go/deepseek-v4-pro", "opencode-go/deepseek-v4-pro"])
        self.assertEqual(len(rows), 3)

    def test_completed_teacher_keys_only_resume_successful_rows(self):
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "teacher.jsonl"
            path.write_text(
                "\n".join(
                    [
                        '{"id":"task-1","teacher":"kimi/kimi-for-coding","status":"ok"}',
                        '{"id":"task-2","teacher":"opencode-go/deepseek-v4-pro","status":"error"}',
                        '{"id":"task-3","teacher":"opencode-go/deepseek-v4-pro"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            self.assertEqual(
                load_completed_teacher_keys(path),
                {("task-1", "kimi/kimi-for-coding")},
            )

    def test_load_raw_tasks_reuses_existing_resume_task_set(self):
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "raw.jsonl"
            path.write_text(
                '{"task":"main_session_qa","instruction":"i","input":"x","source_ids":["s1",2]}\n'
                '{"task":"broken","instruction":1,"input":"x","source_ids":[]}\n',
                encoding="utf-8",
            )

            tasks = load_raw_tasks(path)

        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0], DistillTask("main_session_qa", "i", "x", ["s1", "2"]))

    def test_teacher_row_collection_skips_completed_rows_on_resume(self):
        tasks = [
            DistillTask("main_session_qa", "i", "x", ["s"]),
            DistillTask("finance_analysis", "i", "y", ["s2"]),
        ]
        completed = {(task_key(tasks[0]), "kimi/kimi-for-coding")}
        calls = []

        def fake_teacher(current_task, model):
            calls.append((current_task.input, model))
            return "teacher output"

        rows = collect_teacher_rows(
            tasks,
            ["kimi/kimi-for-coding"],
            fake_teacher,
            completed,
        )

        self.assertEqual(calls, [("y", "kimi/kimi-for-coding")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["input"], "y")

    def test_strip_opencode_output_removes_cli_header_and_ansi(self):
        raw = "\x1b[0m\n> build · deepseek-v4-pro\n\x1b[0m\nfinal answer\n"

        self.assertEqual(strip_opencode_output(raw), "final answer")

    def test_teacher_transport_routes_kimi_through_claude_code(self):
        self.assertEqual(
            resolve_teacher_transport("kimi/kimi-for-coding"),
            ("claude-code", "kimi/kimi-for-coding"),
        )
        self.assertEqual(
            resolve_teacher_transport("kimi-coding/kimi-for-coding"),
            ("claude-code", "kimi-coding/kimi-for-coding"),
        )
        self.assertEqual(
            resolve_teacher_transport("opencode-go/deepseek-v4-pro"),
            ("opencode-cli", "opencode-go/deepseek-v4-pro"),
        )

    def test_build_accepted_rows_filters_current_raw_and_keeps_last_ok(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            raw_path = root / "raw.jsonl"
            teacher_path = root / "teacher.jsonl"
            raw_path.write_text(
                "\n".join(
                    [
                        '{"id":"task-1","task":"main_session_qa","instruction":"i1","input":"x1","source_ids":["s1"]}',
                        '{"id":"task-2","task":"finance_analysis","instruction":"i2","input":"x2","source_ids":["s2"]}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            teacher_path.write_text(
                "\n".join(
                    [
                        '{"id":"old-task","teacher":"kimi/kimi-for-coding","status":"ok","output":"old"}',
                        '{"id":"task-1","teacher":"kimi/kimi-for-coding","status":"ok","output":"first"}',
                        '{"id":"task-1","teacher":"kimi/kimi-for-coding","status":"ok","output":"last"}',
                        '{"id":"task-1","teacher":"opencode-go/deepseek-v4-pro","status":"error","output":""}',
                        '{"id":"task-2","teacher":"kimi/kimi-for-coding","status":"ok","output":"kimi-two"}',
                        '{"id":"task-2","teacher":"opencode-go/deepseek-v4-pro","status":"ok","output":"deepseek-two"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            rows, summary = build_accepted_rows(raw_path, teacher_path)

        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["id"], "task-1")
        self.assertEqual(rows[0]["teacher"], "kimi/kimi-for-coding")
        self.assertEqual(rows[0]["teacher_output"], "last")
        self.assertEqual(rows[1]["id"], "task-2")
        self.assertEqual(rows[2]["teacher"], "opencode-go/deepseek-v4-pro")
        self.assertEqual(summary["missing_pairs"], 1)
        self.assertEqual(summary["extra_or_unplanned_rows"], 1)
        self.assertEqual(summary["duplicate_ok_pairs"], 1)

    def test_build_sft_dataset_keeps_main_session_tasks_only_and_pairs_together(self):
        accepted_rows = [
            {
                "id": "task-a",
                "task": "main_session_qa",
                "instruction": "Answer with sources.",
                "input": "Question A",
                "source_ids": ["doc-a"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "Kimi answer",
            },
            {
                "id": "task-a",
                "task": "main_session_qa",
                "instruction": "Answer with sources.",
                "input": "Question A",
                "source_ids": ["doc-a"],
                "teacher": "opencode-go/deepseek-v4-pro",
                "teacher_output": "DeepSeek answer",
            },
            {
                "id": "task-b",
                "task": "crawler_preprocess",
                "instruction": "Return JSON.",
                "input": "News item",
                "source_ids": ["news-b"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": '{"category":"科技"}',
            },
            {
                "id": "task-c",
                "task": "finance_analysis",
                "instruction": "Summarize framework.",
                "input": "Report C",
                "source_ids": ["report-c"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "Finance answer",
            },
            {
                "id": "task-d",
                "task": "zhangjuzheng_wiki_compile",
                "instruction": "Compile Wiki.",
                "input": "Raw D",
                "source_ids": ["wiki-d"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "Wiki answer",
            },
        ]

        train_rows, val_rows, summary = build_sft_datasets(accepted_rows, validation_ratio=0.5)

        all_rows = train_rows + val_rows
        self.assertEqual(summary["input_rows"], 5)
        self.assertEqual(summary["included_rows"], 2)
        self.assertEqual(summary["excluded_rows"], 3)
        self.assertEqual({row["metadata"]["task"] for row in all_rows}, {"main_session_qa"})

        task_a_splits = {
            "train" if row in train_rows else "validation"
            for row in all_rows
            if row["metadata"]["id"] == "task-a"
        }
        self.assertEqual(len(task_a_splits), 1)
        self.assertTrue(all("### Assistant" in row["text"] for row in all_rows))
        self.assertTrue(all(row["text"].strip() for row in all_rows))

    def test_build_sft_dataset_includes_main_tool_calling_for_27b_main_only(self):
        accepted_rows = build_tool_calling_rows(
            [
                {
                    "id": "task-a",
                    "task": "main_session_qa",
                    "instruction": "Answer.",
                    "input": "Question",
                    "source_ids": ["doc-a"],
                    "teacher": "opencode-go/deepseek-v4-pro",
                    "teacher_output": "Answer",
                },
                {
                    "id": "task-b",
                    "task": "zhangjuzheng_wiki_compile",
                    "instruction": "Compile.",
                    "input": "Raw",
                    "source_ids": ["wiki-b"],
                    "teacher": "opencode-go/deepseek-v4-pro",
                    "teacher_output": "Wiki",
                },
            ]
        )

        train_rows, val_rows, summary = build_sft_datasets(
            accepted_rows,
            target="27b-main",
            validation_ratio=0,
        )

        all_rows = train_rows + val_rows
        self.assertIn(TOOL_CALLING_TASK, summary["task_counts"])
        self.assertNotIn("zhangjuzheng_wiki_compile", summary["task_counts"])
        self.assertEqual(summary["task_counts"]["main_session_qa"], 36)
        self.assertTrue(all(row["metadata"]["target"] == "27b-main" for row in all_rows))

    def test_build_27b_zhangjuzheng_dataset_keeps_wiki_tasks_only(self):
        accepted_rows = [
            {
                "id": "task-a",
                "task": "main_session_qa",
                "instruction": "Answer.",
                "input": "Question",
                "source_ids": ["doc-a"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "Answer",
            },
            {
                "id": "task-b",
                "task": "zhangjuzheng_wiki_compile",
                "instruction": "Compile.",
                "input": "Raw",
                "source_ids": ["wiki-b"],
                "teacher": "opencode-go/deepseek-v4-pro",
                "teacher_output": "Compiled body",
            },
            {
                "id": "task-c",
                "task": "zhangjuzheng_wiki_health",
                "instruction": "Check.",
                "input": "Compiled",
                "source_ids": ["wiki-c"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "Health notes",
            },
        ]

        train_rows, val_rows, summary = build_sft_datasets(
            accepted_rows,
            target="27b-zhangjuzheng",
            validation_ratio=0,
        )

        all_rows = train_rows + val_rows
        self.assertEqual(summary["included_rows"], 2)
        self.assertEqual(summary["excluded_rows"], 1)
        self.assertEqual(
            {row["metadata"]["task"] for row in all_rows},
            {"zhangjuzheng_wiki_compile", "zhangjuzheng_wiki_health"},
        )
        self.assertTrue(all(row["metadata"]["target"] == "27b-zhangjuzheng" for row in all_rows))
        self.assertTrue(all("messages" in row for row in all_rows))

    def test_build_8b_sft_dataset_keeps_only_crawler_and_normalizes_json(self):
        accepted_rows = [
            {
                "id": "task-a",
                "task": "main_session_qa",
                "instruction": "Answer.",
                "input": "Question",
                "source_ids": ["doc-a"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "Answer",
            },
            {
                "id": "task-b",
                "task": "crawler_preprocess",
                "instruction": "Return JSON.",
                "input": "News item",
                "source_ids": ["news-b"],
                "teacher": "opencode-go/deepseek-v4-pro",
                "teacher_output": '```json\n{"category":"","summary":"摘要内容","stock_codes":["000001.SZ","000001.SZ"],"keywords":["AI","AI","铜箔"],"relevance":"high","sentiment":"neutral_positive"}\n```',
            },
            {
                "id": "task-c",
                "task": "crawler_preprocess",
                "instruction": "Return JSON.",
                "input": "Broken news",
                "source_ids": ["news-c"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "not json",
            },
        ]

        train_rows, val_rows, summary = build_sft_datasets(accepted_rows, target="8b", validation_ratio=0)

        all_rows = train_rows + val_rows
        self.assertEqual(summary["included_rows"], 1)
        self.assertEqual(summary["excluded_rows"], 1)
        self.assertEqual(summary["skipped_rows"], 1)
        self.assertEqual(summary["output_normalized_rows"], 1)
        self.assertEqual(all_rows[0]["metadata"]["target"], "8b")
        self.assertIn("messages", all_rows[0])
        assistant = all_rows[0]["messages"][-1]["content"]
        payload = __import__("json").loads(assistant)
        self.assertEqual(payload["category"], "其他")
        self.assertEqual(payload["stock_codes"], ["000001.SZ"])
        self.assertEqual(payload["keywords"], ["AI", "铜箔"])
        self.assertEqual(payload["relevance"], 5)

    def test_build_31b_completions_dataset_splits_prompt_and_completion(self):
        accepted_rows = [
            {
                "id": "task-a",
                "task": "main_session_qa",
                "instruction": "Answer with sources.",
                "input": "Question A",
                "source_ids": ["doc-a"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "Grounded answer",
            }
        ]

        train_rows, val_rows, summary = build_sft_datasets(
            accepted_rows,
            dataset_format="completions",
            validation_ratio=0,
        )

        self.assertEqual(val_rows, [])
        self.assertEqual(summary["dataset_format"], "completions")
        row = train_rows[0]
        self.assertIn("Hermes Wolong main-session assistant", row["prompt"])
        self.assertIn("Task: main_session_qa", row["prompt"])
        self.assertNotIn("### Assistant", row["prompt"])
        self.assertNotIn("Grounded answer", row["prompt"])
        self.assertEqual(row["completion"], "Grounded answer")
        self.assertEqual(row["metadata"]["prompt_format"], "plain_system_plus_user")

    def test_completion_row_to_messages_preserves_prompt_boundary(self):
        row = {
            "prompt": (
                "You are a Hermes main-session assistant. Follow the requested task boundary, "
                "preserve evidence, avoid repetitive phrasing, and avoid baking volatile facts into weights."
                "\n\n训练前怎么切模型？"
            ),
            "completion": "先切 training profile，再停止本地 31B。",
            "metadata": {"id": "core-1", "topic": "model_switch"},
        }

        converted = completion_row_to_messages(row)

        self.assertEqual(converted["metadata"]["task"], "core_behavior")
        self.assertEqual(converted["metadata"]["topic"], "model_switch")
        self.assertEqual(converted["metadata"]["converted_from"], "completions")
        self.assertEqual(converted["messages"][1]["content"], "训练前怎么切模型？")
        self.assertEqual(converted["messages"][2]["content"], "先切 training profile，再停止本地 31B。")

    def test_select_core_rows_caps_each_topic_and_holds_out_validation(self):
        rows = []
        for topic in ("model_switch", "promotion_gate"):
            for index in range(5):
                rows.append(
                    {
                        "prompt": "System\n\nPrompt",
                        "completion": f"{topic} answer {index}",
                        "metadata": {"id": f"{topic}-{index}", "topic": topic},
                    }
                )

        train_rows, valid_rows = select_core_rows(rows, train_per_topic=2, valid_per_topic=1)

        self.assertEqual(len(train_rows), 4)
        self.assertEqual(len(valid_rows), 2)
        self.assertEqual(
            {row["metadata"]["id"] for row in valid_rows},
            {"model_switch-0", "promotion_gate-0"},
        )

    def test_build_balanced_dataset_merges_base_messages_and_capped_core(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            base = root / "base"
            core = root / "core"
            base.mkdir()
            core.mkdir()
            base_row = {
                "messages": [
                    {"role": "system", "content": "system"},
                    {"role": "user", "content": "user"},
                    {"role": "assistant", "content": "assistant"},
                ],
                "metadata": {"id": "base-1", "task": "rainevo_qa"},
            }
            (base / "train.jsonl").write_text(__import__("json").dumps(base_row) + "\n", encoding="utf-8")
            (base / "valid.jsonl").write_text("", encoding="utf-8")
            core_rows = [
                {
                    "prompt": "System\n\nPrompt A",
                    "completion": "Answer A",
                    "metadata": {"id": "core-a", "topic": "model_switch"},
                },
                {
                    "prompt": "System\n\nPrompt B",
                    "completion": "Answer B",
                    "metadata": {"id": "core-b", "topic": "model_switch"},
                },
            ]
            (core / "train.jsonl").write_text(
                "\n".join(__import__("json").dumps(row) for row in core_rows) + "\n",
                encoding="utf-8",
            )
            (core / "valid.jsonl").write_text("", encoding="utf-8")

            summary = build_balanced_dataset(
                dataset_root=root,
                base_dataset="base",
                core_dataset="core",
                output_name="out",
                train_per_topic=1,
                valid_per_topic=1,
            )

            self.assertEqual(summary["train_rows"], 2)
            self.assertEqual(summary["validation_rows"], 1)
            self.assertEqual(summary["source_counts"]["base"], 1)
            self.assertEqual(summary["source_counts"]["core"], 2)
            self.assertTrue((root / "out" / "summary.json").exists())

    def test_build_8b_strict_json_dataset_adds_numeric_guardrails(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            source = root / "source"
            source.mkdir()
            base = {
                "messages": [
                    {"role": "system", "content": "old"},
                    {"role": "user", "content": "Task: crawler_preprocess"},
                    {
                        "role": "assistant",
                        "content": '{"category":"科技","summary":"摘要","stock_codes":[],"keywords":["AI"],"relevance":3,"sentiment":"neutral"}',
                    },
                ],
                "metadata": {"id": "base-1", "task": "crawler_preprocess"},
            }
            (source / "train.jsonl").write_text(__import__("json").dumps(base) + "\n", encoding="utf-8")
            (source / "valid.jsonl").write_text("", encoding="utf-8")

            summary = build_8b_strict_dataset(root, "source", "out")

            self.assertEqual(summary["relevance_types"], {"int": 9})
            self.assertEqual(summary["guardrail_train_rows_added"], 6)
            row = __import__("json").loads((root / "out" / "train.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertIn("relevance integer from 1 to 5", row["messages"][0]["content"])

    def test_build_short_31b_dataset_filters_long_rows_and_adds_holdouts(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            source = root / "source"
            source.mkdir()
            short_row = {
                "messages": [
                    {"role": "system", "content": "system"},
                    {"role": "user", "content": "short user"},
                    {"role": "assistant", "content": "short answer"},
                ],
                "metadata": {"id": "short", "task": "core_behavior", "topic": "model_switch"},
            }
            long_row = {
                "messages": [
                    {"role": "system", "content": "system"},
                    {"role": "user", "content": "u" * 2000},
                    {"role": "assistant", "content": "short"},
                ],
                "metadata": {"id": "long", "task": "finance_analysis"},
            }
            (source / "train.jsonl").write_text(
                "\n".join(__import__("json").dumps(row) for row in [short_row, long_row]) + "\n",
                encoding="utf-8",
            )
            (source / "valid.jsonl").write_text("", encoding="utf-8")

            summary = build_short_31b_dataset(
                dataset_root=root,
                source_dataset="source",
                output_name="out",
                max_user_chars=1000,
                max_assistant_chars=1000,
            )

            self.assertEqual(summary["kept_train_rows"], 1)
            self.assertEqual(summary["guardrail_validation_rows_added"], 2)
            valid_text = (root / "out" / "valid.jsonl").read_text(encoding="utf-8")
            self.assertIn("CUDA OOM", valid_text)

    def test_build_8b_strict_json_v3_adds_sentiment_enum_repairs(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            source = root / "source"
            source.mkdir()
            base = {
                "messages": [
                    {"role": "system", "content": "old"},
                    {"role": "user", "content": "Task: crawler_preprocess"},
                    {
                        "role": "assistant",
                        "content": '{"category":"科技","summary":"摘要","stock_codes":[],"keywords":["AI"],"relevance":3,"sentiment":"neutral"}',
                    },
                ],
                "metadata": {"id": "base-1", "task": "crawler_preprocess"},
            }
            (source / "train.jsonl").write_text(__import__("json").dumps(base) + "\n", encoding="utf-8")
            (source / "valid.jsonl").write_text("", encoding="utf-8")

            summary = build_8b_strict_dataset_v3(root, "source", "out")

            self.assertEqual(summary["guardrail_train_rows_added"], 4)
            self.assertEqual(summary["sentiment_counts"]["neutral"], 4)
            text = (root / "out" / "train.jsonl").read_text(encoding="utf-8")
            self.assertIn("Never use Chinese sentiment values", text)

    def test_build_short_31b_v3_adds_anti_hallucination_repairs(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            source = root / "source"
            source.mkdir()
            base = {
                "messages": [
                    {"role": "system", "content": "old"},
                    {"role": "user", "content": "short user"},
                    {"role": "assistant", "content": "short answer"},
                ],
                "metadata": {"id": "base-1", "task": "main_session_qa"},
            }
            (source / "train.jsonl").write_text(__import__("json").dumps(base) + "\n", encoding="utf-8")
            (source / "valid.jsonl").write_text("", encoding="utf-8")

            summary = build_short_31b_dataset_v3(root, "source", "out")

            self.assertEqual(summary["repair_train_rows_added"], 6)
            text = (root / "out" / "train.jsonl").read_text(encoding="utf-8")
            self.assertIn("不要发明训练框架命令", text)
            self.assertIn("Final answer only", text)
            self.assertIn("不能。没有日志片段时，只能说当前没有证据支持该结论。", text)

    def test_normalize_crawler_output_requires_summary_and_strict_json(self):
        self.assertIsNone(normalize_crawler_output("not json"))
        self.assertIsNone(normalize_crawler_output('{"category":"x","summary":""}'))
        normalized = normalize_crawler_output(
            '{"category":"科技","summary":"有效摘要","stock_codes":[],"keywords":[],"relevance":2,"sentiment":"neutral"}'
        )
        self.assertIsNotNone(normalized)

    def test_eval_8b_crawler_gate_accepts_strict_output(self):
        result = evaluate_output(
            '{"category":"科技","summary":"有效摘要","stock_codes":["688981.SH"],"keywords":["半导体"],"relevance":5,"sentiment":"positive"}',
            source_text="公告显示 688981.SH 供应链订单增长。",
        )

        self.assertTrue(result["passed"])

    def test_eval_8b_crawler_gate_rejects_missing_key_and_hallucinated_code(self):
        missing = evaluate_output(
            '{"category":"科技","stock_codes":[],"keywords":["半导体"],"relevance":3,"sentiment":"neutral"}',
            source_text="未出现股票代码。",
        )
        hallucinated = evaluate_output(
            '{"category":"科技","summary":"摘要","stock_codes":["688981.SH"],"keywords":[],"relevance":3,"sentiment":"neutral"}',
            source_text="未出现股票代码。",
        )

        self.assertFalse(missing["passed"])
        self.assertIn("missing keys: summary", missing["failures"])
        self.assertFalse(hallucinated["passed"])
        self.assertIn("stock_codes not explicit in source: 688981.SH", hallucinated["failures"])

    def test_eval_8b_production_preprocess_gate_accepts_current_fixtures(self):
        result = run_gate()

        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["passed"], result["total"])

    def test_eval_8b_production_preprocess_output_normalizes_suffix_codes(self):
        result = evaluate_production_preprocess_output(
            '{"category":"科技","summary":"有效摘要","stock_codes":["688981.SH"],"keywords":["半导体","芯片"],"relevance":"高相关","sentiment":"偏多"}'
        )

        self.assertTrue(result["passed"])
        self.assertEqual(result["normalized"]["stock_codes"], ["688981"])
        self.assertEqual(result["normalized"]["relevance"], 4)
        self.assertEqual(result["normalized"]["sentiment"], "neutral_positive")

    def test_8b_v10_canary_rows_use_pure_digit_codes_and_complete_three_code_case(self):
        train_rows, valid_rows = production_canary_rows()
        rows = train_rows + valid_rows
        outputs = {
            row["metadata"]["id"]: json.loads(row["messages"][-1]["content"])
            for row in rows
        }

        self.assertEqual(
            outputs["8b_v10_train_canary_three_codes_complete"]["stock_codes"],
            ["600031", "000425", "603338"],
        )
        for output in outputs.values():
            self.assertLessEqual(len(output["keywords"]), 6)
            for code in output["stock_codes"]:
                self.assertRegex(code, r"^\d{6}$")

    def test_8b_v11_multicode_rows_preserve_middle_code(self):
        train_rows, valid_rows = multicode_repair_rows()
        rows = train_rows + valid_rows
        outputs = {
            row["metadata"]["id"]: json.loads(row["messages"][-1]["content"])
            for row in rows
        }

        self.assertEqual(
            outputs["8b_v11_train_three_codes_middle_code"]["stock_codes"],
            ["600031", "000425", "603338"],
        )
        self.assertEqual(
            outputs["8b_v11_train_four_codes_all"]["stock_codes"],
            ["600309", "002648", "000830", "603260"],
        )

    def test_production_preprocess_merges_explicit_a_share_codes_without_false_positive_digits(self):
        self.assertEqual(
            _extract_explicit_a_share_codes("600031.SH、000425.SZ、603338.SH，活动编号 123456"),
            ["600031", "000425", "603338"],
        )
        merged = _merge_explicit_source_codes(
            {"stock_codes": ["600031", "603338"]},
            "工程机械出口改善",
            "600031.SH、000425.SZ、603338.SH 均被提到。",
        )

        self.assertEqual(merged["stock_codes"], ["600031", "000425", "603338"])

    def test_eval_8b_production_preprocess_gate_rejects_bad_normalized_payload(self):
        failures = validate_normalized_payload(
            {
                "category": "科技",
                "summary": "摘要",
                "stock_codes": ["688981.SH", "688981.SH"],
                "keywords": ["半导体"] * 7,
                "relevance": 6,
                "relevance_score": 66,
                "sentiment": "中性",
            }
        )

        self.assertIn("stock_codes must be deduplicated", failures)
        self.assertIn("stock_codes must be pure 6-digit strings: 688981.SH,688981.SH", failures)
        self.assertIn("keywords must contain at most 6 items", failures)
        self.assertIn("relevance must be integer from 1 to 5", failures)
        self.assertIn("relevance_score must be one of 20/40/60/80/100", failures)
        self.assertIn("sentiment must use production sentiment enum", failures)

    def test_truncate_text_reports_whether_value_was_truncated(self):
        self.assertEqual(truncate_text("abc", 0), ("abc", False))
        text, truncated = truncate_text("abcdef", 3)
        self.assertTrue(truncated)
        self.assertTrue(text.startswith("abc"))
        self.assertIn("TRUNCATED_FOR_TRAINING", text)

    def test_build_sft_dataset_can_skip_long_outputs(self):
        rows = [
            {
                "id": "task-a",
                "task": "main_session_qa",
                "instruction": "Answer.",
                "input": "Question",
                "source_ids": ["doc-a"],
                "teacher": "kimi/kimi-for-coding",
                "teacher_output": "abcdef",
            }
        ]

        train_rows, val_rows, summary = build_sft_datasets(
            rows,
            validation_ratio=0,
            max_output_chars=3,
            long_output_policy="skip",
        )

        self.assertEqual(train_rows, [])
        self.assertEqual(val_rows, [])
        self.assertEqual(summary["skipped_rows"], 1)

    def test_train_mlx_lora_command_uses_external_dataset_and_adapter_paths(self):
        command = build_lora_command(
            executable="mlx_lm.lora",
            model_path=Path("/models/gemma-4-31B-safetensors"),
            data_dir=Path("/work/datasets/sft/run-1"),
            adapter_path=Path("/work/adapters/run-1"),
            iters=20,
            batch_size=1,
            learning_rate="1e-5",
            max_seq_length=4096,
            mask_prompt=True,
            grad_checkpoint=True,
            resume_adapter_file=Path("/work/adapters/base/adapters.safetensors"),
            save_every=25,
            steps_per_report=5,
        )

        self.assertEqual(command[0], "mlx_lm.lora")
        self.assertIn("--model", command)
        self.assertIn("/models/gemma-4-31B-safetensors", command)
        self.assertIn("--data", command)
        self.assertIn("/work/datasets/sft/run-1", command)
        self.assertIn("--adapter-path", command)
        self.assertIn("/work/adapters/run-1", command)
        self.assertIn("--iters", command)
        self.assertIn("20", command)
        self.assertIn("--mask-prompt", command)
        self.assertIn("--grad-checkpoint", command)
        self.assertIn("--resume-adapter-file", command)
        self.assertIn("/work/adapters/base/adapters.safetensors", command)
        self.assertIn("--save-every", command)
        self.assertIn("--steps-per-report", command)

    def test_validate_training_inputs_requires_base_and_dataset_files(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            model = root / "model"
            data = root / "data"
            model.mkdir()
            data.mkdir()
            (model / "config.json").write_text("{}", encoding="utf-8")
            (model / "model.safetensors.index.json").write_text("{}", encoding="utf-8")
            (data / "train.jsonl").write_text("{}\n", encoding="utf-8")
            (data / "valid.jsonl").write_text("{}\n", encoding="utf-8")

            validate_training_inputs(model, data)

            (data / "valid.jsonl").unlink()
            with self.assertRaises(FileNotFoundError):
                validate_training_inputs(model, data)

    def test_local_eval_rows_can_be_limited_for_smoke_gates(self):
        tasks = [
            DistillTask("crawler_preprocess", "i", "x", ["s1"]),
            DistillTask("main_session_qa", "i", "y", ["s2"]),
            DistillTask("finance_analysis", "i", "z", ["s3"]),
        ]
        calls = []

        def fake_eval(model, task):
            calls.append((model, task.input))
            return f"{model}:{task.input}"

        rows = collect_local_eval_rows(tasks, eval_caller=fake_eval, limit=2)

        self.assertEqual(len(rows), 2)
        self.assertEqual(calls, [("loyu-qwen3-8b", "x"), ("loyu-gemma4-31b-q5", "y")])
        self.assertEqual(rows[0]["loyu-qwen3-8b"], "loyu-qwen3-8b:x")
        self.assertEqual(rows[1]["loyu-gemma4-31b-q5"], "loyu-gemma4-31b-q5:y")

    def test_build_31b_preference_dataset_uses_trl_prompt_chosen_rejected_shape(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            report = root / "hard_gate.json"
            report.write_text(
                """
{
  "rows": [
    {
      "id": "model_switch",
      "passed": false,
      "output": "claw status\\nclaw switch main"
    },
    {
      "id": "unknown_evidence",
      "passed": false,
      "output": "根据当前证据，这次训练没有出现 CUDA OOM。\\n\\n用户问题：这轮训练有没有 CUDA OOM？"
    }
  ]
}
""".strip()
                + "\n",
                encoding="utf-8",
            )

            summary = build_31b_preference_dataset(
                root,
                "pref",
                report_paths=[report],
                validation_stride=5,
                max_rejected_chars=200,
            )

            self.assertGreaterEqual(summary["total_rows"], 100)
            self.assertEqual(summary["dataset_format"], "trl_conversational_preference")
            train_file = root / "pref" / "train.jsonl"
            valid_file = root / "pref" / "valid.jsonl"
            self.assertTrue(train_file.exists())
            self.assertTrue(valid_file.exists())
            first = json.loads(train_file.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(set(first), {"chosen", "metadata", "prompt", "rejected"})
            self.assertEqual(first["prompt"][0]["role"], "user")
            self.assertEqual(first["chosen"][0]["role"], "assistant")
            self.assertEqual(first["rejected"][0]["role"], "assistant")
            self.assertNotIn("claw switch", first["chosen"][0]["content"])
            self.assertIn("preference_group", first["metadata"])

    def test_31b_hard_gate_flags_repeated_answer_loop(self):
        failures = evaluate_gate(
            "model_switch",
            "训练模型时主会话应该怎么切？",
            "训练前切到训练模式。训练前切到训练模式。训练前切到训练模式。",
            None,
        )

        self.assertIn("repeated answer loop", failures)

    def test_8b_v8_keyword_repair_rows_are_deduplicated_and_capped(self):
        train_rows, valid_rows = keyword_runaway_repair_rows()

        for row in train_rows + valid_rows:
            payload = json.loads(row["messages"][-1]["content"])
            self.assertLessEqual(len(payload["keywords"]), 6)
            self.assertEqual(len(payload["keywords"]), len(set(payload["keywords"])))

    def test_8b_v9_repair_rows_preserve_summary_and_required_keys(self):
        train_rows, valid_rows = required_key_repair_rows()

        required = {"category", "summary", "stock_codes", "keywords", "relevance", "sentiment"}
        for row in train_rows + valid_rows:
            payload = json.loads(row["messages"][-1]["content"])
            self.assertEqual(set(payload), required)
            self.assertTrue(payload["summary"].strip())
            self.assertLessEqual(len(payload["keywords"]), 6)

    def test_14b_wiki_gate_accepts_canonical_stock_template(self):
        case = {
            "id": "stock_single_source",
            "stock_code": "300750.SZ",
            "stock_name": "宁德时代",
            "raw_files": ["memory/wiki/raw/finance/news_id:test-001.md"],
            "prompt": "必须保留来源锚点。",
        }
        output = """
---
type: compiled
domain: finance
category: 个股分析
page_kind: canonical_stock
title: 宁德时代-电池出货
stock_code: 300750.SZ
stock_name: 宁德时代
sources: [memory/wiki/raw/finance/news_id:test-001.md]
provenance: {raw_files: [memory/wiki/raw/finance/news_id:test-001.md], source_count: 1}
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 宁德时代-电池出货

## 来源锚点

- [S1] memory/wiki/raw/finance/news_id:test-001.md

## 当前有效结论

- 结论仅基于 [S1]。

## 时间线

- [S1] 原始材料记录了电池出货信息。

## 冲突与待核实

- 暂无自动识别冲突。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->
""".strip()

        self.assertEqual(evaluate_wiki_output(case, output), [])

    def test_14b_wiki_gate_rejects_plain_auto_generated_and_missing_fields(self):
        case = {
            "id": "stock_single_source",
            "stock_code": "300750.SZ",
            "stock_name": "宁德时代",
            "raw_files": ["memory/wiki/raw/finance/news_id:test-001.md"],
            "prompt": "必须保留来源锚点。",
        }
        output = """
---
page_kind: wiki
title: 宁德时代-电池出货
sources: []
---
AUTO-GENERATED
## 来源锚点
- [S1] memory/wiki/raw/finance/news_id:test-001.md
""".strip()

        failures = evaluate_wiki_output(case, output)

        self.assertIn("missing AUTO-GENERATED START marker", failures)
        self.assertIn("missing frontmatter field: type", failures)
        self.assertIn("stock case must use page_kind=canonical_stock", failures)

    def test_14b_v3_template_row_teaches_exact_marker_contract(self):
        case = {
            "id": "stock_single_source",
            "title": "宁德时代-电池出货",
            "stock_code": "300750.SZ",
            "stock_name": "宁德时代",
            "raw_files": ["memory/wiki/raw/finance/news_id:test-001.md"],
            "prompt": "必须保留来源锚点。",
        }

        row = template_row(case, dataset_name="unit_test_14b_v3")
        answer = row["messages"][-1]["content"]

        self.assertIn("<!-- AUTO-GENERATED:WIKI-MANAGER START -->", answer)
        self.assertIn("<!-- AUTO-GENERATED:WIKI-MANAGER END -->", answer)
        self.assertIn('page_kind: "canonical_stock"', answer)
        self.assertIn("stock_code: \"300750.SZ\"", answer)
        self.assertEqual(evaluate_wiki_output(case, answer), [])

    def test_27b_zhangjuzheng_wiki_repair_rows_teach_gate_contracts(self):
        rows = wiki_gate_repair_rows()

        self.assertGreaterEqual(len(rows), 5)
        self.assertEqual({row["task"] for row in rows}, {"zhangjuzheng_wiki_compile"})
        self.assertTrue(all(row["prompt_style"] == "raw_user" for row in rows))
        full_rows = [row for row in rows if "AUTO-GENERATED" in row["teacher_output"]]
        body_rows = [row for row in rows if "AUTO-GENERATED" not in row["teacher_output"]]
        self.assertGreaterEqual(len(full_rows), 3)
        self.assertGreaterEqual(len(body_rows), 2)

        for row in body_rows:
            answer = row["teacher_output"]
            self.assertTrue(answer.startswith("# "))
            self.assertNotIn("---", answer)
            self.assertIn("## 来源锚点", answer)
            self.assertIn("## 当前有效结论", answer)
            self.assertIn("## 时间线", answer)
            self.assertIn("## 冲突与待核实", answer)

        case = {
            "id": "stock_single_source",
            "stock_code": "300750.SZ",
            "stock_name": "宁德时代",
            "raw_files": ["memory/wiki/raw/finance/news_id:test-001.md"],
            "prompt": "必须保留来源锚点。",
        }
        self.assertEqual(evaluate_wiki_output(case, full_rows[0]["teacher_output"]), [])

    def test_27b_zhangjuzheng_wiki_repair_rows_merge_only_wiki_tasks(self):
        rows = build_zhangjuzheng_wiki_repair_rows(
            [
                {
                    "id": "main-task",
                    "task": "main_session_qa",
                    "instruction": "Answer",
                    "input": "Question",
                    "source_ids": ["doc"],
                    "teacher": "teacher",
                    "teacher_output": "Answer",
                },
                {
                    "id": "wiki-task",
                    "task": "zhangjuzheng_wiki_health",
                    "instruction": "Check",
                    "input": "Wiki",
                    "source_ids": ["wiki"],
                    "teacher": "teacher",
                    "teacher_output": "Health",
                },
            ]
        )

        self.assertNotIn("main_session_qa", {row["task"] for row in rows})
        self.assertIn("zhangjuzheng_wiki_health", {row["task"] for row in rows})
        self.assertIn("zhangjuzheng_wiki_compile", {row["task"] for row in rows})

    def test_27b_zhangjuzheng_wiki_body_v11_rows_are_short_body_only(self):
        rows = build_zhangjuzheng_wiki_body_v11_rows()

        self.assertEqual(len(rows), 12)
        self.assertEqual({row["task"] for row in rows}, {"zhangjuzheng_wiki_compile"})
        self.assertTrue(all(row["prompt_style"] == "raw_user" for row in rows))
        self.assertTrue(all(row["teacher"] == "manual/wiki-body-v11-antirepeat" for row in rows))

        for row in rows:
            answer = row["teacher_output"]
            self.assertTrue(answer.startswith("# "))
            self.assertNotIn("---", answer)
            self.assertNotIn("AUTO-GENERATED", answer)
            self.assertNotIn("```", answer)
            self.assertLess(len(answer), 1400)
            self.assertEqual(evaluate_body(answer, ["memory/wiki/raw/test.md"]), [])
            lines = [line.strip() for line in answer.splitlines() if line.strip().startswith("- ")]
            self.assertEqual(len(lines), len(set(lines)))


if __name__ == "__main__":
    unittest.main()
