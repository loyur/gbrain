#!/bin/bash
# Batch run Hermes skill evaluation
# Usage: bash scripts/skill_eval_batch_fixed.sh
# Fixed for bash 3.2 (macOS default)

set -e

BASE=~/.hermes
REPORTS=$BASE/skill_eval_reports
SCRIPT=$BASE/scripts/skill_eval.py
MODEL="anthropic:deepseek-v4-pro"
JUDGE_MODEL="anthropic:deepseek-v4-pro"
COST_CAP=3.00
MAX_COST=10.00

mkdir -p "$REPORTS"

# Skills to evaluate - format: name|skill_dir|benchmark_path
SKILL_LIST=(
    "scoring|SupremeFormless/scoring|SupremeFormless/scoring/skillopt-benchmark.jsonl"
    "routing-brain|devops/hermes-routing-brain|devops/hermes-routing-brain/skillopt-benchmark.jsonl"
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
echo "Target skills: ${#SKILL_LIST[@]}"
echo "Total cost cap: \$${MAX_COST}"
echo ""

total_cost=0
results=()

for skill_spec in "${SKILL_LIST[@]}"; do
    IFS='|' read -r name skill_dir benchmark_path <<< "$skill_spec"
    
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

    results+=("${name}|${tasks}|${avg_score}|${pass_rate}|${cost}|${duration}|${exit_code}")
    echo "    -> Cost: \$${cost}, Avg: ${avg_score}, Tasks: ${tasks}, Pass: ${pass_rate}%, Duration: ${duration}s"

    # Stop if total cost exceeds cap
    if [ "$cost" != "N/A" ]; then
        total_cost=$(python3 -c "print($total_cost + $cost)")
        echo "    -> Total spent so far: \$${total_cost}"
        if [ $(echo "$total_cost > $MAX_COST" | bc -l 2>/dev/null || echo 0) -eq 1 ]; then
            echo "  [STOP] Cost cap reached (\$${total_cost} > \$${MAX_COST})"
            break
        fi
    fi

    echo ""
done

echo "=== Batch Summary ==="
printf "%-25s %6s %8s %8s %10s %8s %4s\n" "Skill" "Tasks" "AvgScore" "PassRate" "Cost" "Time(s)" "RC"
echo "-------------------------------------------------------------------------------------------"
for result in "${results[@]}"; do
    IFS='|' read -r name tasks avg pass cost duration rc <<< "$result"
    printf "%-25s %6s %8s %8s %10s %8s %4s\n" "$name" "$tasks" "$avg" "${pass}%" "\$${cost}" "$duration" "$rc"
done
echo "-------------------------------------------------------------------------------------------"
echo "Total cost: \$${total_cost}"
echo ""
echo "Reports saved to: $REPORTS/"
