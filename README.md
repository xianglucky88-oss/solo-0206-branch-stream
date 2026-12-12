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

## 多成员 gzip Newick 归档

`branch_stream.gzarchive` 读取由多个标准 gzip 成员拼接而成的 Newick 归档。一棵树可能在所属成员校验完成前就读到分号，也可能横跨多个成员；读取器只在树完整（读到结构分号）**且**它依赖的每个成员都通过 CRC32/ISIZE 校验后才按序交付。

```python
from branch_stream.gzarchive import ArchiveReader, readback_tree

reader = ArchiveReader(budget=64 * 1024)  # 工作内存额度（字节）
with open('forest.gz', 'rb') as handle:
    reader.feed(handle.read())            # feed 分块大小不影响结果
reader.finish()

for tree in reader.drain():
    print(tree.ordinal, tree.read_all_bytes())
    # 原始解压区间
    print(tree.decompressed_start, tree.decompressed_end)
    # 凭压缩定位信息只解压相关成员即可从归档局部取回原始字节
    for piece in readback_tree('forest.gz', tree.locator):
        ...
for diag in reader.diagnostics():
    print(diag)                            # 成员序号、压缩起点、故障类别
```

交付与诊断的保证：

- 每棵树附带原始**解压区间**和 JSON 可序列化的**压缩定位信息**（`Locator`），定位信息列出贡献该树的成员、成员完整压缩字节区间以及所需解压切片；回读只触碰列出的成员，不必解压整个归档。
- 成员损坏时，已经确认的树仍可领取；任何依赖坏成员的树都不会交付。诊断给出成员序号、压缩起点和故障类别，并区分 gzip 截断（头部/deflate/尾部）与 Newick 截断（解压流有效但树未闭合）。
- 消费者可延后领取。即使单个成员或单棵树超过工作内存额度，接收过程仍遵守该额度：内存头放不下时透明溢出到临时文件；只有当预算连一个基本处理单元（压缩窗口、8 字节尾部）都放不下时才抛出 `BudgetExceeded`。
- 改变输入 `feed()` 分块不会改变交付内容、回读内容或诊断——所有解析都由字节级状态机驱动。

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
