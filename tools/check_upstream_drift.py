# -*- coding: utf-8 -*-
"""备胎上游漂移监控（只读，不改任何文件）。

背景：备胎 99 站的 spider jar 与 ext 已镜像到本仓库并哈希锁定（tools/spider_hashes.json），
CI 已校验镜像不会被改动。但上游（kstore）自己会换 jar —— 2026-12-24 -> 12-31 已换过一次
（md5 d9a7b9f8… -> a04d6d7a…）。本脚本把「上游当前内容」与「锁定镜像」比对，只报告：
  - 上游 spider / ext 内容变了 -> [DRIFT]，人工核对后才更新镜像与清单（不允许自动追上游）
  - 上游 newwex.json 的 spider 指向或站点数变了 -> [DRIFT] / [INFO]
  - 上游不可达 -> [WARN]，不算漂移（退出码 2），避免误报

用法：python tools/check_upstream_drift.py
退出码：0 无漂移；1 检测到漂移；2 抓取失败（网络/上游不可达）
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "tools" / "spider_hashes.json"
MIRROR_CFG = ROOT / "mirror" / "newwex" / "newwex.json"
UPSTREAM_CFG = "https://9280.kstore.vip/newwex.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; tvbox-subs-drift/1.0)"}

drift = False
fetch_fail = False


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def main():
    global drift, fetch_fail
    print("== 1) 上游文件 vs 锁定镜像 ==")
    try:
        manifest = json.loads(MANIFEST.read_bytes().decode("utf-8-sig"))
    except Exception as e:
        print("  [FAIL] 清单无法读取: %s" % e)
        return 2
    files = manifest.get("files", [])
    for item in files:
        rel = item.get("path", "?")
        url = item.get("originalUrl", "")
        print("== " + rel)
        if not url:
            print("  [SKIP] 清单无 originalUrl")
            continue
        try:
            data = fetch(url)
        except Exception as e:
            print("  [WARN] 上游抓取失败: %s" % type(e).__name__)
            fetch_fail = True
            continue
        md5 = hashlib.md5(data).hexdigest()
        sha256 = hashlib.sha256(data).hexdigest()
        if md5 == item.get("md5") and sha256 == item.get("sha256"):
            print("  [OK] 与锁定镜像一致 (%d B, md5 %s…)" % (len(data), md5[:12]))
        else:
            drift = True
            print("  [DRIFT] 上游已变化: %d B, md5 %s, sha256 %s" % (len(data), md5, sha256))
            print("          锁定镜像: %s B, md5 %s, sha256 %s" % (item.get("bytes"), item.get("md5"), item.get("sha256")))
            print("          -> 人工核对后更新 mirror/ 与 tools/spider_hashes.json（勿自动追上游）")

    print("== 2) 上游订阅配置 " + UPSTREAM_CFG)
    try:
        up = json.loads(fetch(UPSTREAM_CFG).decode("utf-8-sig"))
        up_spider = str(up.get("spider", ""))
        up_md5 = up_spider.split(";md5;")[1].strip() if ";md5;" in up_spider else ""
        expect = next((f for f in files if f.get("kind") == "spider-jar"), None)
        if expect is None:
            print("  [WARN] 清单无 spider-jar 条目，跳过比对")
        elif up_md5 == expect.get("md5"):
            print("  [OK] 上游 spider 声明 md5 与锁定一致 (%s…)" % up_md5[:12])
            if up_spider.split(";md5;")[0] != expect.get("originalUrl"):
                print("  [INFO] 上游 spider URL 已换（内容 md5 相同）: %s" % up_spider.split(";md5;")[0][:120])
        else:
            drift = True
            print("  [DRIFT] 上游 spider 声明 md5 已变: %s" % (up_md5 or "(无 md5)"))
            print("          锁定: %s" % expect.get("md5"))
            print("          上游 spider: %s" % up_spider[:200])
        up_sites = len(up.get("sites", []))
        if MIRROR_CFG.is_file():
            mir = json.loads(MIRROR_CFG.read_bytes().decode("utf-8-sig"))
            mir_sites = len(mir.get("sites", []))
            if up_sites != mir_sites:
                drift = True
                print("  [DRIFT] 站点数变化: 上游=%d 镜像=%d（上游增删了站点）" % (up_sites, mir_sites))
            else:
                print("  [OK] 站点数一致: %d" % up_sites)
    except Exception as e:
        print("  [WARN] 上游配置抓取/解析失败: %s" % type(e).__name__)
        fetch_fail = True

    print()
    if drift:
        print("检测到上游漂移 —— 需人工复核（见上方 [DRIFT] 明细）")
        return 1
    if fetch_fail:
        print("部分上游不可达，未完成比对（非漂移）")
        return 2
    print("上游与锁定镜像一致，无漂移 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
