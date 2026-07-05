---
title: "《深入理解计算机系统 (第3版)》读书笔记"
type: "compiled"
domain: "reading"
category: "科技前沿"
sources:
  - "https://book.douban.com/subject/26912767/"
  - "http://www.baidu.com/link?url=vp82TfT4APY-cUiDzS2GzebozizeUsTI6N-iX7v3KxDVQlZUvMO3lxy1d91VegOwwm_jhD9mpAHn_xMmyvKyQa"
  - "http://www.baidu.com/link?url=257BQRNbndXPUpzXo8oGZzp1P2WjyDe7gmzzu2sYnddf1Pwdk-xz1PyYHvKBKZyFgRV9n8FudBpR4HI7ZHkBp_"
  - "http://www.baidu.com/link?url=vp82TfT4APY-cUiDzS2GzcYJpvOjDT30RreSdB3ykvalnvgHHS4DjG26s46knBEqpkYa3u_c2_rFeIXoepNGC7rXpPGUZwykhYdacxdVdzq"
  - "http://www.baidu.com/link?url=vp82TfT4APY-cUiDzS2GzcYJpvOjDT30RreSdB3ykvcLovP0_Y3hEhRUvfWVVGttCTqCK0BTUO3asyAjurpbqbe3JOAprBkGV9-btUvmZ8C"
  - "http://www.baidu.com/link?url=Qa9x8LGHwqRGS53C7izERbBX1kS3nTG2E2a7mxJuLoO9SrfXfnlWkQ8aV1ieXv-8"
provenance: {"compiled_at": "2026-06-24T05:23:16+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 60177.85, "model": "astron-code-latest",
        "ok": true, "provider": "xunfei"}], "llm_provider": "xunfei", "raw_file": "macraw/reading/reading-websearch-深入理解计算机系统-第3版-2026-05-12.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-24"
updated: "2026-06-24"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
ingestedAt: "2026-05-12T14:21:37+00:00"
sourcePath: "https://book.douban.com/subject/26912767/"
sourceType: "websearch"
updatedAt: "2026-05-12T14:21:37+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 《深入理解计算机系统 (第3版)》读书笔记

## 摘要
> 这是一本从程序员视角出发，深入剖析计算机硬件、操作系统与应用程序之间如何协同工作的经典之作，帮助读者理解整个计算机系统的全貌，从而编写出更高效、更可靠的程序。

## 关键信息
### 核心观点
- **信息即“位+上下文”**：系统中所有的信息——包括磁盘文件、内存中的程序和数据、网络上传送的数据——本质上都是由一串比特（0和1）表示的。区分不同数据对象的唯一方法，是我们读取这些数据对象时的上下文。同一个字节序列，在不同的上下文中可能被解释为整数、浮点数、指令或字符。
- **编译系统将源程序转化为可执行文件**：一个C语言源程序需要经过预处理、编译、汇编和链接四个阶段，才能转化为可执行目标文件。理解编译系统如何工作，有助于优化程序性能、理解链接时出现的错误，以及避免缓冲区溢出等安全漏洞。
- **存储层次结构是性能的关键**：计算机系统采用层次化的存储结构，从寄存器、多级高速缓存（L1/L2/L3）、主存到磁盘，访问速度逐级下降，容量逐级上升。核心思想是：每一层存储器都作为下一层存储器的高速缓存。利用程序的局部性原理，合理使用高速缓存可以极大提升应用程序的性能。
- **操作系统通过抽象管理硬件**：操作系统在应用程序和硬件之间插入一层软件，提供三个关键抽象：进程（对处理器、主存和I/O设备的抽象）、虚拟内存（对主存和I/O设备的抽象）和文件（对I/O设备的抽象）。这些抽象使得应用程序无需关心底层硬件的具体细节，同时防止硬件被失控的程序滥用。
- **并发与并行是提升性能的核心手段**：并发是指系统同时具有多个活动，并行则是利用并发使系统运行得更快。计算机系统在三个层次上实现并行：线程级并发（多核处理器、超线程）、指令级并行（流水线技术、超标量处理器）和单指令多数据并行（SIMD）。理解这些层次有助于编写充分利用硬件能力的程序。
- **Amdahl定律指导系统性能优化**：Amdahl定律指出：当我们对系统的某个部分加速时，其对系统整体性能的影响取决于该部分的重要性和加速程度。即使将某个部分的性能提升到极致，整体性能的提升也受限于该部分在总执行时间中的占比。这提醒我们，优化应聚焦于系统中的瓶颈部分。
- **虚拟内存为每个进程提供独立的内存视图**：虚拟内存为每个进程提供了一个假象，即每个进程都在独占地使用主存。每个进程看到的虚拟地址空间结构一致，包括代码区、全局数据区、运行时堆、共享库映射区、用户栈和内核虚拟内存。这种抽象简化了内存管理，同时提供了进程间的隔离保护。

### 金句摘录
> "系统中所有的信息——包括磁盘文件、内存中的程序、内存中存放的用户数据以及网络上传送的数据——都是由一串比特表示的。"（来源：来源1）

> "区分不同数据对象的唯一方法是我们读到这些数据对象时的上下文。"（来源：来源1）

> "进程是操作系统对一个正在运行的程序的一种抽象。"（来源：来源1）

> "虚拟内存：一个抽象概念，它为每个进程提供了一个假象，即每个进程都在独占地使用主存。"（来源：来源1）

> "文件就是字节序列。"（来源：来源1）

> "每个 I/O 设备，包括磁盘、键盘、显示器，甚至网络，都可以看成是文件。"（来源：来源1）

> "当我们对系统的某个部分加速时，其对系统整体性能的影响取决于该部分的重要性和加速程度。"（来源：来源1）

> "并发(concurrency)：一个同时具有多个活动的系统；并行（parallelism)：用并发来使一个系统运行得更快。"（来源：来源1）

> "上一层的存储器作为低一层存储器的高速缓存。"（来源：来源1）

> "操作系统：应用程序和硬件之间插入的一层软件，所有应用程序对硬件的操作尝试都必须通过操作系统。"（来源：来源1）

> "一个进程实际上可以由多个称为线程的执行单元组成，每个线程都运行在进程的上下文中，并共享同样的代码和全局数据。"（来源：来源1）

> "内核不是一个独立的进程，相反，内核是系统管理全部进程所用代码和数据结构的集合。"（来源：来源4）

### 个人感悟
- 这本书让我深刻理解了计算机系统的各个层次是如何协同工作的，从硬件到软件，从底层到上层，形成了一个完整的生态系统。
- 特别是关于存储层次结构和虚拟内存的部分，让我明白了为什么有时候程序会慢，以及如何通过优化来提升性能。
- Amdahl定律提醒我，在做性能优化时，不能只盯着某一个点，而要考虑整体的效率，找到真正的瓶颈所在。
- 并发和并行的概念也很重要，特别是在多核时代，如何有效地利用多线程来提高程序的执行效率是一个值得深入研究的话题。

## 来源锚点

- [S1] reading-websearch-深入理解计算机系统-第3版-2026-05-12 — `macraw/reading/reading-websearch-深入理解计算机系统-第3版-2026-05-12.md` — 原始分类：科技前沿

## 板块归类
科技前沿

## 时间线

### 自动提取时间线

- 2017-01-01 — 2017-01-01 17:57（来源：[S1] reading-websearch-深入理解计算机系统-第3版-2026-05-12）
- 2025-09-02 — 2025-09-24 08:38（来源：[S1] reading-websearch-深入理解计算机系统-第3版-2026-05-12）

## 关联知识

### 自动交叉链接

- 领域索引: [[reading/index|READING 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
