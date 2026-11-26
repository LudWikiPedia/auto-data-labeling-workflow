# -*- coding: utf-8 -*-
"""Pull the hardcoded RSA private key out of the tool bundle and decrypt one sample file."""
import base64
import io
import json
import os
import re
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLE = os.path.join(HERE, 'bundle', 'pc-index.js')

src = io.open(BUNDLE, encoding='utf-8', errors='replace').read()
m = re.search(r'const Oue="(-----BEGIN PRIVATE KEY-----.*?-----END PRIVATE KEY-----\\n)"', src, re.S)
if not m:
    print('key literal not found')
    sys.exit(1)
pem = m.group(1).replace('\\n', '\n')
key_path = os.path.join(HERE, 'rsa_private.pem')
io.open(key_path, 'w', encoding='ascii', newline='\n').write(pem)
print('RSA private key -> %s (%d bytes)' % (key_path, len(pem)))

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    print('cryptography: OK')
except Exception as exc:
    print('cryptography: MISSING %r' % (exc,))
    sys.exit(2)

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

priv = serialization.load_pem_private_key(pem.encode(), password=None)
print('key size: %d bits' % priv.key_size)

manifest = json.load(open(os.path.join(HERE, '_manifest_18969.json'), encoding='utf-8'))
row = manifest[0]
target = None
for s in row['content']:
    if s['name'] == 'position':
        f = s['files'][0]['file']
        target = f.get('binary') or f
        break
print('picked file: %s size=%s encrypted=%s' % (target['name'], target['size'], target.get('isEncrypted')))

r = requests.get(target['url'], timeout=120)
print('download -> %s, %d bytes' % (r.status_code, len(r.content)))
raw = r.content
print('first 120 bytes: %r' % raw[:120])
lines = raw.decode('utf-8', 'replace').split('\n')
print('lines: %d, line lens: %s' % (len(lines), [len(x) for x in lines[:4]]))


def decrypt_payload(text):
    parts = text.split('\n')
    key_b64 = priv.decrypt(base64.b64decode(parts[0]), padding.PKCS1v15())
    try:
        aes_key = base64.b64decode(key_b64, validate=False)
        if len(aes_key) not in (16, 24, 32):
            aes_key = key_b64
    except Exception:
        aes_key = key_b64
    print('aes key len=%d (from %d chars b64)' % (len(aes_key), len(key_b64)))
    data = base64.b64decode(parts[1])
    dec = Cipher(algorithms.AES(aes_key), modes.ECB()).decryptor()
    out = dec.update(data) + dec.finalize()
    pad = out[-1]
    if 1 <= pad <= 16:
        out = out[:-pad]
    return out


out = decrypt_payload(raw.decode('utf-8', 'replace'))
print('\n--- decrypted (%d bytes) ---' % len(out))
print(out.decode('utf-8', 'replace')[:1200])
open(os.path.join(HERE, '_sample_position.json'), 'wb').write(out)
