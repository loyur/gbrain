# GLM 系列模型规格(2026-06-23 朱雀方案)

基于 z.ai / 智谱 / HuggingFace / OpenRouter 等官方文档整理。

## 主用模型(zai provider)

### glm-5.2
- **context_length**: 1,000,000 (1M)
- **max_output_tokens**: 131,072 (128K)
- **官方来源**: https://docs.z.ai/guides/llm/glm-5.2
- **thinking 模式**: 是(默认开启,content 可能为空,小 max_tokens 时只输出 reasoning_content)
- **用途**: coding plan 主用,qinglong profile 默认
- **当前 config**(`~/.hermes/config.yaml`): context=1000000, max_output=32768 → **需改 max_output**

### glm-5-turbo
- **context_length**: 200,000 (200K)
- **max_output_tokens**: 131,072 (128K)
- **官方来源**: https://docs.z.ai/guides/llm/glm-5(系列规格);https://openrouter.ai/z-ai/glm-5-turbo(精确数字)
- **thinking 模式**: 是
- **用途**: 主用 default profile fallback
- **当前 config**: context=200000, max_output=32768 → **需改 max_output**

### glm-5-turbo（原 glm-4.7，已迁移合并）
- **context_length**: 200,000(官方四舍五入;HF 实际 max_position_embeddings=202,752)
- **max_output_tokens**: 131,072 (128K)
- **官方来源**: https://docs.z.ai/guides/llm/glm-4.7（glm-4.7 旧链接，已弃用，glm-5-turbo 当前规格见上方）
- **thinking 模式**: 是
- **用途**: daily_info structure audit 主力
- **当前 config**: context=200000, max_output=131072 → **OK,无需改**

## 兜底模型(deepseek provider)

### deepseek-v4-flash
- **context_length**: 1,048,576 (1M)
- **max_output_tokens**: 384,000 (384K,**非** 2^19)
- **官方来源**: https://api-docs.deepseek.com/news/news260424
- **当前 config**: context=1048576, max_output=32768 → **需改 max_output**

### deepseek-v4-pro
- **context_length**: 1,048,576 (1M)
- **max_output_tokens**: 384,000 (384K)
- **官方来源**: https://huggingface.co/blog/deepseekv4
- **当前 config**: context=1048576, max_output=32768 → **需改 max_output**

## 其他 provider 模型

### minimax / MiniMax-M3
- **context_length**: 1,000,000 (1M)
- **max_output_tokens**: **未找到官方 spec**,保守保留 32K
- **官方来源**: NVIDIA / Together AI / Knightli(均确认 1M context,但 max_output 未明确)
- **建议**: 等官方出 spec,生产部署前跑实测确认

### xunfei / astron-code-latest
- **context_length**: 131,072 (128K)
- **max_output_tokens**: 32,768 (32K)
- **官方来源**: https://www.xfyun.cn/doc/spark/CodingPlan.html(对应 DeepSeek-V3.2 子模型)
- **当前 config**: context=131072, max_output=32768 → **OK**

### ollama / bge-m3 (embedding)
- **context_length**: 8,192
- **max_output_tokens**: 不适用(embedding 模型只生成向量)
- **官方来源**: https://huggingface.co/BAAI/bge-m3
- **建议**: 删除 max_output_tokens 字段(或设为占位 0)

### ollama / qwen27b
- **context_length**: 原生 262,144;本机显存约束推荐 131,072
- **max_output_tokens**: 推荐 32,768(社区 havenoammo 跑过 81K)
- **官方来源**: https://huggingface.co/unsloth/Qwen3.6-27B-MTP-GGUF
- **当前 config**(2026-06-24 起): context=131072, max_output=32768,Modelfile=`scripts/model_distillation/ollama_modelfiles/qwen27b.Modelfile`

### opencode-go / kimi-k2.7-code (待新增)
- **context_length**: 262,144 (256K)
- **max_output_tokens**: 131,072 (128K)
- **官方来源**: https://platform.kimi.ai/docs/guide/kimi-k2-7-code-quickstart
- **当前 config**: models 块为空 → **需新增**

## 思考模式行为差异

| model | thinking 模式 | max_tokens=16 时 content |
|---|---|---|
| glm-5.2 | 是 | **空**(全配额给 reasoning) |
| glm-5-turbo | 是 | **空**(全配额给 reasoning) |
| glm-4.7 | 是 | **有内容**("Pong! I'm online...")(reasoning 跑完后还有配额给 content) |

**判断"模型通"靠 HTTP 200 + response 有 reasoning_content,不靠 content 是否非空。**

## 实测响应时间(2026-06-23 健康检查)

| model | HTTP | time |
|---|---|---:|
| glm-5.2 | 200 | 1.88s |
| glm-5-turbo | 200 | 1.43s |
| glm-4.7 | 200 | 12.77s(略慢,fallback 保护) |

## 配置优先级(朱雀建议落地序)

1. **首批无风险**:zai glm-5.2/glm-5-turbo + deepseek 两个 model 的 max_output(4 行改动)
2. **第二批推荐**:ollama hermes-baihu(显存验证)
3. **第三批开放工单**:opencode-go 补 3 个 model
4. **不动**:glm-4.7、astron、bge-m3、MiniMax-M3(M3 等 spec)
