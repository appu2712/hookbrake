"""Owner-only files, on every platform HookBrake runs on.

`chmod 0o600` is how POSIX says "only the owner may read or write this". On Windows `chmod` only
toggles the read-only bit: permissions come from the file's discretionary ACL, and a file written
inside a user's profile inherits whatever that directory grants. So a record that a test, a doc or a
register row calls owner-only can be readable by another account on the same machine while `chmod`
reports success. The claim would be asserted and untested, which is worse than a narrower claim.

This module is the one place that answers the question, and it answers it from the platform's own
structure rather than from the mode bits:

* POSIX: mode 0600 and the owner is the current user.
* Windows: the file's DACL is protected (it does not inherit) and holds exactly one access-allowed
  entry, for the current user's SID.

Both functions are honest about failure. A call that cannot establish or read the guarantee returns
False; it does not assume the guarantee held because the call did not raise.

One consequence worth stating rather than hiding: on Windows a protected owner-only DACL removes the
inherited entries, which includes SYSTEM and the Administrators group. That is what "owner-only"
means, and an administrator can still take ownership, so this is a guarantee against other ordinary
accounts on the machine, not against an administrator.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any, Optional, Tuple

OWNER_ONLY_MODE = 0o600


def restrict_to_owner(path: Any) -> bool:
    """Make `path` owner-only. Returns whether the platform accepted the change."""
    target = Path(path)
    if os.name == "nt":
        return _windows_restrict(target)
    try:
        os.chmod(target, OWNER_ONLY_MODE)
    except OSError:
        return False
    return is_owner_only(target)


def is_owner_only(path: Any) -> bool:
    """Read the guarantee back. False when the file is missing, or when it cannot be read."""
    target = Path(path)
    if os.name == "nt":
        return _windows_is_owner_only(target)
    try:
        info = os.stat(target)
    except OSError:
        return False
    return stat.S_IMODE(info.st_mode) & 0o077 == 0 and info.st_uid == os.getuid()


# -- Windows ------------------------------------------------------------------------------------
#
# The declarations are made once and cached: a restype left at its default (int) truncates a
# pointer on 64-bit Windows, and that failure looks like a permissions bug rather than a ctypes bug.

_WIN: Optional[Tuple[Any, Any, Any, Any]] = None

_SE_FILE_OBJECT = 1
_DACL_SECURITY_INFORMATION = 0x00000004
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_ACL_SIZE_INFORMATION_CLASS = 2
_ACCESS_ALLOWED_ACE_TYPE = 0
_FILE_ALL_ACCESS = 0x001F01FF
_GRANT_ACCESS = 1
_NO_INHERITANCE = 0
_TRUSTEE_IS_SID = 0
_TRUSTEE_IS_USER = 1
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1


def _win() -> Tuple[Any, Any, Any, Any]:
    """(ctypes, wintypes, advapi32, kernel32) with the signatures this module relies on."""
    global _WIN
    if _WIN is not None:
        return _WIN
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                             wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.SetEntriesInAclW.argtypes = [wintypes.ULONG, ctypes.c_void_p, ctypes.c_void_p,
                                          ctypes.POINTER(ctypes.c_void_p)]
    advapi32.SetEntriesInAclW.restype = wintypes.DWORD
    advapi32.SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD,
                                               ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                               ctypes.c_void_p]
    advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.GetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD,
                                               ctypes.POINTER(ctypes.c_void_p),
                                               ctypes.POINTER(ctypes.c_void_p),
                                               ctypes.POINTER(ctypes.c_void_p),
                                               ctypes.POINTER(ctypes.c_void_p),
                                               ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    advapi32.GetAclInformation.restype = wintypes.BOOL
    advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetAce.restype = wintypes.BOOL

    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    _WIN = (ctypes, wintypes, advapi32, kernel32)
    return _WIN


def _structs(ctypes: Any, wintypes: Any) -> Tuple[Any, Any, Any]:
    class TRUSTEE_W(ctypes.Structure):
        _fields_ = [("pMultipleTrustee", ctypes.c_void_p),
                    ("MultipleTrusteeOperation", wintypes.DWORD),
                    ("TrusteeForm", wintypes.DWORD),
                    ("TrusteeType", wintypes.DWORD),
                    ("ptstrName", ctypes.c_void_p)]

    class EXPLICIT_ACCESS_W(ctypes.Structure):
        _fields_ = [("grfAccessPermissions", wintypes.DWORD),
                    ("grfAccessMode", wintypes.DWORD),
                    ("grfInheritance", wintypes.DWORD),
                    ("Trustee", TRUSTEE_W)]

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [("AceCount", wintypes.DWORD),
                    ("AclBytesInUse", wintypes.DWORD),
                    ("AclBytesFree", wintypes.DWORD)]

    return TRUSTEE_W, EXPLICIT_ACCESS_W, ACL_SIZE_INFORMATION


def _current_user_sid() -> Tuple[Optional[str], Optional[Any]]:
    """(SID as a string, a buffer holding the SID bytes). The buffer must outlive any use of the SID."""
    ctypes, wintypes, advapi32, kernel32 = _win()
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        return None, None
    try:
        needed = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
        if not needed.value:
            return None, None
        buffer = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, _TOKEN_USER, buffer, needed, ctypes.byref(needed)):
            return None, None
        # TOKEN_USER begins with SID_AND_ATTRIBUTES, whose first member is the SID pointer.
        sid_pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        return _sid_to_string(sid_pointer), (buffer, sid_pointer)
    finally:
        kernel32.CloseHandle(token)


def _sid_to_string(sid_pointer: Any) -> Optional[str]:
    ctypes, wintypes, advapi32, kernel32 = _win()
    text = wintypes.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(sid_pointer, ctypes.byref(text)):
        return None
    try:
        return text.value
    finally:
        kernel32.LocalFree(ctypes.cast(text, ctypes.c_void_p))


def _windows_restrict(path: Path) -> bool:
    try:
        ctypes, wintypes, advapi32, kernel32 = _win()
        _TRUSTEE_W, EXPLICIT_ACCESS_W, _ACL_SIZE_INFORMATION = _structs(ctypes, wintypes)
        sid_text, held = _current_user_sid()
        if not sid_text or held is None:
            return False
        sid_pointer = held[1]

        entry = EXPLICIT_ACCESS_W()
        entry.grfAccessPermissions = _FILE_ALL_ACCESS
        entry.grfAccessMode = _GRANT_ACCESS
        entry.grfInheritance = _NO_INHERITANCE
        entry.Trustee.pMultipleTrustee = None
        entry.Trustee.MultipleTrusteeOperation = 0
        entry.Trustee.TrusteeForm = _TRUSTEE_IS_SID
        entry.Trustee.TrusteeType = _TRUSTEE_IS_USER
        entry.Trustee.ptstrName = sid_pointer

        new_acl = ctypes.c_void_p()
        result = advapi32.SetEntriesInAclW(1, ctypes.byref(entry), None, ctypes.byref(new_acl))
        if result != 0 or not new_acl:
            return False
        try:
            status = advapi32.SetNamedSecurityInfoW(
                str(path), _SE_FILE_OBJECT,
                _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
                None, None, new_acl, None)
        finally:
            kernel32.LocalFree(new_acl)
        if status != 0:
            return False
    except Exception:  # noqa: BLE001 - a permission change that cannot be made is reported, not raised
        return False
    return _windows_is_owner_only(path)


def _windows_is_owner_only(path: Path) -> bool:
    try:
        ctypes, wintypes, advapi32, kernel32 = _win()
        _TRUSTEE_W, _EXPLICIT_ACCESS_W, ACL_SIZE_INFORMATION = _structs(ctypes, wintypes)
        security_descriptor = ctypes.c_void_p()
        dacl = ctypes.c_void_p()
        status = advapi32.GetNamedSecurityInfoW(
            str(path), _SE_FILE_OBJECT, _DACL_SECURITY_INFORMATION,
            None, None, ctypes.byref(dacl), None, ctypes.byref(security_descriptor))
        if status != 0:
            return False
        try:
            if not dacl:
                # A NULL DACL grants everyone full access: the opposite of owner-only.
                return False
            size = ACL_SIZE_INFORMATION()
            if not advapi32.GetAclInformation(dacl, ctypes.byref(size), ctypes.sizeof(size),
                                              _ACL_SIZE_INFORMATION_CLASS):
                return False
            if size.AceCount != 1:
                return False
            ace = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, 0, ctypes.byref(ace)) or not ace:
                return False
            # ACE_HEADER is four bytes (type, flags, size); the access mask follows, then the SID.
            if ctypes.cast(ace, ctypes.POINTER(ctypes.c_ubyte))[0] != _ACCESS_ALLOWED_ACE_TYPE:
                return False
            sid_pointer = ctypes.cast(ace.value + 8, ctypes.c_void_p)
            sid_text = _sid_to_string(sid_pointer)
            current, _held = _current_user_sid()
            return bool(sid_text) and sid_text == current
        finally:
            kernel32.LocalFree(security_descriptor)
    except Exception:  # noqa: BLE001 - an unreadable guarantee is not a guarantee
        return False
