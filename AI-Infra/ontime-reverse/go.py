# -*- coding: utf-8 -*-
"""一条命令跑通：标注网站取包 → 解密落盘 → 出导入包 → 导入本机 Xtreme1。

    python go.py --dataset 23264                  # 按数据集
    python go.py --record 18969 --name MyTest     # 按题包，自定义数据集名
    python go.py --dataset 23231 --chunk 5        # 少帧数分卷

前置：VPN 已连、Edge 里登录着标注网站、（导入还需要）本机 Xtreme1 已启动。
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ontime                      # noqa: E402
import pack_for_xtreme1 as packer  # noqa: E402
import xtreme1_import as x1        # noqa: E402


def step(title):
    print('\n' + '=' * 68)
    print('== %s' % title)
    print('=' * 68)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--dataset', type=int, help='数据集 id')
    g.add_argument('--record', type=int, help='题包 id')
    ap.add_argument('--name', default=None, help='Xtreme1 数据集名，默认按来源自动起名')
    ap.add_argument('--chunk', type=int, default=10, help='每个 zip 的帧数（上限 512 MiB）')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--skip-fetch', action='store_true', help='跳过下载，直接用已有 raw 目录')
    ap.add_argument('--skip-import', action='store_true', help='只取包，不导入')
    ap.add_argument('--type', default='LIDAR_BASIC', choices=('LIDAR_BASIC', 'LIDAR_FUSION'))
    args = ap.parse_args()

    t_all = time.time()

    # ---------------------------------------------------------------- 1. 取包
    if args.skip_fetch:
        label = ('dataset_%d' % args.dataset) if args.dataset else ('record_%d' % args.record)
        print('跳过下载，复用 raw/%s' % label)
        if not args.dataset and not args.record:
            raise SystemExit('需要 --dataset 或 --record')
    else:
        step('1/3 从标注网站取包并解密')
        ns = argparse.Namespace(dataset=args.dataset, record=args.record, frames=0,
                                workers=args.workers, out=os.path.join(HERE, 'raw'))
        if ontime.cmd_fetch(ns) != 0:
            print('取包失败，停止')
            return 1
        label = ('dataset_%d' % args.dataset) if args.dataset else ('record_%d' % args.record)

    root = os.path.join(HERE, 'raw', label)
    if not os.path.isdir(root):
        print('找不到下载目录 %s' % root)
        return 1

    # ---------------------------------------------------------------- 2. 打包
    step('2/3 出 Xtreme1 导入包（自动分卷 + 适配器预验）')
    frames = sorted({os.path.splitext(fn)[0]
                     for _n, p in packer.frame_dirs(root)
                     for fn in os.listdir(os.path.join(p, 'pointCloud'))
                     if fn.lower().endswith('.pcd')})
    groups = ([frames[i:i + args.chunk] for i in range(0, len(frames), args.chunk)]
              if args.chunk and len(frames) > args.chunk else [frames])
    out_dir = os.path.join(HERE, 'xtreme1-import')
    os.makedirs(out_dir, exist_ok=True)
    zips = []
    for gi, group in enumerate(groups, 1):
        suffix = '' if len(groups) == 1 else '_part%d' % gi
        out_zip = os.path.join(out_dir, '%s_raw%s.zip' % (label, suffix))
        info = packer.build_raw(root, out_zip, group)
        check = packer.verify_with_adapter(out_zip)
        ok = bool(check and check.get('ok'))
        print('  %s  %d 帧  %.1f MB  适配器验证=%s'
              % (os.path.basename(out_zip), len(info['frames']),
                 info['bytes'] / 1048576.0, '通过' if ok else '失败'))
        if not ok:
            print('    原因: %s' % (check or {}).get('error'))
            return 1
        zips.append(out_zip)

    if args.skip_import:
        print('\n已生成 %d 个导入包，跳过导入。' % len(zips))
        return 0

    # ---------------------------------------------------------------- 3. 导入
    step('3/3 导入本机 Xtreme1')
    name = args.name or ('Ontime_' + label)
    x1.login()
    total = 0
    scenes = []
    results = []
    for z in zips:
        res = x1.import_zip(z, name, args.type)
        results.append({k: res[k] for k in ('datasetId', 'frames', 'added', 'scenes', 'serial')})
        total = res['frames']
        scenes.extend(res['scenes'])
    print('\n导入后数据集 %s：%d 帧，场景 %d 个' % (name, total, len(set(scenes))))

    summary = os.path.join(HERE, 'xtreme1-import', '%s_import_result.json' % label)
    with open(summary, 'w', encoding='utf-8') as fh:
        json.dump({'source': label, 'datasetName': name, 'zips': zips,
                   'imports': results, 'frames': total, 'scenes': sorted(set(scenes)),
                   'seconds': round(time.time() - t_all, 1)}, fh, ensure_ascii=False, indent=1)
    print('结果 -> %s' % summary)
    print('总耗时 %.1f 秒' % (time.time() - t_all))
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
