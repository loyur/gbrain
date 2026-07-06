#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
Zhipu GLM 调用工具
用法: python3 scripts/zhipu_vl.py <image_path> [prompt]
"""
import base64, json, os, sys, urllib.request, urllib.error

IMG_PATH = "/Users/loyuruan/.hermes/ef_strip_0.jpg"
ZHIPU_KEY = os.environ.get("GLM_API_KEY", "").strip()
ZHIPU_URL = (os.environ.get("GLM_BASE_URL", "https://open.bigmodel.cn/api/coding/paas/v4")).rstrip("/") + "/chat/completions"
MODEL = os.environ.get("GLM_VL_MODEL", "glm-5-turbo").strip()


def describe_image(image_path: str, prompt: str = "描述这张图片的内容，用中文回答。") -> str:
    if not ZHIPU_KEY:
        raise RuntimeError("GLM_API_KEY is required")

    with open(image_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()

    payload = {
        "model": MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}}
            ]
        }]
    }
    # glm-5-turbo 是 reasoning 模型，关闭思考。复用 rainevo 统一配置。
    try:
        from skills.rainevo.core.llm_config import apply_reasoning_payload
        apply_reasoning_payload(payload, MODEL)
    except ImportError:
        if "glm-5" in MODEL.lower():
            payload["thinking"] = {"type": "disabled"}

    req = urllib.request.Request(
        ZHIPU_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {ZHIPU_KEY}",
            "Content-Type": "application/json"
        }
    )

    with urllib.request.urlopen(req, timeout=30) as r:
        resp = json.loads(r.read().decode())
        return resp["choices"][0]["message"]["content"]


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else IMG_PATH
    prompt = sys.argv[2] if len(sys.argv) > 2 else "描述这张图片，用中文回答。"
    result = describe_image(path, prompt)
    print(result)
