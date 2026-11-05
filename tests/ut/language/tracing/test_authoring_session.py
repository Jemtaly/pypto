# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

"""Function collection and borrowing through the source authoring session."""

from typing import cast

import pypto.language as pl
import pytest
from pypto.ir.utils import return_value_types
from pypto.language.ambient import active_frame
from pypto.language.authoring import FunctionContract, ParamSpec
from pypto.language.authoring.session import AuthoringSession
from pypto.language.tracing.entry import TracedCallable
from pypto.language.tracing.entry.annotation import derive
from pypto.language.tracing.semantics import PtoFrame
from pypto.pypto_core import ir


def _trace(body):
    plan = derive(body)
    return TracedCallable.from_callable(body, decl=plan.decl).invoke(args=plan.args, kwargs=plan.kwargs)


def _child(x):
    return pl.add(x, x)


def test_collect_declared_and_derived_functions():
    artifacts = []

    def compose(x):
        frame = cast(PtoFrame, active_frame())
        session = AuthoringSession(frame)
        scalar = ir.ScalarType(pl.INT32)
        outer = session.push_function(
            FunctionContract("outer", params=(ParamSpec("x", scalar),), returns=(scalar,))
        )
        inner = session.push_function(FunctionContract("inner"))
        with pytest.raises(TypeError, match="LIFO"):
            outer.collect_body(_child)
        receipt = inner.collect_body(_child, args=(x,))
        with pytest.raises(TypeError, match="own collection receipt"):
            outer.finalize(receipt)
        child = inner.finalize(receipt)
        artifacts.append(child)
        receipt = outer.collect_body(_child)
        artifacts.append(outer.finalize(receipt))
        call = session.emit_call(child, x)
        assert isinstance(call, pl.Scalar)
        session._validate_complete()
        session.close()
        with pytest.raises(RuntimeError, match="session has ended"):
            outer.finalize()
        assert active_frame() is frame
        return call

    def kernel(x: pl.Scalar[pl.INT32]):
        result = compose(x)
        return pl.add(result, x)

    caller = _trace(kernel)
    assert "inner(x)" in caller.as_python()
    assert [artifact.function.name for artifact in artifacts] == ["inner", "outer"]
    for artifact in artifacts:
        function = artifact.function
        assert function.params[0] is not caller.params[0]
        ir.assert_structural_equal(function.params[0].type, ir.ScalarType(pl.INT32))
        ir.assert_structural_equal(function.return_types[0], ir.ScalarType(pl.INT32))


def test_discard_and_failed_collection_cannot_finalize():
    def broken(x):
        raise ValueError("body failure")

    def compose(x):
        frame = cast(PtoFrame, active_frame())
        session = AuthoringSession(frame)
        unused = session.push_function(FunctionContract("unused"))
        unused.discard()
        with pytest.raises(TypeError, match="discarded"):
            unused.collect_body(_child, args=(x,))
        unit = session.push_function(FunctionContract("broken"))
        with pytest.raises(ValueError, match="body failure"):
            unit.collect_body(broken, args=(x,))
        assert active_frame() is frame
        with pytest.raises(TypeError, match="failed"):
            unit.finalize()
        with pytest.raises(TypeError, match="unfinalized"):
            session._validate_complete()
        session.close()

    def kernel(x: pl.Scalar[pl.INT32]):
        compose(x)
        return x

    _trace(kernel)
    assert active_frame() is None


def test_splice_rebinds_the_callers_variable():
    def add_in_place(value, addend):
        value = pl.add(value, addend)
        return value

    def splice(value, addend):
        session = AuthoringSession(cast(PtoFrame, active_frame()))
        try:
            return session.splice_body(add_in_place, args=(value, addend))
        finally:
            session.close()

    def kernel(x: pl.Scalar[pl.INT32], y: pl.Scalar[pl.INT32]):
        result = x
        result = splice(result, y)
        return result

    rendered = _trace(kernel).as_python()
    assert " = result + y" in rendered
    assert " = result\n" not in rendered
    assert "add_in_place" not in rendered


def test_rebinding_tile_preserves_the_new_storage_slot():
    def kernel(
        left: pl.Tile[[4], pl.FP32, pl.MemRef("scratch", slots=2)[0], pl.Mem.Vec],
        right: pl.Tile[[4], pl.FP32, pl.MemRef("scratch", slots=2)[1], pl.Mem.Vec],
    ):
        # Both parameters share an allocation but select different slots.
        # Reusing the first Var would keep the wrong slot on the return.
        tile = left
        tile = right
        return tile

    fn = _trace(kernel)
    result = cast(ir.TileType, return_value_types(fn)[0])
    assert result.memref is not None
    assert isinstance(result.memref.slot_index_, ir.ConstInt)
    assert result.memref.slot_index_.value == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
