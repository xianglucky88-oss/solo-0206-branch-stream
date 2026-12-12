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

## JSON 数组归档

归档服务把多棵树放在一个持续传输的 JSON 数组里，元素形如
`{"newick": "(a,b);", "rooted": true}`，`rooted` 可省略（缺省为 `None`，与显式
`false` 区分）。`ArchiveStream` 只在确认元素边界后按序交付：

```python
from branch_stream import ArchiveStream, ArchiveTree, ElementDiagnostic

stream = ArchiveStream()
stream.feed(b'[{"newick":"a;"}, {"newick":"(b,;"}, {"newick":"c;"}]')
stream.finish()
for record in stream.drain():
    if isinstance(record, ArchiveTree):
        ...  # record.root, record.rooted, record.start, record.end
    elif isinstance(record, ElementDiagnostic):
        ...  # record.scope, record.code, record.start（元素原始字节起点）
```

两类错误严格区分：

- **容器错误（`scope='container'`）**：元素不是对象、缺少或写错 `newick` /
  `rooted` 字段、出现未知字段或重复字段、超出 JSON 嵌套深度或单元素字节额度。
  该元素被拒绝，但仍会跑完外层语法到边界，后续合法元素继续领取。
- **内嵌树错误（`scope='tree'`）**：Newick 本身不合法，`code` 取 Newick 解析器的
  错误码，`inner_position` 是负载内的相对字节位置。
- **外层 JSON 损坏或截断**是致命错误：抛出 `ParseError` 并关闭流，错误位置指向首个
  出错字节；EOF 处截断时指向文件结束位置。抛出前已确认的元素仍可 `drain()`。

每条记录的 `start`/`end` 是元素在外层输入中的闭区间字节位置（含多字节 UTF-8 的全部
字节），`raw_bytes` 是元素占用的计费字节数（元素内部空白不计）。`Limits` 新增
`json_depth`、`element_bytes`、`memory` 三个额度：前两者按元素拒绝，`memory` 是
覆盖在途解析与未排空结果的全局字节预算，超出即致命；`drain()` 会退还已领取部分。
分块方式不影响任何已确认结果。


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
