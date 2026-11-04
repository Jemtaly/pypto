# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

"""Source21 contracts exercised with normal annotation facades and trace entries."""

from typing import Any, cast

import pypto.language as pl
import pytest
from pypto.ir import compile as ir_compile
from pypto.language.tracing.argument_contract import (
    bind_declared_keywords,
    check_declared_arguments,
    coerce_declared_arguments,
    reject_bare_data_type_annotations,
)
from pypto.language.tracing.entry import TracedCallable
from pypto.language.tracing.entry.annotation import derive
from pypto.language.tracing.return_contract import pin_derived_return_types
from pypto.language.typing import annotation_to_type
from pypto.language.typing._ir_facade import facade_from_ir_type
from pypto.language.typing.constexpr import constexpr_value_key
from pypto.pypto_core import ir, passes


@pytest.mark.parametrize("sample", [pl.Tensor[[8], pl.FP32], pl.Tensor[[4], pl.INT32], pl.Tile[[4], pl.FP32]])
def test_argument_rejects_shape_dtype_and_kind(sample):
    with pytest.raises(TypeError, match="parameter 'x'"):
        check_declared_arguments({"x": pl.Tensor[[4], pl.FP32]}, ["x"], [sample], "kernel")


def test_shared_dynamic_extent_must_agree():
    extent = pl.dynamic("extent")
    hints = {"x": pl.Tensor[[extent, 8], pl.FP32], "y": pl.Tensor[[extent, 8], pl.FP32]}
    check_declared_arguments(hints, ["x", "y"], [pl.Tensor[[4, 8], pl.FP32]] * 2, "kernel")
    with pytest.raises(TypeError, match="One symbol names one dimension"):
        check_declared_arguments(
            hints, ["x", "y"], [pl.Tensor[[4, 8], pl.FP32], pl.Tensor[[16, 8], pl.FP32]], "kernel"
        )


def test_host_scalar_sample_converts_to_declared_abi():
    sample = pl.Scalar[pl.INDEX]
    (converted,) = coerce_declared_arguments({"x": pl.Scalar[pl.INT32]}, ["x"], [sample], "kernel")
    converted_type = annotation_to_type(converted)
    sample_type = annotation_to_type(sample)
    assert isinstance(converted_type, ir.ScalarType)
    assert isinstance(sample_type, ir.ScalarType)
    assert converted_type.dtype == pl.INT32
    assert sample_type.dtype == pl.INDEX


def test_active_trace_scalar_conversion_emits_declared_type():
    # The same helper used by a later call boundary must emit a real cast when
    # its input is a runtime value, rather than only changing facade metadata.
    def kernel(x: pl.Scalar[pl.INDEX]) -> pl.Scalar[pl.INT32]:
        converted = coerce_declared_arguments({"x": pl.Scalar[pl.INT32]}, ["x"], [x], "callee")
        return converted[0]

    result = _trace(kernel)
    result_type = result.return_types[0]
    assert isinstance(result_type, ir.ScalarType)
    assert result_type.dtype == pl.INT32
    assert "pl.cast" in result.as_python()


def test_scalar_conversion_refuses_float_to_integer():
    with pytest.raises(TypeError, match="pl.cast"):
        check_declared_arguments({"x": pl.Scalar[pl.INT32]}, ["x"], [pl.Scalar[pl.FP32]], "kernel")


def test_keyword_binding_preserves_order_and_metadata():
    args, metadata = bind_declared_keywords(
        ["x", "y"], (1,), {"y": 2, "device": 3}, "kernel", reserved={"device"}
    )
    assert args == (1, 2)
    assert metadata == {"device": 3}


@pytest.mark.parametrize(
    "args,kwargs,diagnostic",
    [
        ((1, 2), {}, "positional"),
        ((1,), {"x": 2}, "both positionally"),
        ((), {}, "does not bind"),
        ((), {"unknown": 1}, "no parameter"),
    ],
)
def test_keyword_binding_rejects_invalid_calls(args, kwargs, diagnostic):
    with pytest.raises(TypeError, match=diagnostic):
        bind_declared_keywords(["x"], args, kwargs, "kernel")


def test_bare_dtype_is_not_runtime_declaration():
    with pytest.raises(TypeError, match=r"pl.Scalar\[pl.INT32\]"):
        reject_bare_data_type_annotations({"x": pl.INT32}, ["x"], "kernel")
    reject_bare_data_type_annotations({"x": pl.Scalar[pl.INT32]}, ["x"], "kernel")


@pytest.mark.parametrize(
    "hint",
    [
        pl.Tensor[[4, 8], pl.FP32],
        pl.Tile[[4, 8], pl.FP32, pl.Mem.Mat],
        pl.Scalar[pl.INT32],
        pl.Array[4, pl.INT32],
    ],
)
def test_facade_reconstruction_preserves_concrete_type(hint):
    original = annotation_to_type(hint)
    restored = annotation_to_type(facade_from_ir_type(original))
    ir.assert_structural_equal(original, restored)


def test_constexpr_key_preserves_container_and_value_identity():
    assert constexpr_value_key([1, pl.FP32]) == constexpr_value_key([1, pl.FP32])
    assert constexpr_value_key([1]) != constexpr_value_key((1,))
    assert constexpr_value_key(True) != constexpr_value_key(1)
    assert constexpr_value_key([object()]) is None


def _trace(kernel):
    plan = derive(kernel)
    return TracedCallable.from_callable(kernel, decl=plan.decl).invoke(args=plan.args, kwargs=plan.kwargs)


def test_declared_return_cannot_replace_actual_dtype():
    def kernel(x: pl.Scalar[pl.FP32]) -> pl.Scalar[pl.INT32]:
        return cast(Any, x)

    with pytest.raises(TypeError, match="return position 0 is declared"):
        _trace(kernel)


def test_declared_return_cannot_replace_actual_shape():
    def kernel(x: pl.Tensor[[4], pl.FP32]) -> pl.Tensor[[8], pl.FP32]:
        return cast(Any, x)

    with pytest.raises(TypeError, match="return position 0 is declared"):
        _trace(kernel)


def test_return_paths_must_have_one_signature():
    def kernel(flag: pl.Scalar[pl.BOOL], x: pl.Scalar[pl.INT32], y: pl.Scalar[pl.FP32]):
        if flag:
            return x
        else:
            return y

    with pytest.raises(TypeError, match="return paths disagree"):
        _trace(kernel)


def test_valid_structural_tuple_return():
    def kernel(x: pl.Scalar[pl.FP32]) -> pl.Tuple[pl.Scalar[pl.FP32], pl.Scalar[pl.FP32]]:
        return pl.Tuple(x, pl.add(x, x))

    result = _trace(kernel)
    assert len(result.return_types) == 1
    assert isinstance(result.return_types[0], ir.TupleType)


def test_implicit_out_has_a_compilable_return(tmp_path):
    @pl.function(type=pl.FunctionType.InCore)
    def write(x: pl.Tensor[[8, 8], pl.FP32], out: pl.Out[pl.Tensor[[8, 8], pl.FP32]]):
        pl.store(pl.load(x, [0, 0], [8, 8]), [0, 0], out)
        return out

    def entry(x: pl.Tensor[[8, 8], pl.FP32], out: pl.Out[pl.Tensor[[8, 8], pl.FP32]]):
        write(x, out)
        # The implicit result still refers to the buffer passed by the caller.
        out = x  # noqa: F841

    plan = derive(entry, function_type=pl.FunctionType.Orchestration)
    traced = TracedCallable.from_callable(entry, decl=plan.decl).invoke()
    fn = pin_derived_return_types(traced)
    program = ir.Program([fn, write], fn.name, fn.span)

    # Normalization requires a body return for every slot in the pinned signature.
    compiled = ir_compile(program, output_dir=str(tmp_path), skip_ptoas=True)
    assert list(compiled.output_dir.rglob("*.pto"))
    normalized = passes.normalize_return_order()(passes.convert_to_ssa()(program))
    normalized_entry = normalized.get_function(fn.name)
    assert normalized_entry is not None
    assert ir.returned_param_indices(normalized_entry, normalized) == [1]


@pytest.mark.parametrize("literal", [False, True])
def test_explicit_void_return_does_not_infer_out(literal):
    def bare(out: pl.Out[pl.Tensor[[8, 8], pl.FP32]]):
        return

    def none(out: pl.Out[pl.Tensor[[8, 8], pl.FP32]]):
        return None

    kernel = none if literal else bare
    plan = derive(kernel, function_type=pl.FunctionType.Orchestration)
    traced = TracedCallable.from_callable(kernel, decl=plan.decl).invoke()
    assert pin_derived_return_types(traced) is traced


@pytest.mark.parametrize("host_entry", [False, True], ids=["inout-only", "host"])
def test_only_chip_out_fallthrough_can_infer_output(host_entry):
    def host(out: pl.Out[pl.Tensor[[8, 8], pl.FP32]]):
        pass

    def inout(state: pl.InOut[pl.Tensor[[8, 8], pl.FP32]]):
        pass

    kernel = host if host_entry else inout
    if host_entry:
        plan = derive(kernel, level=pl.Level.HOST, role=pl.Role.Orchestrator)
    else:
        plan = derive(kernel, function_type=pl.FunctionType.Orchestration)
    traced = TracedCallable.from_callable(kernel, decl=plan.decl).invoke()
    assert pin_derived_return_types(traced) is traced


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
