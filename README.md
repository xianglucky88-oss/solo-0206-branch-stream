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

## 断点移交

`Stream.checkpoint()`（别名 `save_progress()`）返回可跨进程保存的 `bytes`，
`Stream.restore(data)` 用它与源端提供的剩余字节继续读取：

```python
from branch_stream import Stream

stream = Stream()
stream.feed(prefix)                 # 本进程已收到的字节
saved = stream.checkpoint()         # 只保留未确认进度，可写入文件
# ... 旧进程退出 ...
stream = Stream.restore(saved)
stream.feed(remaining_bytes)        # 源端只提供余下的字节
stream.finish()
records = stream.drain()
```

检查点只包含尚未经 `drain()` 确认的内容（未完成的 UTF-8 字符、词元、注释、
引号标签、未闭合的帧与草稿、已提交但未排空的树），因此其大小与接手后的工作量只取决于
尚未完成或尚未确认的部分，与已排空的历史长度无关。断点可落在任意字节处，
包括多字节字符、词元、注释或引号标签中间；续传分块不影响得到的树、树编号、
原文起止位置，以及错误的类别与位置。恢复时默认沿用保存的 `Limits`，
也可用 `Stream.restore(saved, limits=...)` 覆盖。若解析已经报错，检查点仍会带上
错误之前尚未排空的树以及该错误本身；恢复后 `feed()`/`finish()` 继续抛
`RuntimeError`，`drain()` 照常取走已提交的树。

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
