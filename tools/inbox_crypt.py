# 자동 게시로 보내는 원고를 저장소에 올리기 전에 잠그고, 서버에서 푸는 도구
# -*- coding: utf-8 -*-
"""저장소가 공개라 작업표·한글 원고를 평문으로 올리면 지운 뒤에도 git 기록에 남는다.
그래서 올리는 쪽은 공개 열쇠로 잠그기만 하고, 푸는 일은 GitHub Actions 만 한다.

  inbox-key.json  pub  잠그는 열쇠(공개해도 된다)
                  key  푸는 열쇠를 SAYEON_PASS 로 잠근 것(crypt.seal)
  잠근 파일        'SAB1' + 임시 공개 열쇠 65바이트 + iv 12바이트 + AES-GCM
  열쇠 만들기      ECDH P-256 → HKDF-SHA256(소금=임시 공개 열쇠, info='sayeon-inbox-1')

브라우저 쪽 짝은 upload/seal.js 다. 한쪽을 고치면 다른 쪽도 맞춘다.
sayeon·malsseum 두 저장소가 같은 파일과 같은 열쇠 쌍을 쓴다.

  python tools/inbox_crypt.py <평문 파일> <낼 파일.enc>     잠그기(암호 필요 없음)
  python tools/inbox_crypt.py --new-key [다른 저장소 …]      열쇠 쌍 새로 만들기(SAYEON_PASS 필요)

암호(SAYEON_PASS)를 바꾸면 --new-key 를 다시 돌려야 한다.
"""
import base64
import io
import json
import os
import sys

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY_FILE = 'inbox-key.json'
MAGIC = b'SAB1'
INFO = b'sayeon-inbox-1'
POINT = 65
HEAD = len(MAGIC) + POINT + 12


def _pub_bytes(public):
    return public.public_bytes(serialization.Encoding.X962,
                               serialization.PublicFormat.UncompressedPoint)


def _aes(private, public, ephemeral):
    shared = private.exchange(ec.ECDH(), public)
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=ephemeral, info=INFO).derive(shared))


def _key_file():
    with io.open(os.path.join(REPO, KEY_FILE), encoding='utf-8') as stream:
        return json.load(stream)


def seal(data, pub=None):
    """바이트를 공개 열쇠로 잠근다. 잠근 사람도 다시 풀 수 없다."""
    pub = pub or base64.b64decode(_key_file()['pub'])
    target = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub)
    mine = ec.generate_private_key(ec.SECP256R1())
    ephemeral = _pub_bytes(mine.public_key())
    iv = os.urandom(12)
    return MAGIC + ephemeral + iv + _aes(mine, target, ephemeral).encrypt(iv, data, None)


def open_with(blob, private):
    if blob[:len(MAGIC)] != MAGIC or len(blob) < HEAD + 16:
        raise ValueError('잠근 원고 파일이 아니거나 깨졌습니다.')
    ephemeral = blob[len(MAGIC):len(MAGIC) + POINT]
    iv = blob[len(MAGIC) + POINT:HEAD]
    sender = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ephemeral)
    try:
        return _aes(private, sender, ephemeral).decrypt(iv, blob[HEAD:], None)
    except Exception:
        raise ValueError('잠근 원고를 풀지 못했습니다. 열쇠(inbox-key.json)가 바뀌었거나 파일이 깨졌습니다.')


def private_key():
    import crypt   # tools/crypt.py — 암호가 필요한 때만 부른다
    raw = crypt.open_(base64.b64decode(_key_file()['key']))
    return ec.derive_private_key(int.from_bytes(raw, 'big'), ec.SECP256R1())


def open_(blob):
    """SAYEON_PASS 로 푸는 열쇠를 꺼내 잠긴 원고를 푼다."""
    return open_with(blob, private_key())


def read(path):
    """파일을 읽는다. .enc 면 풀어서 돌려준다."""
    with io.open(path, 'rb') as stream:
        data = stream.read()
    return open_(data) if path.endswith('.enc') else data


def new_key(repos):
    import crypt
    private = ec.generate_private_key(ec.SECP256R1())
    raw = private.private_numbers().private_value.to_bytes(32, 'big')
    pub = base64.b64encode(_pub_bytes(private.public_key())).decode()
    for repo in repos:
        crypt.META, crypt._key = os.path.join(repo, 'crypt.json'), None   # 소금이 저장소마다 다를 수 있다
        value = {'v': 1, 'pub': pub, 'key': base64.b64encode(crypt.seal(raw)).decode()}
        with io.open(os.path.join(repo, KEY_FILE), 'w', encoding='utf-8', newline='\n') as out:
            out.write(json.dumps(value, indent=1) + '\n')
        print('새 열쇠: %s' % os.path.join(repo, KEY_FILE))


def main(args):
    if args and args[0] == '--new-key':
        return new_key([REPO] + [os.path.abspath(p) for p in args[1:]])
    if len(args) != 2 or not args[1].endswith('.enc'):
        raise SystemExit('쓰는 법: python tools/inbox_crypt.py <평문 파일> <낼 파일.enc>')
    if os.path.exists(args[1]):
        raise SystemExit('이미 있는 파일은 덮어쓰지 않습니다: %s' % args[1])
    with io.open(args[0], 'rb') as stream:
        blob = seal(stream.read())
    with io.open(args[1], 'wb') as out:
        out.write(blob)
    print('잠갔습니다: %s (%d바이트)' % (args[1], len(blob)))


if __name__ == '__main__':
    main(sys.argv[1:])
