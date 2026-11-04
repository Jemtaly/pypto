# 构造配方

`@pl.authoring.construct` 允许框架作者组合分阶段 `with` 和 `for` 区域，
无需扩展收集器（collector）。生成器在唯一一次 `yield` 前打开区域，
向主体交付绑定值，并在主体结束后关闭区域。收集器继续管理执行、词法绑定
和控制流；配方通过能力视图访问同一个作者会话（authoring session）。

## 集成边界

此层通过内部声明驱动的追踪入口（`TracedCallable` 和
`entry.annotation.derive`）使用。公开的 `pl.function`、`pl.program`
及 `pl.jit` 仍走现有解析器路径。标准 `pl.spmd`、`pl.at`、运行时作用域
及循环写法现已通过共享构造支持追踪。通用配方和预备函数体见
[编写配方](10-authoring-recipes.md)。`pl.reg_scope` 和 `pl.simt_scope`
仍仅支持解析器。

公开的 `pl.range` 系列使用 `pypto.language.constructs.loops`，与解析器
共享类型推导，同时保留普通主机迭代行为。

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

## 当前在该层上编写的内容

以下标准 `with` 构造使用配方：`pl.at`、`pl.scope`、
`pl.manual_scope`、`pl.graph`、`pl.cluster`，以及 `pl.spmd`。每个构造的
pre-yield 代码都是其原 `__trace_enter__` 主体按原顺序的等价物
（attr 收集、TaskId 捕获、parser 一致性校验），没有 builder 访问。转换的
验收是与手写形态的 **IR 等价** —— 对一个极简 `core_group` 配方直接断言其与
`pl.at` 等价，并由完整的构造语料（tracer 与 parser 的 lane parity 套件）
保证。

三种形态覆盖全部：

- **叶子作用域**（`pl.at`、`pl.scope`、`pl.manual_scope`、`pl.graph`、
  `pl.cluster`）—— 每个构造一次 `ctx.open_scope`。`pl.at` 延迟（它接受
  cache-policy 声明）；其余四个立即打开（`defer=False`），与原先完全一致，
  因此它们对 cache-policy 的拒绝行为不变。
- **Carrier**（`pl.spmd`）—— `ctx.open_carrier` 打开嵌在 dispatch 作用域内的
  自动 outline InCore 区域，并标记 `primary=True`，因为 carrier —— 而非其外层
  dispatch 作用域 —— 拥有由主体决定的打开时机。普通形式等待 per-block-index
  读取；split 提示、cross-core slot，或带捕获的多语句主体在第一次发射处打开。
- **立即打开的 for 区域**（`pl.split_aiv`）—— `ctx.open_scope(...,
  defer=False, prologue=[(loop_var, lane_idx)])` 打开 SplitAiv 区域本身；
  裸顶层形态另合成一个 InCore wrapper（前向 sticky dump 标记合并在它上面；
  已在 InCore 内 —— 或在 InCore 类型函数体内 —— 的形态原位发射）。没有
  任何延迟，因此该配方不需要结构面。

两个 `for` 拼写都是同一层上的配方。`pl.spmd` 是**两种拼写共用**的一个配方：`with pl.spmd(...)` 与
`for i in pl.spmd(...)`。with 臂保持原手写下降（捕获、wrap 决策、名字拆分决策）；
for 臂不捕获、总是 wrap，并铸造绑定到 `pl.tile.get_block_idx()` 的循环变量
作为 carrier 的延迟 prologue。此次转换从 `constructs/scopes.py` 删除了
for 形式的独立描述符路径（其 `begin`/`__trace_exit__` 分支与 carrier 状态）——
该类现在只是创建配方实例并转发的薄门面。验收是 IR 等价：for 形式与手写
前任逐字节一致（plain、空主体、`deps=`、cache-policy、split/slot 与 cluster
拒绝诸变体），tracer 与 parser 的 lane parity 通过 `spmd_loop_kernel` 参照覆盖它。
`pl.split_aiv` 是立即打开的对应物：一个配方（`_split_aiv_scope`）只为裸顶层
形态合成 InCore wrapper，RFC #1820 的函数级 split 拒绝读取
`ctx.enclosing_user_split()` —— lane parity 通过 `split_aiv_loop_kernel` 参照覆盖它。

`pl.range` / `parallel` / `unroll` / `pipeline` 有意保持手写：它们已共享一个
干净的 `RangeIterator`，并携带 host 执行等价路径（同一源码的 host 迭代）——
一种配方按设计拒绝的语义。该层的 `ForStmt` 原语是 `ctx.open_loop`：配方可以
授权真实的循环 region（`counted` / `accumulate` 验收配方与它们替换的
`pl.range` 形式追踪到相同 IR，含携带通道），但标准库条目本身保持框架拥有，
使 `pl.range(n)` 保持其 host 行为。

第一个外部编写的配方是 `blocked_spmd` —— 基于 `pl.spmd` 的块网格分发：一个代表
性块，其坐标轴投影到张量上，并暴露调度 TaskId 用于 `deps=` 接线。它的验收
测试断言 **IR 等价** —— 配方与它所替代的手写 `pl.spmd` 网格 trace 出结构
完全一致的 IR —— 见 `tests/ut/language/tracing/test_recipe.py`；同处还有一个
`grid_loop` 配方，证明 kernel 作者能自己编写 for 拼写（与
`for i in pl.spmd(n)` IR 等价），且不 import `pypto.language` 以下的任何内容。
