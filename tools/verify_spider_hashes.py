#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 spider / 扩展镜像与 tools/spider_hashes.json 清单一致（CI 与本地通用）。

背景：TVBox 内核对 spider 只支持 `<url>;md5;<md5>` 后缀，且**下载完成后不比对 md5**
（ApiConfig.loadJar 仅用它判断缓存是否有效）。因此"防上游悄悄替换"只能靠：
  1. 订阅里的 spider/ext 全部指向本仓库镜像；
  2. 本清单记录 md5 + sha256，CI 每次校验镜像文件未被改动；
  3. 更新镜像必须人工核对后同步改清单，不允许脚本自动追上游。

用法：python tools/verify_spider_hashes.py
退出码：0 全部通过；1 存在不一致。
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "tools", "spider_hashes.json")
MIRROR_BASE = "https://raw.githubusercontent.com/hengge345666/tvbox-subs/main/"
UPSTREAM_NEWWEX = "9280.kstore.vip/newwex.json"

errors = []


def fail(msg):
    errors.append(msg)
    print("  [FAIL] " + msg)


def ok(msg):
    print("  [OK] " + msg)


def digest(path):
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            size += len(chunk)
            md5.update(chunk)
            sha256.update(chunk)
    return size, md5.hexdigest(), sha256.hexdigest()


def main():
    if not os.path.exists(MANIFEST):
        fail("清单缺失: tools/spider_hashes.json")
        return report()
    with open(MANIFEST, encoding="utf-8") as f:
        manifest = json.load(f)
    files = manifest.get("files", [])
    if not files:
        fail("清单 files 为空")
    by_path = {}
    for item in files:
        rel = item["path"]
        by_path[rel] = item
        print("== " + rel)
        path = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.exists(path):
            fail("镜像文件缺失")
            continue
        size, md5, sha256 = digest(path)
        bad = False
        if size != item.get("bytes"):
            bad = True
            fail(f"字节数不符: 实际 {size} != 清单 {item.get('bytes')}")
        if md5 != item.get("md5"):
            bad = True
            fail(f"md5 不符: 实际 {md5} != 清单 {item.get('md5')}")
        if sha256 != item.get("sha256"):
            bad = True
            fail(f"sha256 不符: 实际 {sha256} != 清单 {item.get('sha256')}")
        if not bad:
            ok(f"{size} B, md5 {md5[:12]}…, sha256 {sha256[:12]}…")

    # 订阅内的 spider 必须指向本仓库镜像，且 md5 与清单一致
    newwex = os.path.join(ROOT, "mirror", "newwex", "newwex.json")
    if os.path.exists(newwex):
        print("== mirror/newwex/newwex.json 订阅指向")
        with open(newwex, encoding="utf-8") as f:
            cfg = json.load(f)
        spider = cfg.get("spider", "")
        parts = spider.split(";md5;")
        url = parts[0]
        md5 = parts[1].strip() if len(parts) > 1 else ""
        expect = by_path.get("mirror/newwex/spider.jpg")
        if not url.startswith(MIRROR_BASE):
            fail("spider 未指向本仓库镜像: " + url)
        elif expect and not url.endswith("/" + expect["path"]):
            fail("spider 指向了清单之外的文件: " + url)
        else:
            ok("spider 使用仓库镜像")
        if expect and md5 != expect["md5"]:
            fail(f"spider 声明 md5 {md5} 与清单 {expect['md5']} 不一致")
        elif expect:
            ok("spider 声明 md5 与清单一致")
        for site in cfg.get("sites", []):
            ext = site.get("ext")
            if isinstance(ext, str) and ext.startswith("http") and "waimaimingtang.com" in ext:
                fail(f"站点 {site.get('key')} 的 ext 仍指向上游 CDN: {ext}")
    else:
        fail("缺少 mirror/newwex/newwex.json")

    # 防止 subs.json 回退成上游直链
    subs = os.path.join(ROOT, "subs.json")
    if os.path.exists(subs):
        with open(subs, encoding="utf-8") as f:
            text = f.read()
        if UPSTREAM_NEWWEX in text:
            fail("subs.json 仍引用上游直链 " + UPSTREAM_NEWWEX + "，应改为 mirror/newwex/newwex.json")
        elif "mirror/newwex/newwex.json" in text:
            ok("subs.json 备胎已指向镜像")
        else:
            print("  [INFO] subs.json 未包含 newwex 备胎条目")

    return report()


def report():
    print()
    if errors:
        print(f"spider 哈希校验失败，共 {len(errors)} 项")
        return 1
    print("spider 哈希校验全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
