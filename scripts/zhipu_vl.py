#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
Zhipu GLM-4V-Flash 图像识别工具
用法: python3 scripts/zhipu_vl.py <image_path> [prompt]
"""
import base64, json, sys, urllib.request, urllib.error

IMG_PATH = "/Users/loyuruan/.hermes/ef_strip_0.jpg"
ZHIPU_KEY = "0053abe0452e472eb4eb8626dc3f814d.xdF2c3mMG1lEi5iP"
ZHIPU_URL = "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions"
MODEL = "glm-4v-flash"


def describe_image(image_path: str, prompt: str = "描述这张图片的内容，用中文回答。") -> str:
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
