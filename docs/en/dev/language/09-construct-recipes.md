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
`pl.spmd`, `pl.at`, and public loop spellings have not yet been migrated to
recipe-backed tracing. See [Authoring Recipes](10-authoring-recipes.md) for general recipes and
prepared bodies. Compose another construct recipe now; composing a standard construct
requires that construct to implement the trace-enter/exit protocol.

The loop descriptors in `pypto.language.constructs.loops` provide the tracing
range family and the loop-target binding used by recipes. They are not yet
re-exported as the public `pl.range` family. Their dtype inference matches the
existing parser rule; parser migration to the shared helper is later work.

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
