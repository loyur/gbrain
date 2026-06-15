# DOCX 文本提取技术

当收到 .docx 文件需要提取文本内容时（wiki 编译入库前预处理），使用以下方法。

## 方法一（推荐）：unzip + Python XML 解析

```bash
# 解压 docx（本质是 ZIP）到临时目录
unzip -o -q "path/to/file.docx" -d /tmp/docx_extracted/

# 从 word/document.xml 提取纯文本
cat /tmp/docx_extracted/word/document.xml | python3 -c "
import sys, re
from xml.etree import ElementTree as ET

ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
root = ET.fromstring(sys.stdin.read())
text_parts = []

for p in root.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p'):
    parts = []
    for t in p.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t'):
        if t.text:
            parts.append(t.text)
    if parts:
        text_parts.append(''.join(parts))

print('\n'.join(text_parts))
" 2>&1
```

## 方法二：pandoc（需安装）

```bash
# 如果系统有 pandoc
pandoc "path/to/file.docx" -t plain -o /tmp/extracted.txt
cat /tmp/extracted.txt
```

## 注意事项

- .docx 本质是 ZIP 压缩包，内含 XML 文件
- 方法一无额外依赖（unzip + Python 标准库），推荐在 Hermes 环境中使用
- 大文件（>10MB）提取可能较慢，考虑 `head -N` 限制输出
- 提取后注意中文编码（默认 UTF-8，无需额外处理）
