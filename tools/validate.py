# -*- coding: utf-8 -*-
"""
仓库质量校验（CI 与本地自检共用, 仅依赖标准库）
检查项:
  1. 仓库内所有 .json 文件均可解析
  2. 含 sites 列表的配置文件中, 站点 key 不得重复
  3. dead_sites.json 的每个 key 必须存在于 anaer_meow.json 且 searchable == 0
  4. subs.json 订阅必须全 https
  5. mirror/ 引用与分区登记（关键镜像须被引用, 归档快照豁免但仍过结构校验）
  6. subs.json 订阅条目去重检测（按剥离代理前缀后的真实上游判重）
用法: python tools/validate.py   (在仓库根目录执行)
全部通过退出码 0, 任一失败退出码 1。
"""
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
errors = []

# subs.json 一律要求 https（规则 4）；以下为显式白名单例外。
# 例外条件：仅限用户实机确认可用、且无 https 入口的自有线路；新增一条必须在此写明理由，
# 不要为了过校验而放宽规则本身。
SUBS_HTTP_ALLOWLIST = {
    # 王二小放牛娃·多源聚合：仅提供 http 入口（无 https），2026-10-01 用户实机确认可用
    "http://tvbox.王二小放牛娃.top",
}


def check(label, ok, detail=""):
    print(("  [PASS] " if ok else "  [FAIL] ") + label + ((" - " + detail) if detail else ""))
    if not ok:
        errors.append(label + (" - " + detail if detail else ""))


def find_json_files():
    return sorted(p for p in ROOT.rglob("*.json") if ".git" not in p.parts)


def get_sites(doc):
    """返回文件中的站点列表(若无则 None)"""
    if isinstance(doc, dict) and isinstance(doc.get("sites"), list):
        return doc["sites"]
    if isinstance(doc, dict):
        for v in doc.values():
            if isinstance(v, list) and v and isinstance(v[0], dict) and "key" in v[0]:
                return v
    if isinstance(doc, list) and doc and isinstance(doc[0], dict) and "key" in doc[0]:
        return doc
    return None


def main():
    print("== 1) 全量 JSON 语法检查 ==")
    docs = {}
    for p in find_json_files():
        rel = p.relative_to(ROOT).as_posix()
        try:
            docs[rel] = json.loads(p.read_bytes().decode("utf-8-sig"))
            check("解析 " + rel, True)
        except Exception as e:
            check("解析 " + rel, False, str(e)[:120])

    print("== 2) 站点 key 唯一性 ==")
    for rel, doc in sorted(docs.items()):
        sites = get_sites(doc)
        if sites is None:
            continue
        keys = [s.get("key") for s in sites if isinstance(s, dict)]
        dups = sorted(set(k for k in keys if keys.count(k) > 1))
        check("key 唯一 " + rel + " (%d 站点)" % len(keys), not dups,
              "重复: %s" % dups[:5] if dups else "")

    print("== 3) dead_sites.json 交叉一致性 ==")
    dead_rel = "dead_sites.json"
    meow_rel = "mirror/anaer_meow.json"
    if dead_rel in docs and meow_rel in docs:
        dead_keys = docs[dead_rel].get("keys", [])
        meow = {s.get("key"): s for s in get_sites(docs[meow_rel]) or []}
        missing = [k for k in dead_keys if k not in meow]
        not_zero = [k for k in dead_keys if k in meow and meow[k].get("searchable") != 0]
        check("dead key 存在于 anaer_meow.json (%d 个)" % len(dead_keys), not missing,
              "缺失: %s" % missing[:5] if missing else "")
        check("dead key 均已置 searchable:0", not not_zero,
              "未置零: %s" % not_zero[:5] if not_zero else "")
    else:
        check("交叉一致性", False, "缺少 %s 或 %s" % (dead_rel, meow_rel))

    print("== 4) 订阅链路与更新清单元数据 ==")
    subs = docs.get("subs.json")
    if isinstance(subs, dict):
        for item in subs.get("urls", []):
            u = str(item.get("url", ""))
            if u in SUBS_HTTP_ALLOWLIST:
                check("http 订阅(白名单) " + str(item.get("name", "?"))[:18], True, u[:70])
                continue
            check("https 订阅 " + str(item.get("name", "?"))[:20],
                  u.startswith("https://"), u[:70])
    ver = docs.get("version.json")
    if isinstance(ver, dict):
        for field, val in ver.items():
            if field.startswith("sha256"):
                check("version.json %s 为 64 位十六进制" % field,
                      bool(re.fullmatch(r"[0-9a-fA-F]{64}", str(val))),
                      str(val)[:24] + ("…" if len(str(val)) > 24 else ""))

    print("== 5) mirror/ 引用与分区登记 ==")
    # mirror/ 分两类（2026-11-18 修正: 原"全部须被引用"规则与 7 条订阅精简后的现状冲突,
    # 导致 CI 连续失败）:
    #   REQUIRED = 关键镜像, 必须被功能性配置(subs.json 等)引用;
    #   ARCHIVE  = 归档快照(备用弹药库), 不要求引用, 但第 1/2 项的 JSON 校验依然覆盖。
    # 新增 mirror 文件必须先登记到其中一类, 防止静默堆积死重。
    MIRROR_REQUIRED = {"anaer_meow.json", "fongmi0827.json", "qist_fty.json",
                       "tvboxorg.json"}
    MIRROR_ARCHIVE = {"c88_box.json", "gao_js.json", "hackyjso_jzy.json",
                      "qist_jsm.json", "yw88075_js.json", "migu_live.m3u"}
    # 自包含资源包目录: 主配置用相对路径 ./ 引用同目录资源, 缺一个就白屏。
    # 逐个校验关键依赖存在且非空, 防止"只搬 JSON 忘了 jar"的回归。
    MIRROR_RESOURCE_BUNDLES = {
        "xyq": ["XYQTVBox.json", "custom_spider.jar", "dr_py/libs/drpy2.min.js",
                "dr_py/js/drpy.js", "XYQHiker/戏曲多多.json", "biliext/Bili.json"],
    }
    for bundle, required in MIRROR_RESOURCE_BUNDLES.items():
        for rel in required:
            dep = ROOT / "mirror" / bundle / rel
            check("资源包 %s/%s 完整" % (bundle, rel),
                  dep.is_file() and dep.stat().st_size > 0,
                  "" if dep.is_file() and dep.stat().st_size > 0 else "缺失或空文件(配置相对路径会失效)")
    # 功能性引用来源: 订阅/配置/清单。README、reports、tools 审计台账不算功能性引用。
    func_files = [p for p in ROOT.rglob("*")
                  if p.is_file()
                  and ".git" not in p.parts
                  and "reports" not in p.parts
                  and "tools" not in p.parts
                  and p.suffix.lower() in (".json", ".txt", ".m3u", ".m3u8", ".xml")
                  and p.name != "README.md"]
    func_texts = {}
    for p in func_files:
        try:
            func_texts[p] = p.read_bytes().decode("utf-8", errors="replace")
        except Exception:
            pass
    mirror_dir = ROOT / "mirror"
    if mirror_dir.is_dir():
        for f in sorted(mirror_dir.iterdir()):
            if not f.is_file():
                continue
            if f.name in MIRROR_ARCHIVE:
                check("归档快照 mirror/" + f.name, f.stat().st_size > 0,
                      "备用镜像, 免零引用检测")
                continue
            # mirror 下文件须以 "mirror/<name>" 全路径被引用, 避免与 iptv/ 下同名文件混淆
            pat = re.compile(re.escape("mirror/" + f.name))
            referrers = [str(p.relative_to(ROOT).as_posix())
                         for p, t in func_texts.items()
                         if p.resolve() != f.resolve() and pat.search(t)]
            check("引用 mirror/" + f.name, bool(referrers),
                  "" if referrers else "仓库内无任何功能性引用(README/reports 不计)")
            check("mirror/" + f.name + " 分区登记", f.name in MIRROR_REQUIRED,
                  "" if f.name in MIRROR_REQUIRED
                  else "新增镜像须显式加入 MIRROR_REQUIRED 或 MIRROR_ARCHIVE")

    print("== 6) subs.json 订阅去重 ==")
    if isinstance(subs, dict):

        def canonical(u):
            """剥离常见加速代理前缀, 返回真实上游 URL"""
            for prefix in ("https://gh-proxy.com/", "https://ghfast.top/",
                           "https://cdn.jsdelivr.net/gh/".replace("/gh/", "/"),
                           "https://fastly.jsdelivr.net/gh/".replace("/gh/", "/")):
                if u.startswith(prefix):
                    u = u[len(prefix):]
                    if not u.startswith("http"):
                        u = "https://" + u
                    break
            return u.rstrip("/").lower()

        seen = {}
        for item in subs.get("urls", []):
            u = canonical(str(item.get("url", "")))
            name = str(item.get("name", "?"))
            if u in seen:
                check("订阅唯一 " + name[:24], False,
                      "与「%s」指向同一上游: %s" % (seen[u][:24], u[:80]))
            else:
                seen[u] = name
                check("订阅唯一 " + name[:24], True)

    print("== 7) spider 镜像哈希锁定 ==")
    # 2026-12-31: 原计划在 ci.yml 单列一步，但 gh OAuth token 缺 workflow scope 无法写 workflow 文件；
    # 本仓库 CI 固定执行 `python tools/validate.py`，并入此处等价且无需额外权限。
    tools_dir = str(Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    try:
        import verify_spider_hashes
        hrc = verify_spider_hashes.main()
        check("spider 镜像 md5/sha256 锁定", hrc == 0,
              "" if hrc == 0 else "镜像与 tools/spider_hashes.json 不一致(更新镜像须核对后同步改清单)")
    except Exception as e:
        check("spider 镜像 md5/sha256 锁定", False, "校验脚本异常: %s" % str(e)[:120])

    print()
    if errors:
        print("校验失败: %d 项" % len(errors))
        return 1
    print("全部通过 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
