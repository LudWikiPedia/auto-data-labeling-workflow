# -*- coding: utf-8 -*-
"""Convert a downloaded OnTime record into an Xtreme1-importable package.

Xtreme1 (v0.9.3) 2D & 3D LiDAR Fusion layout:
    camera_config/<frame>.json      camera param array, indexed by camera number
    image0/<frame>.png ... imageN/  camera images, identical names across folders
    point_cloud/<frame>.pcd         lidar frame

OnTime per-frame layout is:
    <frame>/pointCloud/*.pcd, <frame>/image0..3/*.png,
    <frame>/cameraConfig/*.json, <frame>/position/*.json

The camera JSON already uses `camera_internal` / `camera_external` / `rowMajor`,
which is exactly what Xtreme1's translateCameraConfig() reads, so it is copied
verbatim. `position` (lidar2car / gnss2lidar) has no Xtreme1 equivalent and is
kept in the sidecar manifest only.
"""
import argparse
import json
import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))


def frame_dirs(root):
    out = []
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if os.path.isdir(p) and os.path.isdir(os.path.join(p, 'pointCloud')):
            out.append((name, p))
    return out


def build(record_root, out_root, split):
    frames = frame_dirs(record_root)
    if not frames:
        raise SystemExit('no frames found under %s' % record_root)

    staging = os.path.join(out_root, 'stage')
    if os.path.isdir(staging):
        shutil.rmtree(staging)
    os.makedirs(staging)

    mapping = []
    for name, path in frames:
        pc_dir = os.path.join(path, 'pointCloud')
        pcd = [f for f in os.listdir(pc_dir) if f.lower().endswith('.pcd')]
        if not pcd:
            print('  skip %s: no pcd' % name)
            continue
        dst_pc = os.path.join(staging, 'point_cloud')
        os.makedirs(dst_pc, exist_ok=True)
        shutil.copy2(os.path.join(pc_dir, pcd[0]), os.path.join(dst_pc, pcd[0]))

        cfg_dir = os.path.join(path, 'cameraConfig')
        cfg = [f for f in os.listdir(cfg_dir) if f.lower().endswith('.json')]
        if cfg:
            dst_cfg = os.path.join(staging, 'camera_config')
            os.makedirs(dst_cfg, exist_ok=True)
            shutil.copy2(os.path.join(cfg_dir, cfg[0]), os.path.join(dst_cfg, cfg[0]))

        img_dirs = sorted(d for d in os.listdir(path) if re.fullmatch(r'image\d+', d))
        for d in img_dirs:
            idx = d[len('image'):]
            src_dir = os.path.join(path, d)
            dst_dir = os.path.join(staging, 'image%s' % idx)
            os.makedirs(dst_dir, exist_ok=True)
            for fn in os.listdir(src_dir):
                if fn.lower().endswith(('.png', '.jpg', '.jpeg')):
                    shutil.copy2(os.path.join(src_dir, fn), os.path.join(dst_dir, fn))

        pos_dir = os.path.join(path, 'position')
        pos = None
        if os.path.isdir(pos_dir):
            pf = [f for f in os.listdir(pos_dir) if f.lower().endswith('.json')]
            if pf:
                with open(os.path.join(pos_dir, pf[0]), encoding='utf-8') as fh:
                    pos = json.load(fh)
        mapping.append({'frame': name, 'pcd': pcd[0], 'cameras': len(img_dirs),
                        'cameraConfig': cfg[0] if cfg else None, 'position': pos})

    record_name = os.path.basename(os.path.normpath(record_root))
    zips = []
    size = max(1, split)
    groups = [mapping[i:i + size] for i in range(0, len(mapping), size)] if size < len(mapping) else [mapping]
    for gi, group in enumerate(groups, 1):
        suffix = '' if len(groups) == 1 else '_part%d' % gi
        zip_path = os.path.join(out_root, '%s%s.zip' % (record_name, suffix))
        wanted = {m['frame'] for m in group}
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_STORED, allowZip64=True) as zf:
            for dirpath, _dirs, files in os.walk(staging):
                for fn in files:
                    full = os.path.join(dirpath, fn)
                    rel = os.path.relpath(full, staging).replace('\\', '/')
                    stem = os.path.splitext(fn)[0]
                    if stem not in wanted:
                        continue
                    zf.write(full, rel)
        zips.append(zip_path)
        print('zip -> %s (%.1f MB, %d frames)'
              % (zip_path, os.path.getsize(zip_path) / 1048576.0, len(group)))

    manifest = os.path.join(out_root, '%s_xtreme1_manifest.json' % record_name)
    with open(manifest, 'w', encoding='utf-8') as fh:
        json.dump({'source': record_root, 'frames': mapping, 'zips': zips}, fh,
                  ensure_ascii=False, indent=1)
    print('manifest -> %s' % manifest)
    print('staging tree -> %s' % staging)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('record_root')
    ap.add_argument('--out', default=os.path.join(HERE, 'xtreme1-import'))
    ap.add_argument('--split', type=int, default=0, help='frames per zip, 0 = single zip')
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    return build(os.path.abspath(args.record_root), os.path.abspath(args.out), args.split or 10 ** 6)


if __name__ == '__main__':
    sys.exit(main())
