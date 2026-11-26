# -*- coding: utf-8 -*-
"""把下载解密的记录打成 Xtreme1 能吃的包。

两种模式：
  raw      —— 本机改造入口（nginx /api/data/upload -> remote-inference 适配器）认的
              原始提包格式：pointCloud/ position/ cameraConfig/ image0..3/ + FILE_INDEX.json
  xtreme1  —— 官方标准格式：lidar_point_cloud_0/ camera_config/ camera_image_0..3/

raw 模式会被 remote-inference/sgm_import.py 逐文件校验（字节数 + SHA256 + PCD 结构），
上传后由适配器映射成 <scene>/lidar_point_cloud_0/... 再交给官方导入接口。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SIDECAR = ('_download_manifest.json',)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def frame_dirs(root):
    out = []
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if os.path.isdir(p) and os.path.isdir(os.path.join(p, 'pointCloud')):
            out.append((name, p))
    return out


def check_pcd(path):
    with open(path, 'rb') as fh:
        head = fh.read(4096)
    m = re.search(rb'\nDATA binary\r?\n', head)
    ok = (m and re.search(rb'\nFIELDS x y z intensity\r?\n', head)
          and re.search(rb'\nSIZE 4 4 4 4\r?\n', head)
          and re.search(rb'\nTYPE F F F F\r?\n', head))
    if not ok:
        return None, 'PCD 头不是 float32 xyz+intensity 二进制格式'
    pts = re.search(rb'\nPOINTS (\d+)\r?\n', head)
    if not pts:
        return None, 'PCD 缺少 POINTS 字段'
    n = int(pts.group(1))
    if os.path.getsize(path) - m.end() != n * 16:
        return None, 'PCD 点数与文件大小不匹配'
    return n, None


def collect(root):
    """返回 [(zip 内相对路径, 本地绝对路径)]，按 raw 模式平铺。"""
    items = []
    for name, path in frame_dirs(root):
        pc = os.path.join(path, 'pointCloud')
        for fn in os.listdir(pc):
            if fn.lower().endswith('.pcd'):
                items.append(('pointCloud/%s' % fn, os.path.join(pc, fn)))
        for folder in ('position', 'cameraConfig'):
            d = os.path.join(path, folder)
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    if fn.lower().endswith('.json'):
                        items.append(('%s/%s' % (folder, fn), os.path.join(d, fn)))
        for sub in sorted(os.listdir(path)):
            if re.fullmatch(r'image\d+', sub):
                d = os.path.join(path, sub)
                for fn in os.listdir(d):
                    if fn.lower().endswith(('.png', '.jpg', '.jpeg')):
                        items.append(('%s/%s' % (sub, fn), os.path.join(d, fn)))
    return items


def build_raw(root, out_zip, only_frames=None):
    items = collect(root)
    if only_frames is not None:
        keep = set(only_frames)
        items = [(rel, dst) for rel, dst in items if os.path.splitext(os.path.basename(dst))[0] in keep]
    if not items:
        raise SystemExit('没有可打包的帧：%s' % root)
    frames = sorted({os.path.splitext(os.path.basename(dst))[0]
                     for rel, dst in items if rel.startswith('pointCloud/')})
    manifest = {'files': []}
    for rel, dst in items:
        manifest['files'].append({'file': rel, 'bytes': os.path.getsize(dst),
                                  'sha256': sha256_of(dst)})
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_STORED, allowZip64=True) as zf:
        for rel, dst in items:
            zf.write(dst, rel)
        zf.writestr('FILE_INDEX.json', json.dumps(manifest, ensure_ascii=False, indent=1))
    return {'zip': out_zip, 'frames': frames, 'files': len(items),
            'bytes': os.path.getsize(out_zip)}


def build_xtreme1(root, out_zip):
    items = []
    for name, path in frame_dirs(root):
        pc = os.path.join(path, 'pointCloud')
        for fn in os.listdir(pc):
            if fn.lower().endswith('.pcd'):
                items.append(('lidar_point_cloud_0/%s' % fn, os.path.join(pc, fn)))
        cc = os.path.join(path, 'cameraConfig')
        if os.path.isdir(cc):
            for fn in os.listdir(cc):
                if fn.lower().endswith('.json'):
                    items.append(('camera_config/%s' % fn, os.path.join(cc, fn)))
        for sub in sorted(os.listdir(path)):
            if re.fullmatch(r'image\d+', sub):
                items.append(('camera_image_%s/%s' % (sub[5:], os.path.join(sub, '')), None))
    items = [i for i in items if i[1]]
    for name, path in frame_dirs(root):
        for sub in sorted(os.listdir(path)):
            if re.fullmatch(r'image\d+', sub):
                d = os.path.join(path, sub)
                for fn in os.listdir(d):
                    if fn.lower().endswith(('.png', '.jpg', '.jpeg')):
                        items.append(('camera_image_%s/%s' % (sub[5:], fn), os.path.join(d, fn)))
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_STORED, allowZip64=True) as zf:
        for rel, dst in items:
            zf.write(dst, rel)
    return {'zip': out_zip, 'files': len(items), 'bytes': os.path.getsize(out_zip)}


def verify_with_adapter(raw_zip):
    """直接调用本机改造入口的校验函数，确认这包会被接受。"""
    cand = os.path.join(os.path.dirname(HERE), 'xtreme1', 'remote-inference')
    if not os.path.isdir(cand):
        return None
    sys.path.insert(0, cand)
    try:
        from sgm_import import adapt
    except Exception as exc:                            # noqa: BLE001
        return {'ok': False, 'error': 'adapter import failed: %r' % (exc,)}
    target = raw_zip + '.adapted.zip'
    try:
        report = adapt(raw_zip, target)
        if report is None:
            return {'ok': False, 'error': '适配器没有识别为原始提包（缺少 pointCloud/*.pcd）'}
        return {'ok': True, 'scene': report['scene'], 'frames': report['frameCount'],
                'points_first': report['frames'][0]['points'] if report['frames'] else None,
                'adapted_bytes': os.path.getsize(target)}
    except Exception as exc:                            # noqa: BLE001
        return {'ok': False, 'error': str(exc)}
    finally:
        if os.path.exists(target):
            os.remove(target)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('record_root')
    ap.add_argument('--mode', choices=('raw', 'xtreme1'), default='raw')
    ap.add_argument('--out', default=os.path.join(HERE, 'xtreme1-import'))
    ap.add_argument('--name', default=None)
    ap.add_argument('--chunk', type=int, default=10, help='每卷帧数（改造入口单包上限 512 MiB）')
    args = ap.parse_args()

    root = os.path.abspath(args.record_root)
    os.makedirs(args.out, exist_ok=True)
    name = args.name or os.path.basename(root.rstrip('\\/'))
    out_zip = os.path.join(args.out, '%s_%s.zip' % (name, args.mode))

    if args.mode == 'raw':
        all_frames = sorted({os.path.splitext(fn)[0]
                             for _n, p in frame_dirs(root)
                             for fn in os.listdir(os.path.join(p, 'pointCloud'))
                             if fn.lower().endswith('.pcd')})
        if args.chunk and len(all_frames) > args.chunk:
            groups = [all_frames[i:i + args.chunk] for i in range(0, len(all_frames), args.chunk)]
        else:
            groups = [all_frames]
        bad = []
        for rel, dst in collect(root):
            if rel.startswith('pointCloud/'):
                n, err = check_pcd(dst)
                if err:
                    bad.append((rel, err))
        if bad:
            print('  PCD 预检问题：')
            for rel, err in bad:
                print('    %s: %s' % (rel, err))
            return 1
        print('  PCD 预检：全部为 float32 xyz+intensity 二进制，点数校验通过')

        for gi, group in enumerate(groups, 1):
            suffix = '' if len(groups) == 1 else '_part%d' % gi
            out_zip = os.path.join(args.out, '%s_raw%s.zip' % (name, suffix))
            info = build_raw(root, out_zip, group)
            print('\n打包完成 -> %s' % out_zip)
            print('  %d 帧 / %d 个文件 / %.1f MB'
                  % (len(info['frames']), info['files'], info['bytes'] / 1048576.0))
            if info['bytes'] > 512 * 1024 * 1024:
                print('  ! 超过改造入口 512 MiB 单包上限，请用 --chunk 10 分卷')
            result = verify_with_adapter(out_zip)
            if result is None:
                print('  适配器验证：跳过（找不到 xtreme1/remote-inference）')
            elif result.get('ok'):
                print('  适配器验证：通过（scene=%s，%d 帧，首帧 %d 点，映射包 %.1f MB）'
                      % (result['scene'], result['frames'], result['points_first'] or 0,
                         result['adapted_bytes'] / 1048576.0))
            else:
                print('  适配器验证：失败 —— %s' % result.get('error'))
                return 1
        print('\n  → 在 Xtreme1 里建一个 LiDAR Basic 数据集，Data Format 选 Xtreme1，'
              '不要勾 “Contains annotation result”，依次上传上面的 zip。')
    else:
        info = build_xtreme1(root, out_zip)
        print('打包完成 -> %s（官方标准格式，%d 个文件，%.1f MB）'
              % (out_zip, info['files'], info['bytes'] / 1048576.0))
    return 0


if __name__ == '__main__':
    sys.exit(main())
