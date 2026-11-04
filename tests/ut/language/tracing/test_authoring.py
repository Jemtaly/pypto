# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

"""Acceptance for the authoring runtime (``@pl.authoring.recipe``, ``@pl.authoring.body``).

The conformance gates of the runtime's contract
(``docs/en/dev/language/10-authoring-recipes.md``):

* **Splice semantics** — ``body.splice(...)`` is the borrowed collection:
  no function, no call, values cross back to the caller.
* **Callee compositions** — ``body.inline(...)`` / ``body.incore(...)`` are
  push / collect / finalize / call compositions: the program gains exactly
  one callee per (body, argument types), typed Inline / InCore.
* **Root parity** — a root recipe (invoke) reproduces the entrance
  foundation's root trace structurally.
* **The invariants** — one collection per unit, LIFO finalization, no
  unfinalized units at completion, stale handles, refused nesting, host
  calls, derived-signature discipline.
"""

import pypto.language as pl
import pytest
from pypto.language.authoring import FunctionArtifact, ParamSpec
from pypto.language.tracing import entry as entrance
from pypto.language.tracing.entry.annotation import derive
from pypto.language.tracing.entry.declaration import Infer, fold_auto_scope
from pypto.pypto_core import ir


def _trace(kernel, *, function_type=ir.FunctionType.Opaque):
    plan = derive(kernel, function_type=function_type)
    return entrance.TracedCallable.from_callable(kernel, decl=plan.decl).invoke(
        args=plan.args, kwargs=plan.kwargs
    )


class TestRecipeEntrance:
    def test_a_host_call_is_rejected(self):
        @pl.authoring.recipe
        def noop(ctx):
            return None

        with pytest.raises(TypeError, match="requires an active trace"):
            noop()

    def test_the_decorator_requires_a_plain_function(self):
        with pytest.raises(TypeError, match="expects a plain function"):
            pl.authoring.recipe(42)  # pyright: ignore[reportArgumentType] - a non-callable is the case under test


class TestSpliceBody:
    def test_a_host_splice_is_rejected(self):
        @pl.authoring.body
        def scaled(x, k):
            return pl.mul(x, k)

        with pytest.raises(TypeError, match="requires an active trace"):
            scaled.splice(1.0, 2.0)

    def test_a_direct_body_call_names_the_placements(self):
        @pl.authoring.body
        def scaled(x, k):
            return pl.mul(x, k)

        with pytest.raises(TypeError, match="place it explicitly"):
            scaled(1.0, 2.0)

    def test_splice_flushes_the_callers_deferred_scope(self):
        @pl.authoring.construct
        def core_region(ctx):
            region = ctx.open_scope(ir.ScopeKind.InCore, attrs=[], split=None)
            yield
            ctx.exit(region)

        @pl.authoring.body
        def copy_tile(x, out):
            tile = pl.load(x, [0], [8])
            pl.store(tile, [0], out)

        def kernel(x: pl.Tensor[[8], pl.FP32], out: pl.Out[pl.Tensor[[8], pl.FP32]]):
            # The splice is the only emission in the deferred region. Its
            # borrowed frame must open the caller's region before loading.
            with core_region():
                copy_tile.splice(x, out)

        function = _trace(kernel, function_type=ir.FunctionType.Orchestration)
        statements = function.body.stmts if isinstance(function.body, ir.SeqStmts) else [function.body]
        assert len(statements) == 1
        assert isinstance(statements[0], ir.InCoreScopeStmt)
        rendered = function.as_python()
        assert "pl.tile.load(" in rendered
        assert "pl.tile.store(" in rendered
        assert "copy_tile(" not in rendered


class TestCalleeCompositions:
    def test_a_host_composition_is_rejected(self):
        @pl.authoring.body
        def squared(x):
            return pl.mul(x, x)

        with pytest.raises(TypeError, match="requires an active trace"):
            squared.inline(1.0)

    @pytest.mark.parametrize("placement", ["inline", "incore"])
    def test_prepared_body_emits_a_typed_callee_call(self, placement):
        @pl.authoring.body
        def squared(x):
            return pl.mul(x, x)

        place = getattr(squared, placement)

        def kernel(x: pl.Scalar[pl.INT32]) -> pl.Scalar[pl.INT32]:
            return place(x)

        function = _trace(kernel)
        assert "squared(x)" in function.as_python()
        ir.assert_structural_equal(function.return_types[0], ir.ScalarType(pl.INT32))

    def test_recipe_collects_a_prepared_body_and_returns_its_call(self):
        artifacts = []

        @pl.authoring.body
        def squared(x):
            return pl.mul(x, x)

        @pl.authoring.recipe
        def compose(ctx, x):
            unit = ctx.push_function(
                pl.authoring.FunctionContract("squared", function_type=ir.FunctionType.Inline)
            )
            artifact = unit.finalize(unit.collect_body(squared, args=(x,)))
            artifacts.append(artifact)
            return ctx.emit_call(artifact, x)

        def kernel(x: pl.Scalar[pl.INT32]) -> pl.Scalar[pl.INT32]:
            return compose(x)

        function = _trace(kernel)
        assert "squared(x)" in function.as_python()
        assert len(artifacts) == 1
        assert artifacts[0].function.func_type == ir.FunctionType.Inline
        ir.assert_structural_equal(artifacts[0].function.return_types[0], ir.ScalarType(pl.INT32))


class TestRootComposition:
    def _contract_from_decl(self, decl) -> pl.authoring.FunctionContract:
        returns = tuple(decl.returns) if decl.returns is not Infer else None
        return pl.authoring.FunctionContract(
            name=decl.name,
            function_type=decl.function_type,
            level=decl.level,
            role=decl.role,
            attrs=fold_auto_scope(decl.attrs, decl.auto_scope),
            params=tuple(ParamSpec(p.name, p.type, p.direction) for p in decl.params),
            returns=returns,
            strict_ssa=decl.strict_ssa,
            requires_runtime_binding=decl.requires_runtime_binding,
        )

    def test_a_root_recipe_reproduces_the_foundation_trace(self):
        T = pl.Tensor[[8, 8], pl.FP32]

        def kernel(a: T, b: T) -> T:  # pyright: ignore[reportInvalidTypeForm]
            return pl.add(a, b)

        plan = derive(kernel)
        reference = entrance.TracedCallable.from_callable(kernel, decl=plan.decl).invoke(
            args=plan.args, kwargs=plan.kwargs
        )

        @pl.authoring.recipe
        def entry_recipe(ctx, body):
            fn = ctx.current
            artifact = fn.finalize(fn.collect_body(body))
            return ctx.materialize_entry(artifact)

        artifact = entry_recipe.invoke(self._contract_from_decl(plan.decl), kernel)
        assert isinstance(artifact, FunctionArtifact)
        assert artifact.is_entry
        assert ir.structural_equal(artifact.function, reference, enable_auto_mapping=True)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
