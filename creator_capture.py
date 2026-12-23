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
    """检测当前页面是否出现验证码/滑块（抖音/快手）。

    返回 True 表示需要用户手动处理。检测到时会同步置位 captcha_state 供前端提示。
    """
    try:
        # URL 特征：verify / captcha / 安全验证
        url = (driver.current_url or "").lower()
        if any(k in url for k in ("verify", "captcha", "security", "passport")):
            _report("浏览器跳转到了验证页面")
            return True
        # DOM 特征：滑块/验证码容器 + 页面文字
        found = driver.execute_script("""
          try {
            var t = (document.body && document.body.innerText || '').slice(0, 600);
            if (/滑动验证|安全验证|请完成验证|滑块验证|验证码|captcha|verify/i.test(t)) return 'text';
            var els = document.querySelectorAll(
              '[class*="captcha"],[class*="verify"],[id*="captcha"],[id*="verify"],' +
              '[class*="slide"],[class*="geetest"],.nc_wrapper');
            if (els.length) return 'element';
          } catch(e) {}
          return '';
        """)
        if found:
            _report("检测到验证码控件")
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
