# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

"""Construct recipes, function contracts, and capability views for traced bodies.

The session owns function units, records completed collections, and exposes
function and control capabilities for higher-level authoring clients. Client
code can work with those views while the session manages the traced frame.
Import the contracts and views from ``pl.authoring``. Construct recipes
compose regions through those capabilities. Prepared bodies and general
recipes compose function units, body placement, dispatch, and control.
"""

from pypto.language.authoring.construct import (
    CarrierRegion,
    ConstructContext,
    ConstructHandle,
    ConstructRecipe,
    LoopRegion,
    ScopeRegion,
    construct,
)
from pypto.language.authoring.contracts import (
    CollectedBody,
    FunctionArtifact,
    FunctionContract,
    ParamSpec,
)
from pypto.language.authoring.recipe import (
    RecipeCallable,
    RecipeContext,
    TraceableBody,
    body,
    recipe,
)
from pypto.language.authoring.session import (
    ControlContext,
    FunctionContext,
)

from . import dispatch as dispatch

__all__ = [
    "CarrierRegion",
    "ConstructContext",
    "ConstructHandle",
    "ConstructRecipe",
    "LoopRegion",
    "ScopeRegion",
    "construct",
    "CollectedBody",
    "ControlContext",
    "FunctionArtifact",
    "FunctionContract",
    "FunctionContext",
    "ParamSpec",
    "RecipeCallable",
    "RecipeContext",
    "TraceableBody",
    "body",
    "dispatch",
    "recipe",
]
