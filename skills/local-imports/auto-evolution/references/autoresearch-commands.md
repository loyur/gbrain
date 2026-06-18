# Autoresearch Commands (Full List)

> Reference file extracted from `SKILL.md` §Autoresearch Commands.
> This file holds the exact command surface; SKILL.md holds a short
> pointer.

## Scaffold-only

Create a scaffold only:

```
python3 scripts/autoresearch_hermes.py init-run --task <slug>
```

## Wiki compile plan eval

```
python3 scripts/autoresearch_hermes.py eval-wiki-compile --domain finance --limit 20 --task wiki-compile-plan
```

## Wiki compile bounded sweep

```
python3 scripts/autoresearch_hermes.py run-wiki-compile-sweep --domain finance --task wiki-compile-plan
```

## Crawler preprocessing

Eval scaffold:

```
python3 scripts/autoresearch_crawler_eval.py init-run --task <slug>
```

Single eval or sweep:

```
python3 scripts/autoresearch_crawler_eval.py eval-single ...
python3 scripts/autoresearch_crawler_eval.py sweep ...
```

## Conventions

- Use command help for parameter details.
- Keep evals bounded, repeatable, and dry-run unless the daily brief
  explicitly authorizes a small source patch.
- `eval-wiki-compile`, crawler `eval-single`, and crawler `sweep` reuse or
  append to an existing task run unless `--new-run` is set, so record the
  intended run directory before comparing metrics.

## Preflight help checks

- `python3 scripts/autoresearch_hermes.py --help`
- `python3 scripts/autoresearch_crawler_eval.py --help`

## When to use which

- `init-run` is for starting a new task run directory; do not use it for
  appending metrics to an older run.
- `eval-wiki-compile` is for the wiki compile planning surface (finance
  domain by default; configurable).
- `run-wiki-compile-sweep` runs the bounded sweep; it requires the task
  scaffold to exist.
- The crawler `eval-single` is for one preprocessed event;
  `sweep` iterates the configured batch.
