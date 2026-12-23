#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交互式抖音号解析：打开有头浏览器，用户手动完成验证+搜索，脚本捕获结果。

用法：
    python dy_resolve_interactive.py <抖音号>

流程：
    1. 打开 Edge（有头，你能看到）
    2. 自动在搜索框输入抖音号并回车
    3. 如果弹出验证码，你手动完成滑块
    4. 脚本持续捕获搜索结果，找到 sec_uid 后写入 dy_resolved.json 并提示
"""
import json
import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

import runtime_paths as _rp
HERE = _rp.DATA_DIR
PROFILE = os.path.join(HERE, "_browser_profile")
OUT = os.path.join(HERE, "dy_resolved.json")
TARGET = sys.argv[1].strip() if len(sys.argv) > 1 else ""


def find_users(data, target=""):
    """递归找 (sec_uid, nickname, unique_id) 三元组。

    短抖音号走 search/sug 联想接口，字段是 rich_sug_sec_uid，
    抖音号本身在 rich_sug_word 里，需结合对象内容判断。
    """
    out = []
    def walk(o):
        if isinstance(o, dict):
            sec = (o.get("sec_uid") or o.get("secUid") or o.get("rich_sug_sec_uid"))
            if isinstance(sec, str) and sec.startswith("MS4wLjABAAAA"):
                uid = str(o.get("rich_sug_short_id") or o.get("unique_id") or
                          o.get("short_id") or o.get("sug_short_id") or "")
                nick = o.get("nickname") or o.get("rich_sug_nickname") or ""
                # 只认抖音号严格相等；sug 响应会回显搜索词，不能用JSON包含匹配
                if target and uid.strip().lstrip("@") == target:
                    out.insert(0, (sec, nick, uid))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o[:50]:
                walk(v)
    walk(data)
    return out


def main():
    if not TARGET:
        print("用法: python dy_resolve_interactive.py <抖音号>")
        return 1
    import creator_capture as cap
    from selenium import webdriver
    from selenium.webdriver.edge.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys

    opt = Options()
    opt.add_argument(f"--user-data-dir={PROFILE}")
    opt.add_argument("--start-maximized")
    opt.add_experimental_option("excludeSwitches", ["enable-automation"])

    print("=" * 60)
    print(f"交互式解析抖音号: {TARGET}")
    print("=" * 60)
    print("即将打开 Edge 并自动输入抖音号搜索。")
    print("★ 如果弹出滑块验证码，请手动完成（脚本会等待）。")
    print("★ 找到结果后会自动保存，你可以关掉浏览器。")
    print("-" * 60)

    driver = webdriver.Edge(options=opt)
    all_captured = []
    result = None
    try:
        cap.install_hook(driver, ["/aweme/", "search", "/user/"])
        driver.get("https://www.douyin.com/")
        time.sleep(4)
        # 找搜索框，用 Keys.ENTER 真正回车
        inp = None
        for sel in ('input[placeholder*="搜索"]', 'input[type="text"]', 'input'):
            try:
                cand = driver.find_elements(By.CSS_SELECTOR, sel)
                if cand:
                    inp = cand[0]
                    break
            except Exception:
                pass
        if inp:
            inp.click()
            inp.clear()
            inp.send_keys(TARGET)
            time.sleep(0.5)
            inp.send_keys(Keys.ENTER)
            print("已输入并回车，请在浏览器中完成验证码（如需）...", flush=True)
            # 主动点「用户」tab（截图证明用户结果在这里）
            time.sleep(3)
            try:
                tabs = driver.find_elements(By.XPATH,
                    "//*[self::span or self::div or self::a][normalize-space(text())='用户']")
                for t in tabs:
                    try:
                        t.click()
                        print("已点击「用户」tab", flush=True)
                        break
                    except Exception:
                        pass
            except Exception:
                pass
        else:
            print("找不到搜索框，请手动在浏览器里搜索:", TARGET, flush=True)

        deadline = time.time() + 180  # 3 分钟，够手动验证
        last_tick = 0
        while time.time() < deadline:
            items = cap.drain_captured(driver)
            for it in items:
                all_captured.append(it)
                url = it.get("url", "")
                # 只从搜索联想接口取（短抖音号走 sug），避免推荐流误判
                if "search/sug" not in url and "general/search/single" not in url:
                    continue
                users = find_users(it.get("data") or {}, TARGET)
                # 只认抖音号精确匹配（sug 的 rich_sug_word 就是抖音号）
                for sec, nick, uid in users:
                    if uid == TARGET:
                        result = {"sec_uid": sec, "nickname": nick,
                                  "unique_id": uid, "douyin_id": TARGET,
                                  "source": "search_sug"}
                        break
                if result:
                    break
            if result:
                break
            # DOM 兜底：用户卡片上直接显示抖音号，往上找 /user/ 链接
            try:
                dom_result = driver.execute_script("""
                    var target = arguments[0];
                    var out = null;
                    var all = document.querySelectorAll('*');
                    for (var i=0; i<all.length && !out; i++) {
                        var el = all[i];
                        if (el.children.length===0 && el.textContent &&
                            el.textContent.indexOf(target)>=0) {
                            var p = el;
                            for (var j=0; j<8 && p; j++) {
                                if (p.tagName==='A' && p.href &&
                                    p.href.indexOf('/user/')>=0 &&
                                    p.href.indexOf('/self')<0) {
                                    var m = p.href.match(/\\/user\\/(MS4wLjABAAAA[^\\/?]+)/);
                                    if (m) { out = {sec_uid: m[1], href: p.href}; break; }
                                }
                                p = p.parentElement;
                            }
                        }
                    }
                    return out;
                """, TARGET)
                if dom_result and dom_result.get("sec_uid"):
                    result = {"sec_uid": dom_result["sec_uid"], "nickname": "",
                              "unique_id": TARGET, "douyin_id": TARGET,
                              "source": "dom"}
                    break
            except Exception:
                pass
            tick = int(time.time())
            if tick - last_tick >= 20:
                print(f"  等待中... 剩余 {int(deadline - time.time())}s "
                      f"(已捕获 {len(all_captured)} 个接口)", flush=True)
                last_tick = tick
            time.sleep(2)

        # 无论成功失败都保存完整捕获，便于分析真实结构
        with open(os.path.join(HERE, "_dy_debug.json"), "w", encoding="utf-8") as fh:
            json.dump([{"url": i.get("url", ""), "data": i.get("data")}
                       for i in all_captured], fh, ensure_ascii=False, indent=2)

        if result:
            with open(OUT, "w", encoding="utf-8") as fh:
                json.dump(result, fh, ensure_ascii=False, indent=2)
            print(f"\n✓ 找到: {result['nickname']} (抖音号 {result['unique_id']})", flush=True)
            print(f"  sec_uid: {result['sec_uid']}", flush=True)
            print(f"  已保存到 {OUT}", flush=True)
        else:
            print("\n✗ 未找到精确匹配。捕获的接口数:", len(all_captured), flush=True)
            print("完整数据已存 _dy_debug.json", flush=True)
    finally:
        try:
            driver.quit()
        except Exception:
            pass
    return 0 if result else 1


if __name__ == "__main__":
    raise SystemExit(main())
