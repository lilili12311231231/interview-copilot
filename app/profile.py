from __future__ import annotations

import re
import time
from pathlib import Path

import httpx

GITHUB_API = "https://api.github.com"
CARD_HEAD = "### 项目："
RESUME_HEAD = "## 简历原文"
PROJECT_HEAD = "## 开源项目"
INTENT_HEAD = "## 求职意向"
TARGET_HEAD = "## 目标岗位"


def extract_text(path: str) -> str:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"找不到简历文件：{p}")
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        return _pdf_text(p)
    if suffix in (".docx", ".doc"):
        return _docx_text(p)
    if suffix in (".md", ".txt", ".markdown"):
        return p.read_text(encoding="utf-8", errors="replace")
    raise ValueError(f"不支持的简历格式：{suffix}（支持 pdf / docx / md / txt）")


def _pdf_text(p: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("读 PDF 需要 pypdf：python -m pip install pypdf") from exc
    reader = PdfReader(str(p))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _docx_text(p: Path) -> str:
    try:
        import docx
    except ImportError as exc:
        raise RuntimeError("读 docx 需要 python-docx：python -m pip install python-docx") from exc
    doc = docx.Document(str(p))
    lines = [para.text.strip() for para in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(dict.fromkeys(cells)))
    return "\n".join(line for line in lines if line)



def fetch_github(user: str, token: str | None = None, top: int = 8,
                 readme_chars: int = 700) -> dict:
    headers = {"User-Agent": "interview-copilot", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token

    with httpx.Client(timeout=30.0, headers=headers, follow_redirects=True) as client:
        info = _json(client, GITHUB_API + "/users/" + user, what="GitHub 用户 " + user)
        url = GITHUB_API + "/users/" + user + "/repos?per_page=100&sort=pushed&type=owner"
        repos = _json(client, url, what=user + " 的仓库列表") or []
        repos = [r for r in repos if not r.get("fork") and not r.get("archived")]
        repos.sort(key=lambda r: (r.get("stargazers_count", 0), r.get("pushed_at") or ""),
                   reverse=True)
        repos = repos[:top]

        cards = []
        for repo in repos:
            readme = ""
            try:
                resp = client.get(GITHUB_API + "/repos/" + repo["full_name"] + "/readme",
                                  headers={**headers, "Accept": "application/vnd.github.raw"})
                if resp.status_code == 200:
                    readme = clean_markdown(resp.text)[:readme_chars]
            except httpx.HTTPError:
                pass
            cards.append({
                "name": repo["name"],
                "full_name": repo["full_name"],
                "url": repo.get("html_url", ""),
                "desc": (repo.get("description") or "").strip(),
                "language": repo.get("language") or "",
                "stars": repo.get("stargazers_count", 0),
                "pushed": (repo.get("pushed_at") or "")[:10],
                "topics": repo.get("topics") or [],
                "readme": readme,
            })
    return {"user": info.get("login", user), "name": info.get("name") or "",
            "bio": info.get("bio") or "", "blog": info.get("blog") or "",
            "company": info.get("company") or "", "location": info.get("location") or "",
            "cards": cards}


def _json(client, url: str, what: str):
    resp = client.get(url)
    if resp.status_code == 404:
        raise RuntimeError(what + " 不存在（检查用户名拼写）")
    if resp.status_code == 403 and "rate limit" in resp.text.lower():
        raise RuntimeError("GitHub 限流了（未登录 60 次/小时）。等一会儿，或设置 GITHUB_TOKEN 环境变量")
    if resp.status_code >= 400:
        raise RuntimeError(what + " 请求失败：HTTP " + str(resp.status_code) + " " + resp.text[:120])
    return resp.json()


FENCE = chr(96) * 3


def clean_markdown(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", text)
    text = re.sub(FENCE + r"[\s\S]*?" + FENCE, " ", text)
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_>|" + chr(96) + r"]+", "", text)
    text = re.sub(r"\n{2,}", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def build_markdown(resume_text: str, gh: dict | None, style: str) -> str:
    parts = [
        "# 候选人资料",
        "",
        "> 由 python -m app profile 生成，可以直接手工编辑。改完重启服务即生效。",
        "> 生成时间：" + time.strftime("%Y-%m-%d %H:%M"),
        "",
    ]
    if gh:
        bits = ["GitHub：" + gh["user"]]
        if gh.get("name"):
            bits.append("姓名：" + gh["name"])
        if gh.get("bio"):
            bits.append("简介：" + gh["bio"])
        if gh.get("blog"):
            bits.append("主页：" + gh["blog"])
        parts += ["## 基本信息", "", "；".join(bits), ""]

    parts += [RESUME_HEAD, "", (resume_text or "").strip() or "（空）", ""]
    parts += [PROJECT_HEAD, ""]
    if not gh or not gh.get("cards"):
        parts += ["（暂无，可用 --github 从 GitHub 拉取）", ""]
    for card in (gh or {}).get("cards", []):
        stack = ", ".join([card["language"]] + [t for t in card["topics"][:4] if t]).strip(", ")
        parts += [
            CARD_HEAD + card["name"] + "  ★" + str(card["stars"]) + " · "
            + (card["language"] or "-") + " · " + (card["pushed"] or "-"),
            "- 链接：" + card["url"],
            "- 一句话：" + (card["desc"] or "（仓库没写描述）"),
            "- 技术栈：" + stack,
            "- README 摘要：" + " ".join(card["readme"].split())[:700],
            "",
        ]
    return "\n".join(parts).rstrip() + "\n"


def load_profile(path: Path) -> dict:
    if not path.exists():
        return {"resume": "", "cards": [], "intent": {}, "target": "", "path": str(path)}
    raw = path.read_text(encoding="utf-8", errors="replace")
    target = ""
    if TARGET_HEAD in raw:
        target = raw.split(TARGET_HEAD, 1)[1].split("\n## ", 1)[0].strip()

    resume = ""
    if RESUME_HEAD in raw:
        tail = raw.split(RESUME_HEAD, 1)[1]
        resume = tail.split(PROJECT_HEAD, 1)[0].strip()

    intent: dict[str, str] = {}
    if INTENT_HEAD in raw:
        block = raw.split(INTENT_HEAD, 1)[1].split("\n## ", 1)[0]
        for line in block.splitlines():
            line = line.strip().lstrip("-").strip()
            if "：" in line:
                k, v = line.split("：", 1)
                if v.strip():
                    intent[k.strip()] = v.strip()

    cards = []
    if PROJECT_HEAD in raw:
        body = raw.split(PROJECT_HEAD, 1)[1]
        chunks = re.split(r"^" + re.escape(CARD_HEAD), body, flags=re.M)[1:]
        for chunk in chunks:
            lines = chunk.splitlines()
            if not lines:
                continue
            card = {"name": lines[0].strip().split("  ")[0].strip(), "url": "", "desc": "",
                    "stack": "", "readme": "", "raw": chunk}
            for line in lines[1:]:
                line = line.strip()
                if line.startswith("- 链接："):
                    card["url"] = line[len("- 链接："):].strip()
                elif line.startswith("- 一句话："):
                    card["desc"] = line[len("- 一句话："):].strip()
                elif line.startswith("- 技术栈："):
                    card["stack"] = line[len("- 技术栈："):].strip()
                elif line.startswith("- README 摘要："):
                    card["readme"] = line[len("- README 摘要："):].strip()
            cards.append(card)
    return {"resume": resume, "cards": cards, "intent": intent, "target": target,
            "path": str(path)}


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#._-]{1,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")

# 口语提问里的高频虚词二元组：不携带技术语义，不过滤会让口语化方法论卡片抢走硬件/代码题
_STOP_BIGRAMS = {
    "这个", "那个", "什么", "怎么", "怎样", "如何", "时候", "时侯", "然后", "就是", "可以",
    "能不", "不能", "是不", "不是", "没有", "有没", "一个", "一下", "一些", "一点", "一般",
    "我们", "你们", "他们", "自己", "这边", "那边", "如果", "因为", "所以", "但是", "或者",
    "还是", "而且", "以及", "的话", "来说", "觉得", "知道", "需要", "注意", "问题", "情况",
    "东西", "方面", "主要", "具体", "简单", "详细", "讲一", "说一", "谈一", "聊一", "看一",
    "刚才", "提到", "之前", "做过", "了解", "为什", "是什", "的时", "有什", "在哪", "哪些",
    "哪个", "跟那", "和你", "跟你", "你这", "你在", "里面", "上面", "下面", "过程", "考虑",
    "实现", "使用",
}

_NON_PROJECT_PREFIXES = (
    "hw-", "fae-", "c-", "linux-", "qa-", "cvte-", "manager-", "personality-", "power-board-", "bms-ntc",
)


def tokens(text: str) -> set:
    text = (text or "").lower()
    out: set[str] = set()
    for t in _TOKEN_RE.findall(text):
        low = t.lower()
        if len(low) >= 2:
            out.add(low)
        if "-" in low or "_" in low or "/" in low:
            parts = [p for p in re.split(r"[-_/]+", low) if len(p) >= 2]
            out.update(parts)
            if len(parts) >= 2:
                out.add(parts[0] + "-" + parts[1])
                out.add(parts[0] + parts[1])
    for run in _CJK_RE.findall(text):
        for i in range(max(0, len(run) - 1)):
            bg = run[i:i + 2]
            if bg not in _STOP_BIGRAMS:
                out.add(bg)
    return out


def card_text(card: dict) -> str:
    return " ".join([card.get("name", ""), card.get("desc", ""), card.get("stack", ""),
                     card.get("readme", "")])


def is_project_card(card: dict) -> bool:
    name = (card.get("name") or "").lower()
    if not name or name.startswith(_NON_PROJECT_PREFIXES):
        return False
    return len(card_text(card)) >= 150


VAGUE_REFS = ("这个项目", "该项目", "这套系统", "这块板", "刚才那个", "上一个项目", "你刚说", "继续说", "展开讲", "展开说")


def select_relevant(cards: list, question: str, k: int = 2, prefer: list | None = None) -> list:
    if not cards:
        return []
    q = tokens(question)
    prefer = set(prefer or [])
    try:
        from . import embed as embed_mod
        sem = embed_mod.similarities(question) or {}
    except Exception:  # noqa: BLE001
        sem = {}
    scored = []
    for card in cards:
        body = card_text(card)
        if len(body) < 150:     # 空壳仓库（只有一句话）不参与检索，避免抢走匹配
            continue
        c = tokens(body)
        title_c = tokens((card.get("desc") or "") + " " + (card.get("stack") or ""))
        score = (len(q & c) + 0.45 * len(q & title_c)) / (1 + len(c) ** 0.35)
        if any(w in question for w in ("调试", "踩坑", "最难", "排查", "定位", "故障", "偶发", "时好时坏", "间歇")) and \
                any(w in body for w in ("踩坑", "调试", "排查", "定位", "偶发", "时好时坏")):
            score += 0.55
        if card.get("name", "") and card["name"].lower() in (question or "").lower():
            score += 0.5
        if card.get("name") in prefer and is_project_card(card) and any(w in question for w in VAGUE_REFS):
            # 只有明确指代「这个项目/这块板/继续说」且上一张确实是真实项目卡，才加延续权重
            score += 0.4
        if sem:
            s = sem.get(card.get("name", ""), 0.0)
            score += 1.2 * max(0.0, min(1.0, (s - 0.35) / 0.4))   # 语义分归一到 0~1
        scored.append((score, card))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [card for score, card in scored[:k] if score > 0]
