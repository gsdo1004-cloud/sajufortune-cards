# -*- coding: utf-8 -*-
"""내 스레드 글에 달린 댓글에 답글 달기 — **반자동** (2026-07-27 신설).

왜 반자동인가
-------------
인스타 계정이 **자동 댓글로 이미 제재**를 받았다(링크 자동댓글 대량 살포).
스레드에서 같은 실수를 하면 이 계정도 잃는다. 그래서 기본값은 초안 출력이고,
`--send` 를 명시해야만 실제로 나간다. 하루 상한도 둔다.

권한
----
Threads 문서: "스레드에 답글을 달려면 **루트 게시물의 소유자**이거나
threads_keyword_search / threads_manage_mentions 권한을 보유해야 한다."
→ **내 글에 달린 댓글은 내가 소유자라 추가 권한이 필요 없다.** 지금 토큰으로 된다.
(남의 글에 답글을 다는 것은 별개 — 그건 keyword_search 승인이 필요하고, 하지 않는다.)

실행:
  python threads_replies.py                 # 초안만 출력(기본)
  python threads_replies.py --send          # 실제 발송
  python threads_replies.py --limit 5
환경변수: THREADS_ACCESS_TOKEN, THREADS_USER_ID, (GEMINI_API_KEY / _PAID)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import requests

import llm_fallback as llm

BASE = Path(__file__).resolve().parent
STATE = BASE / "threads_replied.json"
DRAFTS = BASE / "threads_reply_drafts.md"   # 초안 확인용(레포에 커밋 → 휴대폰에서도 열람)
GRAPH = "https://graph.threads.net/v1.0"

DAILY_CAP = 10          # 하루 상한. 이걸 넘기면 자동화 신호가 커진다
LOOKBACK_POSTS = 8      # 최근 글 몇 개까지 훑을지

# 🚨 발송 정지 (2026-07-27)
# reply_to_id 로 특정 댓글에 답글을 달았는데 **엉뚱한 글 아래에 달렸다.**
# API 는 성공(post 18107137718081744)을 돌려줬지만, 실제로는 @majest7 의 댓글이 아니라
# 그날 발행된 띠별운세 글에 붙었다(--inspect 로 확인).
# 원인을 찾고 **발송 후 위치 검증**을 붙이기 전까지 발송을 막는다.
# 초안 생성(--inspect / 기본 모드)은 안전하므로 그대로 쓸 수 있다.
# 해제 조건: ① reply_to_id 동작 재확인 ② 발송 직후 replied_to 조회로 위치 검증 ③ 1건 수동 확인
SEND_DISABLED = True

# 답하지 않는 댓글 — 정치·종교·비방·광고는 건드리지 않는다. 잘못 답하면 계정이 다친다.
SKIP_WORDS = ["정치", "대통령", "좌파", "우파", "종교", "교회", "절에", "목사", "스님",
              "사기", "환불", "고소", "신고", "광고", "홍보", "디엠", "DM", "http"]

PROMPT = """스레드(SNS)에서 내 글에 달린 댓글에 답글을 단다. 자연스러운 답글 한 줄을 써라.

내 글: {post}
받은 댓글: {comment}

규칙:
- **말투는 상대에 맞춘다: {tone}**
  스레드가 반말 문화여도, 존댓말로 말 건 사람에게 반말로 답하면 무례하게 읽힌다.
- 한 문장, 길어도 두 문장. 길면 영업 티가 난다.
- 댓글 내용에 실제로 반응해라. "감사합니다" 같은 복사붙여넣기 답변 금지.
- 운세를 단정하지 마라("무조건 잘 된다" 금지). 그날 흐름 정도로만.
- 링크·해시태그·이모지 남발 금지. 이모지는 써도 하나까지.
- 사주를 팔려고 들지 마라. 궁금해하면 프로필 얘기만 한 번 꺼낼 수 있다.
- 결과 문장만 출력한다."""


def log(m: str):
    print(f"[replies] {m}", flush=True)


def _env():
    import os
    return os.environ["THREADS_USER_ID"], os.environ["THREADS_ACCESS_TOKEN"]


def _done() -> set:
    try:
        return set(json.loads(STATE.read_text(encoding="utf-8"))["ids"])
    except Exception:
        return set()


def _mark(reply_id: str, text: str):
    d = {"ids": [], "log": []}
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        pass
    d.setdefault("ids", []).append(reply_id)
    d.setdefault("log", []).append(
        {"at": dt.datetime.now().isoformat(timespec="seconds"),
         "reply_to": reply_id, "text": text})
    d["ids"] = d["ids"][-500:]
    d["log"] = d["log"][-150:]
    STATE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def my_posts(uid: str, tok: str) -> list[dict]:
    r = requests.get(f"{GRAPH}/{uid}/threads", timeout=30, params={
        "fields": "id,text,timestamp", "limit": LOOKBACK_POSTS,
        "access_token": tok})
    return r.json().get("data", [])


def replies_of(media_id: str, tok: str) -> list[dict]:
    r = requests.get(f"{GRAPH}/{media_id}/replies", timeout=30, params={
        "fields": "id,text,username,timestamp,is_reply_owned_by_me",
        "access_token": tok})
    j = r.json()
    if "error" in j:
        log(f"[WARN] 댓글 조회 실패({media_id}): "
            f"{str(j['error'].get('message'))[:80]}")
        return []
    return j.get("data", [])


POLITE_MARKS = ["습니다", "습니까", "세요", "예요", "에요", "네요",
                "십니다", "시네요", "인가요", "나요", "군요", "겠어요", "해요"]


def _tone_of(comment: str) -> str:
    """상대가 존댓말이면 존댓말로 받는다. 이걸 안 맞추면 답글이 무례해진다."""
    if any(m in comment for m in POLITE_MARKS):
        return "상대가 존댓말을 썼다. **존댓말로 답해라.** 다만 딱딱한 문어체 말고 " \
               "부드러운 구어체('~네요', '~해요')로."
    return "상대가 반말이거나 짧게 썼어도 **존댓말로 답해라.** 부드러운 구어체로. (2026-12-28 choi 지시)"


def draft(post_text: str, comment: str) -> str | None:
    t = llm.ask(PROMPT.format(post=post_text[:180], comment=comment[:180],
                              tone=_tone_of(comment)),
                max_tokens=300, temperature=0.9)
    if not t:
        return None
    t = re.sub(r"[#*`]", "", t).strip().strip('"')
    # 로컬 폴백(qwen2.5)은 한자가 샌다 — 그대로 나가면 자동 생성물 티가 크게 난다
    if re.search(r"[一-鿿぀-ヿ]", t) or len(t) > 120:
        log("[GATE] 답글 초안 폐기(외국 문자 또는 과다 길이)")
        return None
    return t


def send_reply(uid: str, tok: str, reply_to_id: str, text: str) -> str:
    j = requests.post(f"{GRAPH}/{uid}/threads", timeout=30, data={
        "media_type": "TEXT", "text": text,
        "reply_to_id": reply_to_id, "access_token": tok}).json()
    cid = j.get("id")
    if not cid:
        raise SystemExit(f"[FAIL] reply container: {j}")
    time.sleep(3)
    j = requests.post(f"{GRAPH}/{uid}/threads_publish", timeout=30, data={
        "creation_id": cid, "access_token": tok}).json()
    pid = j.get("id")
    if not pid:
        raise SystemExit(f"[FAIL] reply publish: {j}")
    return pid


def _inspect(uid: str, tok: str):
    """답글이 실제로 존재하는데 화면에 안 보이는 경우가 있다(카운트 2, 목록 0).
    숨김(hide_status)인지, 아예 없는지, permalink 는 뭔지를 그대로 찍어 본다."""
    for p in my_posts(uid, tok)[:3]:
        print("=" * 56)
        print(f"[내 글] {(p.get('text') or '')[:60]}")
        r = requests.get(f"{GRAPH}/{p['id']}/replies", timeout=30, params={
            "fields": "id,text,username,timestamp,hide_status,has_replies,"
                      "is_reply_owned_by_me,permalink",
            "reverse": "false", "access_token": tok})
        j = r.json()
        if "error" in j:
            print(f"  [ERR] {json.dumps(j['error'], ensure_ascii=False)[:200]}")
            continue
        data = j.get("data", [])
        print(f"  답글 {len(data)}건")
        for c in data:
            print(f"   - @{c.get('username')} | hide={c.get('hide_status')} "
                  f"| mine={c.get('is_reply_owned_by_me')}")
            print(f"     {(c.get('text') or '')[:70]}")
            print(f"     {c.get('permalink','')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--send", action="store_true", help="실제 발송(기본은 초안만)")
    ap.add_argument("--limit", type=int, default=DAILY_CAP)
    ap.add_argument("--inspect", action="store_true",
                    help="최근 글의 답글 상태를 그대로 출력(숨김 여부 진단)")
    a = ap.parse_args()

    uid, tok = _env()
    if a.inspect:
        return _inspect(uid, tok)
    if a.send and SEND_DISABLED:
        log("[정지] 발송이 막혀 있습니다 — 답글이 엉뚱한 글에 달리는 문제 미해결. "
            "초안만 출력합니다. (해제: SEND_DISABLED = False)")
        a.send = False
    done = _done()
    posts = my_posts(uid, tok)
    log(f"최근 글 {len(posts)}개 확인")

    n, drafts = 0, []
    for p in posts:
        if n >= a.limit:
            break
        for c in replies_of(p["id"], tok):
            if n >= a.limit:
                break
            rid, ctext = c.get("id"), (c.get("text") or "").strip()
            if not rid or not ctext or rid in done:
                continue
            if c.get("is_reply_owned_by_me"):
                continue                      # 내가 쓴 답글에 또 답하지 않는다
            if any(w in ctext for w in SKIP_WORDS):
                log(f"[SKIP] 민감/광고 댓글 — 건드리지 않음: {ctext[:24]}")
                continue
            d = draft(p.get("text", ""), ctext)
            if not d:
                continue
            print("-" * 52)
            print(f"@{c.get('username','?')}: {ctext[:70]}")
            print(f"  → {d}")
            drafts.append({"user": c.get("username", "?"), "comment": ctext,
                           "draft": d, "post": (p.get("text") or "")[:60],
                           "reply_id": rid})
            if a.send:
                pid = send_reply(uid, tok, rid, d)
                _mark(rid, d)
                log(f"발송: {pid}")
                time.sleep(8)
            n += 1
    print("-" * 52)
    # 초안을 파일로도 남긴다 — Actions 로그를 뒤지는 건 불편하다.
    # 레포에 커밋되므로 휴대폰에서도 GitHub 앱으로 바로 볼 수 있다.
    if drafts:
        md = [f"# 스레드 답글 초안 — {dt.date.today()}", "",
              f"{'발송 완료' if a.send else '**초안만. 보내려면 send=true 로 다시 실행**'}", ""]
        for d in drafts:
            md += [f"### @{d['user']}",
                   f"- 내 글: {d['post']}…",
                   f"- 댓글: {d['comment']}",
                   f"- **답글안: {d['draft']}**", ""]
        DRAFTS.write_text("\n".join(md), encoding="utf-8")
        log(f"초안 파일: {DRAFTS.name}")

    if not a.send:
        log(f"[초안] {n}건 — 발송하지 않았습니다. 실제로 보내려면 --send")
    else:
        log(f"발송 완료 {n}건 (상한 {a.limit})")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
