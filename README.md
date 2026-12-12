# solo-0206-branch-stream

用流式解码读取 Newick 的 UTF-8 子集。每个完整树独立发布，可供处理聚类树或层级样本的管线消费。

## 最小示例

```python
from branch_stream import Stream, summarize

stream = Stream()
stream.feed(b"(north")
stream.feed(b":0.3,'south west':2)root;")
stream.finish()
record, = stream.drain()
print(summarize(record.root))
```

使用 `feed(bytes)` 写入任意分块，`drain()` 消费已提交树，`finish()` 宣告输入结束。错误有稳定的类别与 UTF-8 字节位置，错误前提交的树仍能读取。
支持词元、双单引号转义、下划线转空格、非负十进制长度、嵌套的忽略注释、一流多树。叶名和结尾分号必填，允许单叶树。入口由调用方负责及时排空结果。

## 精确归档模式

普通模式把枝长存成二进制 `float`，极小的非零值会变成 `0.0`，重新导出也无法还原原始拼写。归档模式（`exact=True`）不经过浮点：

```python
from branch_stream import Limits, Stream, archive_summary, newick

stream = Stream(Limits(exponent=10**9, number_bytes=64), exact=True)
stream.feed(b"(a:1e-400,b:1.20e-3,c)root;")
stream.finish()
record, = stream.drain()

summary = archive_summary(record, budget="0.0012")
print(summary.total)       # 精确十进制总量，只含已知枝长
print(summary.missing)     # 缺失枝长条数，单独计数，不当作 0
print(summary.relation)    # "greater"：1e-400 使总量略超 0.0012
print(summary.total.to_sparse())   # 紧凑写法，不展开零位
print("".join(newick(record.root)))   # (a:1e-400,b:1.20e-3,c)root;
```

* 每个节点保留 `exact_length`（稀疏十进制数字表）与 `length_text`（原数字拼写，逐字节）；`length` 为 `None`。
* `archive_summary(tree, budget=...)` 只读树；已交付的树可用新预算反复复核（也可用 `summary.check(budget)`）。
* `missing` 与总量分开报告；有缺失枝长的树不会被当成完整树。
* `Limits.exponent` 限制数字拼写中指数的绝对值（默认且至多 `10**9`）；`Limits.number_bytes` 是单个数字的字节上限（默认 4096），在词法阶段即生效，错误码为 `number-limit`。
* 非法数字报 `invalid-length`，位置指向原档字节；坏树或 `finish()` 时未完结的树不交付，之前已完整交付的树仍可 `drain()`。
* 分块方式不影响结果：切点可落在数字、引号或 UTF-8 多字节序列内部。
* 总量用稀疏数字表保存，工作内存与指数的零位跨度无关；`1e1000000000` 与 `1e-1000000000` 相加只需几个数字。需要完整明文时显式调用 `total.to_plain(max_chars)`，超出上限会拒绝展开。

## 拓扑比较

```python
from branch_stream import compare_topologies, parse_one

left = parse_one(b'((a,b),c,d);')
right = parse_one(b'((a,c),b,d);')
comparison = compare_topologies(left, right, rooted=False)
assert comparison.distance == 2 and not comparison.compatible
print(comparison.left_only)
```

比较要求两棵树有相同且唯一的叶标签。迭代后序遍历用叶集位掩码累计子树，并忽略枝长和兄弟顺序。无根模式把绕不同根表示的同一个二分映射到同一侧。冲突见证仅从另一棵树的独有分裂中选取，能区分分裂冲突和兼容的多分叉细化。若两侧各有 `a` 和 `b` 个独有分裂，冲突检查最坏执行 `O(a*b)` 次位掩码判定。

## Linux 验证

项目使用 CPython 3.11.2 标准库。从仓库根目录运行：

```sh
python3 --version
python3 -m unittest discover -s tests -v
```

也可在仓库根目录构建 Debian Bookworm 镜像并运行测试：

```sh
docker build -t solo-0206-branch-stream .
docker run --rm solo-0206-branch-stream
```
