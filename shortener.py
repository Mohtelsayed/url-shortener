import hashlib

CHARSET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
CODE_LENGTH = 8


def generate_short_code(url: str) -> str:
    digest = hashlib.sha256(url.encode("utf-8")).digest()
    num = int.from_bytes(digest[:6], "big")
    code = []
    for _ in range(CODE_LENGTH):
        num, rem = divmod(num, len(CHARSET))
        code.append(CHARSET[rem])
    return "".join(code)
