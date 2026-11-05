# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

"""Dispatch lowering independently of the later submit spelling integration."""

import pypto.language as pl
import pytest
from pypto.language.ambient import active_frame
from pypto.language.authoring import dispatch
from pypto.language.diagnostics import ParserTypeError
from pypto.language.op.marker import Marker
from pypto.language.tracing.entry import TracedCallable
from pypto.language.tracing.entry.annotation import derive
from pypto.pypto_core import DataType, ir


def _trace(body):
    plan = derive(body)
    return TracedCallable.from_callable(body, decl=plan.decl).invoke(args=plan.args, kwargs=plan.kwargs)


def _identity(x: pl.Scalar[pl.INDEX]) -> pl.Scalar[pl.INDEX]:
    return x


@pytest.mark.parametrize("value,dtype", [(True, pl.BOOL), (3, pl.INDEX), (1.5, DataType.DEFAULT_CONST_FLOAT)])
def test_submit_literals_reuse_language_operand_types(value, dtype):
    expr = dispatch.submit_expr(value, "dispatch")
    assert isinstance(expr.type, ir.ScalarType)
    assert expr.type.dtype == dtype


def test_dispatch_preserves_launch_and_dependency_fields():
    marker = Marker(_identity)
    tid = ir.Var("previous", ir.ScalarType(pl.TASK_ID), ir.Span.unknown())
    result = dispatch.dispatch(
        callee=marker,
        kernel_args=(7,),
        construct="dispatch",
        deps=[None, tid],
        core_num=4,
        sync_start=True,
        allow_early_resolve=True,
        predicate=True,
        device=2,
        timing_slot=3,
    )
    node = result.unwrap()
    assert isinstance(node, ir.Submit)
    assert node.op.name == marker.name
    assert isinstance(node.args[0], ir.ConstInt)
    assert node.args[0].value == 7
    assert list(node.deps) == [tid]
    assert isinstance(node.core_num, ir.ConstInt)
    assert node.core_num.value == 4
    assert node.sync_start and node.allow_early_resolve
    assert isinstance(node.predicate, ir.ConstBool)
    assert node.attrs["worker"].value == 2
    assert node.attrs["task_timing_slot"] == 3
    ir.assert_structural_equal(node.type, ir.TupleType([ir.ScalarType(pl.INDEX), ir.ScalarType(pl.TASK_ID)]))


@pytest.mark.parametrize(
    "width,error", [(0, ValueError), (-1, ValueError), (True, TypeError), (1.5, TypeError)]
)
def test_dispatch_rejects_invalid_launch_width(width, error):
    with pytest.raises(error, match="core_num"):
        dispatch.dispatch(callee=Marker(_identity), kernel_args=(1,), construct="dispatch", core_num=width)


def test_callee_resolution_uses_the_specialized_signature():
    target = Marker(_identity)

    class Specialized(Marker):
        def resolve_submit(self, args):
            return target, (args[0],)

    marker = Specialized(_identity)
    result = dispatch.dispatch(callee=marker, kernel_args=(8, 99), construct="dispatch")
    assert len(result.unwrap().args) == 1
    assert result.unwrap().args[0].value == 8


def test_dispatch_rejects_unknown_returns_and_missing_input():
    def undeclared(x: pl.Scalar[pl.INDEX]):
        return x

    with pytest.raises(TypeError, match="not pinned yet"):
        dispatch.dispatch(callee=Marker(undeclared), kernel_args=(1,), construct="dispatch")
    with pytest.raises(TypeError, match="only Out parameters"):
        dispatch.dispatch(callee=Marker(_identity), kernel_args=(), construct="dispatch")
    with pytest.raises(TypeError, match="marked sub-kernel"):
        dispatch.dispatch(callee=_identity, kernel_args=(1,), construct="dispatch")


def test_traced_multi_output_unpack_emits_one_submit():
    def pair(x: pl.Scalar[pl.INDEX]) -> tuple[pl.Scalar[pl.INDEX], pl.Scalar[pl.INDEX]]:
        return x, x

    marker = Marker(pair)

    def launch(x):
        return dispatch.dispatch(callee=marker, kernel_args=(x,), construct="dispatch", frame=active_frame())

    def caller(x: pl.Scalar[pl.INDEX]):
        (left, right), task_id = launch(x)
        return left, right, task_id

    # Projection binding must name the asynchronous launch exactly once;
    # duplicating it would execute the task once per returned value.
    text = _trace(caller).as_python()
    assert text.count("pl.submit(") == 1


def test_per_element_dependencies_lower_at_the_callers_insertion_point():
    marker = Marker(_identity)

    def launch(x, tasks):
        return dispatch.dispatch(
            callee=marker,
            kernel_args=(x,),
            construct="dispatch",
            frame=active_frame(),
            deps=[None, tasks[0], tasks[1]],
        )

    def caller(x: pl.Scalar[pl.INDEX], tasks: pl.Array[2, pl.TASK_ID]):
        output, task_id = launch(x, tasks)
        return output, task_id

    text = _trace(caller).as_python()
    assert text.count("pl.submit(") == 1
    assert "submit_deps" in text
    assert text.index("pl.array.create(") < text.index("pl.submit(")


def test_omitted_output_is_allowed_locally_but_rejected_at_host_level():
    def kernel(x: pl.Tensor[[4], pl.FP32], out: pl.Out[pl.Tensor[[4], pl.FP32]]) -> pl.Tensor[[4], pl.FP32]:
        return out

    marker = Marker(kernel)
    tensor = pl.Tensor(expr=ir.Var("x", ir.TensorType([4], pl.FP32), ir.Span.unknown()))
    result = dispatch.dispatch(callee=marker, kernel_args=(tensor,), construct="dispatch")
    assert len(result.unwrap().args) == 1

    def launch(x):
        return dispatch.dispatch(callee=marker, kernel_args=(x,), construct="dispatch", frame=active_frame())

    def caller(x: pl.Tensor[[4], pl.FP32]):
        return launch(x)

    plan = derive(caller, level=ir.Level.HOST)
    with pytest.raises(ParserTypeError, match="requires every callee argument"):
        TracedCallable.from_callable(caller, decl=plan.decl).invoke(args=plan.args, kwargs=plan.kwargs)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
