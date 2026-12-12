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

## 节点注记

节点可以携带一个结构化的 JSON 注记，语法采用节点注记格式口径：热注记标记 `[&` 紧跟一个 JSON 对象，再以 `]` 闭合。注记位于节点标签之后（无标签内部节点则在右括号之后）、枝长之前；普通 `[...]` 注释不含 `&` 标记，照旧忽略，因此带普通注释的旧档仍可读取。

```python
from branch_stream import parse_one, newick, set_annotation, delete_annotation

root = parse_one(b'(a[&{"k":1,"ok":true}]:0.5, b)inner[&{"z":[null,2]}];')
root.children[0].note          # {'k': 1, 'ok': True}，字段类型原样保留
''.join(newick(root))          # 确定性导出：键排序、紧凑分隔、字面 UTF-8
```

注记必须是 JSON 对象（顶层为数组或值会报错）。扫描器感知 JSON 字符串与括号嵌套，字符串里出现的 `[`、`]` 不会提前闭合注记。无效注记报 `invalid-annotation`，未闭合报 `unclosed-annotation`，同一节点重复注记报 `duplicate-annotation`；出错的树不会交付，错误位置定位到注记起始的原始字节。`Limits.annotation_bytes` 限制单个注记的原始字节跨度（含 `[&` 与 `]` 标记，多字节字符按 UTF-8 字节计），超限报 `annotation-byte-limit`。

树交付后可按节点路径（根为 `()`，子节点为下标元组）不可变地修改或删除注记，并确定性导出。空注记 `{}` 与已删除注记是两种状态：前者导出为 `[&{}]`，后者完全不输出注记跨度。

```python
updated = set_annotation(root, (0,), {'k': [3, 2, 1]})   # 替换该节点注记
pruned = delete_annotation(updated, (1,))                # 删除兄弟节点注记
```

即使注记被切在不同的 `feed` 块内，重读仍还原到同一节点和修改后的字段。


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
