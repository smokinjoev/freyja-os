# Calculator Verification — 2026-12-08

Target: deployed file at Atlas (100.119.235.114) `/home/joe/cloyd-services/dashboard/calculator.py`
Fetched to: `atlas-dashboard/calculator.py` (108 lines). No changes made on Atlas.

## 1. Fetch

```
$ mkdir -p atlas-dashboard && ssh -o BatchMode=yes -o ConnectTimeout=10 joe@100.119.235.114 'cat /home/joe/cloyd-services/dashboard/calculator.py' > atlas-dashboard/calculator.py && wc -l atlas-dashboard/calculator.py
108 atlas-dashboard/calculator.py
```

## 2. Code review

- **Safe evaluator, no raw eval.** Uses `ast.parse(expr, mode="eval")` and a recursive
  `evaluate()` that whitelists node types: numeric `ast.Constant`, 7 binary ops
  (`+ - * / // % **`), unary `+/-`, known constants (`pi e tau inf`), and whitelisted
  functions. Unknown names/calls/operators raise `ValueError`. No `eval`, `exec`, `getattr`,
  `__builtins__` access — arbitrary code execution is not reachable (confirmed empirically
  below with `__import__('os')`).
- **Abuse guards:** exponent capped at 10000; bool literals rejected; errors caught
  (ZeroDivisionError, SyntaxError, OverflowError, MemoryError, RecursionError, …) in both
  one-shot and REPL modes.
- **CLI usage** (per docstring; there is no `--help` flag):
  one-shot `python3 calculator.py "2 + 3 * 4"`; no args starts an interactive REPL
  (`quit`/`exit`/`q` or Ctrl-D to exit).

## 3. Local exercise (python3, local copy of the deployed file)

Required test expressions (one-shot CLI mode):

```
$ python3 calculator.py "2+3*4"      -> 14
$ python3 calculator.py "7/2"        -> 3.5
$ python3 calculator.py "2**10"      -> 1024
$ python3 calculator.py "(2+3)*4"    -> 20
$ python3 calculator.py "10%3"       -> 1
```

All 5 correct (precedence, float division, power, parentheses, modulo).

REPL / floor division / functions:

```
$ python3 calculator.py   (stdin: 10//3, sqrt(16), quit)
Simple calculator - try: 2+3*4   sqrt(16)   2**10   pi   sin(pi/2)
Functions: sqrt abs round min max floor ceil sin cos tan log log10 exp factorial
Constants: pi e tau inf - type 'quit' (or Ctrl-D) to exit
calc> 3
calc> 4.0
```

Safety / error handling:

```
$ python3 calculator.py "1/0"                    -> error: division by zero            (exit 1)
$ python3 calculator.py "__import__('os')"       -> error: unsupported function call   (exit 1)
$ python3 calculator.py "2**99999999999"        -> error: exponent too large (max 10000)  (exit 1)
```

## 4. Defects found

None blocking. Minor cosmetic notes:

1. **Multi-arg one-shot concatenation:** `calculator.py "pi" "sqrt(4)"` joins argv with a
   space, producing `pi sqrt(4)` → `error: invalid syntax`. Documented usage is a single
   quoted expression, so this is a UX quirk, not a bug per the stated usage.
2. No `--help` flag (usage is in the module docstring / REPL banner only). Cosmetic.

## Verdict

The deployed calculator is correct for basic arithmetic (`+ - * / // % **`, parentheses)
and is safe (AST-whitelist evaluator; no eval of untrusted input). All required test
expressions produced correct outputs locally against the actual deployed file.