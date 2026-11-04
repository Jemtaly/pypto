# 构造配方

`@pl.authoring.construct` 允许框架作者组合分阶段 `with` 和 `for` 区域，
无需扩展收集器（collector）。生成器在唯一一次 `yield` 前打开区域，
向主体交付绑定值，并在主体结束后关闭区域。收集器继续管理执行、词法绑定
和控制流；配方通过能力视图访问同一个作者会话（authoring session）。

## 集成边界

此层通过内部声明驱动的追踪入口（`TracedCallable` 和
`entry.annotation.derive`）使用。公开的 `pl.function`、`pl.program`
及 `pl.jit` 仍走现有解析器路径。标准 `pl.spmd`、`pl.at` 和公开循环写法
尚未迁移到配方追踪。通用配方和预备函数体见[编写配方](10-authoring-recipes.md)。
当前可以组合其他构造配方；组合标准构造需要其实现追踪进入/退出协议。

`pypto.language.constructs.loops` 提供追踪 range 系列及配方使用的循环目标
绑定，尚未作为公开 `pl.range` 系列重新导出。其类型推导与现有解析器规则
一致；解析器迁移到共享辅助函数属于后续工作。

## 循环配方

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

请从 Python 文件运行源码追踪，以便收集器读取函数体。此操作只构造 IR，
不编译或启动内核。随后 `ConvertToSSA` 从重新绑定推导循环携带值。

## 配方契约

| 写法 | 生成器启动时机 | yield 值 |
| ---- | -------------- | -------- |
| `with recipe(...) as handle` | 构造入口 | `ConstructHandle` 或捕获绑定 |
| `with recipe(...)` | 构造入口 | `None` |
| `for i in recipe(...)` | 已知目标名 `i` 的绑定时刻 | `ctx.open_loop()` 或 `ctx.loop_var()` 的循环变量 |

生成器必须恰好 yield 一次。区域按后进先出顺序关闭。`ctx.region` 和
`ctx.open_loop` 上下文管理器在正常完成时关闭区域；异常会丢弃追踪，
不执行分阶段收尾。每个语句应创建新构造实例。活动实例的重入会被拒绝，
但目前没有强制拒绝已完成实例的复用，调用方须遵守新实例约定。

含延迟作用域的 for 配方必须将待打开载体设为主区域（`primary=True`），
否则驱动会在主体语句逃逸出目标区域之前拒绝配方。立即打开的作用域
（`defer=False`）不需要待打开载体。循环种类保留转移规则：顺序循环允许
`break`/`continue`，parallel 和 unroll 循环拒绝它们。

## 能力视图

配方接收 `ConstructContext`，不接收构建器、解释器或 frame。
能力词汇配置现有 IR 节点；新增 IR 形状仍需修改框架。

| 能力 | 契约 |
| ---- | ---- |
| `region(cm)` / `enter(cm)` / `exit(cm)` | 组合追踪构造；显式进入须按后进先出配对退出。`as_name` 默认使用配方绑定名。 |
| `open_scope(kind, attrs=..., defer=True, primary=False, ...)` | 打开现有作用域种类；延迟作用域在首次发射前收集开头的缓存策略声明。 |
| `open_carrier(kind, attrs=..., flush_on_emit=..., primary=..., ...)` | 在发射或读取块索引时打开内层作用域；可选 prologue 在其内部最先发射。 |
| `open_loop(start, stop, step, kind=..., attrs=..., var_name=...)` | 打开 `ForStmt`；边界决定循环变量类型。 |
| `bind(name, value)` | 创建或重新绑定配方拥有的调用方追踪通道；新通道不得遮蔽已有局部变量或配方目标。 |
| `capture_task_id(name)` / `resolve_binding(binding)` | 创建任务 ID 捕获，并解析到已有 IR 变量。 |
| `lower_deps(deps, owner)` | 复用 dispatch 层依赖转换和调用方 frame 临时变量。 |
| `binding_name`, `spelling`, `loop_var()` | 读取绑定名和语句写法；创建 for 形式的索引变量。 |
| `single_call_body`, `sticky_dump_vars()` | 读取主体形状和 dump 标记。 |
| `is_inside_incore()`, `is_inside_scope(kind)`, `function_type()` | 读取外围作用域和函数信息。 |
| `is_inside_manual_scope()`, `auto_scope_enabled()`, `enclosing_user_split()` | 读取运行时作用域放置及用户声明的 split 元数据。 |

构造参数会立即绑定，进入之前即可在实例上读取。这允许结构查询先检查
作用域 `level` 等事实，再决定是否打开外围延迟区域。

追踪入口、会话及 dispatch 契约见[收集器控制流](08-collector-control-flow.md)；
作用域声明见[缓存策略](05-cache-policy.md)。
