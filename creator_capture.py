#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""浏览器网络响应捕获（CDP 注入 JS 钩子）

新版 Chromium / Selenium 不支持 get_log("performance")，改用最稳的方式：
页面加载前注入 JS，劫持 fetch 和 XMLHttpRequest，
把匹配的接口响应 JSON 存到 window.__captured，滚动后统一读取。

这比 CDP 事件订阅简单可靠，且对 fetch/XHR 两种请求都有效。
注：CDP 是 Chromium 私有协议，Edge / Chrome / Chromium / Brave 都支持，
Firefox / Safari 不作为自动化后端。
"""
import os

# 注入脚本模板：%API_KEYS% 替换为要捕获的 URL 关键字（JSON 数组）
_HOOK_JS = r"""
(function(){
  var KEYS = %API_KEYS%;
  window.__captured = window.__captured || [];
  function hit(url){
    if(!url) return false;
    for(var i=0;i<KEYS.length;i++){ if(url.indexOf(KEYS[i])>=0) return true; }
    return false;
  }
  function save(url, text){
    try {
      var data = JSON.parse(text);
      window.__captured.push({url: String(url), data: data, t: Date.now()});
    } catch(e) {}
  }
  // 劫持 fetch
  var origFetch = window.fetch;
  if (origFetch) {
    window.fetch = function(){
      var args = arguments;
      var url = (typeof args[0] === 'string') ? args[0] :
                (args[0] && args[0].url) ? args[0].url : '';
      return origFetch.apply(this, args).then(function(resp){
        if (hit(url) && resp && resp.clone) {
          resp.clone().text().then(function(t){ save(url, t); }).catch(function(){});
        }
        return resp;
      });
    };
  }
  // 劫持 XHR
  var origOpen = XMLHttpRequest.prototype.open;
  var origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(method, url){
    this.__capUrl = url;
    return origOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function(){
    var self = this;
    this.addEventListener('load', function(){
      if (hit(self.__capUrl)) {
        try { save(self.__capUrl, self.responseText); } catch(e) {}
      }
    });
    return origSend.apply(this, arguments);
  };
})();
"""


def profile_logged_in(profile_dir: str, platform: str) -> bool:
    """检查 profile 里是否真的有该平台的登录 cookie（不只是文件存在）。"""
    import sqlite3
    import shutil
    import tempfile
    # 关键 cookie 名：有其一即认为登录
    KEYS = {
        "douyin": ("sessionid", "sessionid_ss", "ttwid"),
        "kuaishou": ("userId", "kuaishou.api_st", "kuaishou.session", "passportToken"),
    }
    want = KEYS.get(platform, ())
    for rel in (("Default", "Network", "Cookies"), ("Default", "Cookies")):
        ck = os.path.join(profile_dir, *rel)
        if not os.path.exists(ck) or os.path.getsize(ck) == 0:
            continue
        tmp = None
        try:
            tmp = tempfile.mktemp(suffix=".db")
            shutil.copy(ck, tmp)
            conn = sqlite3.connect(tmp)
            rows = conn.execute(
                "SELECT name FROM cookies WHERE host_key LIKE ?",
                (f"%{platform}.com%",)).fetchall()
            conn.close()
            names = {r[0] for r in rows}
            if any(k in names for k in want):
                return True
        except Exception:
            pass
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    return False


def profile_logged_in_any(profile_dirs, platform: str) -> bool:
    """检查多个 profile 目录里是否有该平台的登录 cookie（任一命中即可）。"""
    if isinstance(profile_dirs, (str, bytes)):
        profile_dirs = [profile_dirs]
    for d in profile_dirs:
        if d and profile_logged_in(d, platform):
            return True
    return False


def install_hook(driver, api_keys: list):
    """在页面加载前注入捕获脚本。"""
    import json
    js = _HOOK_JS.replace("%API_KEYS%", json.dumps(api_keys))
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": js})


def drain_captured(driver) -> list:
    """读取并清空已捕获的响应（避免重复处理）。"""
    try:
        items = driver.execute_script(
            "var x = window.__captured || []; window.__captured = []; return x;")
        return items or []
    except Exception:
        return []


def detect_captcha(driver) -> bool:
    """检测当前页面是否真的被验证码/滑块拦住（抖音/快手）。

    只认「真正的验证页」或「可见的验证码组件 / 明确的滑块提示」，
    避免误报（例如 URL 查询参数带 verifyFp、页面普通轮播 class 含 slide、
    登录弹窗里出现“验证码登录”等文案）。返回 True 时会置位 captcha_state。
    """
    try:
        from urllib.parse import urlparse
        raw_url = driver.current_url or ""
        u = urlparse(raw_url.lower())
        host = u.hostname or ""
        path = u.path or ""
        # 1) 独立验证域名（verify.xxx / captcha.xxx）或路径明确是验证页；忽略 query（verifyFp 等参数不算）
        if host.startswith(("verify.", "captcha.")) or "/verify" in path or "/captcha" in path:
            _report("浏览器跳转到了验证页面")
            return True
        # 2) DOM：只认「可见的」验证码/滑块组件，或非常明确的滑块提示文案
        found = driver.execute_script("""
          try {
            function visible(el) {
              if (!el) return false;
              const r = el.getBoundingClientRect();
              if (r.width < 40 || r.height < 24) return false;
              const s = window.getComputedStyle(el);
              return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity || 1) > 0.05;
            }
            const sel = '[class*="captcha"],[id*="captcha"],[class*="geetest"],[id*="geetest"],' +
              '.nc_wrapper,.nc-container,[class*="verify-wrap"],[class*="verifybox"],' +
              '[class*="verify-bar"],[class*="verify-slider"],[class*="verify_"],' +
              '[id*="verify-bar"],[id*="verify-slider"],[class*="slide-verify"]';
            for (const el of document.querySelectorAll(sel)) {
              if (visible(el)) return 'element';
            }
            const t = ((document.body && document.body.innerText) || '').slice(0, 1500);
            if (/拖动滑块|按住滑块|滑动完成验证|请完成下列验证|请完成安全验证|请完成滑块|安全验证中心|请完成验证后继续/i.test(t)) return 'text';
          } catch (e) {}
          return '';
        """)
        if found:
            _report("检测到验证码控件" if found == 'element' else "检测到滑块验证提示")
            return True
    except Exception:
        pass
    return False


def _report(reason: str):
    try:
        import captcha_state
        captcha_state.raise_captcha("browser", reason)
    except Exception:
        pass


def clear_captcha():
    try:
        import captcha_state
        captcha_state.clear_captcha()
    except Exception:
        pass
