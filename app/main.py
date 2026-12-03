#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 辅助函数：调用 OpenAI 兼容的 Chat Completions 接口出题与讲题。

本模块只做三件事：判断配置是否可用、发请求、把返回的 JSON 归一成题目结构。
题库 / 进度 / 导入导出都由 ``qt_app.start_backend()`` 里的 Flask 蓝图提供，
这里不承载任何路由。

配置来源：``CONFIG`` 由 ``qt_app.start_backend()`` 在启动后端时注入
（与界面侧共用同一个 dict，改完 AI 设置即时生效），本模块不再自己读
config.json，避免两份配置互相打架。
"""
import json
import urllib.error
import urllib.request

from bank import LEGACY_TYPE_NAMES as TYPE_NAMES

# 未注入配置时的兜底（正常流程下 start_backend 会立刻覆盖它）
CONFIG = {"ai": {}}


# ============================ AI ============================
def ai_config_ok():
    ai = CONFIG.get("ai") or {}
    return bool(ai.get("enabled") and ai.get("api_key") and ai.get("base_url"))


def ai_chat(messages, temperature=0.7, json_mode=True):
    ai = CONFIG.get("ai") or {}
    url = ai["base_url"].rstrip("/") + "/chat/completions"
    payload = {"model": ai["model"], "messages": messages, "temperature": temperature}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {ai['api_key']}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=int(ai.get("timeout", 90))) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        # 有的服务不支持 response_format，去掉再试一次
        if json_mode and e.code in (400, 422):
            return ai_chat(messages, temperature, json_mode=False)
        raise RuntimeError(f"AI 接口返回 {e.code}：{detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"连不上 AI 接口：{e.reason}")


def ai_make_exam(qtype, count, topic=""):
    if not ai_config_ok():
        raise RuntimeError("AI 未配置：请在 config.json 里填 ai.api_key（及 base_url / model）")

    # v2.0.2 起随包示例题库已移除、SQLite 通道停用，题库里再没有样例题可参考，
    # 提示词改为一句话说明，让模型按通用风格出题（与移除前的降级文案一致）。
    sample_txt = "（题库中暂无可参考样本）"

    tname = TYPE_NAMES.get(qtype, "单选")
    want_opts = "4 个选项 A/B/C/D" if qtype in (1, 2, 6) else "不需要选项"
    prompt = (
        f"你是华为 AI 认证考试的命题专家。请模仿下面真实题目的风格，"
        f"出 {count} 道{tname}题" + (f"，主题围绕「{topic}」" if topic else "") + "。\n\n"
        f"{sample_txt}\n\n"
        "要求：\n"
        f"1. 每道题 {want_opts}；\n"
        "2. 题干完整、无歧义，选项互斥；\n"
        "3. 答案必须与解析一致；\n"
        "4. 只输出 JSON，不要任何解释性文字。\n\n"
        'JSON 结构：{"questions":[{"title":"题干","options":["选项A内容","选项B内容","选项C内容","选项D内容"],'
        '"answer":["A"],"analysis":"解析"}]}'
    )
    content = ai_chat([{"role": "user", "content": prompt}])
    content = content.strip()
    if content.startswith("```"):
        content = content.split("```")[1]
        content = content[4:] if content.startswith("json") else content
    obj = json.loads(content)
    items = obj.get("questions") or obj.get("data") or []

    out = []
    for i, it in enumerate(items):
        opts = []
        raw = it.get("options") or []
        for j, o in enumerate(raw):
            label = chr(65 + j)
            text = o if isinstance(o, str) else str(o.get("content", o))
            opts.append({"label": label, "side": "L", "content": str(text)})
        ans = it.get("answer") or []
        if isinstance(ans, str):
            ans = [c for c in ans.upper() if c.isalpha()]
        out.append({
            "id": -(i + 1),
            "type": qtype,
            "title": it.get("title", ""),
            "image": "",
            "analysis": it.get("analysis", ""),
            "src": "AI 生成",
            "options": opts,
            "answer": [str(a) for a in ans],
            "pairs": [],
        })
    return out


def ai_explain(qid, question=None):
    if not ai_config_ok():
        raise RuntimeError("AI 未配置：请在 config.json 里填 ai.api_key")
    # 题目由调用方传入（qt_app 会在当前题库里按 id 找好再传进来）；
    # 不再回退查 SQLite —— 该通道自 v2.0.2 起已停用。
    q = question
    if not q:
        raise RuntimeError(f"找不到题目 id={qid}")
    opts = "；".join(f"{o['label']}.{o['content']}" for o in q["options"])
    prompt = (f"请用中文讲解这道华为 AI 认证考试题目，讲清为什么选这个答案、其他选项错在哪，"
              f"控制在 200 字以内。\n\n题目：{q['title']}\n{opts}\n"
              f"正确答案：{''.join(q['answer'])}\n")
    return ai_chat([{"role": "user", "content": prompt}], temperature=0.3, json_mode=False)
