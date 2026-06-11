# 实现计划：Click 补全系统的可观察可选缓存

## Context

大型 Click 命令树在每次 Tab 补全时都要重新遍历命令层级、解析上下文、生成候选列表，开销不小。本方案在 `ShellComplete.get_completions()` 层面加一层可选缓存，命中时跳过昂贵的 `obj.shell_complete()` 调用，同时通过多维缓存键保证不会把旧上下文的候选泄漏到新补全中。

## 关键发现

- **`_resolve_incomplete()` 会修改 args 列表**（遇到 `--opt=val` 时 `args.append(name)`），必须在调用前快照原始 args/incomplete 作为缓存键。
- **链式组（chain=True）** 的兄弟命令可用性取决于 args 中已使用的子命令 — args 变化自然导致缓存 miss。
- **动态命令列表**（覆盖 `list_commands()`）可能随时变化，需要显式 `invalidate()` 机制。
- **缓存完全自包含在 `shell_completion.py`**，不需要改动 `core.py`。

## 文件变更

### 1. `src/click/shell_completion.py` — 新增 + 修改

#### 1.1 新增 `CompletionCache` 类（在 `CompletionItem` 之后，~行 93）

```python
class CompletionCache:
    """可观察的补全结果缓存。"""

    def __init__(self):
        self._entries: dict[tuple[tuple[str, ...], str, tuple], list[CompletionItem]] = {}
        self._hits = 0
        self._misses = 0
        self._version = 0

    def lookup(self, args_tuple, incomplete, source_key) -> list | None:
        key = (args_tuple, incomplete, source_key)
        result = self._entries.get(key)
        if result is not None:
            self._hits += 1
            return list(result)          # 返回副本，防止调用方修改
        self._misses += 1
        return None

    def store(self, args_tuple, incomplete, source_key, items):
        key = (args_tuple, incomplete, source_key)
        self._entries[key] = list(items)  # 存储副本

    def invalidate(self):
        self._version += 1
        self._entries.clear()

    def clear(self):
        self._version += 1
        self._entries.clear()
        self._hits = 0
        self._misses = 0

    @property
    def stats(self) -> dict[str, int]:
        return {"hits": ..., "misses": ..., "size": ..., "version": ...}
```

**缓存键 = `(tuple(args), incomplete, source_key)`**：
- `tuple(args)` — 完整的已输入参数，唯一标识命令路径/上下文
- `incomplete` — 当前正在补全的部分文本
- `source_key` — 标识补全来源对象（Command/Option/Argument + 命令路径）

#### 1.2 新增 `_make_source_key()` 辅助函数（在 `_resolve_incomplete` 附近）

```python
def _make_source_key(ctx, obj):
    if isinstance(obj, Command):
        parts = []; c = ctx
        while c: parts.append(c.command.name or ""); c = c.parent
        return ("command", ".".join(reversed(parts)))
    else:
        param_type = "option" if isinstance(obj, Option) else "argument"
        parts = []; c = ctx
        while c: parts.append(c.command.name or ""); c = c.parent
        return (param_type, ".".join(reversed(parts)), obj.name)
```

#### 1.3 修改 `ShellComplete.__init__` — 添加 `cache` keyword-only 参数

```python
def __init__(self, cli, ctx_args, prog_name, complete_var, *, cache=None):
    ...
    self.cache = cache
```

#### 1.4 修改 `ShellComplete.get_completions` — 缓存逻辑

```python
def get_completions(self, args, incomplete):
    if self.cache is None:
        # 快速路径：零缓存开销
        ctx = _resolve_context(...)
        obj, incomplete = _resolve_incomplete(ctx, args, incomplete)
        return obj.shell_complete(ctx, incomplete)

    # 快照原始值（_resolve_incomplete 会修改 args）
    cache_args = tuple(args)
    cache_incomplete = incomplete

    # 解析以确定 source_key
    ctx = _resolve_context(...)
    obj, incomplete = _resolve_incomplete(ctx, args, incomplete)
    source_key = _make_source_key(ctx, obj)

    cached = self.cache.lookup(cache_args, cache_incomplete, source_key)
    if cached is not None:
        return cached

    results = obj.shell_complete(ctx, incomplete)
    self.cache.store(cache_args, cache_incomplete, source_key, results)
    return results
```

### 2. `tests/test_shell_completion.py` — 新增 8 个测试

| 测试 | 验证内容 |
|------|---------|
| `test_cache_basic_hit_miss` | 相同 args+incomplete → hit；不同 → miss |
| `test_cache_stats` | stats 正确反映 hits/misses/size/version |
| `test_cache_invalidate` | invalidate 后下次 miss |
| `test_cache_clear` | clear 后 stats 归零 |
| `test_cache_chained_groups` | 链式组兄弟命令变化 → miss |
| `test_cache_dynamic_commands` | 动态 list_commands + invalidate 生效 |
| `test_cache_no_context_leakage` | 不同子组的候选不互相泄漏 |
| `test_cache_optional` | 不传 cache 时行为完全不变 |

## 正确性论证

1. **链式组安全**：args 变化 → 缓存键变化 → 自动 miss。已用子命令不出现在候选中。
2. **动态命令列表安全**：`invalidate()` 清空所有条目 + 递增版本号，下次调用重新计算。
3. **无上下文泄漏**：args tuple 编码了完整的命令树路径，`sub1` 和 `sub2` 的键天然不同。source_key 提供额外安全维度。
4. **修改安全**：args 和 incomplete 在传入 resolve 前已快照为不可变值。
5. **向后兼容**：`cache` 是 keyword-only 参数，默认 None。所有现有代码无需改动。

## 不改动

- `core.py` — 缓存完全在 `ShellComplete` 层面运作
- `__init__.py` — 用户通过 `from click.shell_completion import CompletionCache` 使用
- Shell 子类（`BashComplete` 等）— 继承修改后的 `get_completions`
- 顶层 `shell_complete()` 函数 — 创建时不传 cache，保持兼容
