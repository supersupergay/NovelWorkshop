"""Optional user-scoped Windows credential protection."""
import ctypes
import os
import re
from ctypes import wintypes

from providers import AppError


def public_endpoint(url):
    # Arbitrary query fields can carry credentials, including signed URLs.
    # Only display ordinary routing/version fields with simple values.
    base, _, query = url.partition("?")
    if not query:
        return url
    visible = [field for field in query.split("&")
               if re.fullmatch(r"(?:api-version|version|tenant)=[a-zA-Z0-9._-]+", field)]
    return base + ("?" + "&".join(visible) if visible else "")


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def transform(data, binding, *, decrypt=False):
    if os.name != "nt":
        raise AppError("记住密钥需要 Windows 用户账户。")
    def blob(value):
        buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
        return Blob(len(value), buffer)

    source, entropy, result = blob(data), blob(binding.encode()), Blob()
    api = ctypes.windll.crypt32
    operation = api.CryptUnprotectData if decrypt else api.CryptProtectData
    operation.argtypes = (ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob))
    operation.restype = wintypes.BOOL
    if not operation(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(result)):
        raise AppError("当前 Windows 账户无法读取或保存密钥，请重新填写。")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        if decrypt:
            ctypes.memset(result.data, 0, result.size)
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = (ctypes.c_void_p,)
        free.restype = ctypes.c_void_p
        free(result.data)
