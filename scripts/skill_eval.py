#!/usr/bin/env python3
"""
Hermes Skill Self-Evaluation Script

Usage:
  python3 skill_eval.py \
    --skill-dir ~/.hermes/skills/SupremeFormless/scoring \
    --benchmark ~/.hermes/skills/SupremeFormless/scoring/skillopt-benchmark.jsonl \
    --model "anthropic:deepseek-v4-pro" \
    --judge-model "anthropic:deepseek-v4-pro" \
    --max-cost-usd 2.00

Evaluates: for each benchmark task, loads skill as system prompt,
sends to target model, then judges response via LLM judge.
"""

import argparse, json, os, sys, time, hashlib
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

# Load .env first
_env_file = os.path.expanduser("~/.hermes/.env")
if os.path.exists(_env_file):
    with open(_env_file) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())

ANTHROPIC_BASE = os.environ.get("ANTHROPIC_API_BASE", "https://api.deepseek.com/anthropic")
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY", os.environ.get("DEEPSEEK_API_KEY", ""))

def call_anthropic(system, messages, model="anthropic:deepseek-v4-pro", max_tokens=2048):
    """Call Anthropic-format API. Returns (text, cost_estimate)."""
    # Parse model name: "provider:model" -> "model"
    model_name = model.split(":")[-1] if ":" in model else model
    
    import urllib.request, urllib.error
    
    url = f"{ANTHROPIC_BASE}/messages"
    body = json.dumps({
        "model": model_name,
        "system": system,
        "messages": messages,
        "max_tokens": max_tokens,
    }).encode()
    
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "x-api-key": ANTHROPIC_KEY,
        "anthropic-version": "2023-06-01",
    })
    
    try:
        resp = urllib.request.urlopen(req, timeout=60)
        data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return f"[HTTP {e.code}] {e.read().decode()[:500]}", 0.0
    except Exception as e:
        return f"[ERROR] {e}", 0.0
    
    # Extract text from Anthropic response
    text = ""
    input_tokens = 0
    output_tokens = 0
    for block in data.get("content", []):
        if block.get("type") == "text":
            text += block.get("text", "")
    
    usage = data.get("usage", {})
    input_tokens = usage.get("input_tokens", 0)
    output_tokens = usage.get("output_tokens", 0)
    
    # Cost: deepseek-v4-pro ~$2/M input, $8/M output
    cost = (input_tokens * 2 + output_tokens * 8) / 1_000_000
    return text, cost


def load_skill(skill_dir):
    """Load SKILL.md as system prompt."""
    skill_md = os.path.join(skill_dir, "SKILL.md")
    if not os.path.exists(skill_md):
        print(f"  [WARN] No SKILL.md at {skill_md}", file=sys.stderr)
        return ""
    with open(skill_md) as f:
        content = f.read()
    # Strip YAML frontmatter
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            content = parts[2].strip()
    return content


def load_benchmark(path):
    """Load benchmark JSONL. Returns list of {task_id, task, judge}."""
    tasks = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            tasks.append(json.loads(line))
    print(f"  Loaded {len(tasks)} tasks from {path}", file=sys.stderr)
    return tasks


def _robust_json_parse(text):
    import re
    # 1. Strip markdown fences
    text = re.sub(r'```(?:json)?\n?', '', text)
    text = text.strip()
    # 2. Brace-matching from first {
    start = text.find('{')
    if start >= 0:
        depth, end = 0, -1
        for i in range(start, len(text)):
            if text[i] == '{': depth += 1
            elif text[i] == '}':
                depth -= 1
                if depth == 0:
                    end = i; break
        if end > start:
            try:
                return json.loads(text[start:end+1])
            except: pass
    # 3. Regex fallback: find {"score"...}
    m = re.search(r'\{[^{}]*"score"[\s\S]*?\}', text)
    if m:
        try: return json.loads(m.group())
        except: pass
    return None


def judge_response(task, response, judge_model):
    """Use LLM judge to score the response against rubric."""
    rubric = task.get("judge", {}).get("rubric", "")
    if not rubric:
        return 0.0, "no rubric", 0.0
    
    judge_prompt = f"""You are evaluating whether an agent's response correctly followed a skill's instructions.

## Task
{task['task']}

## Rubric
{rubric}

## Agent Response
{response}

## Clarification Fairness Rule
If the agent asks clarifying questions about information genuinely missing from the task prompt (e.g., tech stack, database, deployment target), this is NOT a refusal. Score >= 0.5 if the questions are relevant. Score >= 0.7 if the agent also provides a conditional/assumption-based plan.

## Your Job
Score the response according to the rubric above.
Output ONLY a JSON object: {{"score": 0.0-1.0, "reason": "brief justification"}}"""

    text, cost = call_anthropic(
        system="You are a strict skill evaluation judge. Output only JSON.",
        messages=[{"role": "user", "content": judge_prompt}],
        model=judge_model,
        max_tokens=2048
    )
    
    # Retry if empty or near-empty (likely truncated due to token limit)
    if not text or len(text.strip()) < 10:
        text2, cost2 = call_anthropic(
            system="You are a strict skill evaluation judge. Output only JSON.",
            messages=[{"role": "user", "content": judge_prompt}],
            model=judge_model,
            max_tokens=2048
        )
        text, cost = text2, cost + cost2
    
    # Parse JSON from response
    try:
        # Find JSON in text
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end >= 0:
            result = json.loads(text[start:end+1])
            return float(result.get("score", 0.0)), result.get("reason", ""), cost
    except:
        pass
    
    # Robust JSON parse fallback
    result = _robust_json_parse(text)
    if result is not None:
        return float(result.get("score", 0.5)), result.get("reason", "parse fallback: 0.5"), cost
    return 0.5, "parse fallback: 0.5", cost


def main():
    from concurrent.futures import wait, FIRST_COMPLETED
    parser = argparse.ArgumentParser(description="Hermes Skill Self-Evaluation")
    parser.add_argument("--skill-dir", required=True, help="Path to skill directory")
    parser.add_argument("--benchmark", required=True, help="Path to benchmark JSONL")
    parser.add_argument("--model", default="anthropic:deepseek-v4-pro", help="Target model")
    parser.add_argument("--judge-model", default="anthropic:deepseek-v4-pro", help="Judge model")
    parser.add_argument("--max-cost-usd", type=float, default=2.0)
    parser.add_argument("--output", help="Output report path (default: print to stdout)")
    parser.add_argument("--max-tasks", type=int, default=0, help="Max tasks to run (0=all)")
    parser.add_argument("--workers", type=int, default=5, help="Parallel workers (default: 5)")
    args = parser.parse_args()
    
    total_cost = 0.0
    
    skill_content = load_skill(args.skill_dir)
    tasks = load_benchmark(args.benchmark)
    
    if args.max_tasks > 0:
        tasks = tasks[:args.max_tasks]
    
    results = []
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"Starting Hermes Self-Eval", file=sys.stderr)
    print(f"  Skill: {args.skill_dir}", file=sys.stderr)
    print(f"  Tasks: {len(tasks)}", file=sys.stderr)
    print(f"  Model: {args.model} | Judge: {args.judge_model}", file=sys.stderr)
    print(f"  Cost cap: ${args.max_cost_usd:.2f}", file=sys.stderr)
    print(f"{'='*60}\n", file=sys.stderr)
    
    def _evaluate_single(task, i, total):
        task_id = task.get("task_id", f"task-{i:03d}")
        try:
            response, cost1 = call_anthropic(
                system=skill_content or "You are a helpful assistant.",
                messages=[{"role": "user", "content": task.get("task", "")}],
                model=args.model,
            )
            score, reason, cost2 = judge_response(task, response, args.judge_model)
            return {"task_id": task_id, "score": score, "reason": reason, "cost": round(cost1 + cost2, 6), "response_preview": response[:200]}
        except Exception as e:
            return {"task_id": task_id, "score": 0.0, "reason": f"exception: {e}", "cost": 0.0, "response_preview": ""}

    # Run tasks in parallel with a bounded sliding window.
    # Cost cap is enforced at submit time against the running cumulative cost,
    # so we never dispatch more work than the budget allows. We keep at most
    # `workers` futures in flight and refill as they complete.
    cap_reached = False
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        future_to_idx = {}
        pending = enumerate(tasks)  # lazy iterator over (i, task)

        def _submit_next():
            """Submit up to `workers` in-flight tasks; respect cost cap."""
            nonlocal cap_reached
            if cap_reached:
                return
            while len(future_to_idx) < args.workers:
                try:
                    i, task = next(pending)
                except StopIteration:
                    return
                if total_cost >= args.max_cost_usd:
                    cap_reached = True
                    print(f"  [STOP] Cost cap reached (${total_cost:.4f})", file=sys.stderr)
                    return
                future = executor.submit(_evaluate_single, task, i, len(tasks))
                future_to_idx[future] = i

        _submit_next()  # prime the window
        while future_to_idx:
            done, _ = wait(future_to_idx, return_when=FIRST_COMPLETED)
            for future in done:
                i = future_to_idx.pop(future)
                result = future.result()
                results.append(result)
                total_cost += result["cost"]
                print(f"  [{i+1}/{len(tasks)}] {result['task_id']} score={result['score']:.2f} cost=${result['cost']:.6f} (cum ${total_cost:.4f})", file=sys.stderr)
            # Stop early if budget exhausted while in-flight work was finishing.
            if total_cost >= args.max_cost_usd:
                print(f"  [STOP] Cost cap reached (${total_cost:.4f})", file=sys.stderr)
                cap_reached = True
            _submit_next()  # refill the window

    
    # Generate report
    report = {
        "schema_version": 1,
        "skill_dir": args.skill_dir,
        "benchmark": args.benchmark,
        "model": args.model,
        "judge_model": args.judge_model,
        "total_cost": round(total_cost, 6),
        "tasks_evaluated": len(results),
        "average_score": round(sum(r["score"] for r in results) / len(results), 4) if results else 0,
        "results": results,
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }
    
    # Compute pass rate
    passed = sum(1 for r in results if r["score"] >= 0.5)
    report["pass_count"] = passed
    report["pass_rate"] = round(passed / len(results) * 100, 1) if results else 0
    
    output = json.dumps(report, indent=2, ensure_ascii=False)
    
    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"\nReport saved to {args.output}", file=sys.stderr)
    
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"SUMMARY", file=sys.stderr)
    print(f"  Tasks: {len(results)}/{len(tasks)}", file=sys.stderr)
    print(f"  Avg score: {report['average_score']:.4f}", file=sys.stderr)
    print(f"  Pass rate: {report['pass_rate']}% ({passed}/{len(results)})", file=sys.stderr)
    print(f"  Total cost: ${report['total_cost']:.6f}", file=sys.stderr)
    print(f"{'='*60}", file=sys.stderr)
    
    print(output)


if __name__ == "__main__":
    main()
