#!/bin/bash
# Batch run Hermes skill evaluation (bash 3.2 compatible)
# Usage: bash scripts/skill_eval_batch_compat.sh

set -euo pipefail

BASE=~/.hermes
REPORTS=$BASE/skill_eval_reports
SCRIPT=$BASE/scripts/skill_eval.py
MODEL="anthropic:deepseek-v4-flash"
JUDGE_MODEL="anthropic:deepseek-v4-pro"
COST_CAP=3.00
MAX_COST=10.00

mkdir -p "$REPORTS"

# Skills to evaluate
SKILL_CONFIGS=(
    "trading-day-summary|SupremeFormless/supremeformless-trading-day-summary|SupremeFormless/supremeformless-trading-day-summary/skillopt-benchmark.jsonl"
    "stock_report|SupremeFormless/analysis/stock_report|SupremeFormless/analysis/stock_report/skillopt-benchmark.jsonl"
    "sentiment|SupremeFormless/sentiment|SupremeFormless/sentiment/skillopt-benchmark.jsonl"
    "portfolio|SupremeFormless/portfolio|SupremeFormless/portfolio/skillopt-benchmark.jsonl"
    "systematic-debugging|software-development/systematic-debugging|software-development/systematic-debugging/skillopt-benchmark.jsonl"
    "plan|software-development/plan|software-development/plan/skillopt-benchmark.jsonl"
    "review-gate|software-development/hermes-review-gate|software-development/hermes-review-gate/skillopt-benchmark.jsonl"
    "trade-audit|SupremeFormless/analysis/trade_audit|SupremeFormless/analysis/trade_audit/skillopt-benchmark.jsonl"
    "technical-forecast|SupremeFormless/analysis/technical_forecast|SupremeFormless/analysis/technical_forecast/skillopt-benchmark.jsonl"
)

echo "=== Skill Evaluation Batch Run ==="
echo "Target skills: ${#SKILL_CONFIGS[@]}"
echo "Total cost cap: \$$MAX_COST"
echo ""

total_cost=0
result_line=""

for config in "${SKILL_CONFIGS[@]}"; do
    IFS='|' read -r name skill_dir benchmark_path <<< "$config"
    
    skill_path="$BASE/skills/$skill_dir"
    benchmark="$BASE/skills/$benchmark_path"
    output="$REPORTS/${name}-report.json"

    if [ ! -f "$benchmark" ]; then
        echo "  [SKIP] $name - benchmark not found: $benchmark"
        continue
    fi

    echo "  [$name] Running evaluation..."
    echo "    Skill: $skill_path"
    echo "    Benchmark: $benchmark"
    echo "    Output: $output"

    start=$(date +%s)
    python3 "$SCRIPT" \
        --skill-dir "$skill_path" \
        --benchmark "$benchmark" \
        --model "$MODEL" \
        --judge-model "$JUDGE_MODEL" \
        --max-cost-usd "$COST_CAP" \
        --output "$output" 2>&1 | tee "$REPORTS/${name}.log"
    exit_code=${PIPESTATUS[0]}

    end=$(date +%s)
    duration=$((end - start))

    if [ -f "$output" ]; then
        cost=$(python3 -c "import json; d=json.load(open('$output')); print(d.get('total_cost', 0))" 2>/dev/null || echo "0")
        avg_score=$(python3 -c "import json; d=json.load(open('$output')); print(d.get('average_score', 0))" 2>/dev/null || echo "0")
        tasks=$(python3 -c "import json; d=json.load(open('$output')); print(d.get('tasks_evaluated', 0))" 2>/dev/null || echo "0")
        pass_rate=$(python3 -c "import json; d=json.load(open('$output')); print(d.get('pass_rate', 0))" 2>/dev/null || echo "0")
    else
        cost="N/A"
        avg_score="N/A"
        tasks="N/A"
        pass_rate="N/A"
    fi

    result_line="$result_line
$name|$tasks|$avg_score|$pass_rate|$cost|$duration|$exit_code"
    echo "    -> Cost: \$$cost, Avg: $avg_score, Tasks: $tasks, Pass: ${pass_rate}%, Duration: ${duration}s"

    # Stop if total cost exceeds cap
    if [[ "$cost" != "N/A" ]]; then
        total_cost=$(python3 -c "print($total_cost + $cost)")
        echo "    -> Total spent so far: \$$total_cost"
        cost_check=$(python3 -c "print(1 if $total_cost > $MAX_COST else 0)" 2>/dev/null || echo 0)
        if [ "$cost_check" = "1" ]; then
            echo "  [STOP] Cost cap reached (\$$total_cost > \$$MAX_COST)"
            break
        fi
    fi

    echo ""
done

echo "=== Batch Summary ==="
printf "%-25s %6s %8s %8s %10s %8s %4s\n" "Skill" "Tasks" "AvgScore" "PassRate" "Cost" "Time(s)" "RC"
echo "-------------------------------------------------------------------------------------------"
echo "$result_line" | while IFS= read -r line; do
    if [ -n "$line" ]; then
        IFS='|' read -r name tasks avg pass cost duration rc <<< "$line"
        printf "%-25s %6s %8s %8s %10s %8s %4s\n" "$name" "$tasks" "$avg" "${pass}%" "\$$cost" "$duration" "$rc"
    fi
done
echo "-------------------------------------------------------------------------------------------"
echo "Total cost: \$$total_cost"
echo ""
echo "Reports saved to: $REPORTS/"
