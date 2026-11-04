# Construct Recipes

`@pl.authoring.construct` lets framework authors compose staged `with` and `for`
regions without extending the collector. A generator opens regions before its
single `yield`, yields the body binding, then closes regions after the body.
The collector retains execution, lexical bindings, and control-flow ownership;
the recipe uses capabilities over one authoring session.

## Integration Boundary

This layer is available through the internal declaration-driven tracing entry
(`TracedCallable` and `entry.annotation.derive`). Public `pl.function`,
`pl.program`, and `pl.jit` still use their existing parser path. Standard
`pl.spmd`, `pl.at`, runtime scopes, and loop spellings now support tracing through
shared constructs. See [Authoring Recipes](10-authoring-recipes.md) for general
recipes and prepared bodies. `pl.reg_scope` and `pl.simt_scope` remain parser-only.

The public `pl.range` family uses `pypto.language.constructs.loops`. Its dtype
inference is shared with the parser, while ordinary host iteration is preserved.

## A Loop Recipe

```python
import pypto.language as pl
from pypto.language.tracing.entry import TracedCallable
from pypto.language.tracing.entry.annotation import derive


@pl.authoring.construct
def counted(ctx, stop):
    with ctx.open_loop(0, stop, 1) as i:
        yield i


def kernel(n: pl.Scalar[pl.INDEX], x: pl.Scalar[pl.INDEX]):
    result = x
    for i in counted(n):
        result = result + i
    return result


plan = derive(kernel)
function = TracedCallable.from_callable(kernel, decl=plan.decl).invoke(
    args=plan.args, kwargs=plan.kwargs
)
```

Run source-based tracing from a Python file so the collector can obtain the
function body. This constructs IR; it does not compile or launch a kernel.
`ConvertToSSA` subsequently infers loop-carried values from rebindings.

## Recipe Contract

| Spelling | Generator starts | Yielded value |
| -------- | ---------------- | ------------- |
| `with recipe(...) as handle` | Construct entry | `ConstructHandle` or capture binding |
| `with recipe(...)` | Construct entry | `None` |
| `for i in recipe(...)` | Loop-target binding, when `i` is known | Loop variable from `ctx.open_loop()` or `ctx.loop_var()` |

The generator must yield exactly once. Region closes are LIFO. `ctx.region`
and `ctx.open_loop` context managers close on normal completion; an exception
discards the trace without staged finalization. Use a fresh construct instance
for each statement. Active re-entry is rejected; completed-instance reuse is not
currently enforced, so callers must retain the fresh-instance discipline.

A for-recipe with deferred scopes must expose its pending carrier as the primary
region (`primary=True`). Otherwise the driver rejects the recipe before body
emissions could escape the intended scope. Immediate scopes (`defer=False`) need
no pending carrier. Loop recipes preserve the kind's transfer rules: sequential
loops accept `break`/`continue`, while parallel and unroll loops reject them.

## Capabilities

Recipe code receives `ConstructContext`, not the builder, interpreter, or frame.
The capability vocabulary configures existing IR nodes; adding a new IR shape
remains a framework change.

| Capability | Contract |
| ---------- | -------- |
| `region(cm)` / `enter(cm)` / `exit(cm)` | Compose a trace construct; explicit entry must have a matching LIFO exit. `as_name` defaults to this recipe's binding name. |
| `open_scope(kind, attrs=..., defer=True, primary=False, ...)` | Open an existing scope kind. Deferred scopes collect leading cache-policy declarations before the first emission. |
| `open_carrier(kind, attrs=..., flush_on_emit=..., primary=..., ...)` | Defer an inner scope until emission or a block-index read; an optional prologue is emitted first inside it. |
| `open_loop(start, stop, step, kind=..., attrs=..., var_name=...)` | Open a `ForStmt`; bounds determine the loop-variable dtype. |
| `bind(name, value)` | Create or rebind a recipe-owned caller-trace channel. A new channel cannot shadow an existing local or the recipe's target. |
| `capture_task_id(name)` / `resolve_binding(binding)` | Create a task-ID capture and resolve its binding to the existing IR variable. |
| `lower_deps(deps, owner)` | Reuse the dispatch layer's dependency conversion and caller-frame temporaries. |
| `binding_name`, `spelling`, `loop_var()` | Inspect this use's binding and statement spelling; mint a for-form index variable. |
| `single_call_body`, `sticky_dump_vars()` | Read body-shape and dump-tag facts. |
| `is_inside_incore()`, `is_inside_scope(kind)`, `function_type()` | Inspect enclosing scope and function facts. |
| `is_inside_manual_scope()`, `auto_scope_enabled()`, `enclosing_user_split()` | Inspect runtime-scope placement and user-declared split metadata. |

Constructor arguments are bound eagerly and available on the construct before
entry. This lets structural probes inspect facts such as a scope's `level`
before deciding whether an enclosing deferred region must open.

See [Collector Control Flow](08-collector-control-flow.md) for tracing entry,
session, and dispatch contracts, and [Cache Policy](05-cache-policy.md) for
scope declarations.

## What Is Authored on the Tier Today

The following standard `with`-constructs are recipes: `pl.at`, `pl.scope`,
`pl.manual_scope`, `pl.graph`, `pl.cluster`, and `pl.spmd`. Each
one's pre-yield code is its original `__trace_enter__` body in the original
order — attr collection, TaskId capture, the parser-parity validations — with
no builder access. The conversions' acceptance is IR parity with the
hand-written shapes: asserted directly for a minimal `core_group` recipe
against `pl.at`, and by the full construct corpora (the tracer-vs-parser lane
parity suites).

Three shapes cover them:

- **Leaf scope** (`pl.at`, `pl.scope`, `pl.manual_scope`, `pl.graph`,
  `pl.cluster`) — one `ctx.open_scope` per construct. `pl.at` defers (it
  accepts cache-policy declarations); the other four open immediately
  (`defer=False`), exactly as before, so their cache-policy rejection is
  unchanged.
- **Carrier** (`pl.spmd`) — `ctx.open_carrier` for the auto-outlined InCore
  region nested in the dispatch scope, marked `primary=True` because the
  carrier — not the dispatch scope around it — owns the body-decided open.
  The plain form waits for the per-block-index read; a split hint, a
  cross-core slot, or a captured multi-statement body opens at the first
  emission.
- **Immediate-open for-region** (`pl.split_aiv`) — `ctx.open_scope(...,
  defer=False, prologue=[(loop_var, lane_idx)])` for the SplitAiv region
  itself, plus a synthesized InCore wrapper for the bare top-level form
  (the forward-sticky dump tags merge onto it; a form already inside InCore
  — or inside an InCore-typed function body — emits in place). Nothing is
  deferred, so the recipe needs no structural surface.

The two `for` spellings are recipes on the same tier. `pl.spmd` is one
recipe for **both spellings**: `with pl.spmd(...)` and
`for i in pl.spmd(...)`. The with-arm keeps the original hand-written
lowering (capture, wrap decision, name-split decision); the for-arm captures
nothing, always wraps, and mints the loop variable bound to
`pl.tile.get_block_idx()` as the carrier's deferred prologue. The conversion
deleted the for-form's separate descriptor path (its `begin`/`__trace_exit__`
arms and carrier state) from `constructs/scopes.py` — the class is a thin
façade that creates the recipe instance and forwards. Acceptance is IR parity:
the for-form traces byte-identically to its hand-written predecessor (plain,
empty, `deps=`, cache-policy, split/slot, and cluster-rejection variants), and
the tracer-vs-parser lane parity covers it through the `spmd_loop_kernel`
reference. `pl.split_aiv` is the immediate-open counterpart: one recipe
(`_split_aiv_scope`) synthesizing the InCore wrapper only for the bare
top-level form, with the RFC #1820 function-level-split rejection reading
`ctx.enclosing_user_split()` — and the lane parity covers it through the
`split_aiv_loop_kernel` reference.

`pl.range` / `parallel` / `unroll` / `pipeline` stay hand-written on purpose:
they already share one clean `RangeIterator`, and they carry host-execution
parity (host iteration of the same source) — a semantics a recipe rejects by
design. The tier's `ForStmt` primitive is `ctx.open_loop`: a recipe can
author a real loop region (the `counted` / `accumulate` acceptance recipes
trace IR-identical to the `pl.range` forms they replace, carried channels
included), but the stdlib entries themselves remain framework-owned so
`pl.range(n)` keeps its host behavior.

The first externally authored recipe is `blocked_spmd` — a block-grid
dispatch over `pl.spmd`: one representative block whose axes project onto
tensors, with the dispatch TaskId exposed for `deps=` wiring. Its acceptance
tests assert **IR parity** — the recipe and the
hand-written `pl.spmd` grid it replaces trace to structurally identical IR —
in `tests/ut/language/tracing/test_recipe.py`, alongside a `grid_loop`
recipe proving a kernel author can write the `for` spelling itself (IR-equal
to `for i in pl.spmd(n)`), with no import below `pypto.language`.
