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
