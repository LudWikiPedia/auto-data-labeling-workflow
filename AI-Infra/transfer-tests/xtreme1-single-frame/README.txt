Single-frame remote inference test

Source: Xtreme1 public repository, frontend/pc-tool/public/case-padaset/00.pcd
Upstream: https://github.com/xtreme1-io/xtreme1

Contains one unmodified PCD file and no annotation/label files.
This is a public example, not Luoyang customer data.
Use it only to verify file transfer, point cloud parsing and actual model inference.
Existing PCD fields: index, x, y, z, i, t, d. The reader must select x/y/z/i by field name.
Do not treat the first four stored columns as x/y/z/intensity: the first field is index.
Do not independently normalize spatial coordinates or fabricate annotations.
Return the original prediction JSON, model/config version, elapsed time and any errors.
