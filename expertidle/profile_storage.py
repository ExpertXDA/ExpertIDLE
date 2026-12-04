"""Handle-relative, no-follow storage for service-owned profile files."""
from __future__ import annotations

import ctypes as ct
import errno
import os
from pathlib import Path
import secrets
import stat


def _profile_error(message: str, name: str | os.PathLike[str]) -> OSError:
    return OSError(errno.EPERM, message, os.fspath(name))


def _entry_name(name: str) -> str:
    if (not isinstance(name, str) or not name or name in {".", ".."}
            or os.path.basename(name) != name or os.sep in name
            or (os.altsep is not None and os.altsep in name)):
        raise ValueError("Profile entries must be single file names.")
    return name


class _PosixDirectory:
    _DIRECTORY_FLAGS = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                        | getattr(os, "O_CLOEXEC", 0))
    _NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

    def __init__(self, descriptor: int, path: Path):
        self.descriptor = descriptor
        self.path = path

    @classmethod
    def open(cls, path: Path) -> _PosixDirectory:
        if not cls._NOFOLLOW or os.open not in os.supports_dir_fd:
            raise OSError(errno.ENOTSUP, "Secure profile directory handles are unavailable.")
        descriptor = os.open(path.anchor, cls._DIRECTORY_FLAGS)
        try:
            for component in path.parts[1:]:
                try:
                    os.mkdir(component, 0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
                child = os.open(component, cls._DIRECTORY_FLAGS | cls._NOFOLLOW,
                                dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            cls._validate_directory(descriptor, path)
            return cls(descriptor, path)
        except BaseException:
            os.close(descriptor)
            raise

    @staticmethod
    def _validate_directory(descriptor: int, path: Path) -> None:
        status = os.fstat(descriptor)
        if not stat.S_ISDIR(status.st_mode):
            raise _profile_error("Profile path is not a directory.", path)
        if status.st_uid != os.geteuid():
            raise _profile_error("Profile directories must be owned by the current user.", path)

    def child(self, name: str) -> _PosixDirectory:
        name = _entry_name(name)
        try:
            os.mkdir(name, 0o700, dir_fd=self.descriptor)
        except FileExistsError:
            pass
        descriptor = os.open(name, self._DIRECTORY_FLAGS | self._NOFOLLOW,
                             dir_fd=self.descriptor)
        try:
            path = self.path / name
            self._validate_directory(descriptor, path)
            os.fchmod(descriptor, 0o700)
            return _PosixDirectory(descriptor, path)
        except BaseException:
            os.close(descriptor)
            raise

    def _open_regular(self, name: str, flags: int = os.O_RDONLY) -> int:
        name = _entry_name(name)
        descriptor = os.open(name, flags | self._NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
                             | getattr(os, "O_NONBLOCK", 0),
                             0o600, dir_fd=self.descriptor)
        try:
            status = os.fstat(descriptor)
            if not stat.S_ISREG(status.st_mode):
                raise _profile_error("Profile entries must be regular files.", self.path / name)
            if status.st_uid != os.geteuid():
                raise _profile_error("Profile files must be owned by the current user.",
                                     self.path / name)
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    def _inspect_optional(self, name: str) -> bool:
        try:
            descriptor = self._open_regular(name)
        except FileNotFoundError:
            return False
        else:
            os.close(descriptor)
            return True

    def read_bytes(self, name: str, maximum: int) -> bytes:
        descriptor = self._open_regular(name)
        with os.fdopen(descriptor, "rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            if size > maximum:
                raise ValueError("Profile file exceeds its byte limit.")
            data = stream.read(size + 1)
            if len(data) <= size:
                return data
            chunks = [data]
            remaining = maximum - len(data)
            while remaining >= 0:
                chunk = stream.read(min(64 * 1024, remaining + 1))
                if not chunk:
                    return b"".join(chunks)
                chunks.append(chunk)
                remaining -= len(chunk)
        raise ValueError("Profile file exceeds its byte limit.")

    def open_lock(self, name: str):
        return os.fdopen(self._open_regular(name, os.O_RDWR | os.O_CREAT), "r+b")

    def atomic_write(self, name: str, data: bytes) -> None:
        name = _entry_name(name)
        self._inspect_optional(name)
        temporary = ""
        descriptor: int | None = None
        try:
            for _ in range(128):
                temporary = f".{name}.{secrets.token_hex(12)}.tmp"
                try:
                    descriptor = os.open(
                        temporary,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | self._NOFOLLOW
                        | getattr(os, "O_CLOEXEC", 0),
                        0o600,
                        dir_fd=self.descriptor,
                    )
                    break
                except FileExistsError:
                    continue
            else:
                raise FileExistsError("Could not allocate a profile temporary file.")
            with os.fdopen(descriptor, "wb") as stream:
                descriptor = None
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, name, src_dir_fd=self.descriptor,
                       dst_dir_fd=self.descriptor)
            temporary = ""
        finally:
            if descriptor is not None:
                os.close(descriptor)
            if temporary:
                try:
                    os.unlink(temporary, dir_fd=self.descriptor)
                except FileNotFoundError:
                    pass

    def replace(self, source: str, target: str) -> None:
        source = _entry_name(source)
        target = _entry_name(target)
        descriptor = self._open_regular(source)
        os.close(descriptor)
        self._inspect_optional(target)
        os.replace(source, target, src_dir_fd=self.descriptor,
                   dst_dir_fd=self.descriptor)

    def unlink(self, name: str, *, missing_ok: bool = False) -> None:
        name = _entry_name(name)
        try:
            descriptor = self._open_regular(name)
        except FileNotFoundError:
            if missing_ok:
                return
            raise
        os.close(descriptor)
        os.unlink(name, dir_fd=self.descriptor)

    def close(self) -> None:
        if self.descriptor >= 0:
            os.close(self.descriptor)
            self.descriptor = -1


class _UnicodeString(ct.Structure):
    _fields_ = [("Length", ct.c_ushort), ("MaximumLength", ct.c_ushort),
                ("Buffer", ct.c_void_p)]


class _ObjectAttributes(ct.Structure):
    _fields_ = [("Length", ct.c_ulong), ("RootDirectory", ct.c_void_p),
                ("ObjectName", ct.POINTER(_UnicodeString)), ("Attributes", ct.c_ulong),
                ("SecurityDescriptor", ct.c_void_p),
                ("SecurityQualityOfService", ct.c_void_p)]


class _IoStatusBlock(ct.Structure):
    _fields_ = [("Status", ct.c_void_p), ("Information", ct.c_size_t)]


class _FileAttributeTagInfo(ct.Structure):
    _fields_ = [("FileAttributes", ct.c_ulong), ("ReparseTag", ct.c_ulong)]


class _SidAndAttributes(ct.Structure):
    _fields_ = [("Sid", ct.c_void_p), ("Attributes", ct.c_ulong)]


class _TokenUser(ct.Structure):
    _fields_ = [("User", _SidAndAttributes)]


class _RenameInfo(ct.Structure):
    _fields_ = [("ReplaceIfExists", ct.c_ubyte), ("RootDirectory", ct.c_void_p),
                ("FileNameLength", ct.c_ulong), ("FileName", ct.c_wchar * 1)]


class _DispositionInfo(ct.Structure):
    _fields_ = [("DeleteFile", ct.c_ubyte)]


class _WindowsAPI:
    FILE_READ_ATTRIBUTES = 0x0080
    READ_CONTROL = 0x00020000
    DELETE = 0x00010000
    SYNCHRONIZE = 0x00100000
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_ALL = 0x00000007
    FILE_OPEN = 1
    FILE_CREATE = 2
    FILE_OPEN_IF = 3
    FILE_DIRECTORY_FILE = 0x00000001
    FILE_SYNCHRONOUS_IO_NONALERT = 0x00000020
    FILE_NON_DIRECTORY_FILE = 0x00000040
    FILE_OPEN_FOR_BACKUP_INTENT = 0x00004000
    FILE_OPEN_REPARSE_POINT = 0x00200000
    FILE_ATTRIBUTE_DIRECTORY = 0x00000010
    FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
    FILE_ATTRIBUTE_NORMAL = 0x00000080
    OBJ_CASE_INSENSITIVE = 0x00000040
    OBJ_DONT_REPARSE = 0x00001000
    OPEN_EXISTING = 3
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_ATTRIBUTE_TAG_INFO_CLASS = 9
    FILE_RENAME_INFORMATION_CLASS = 10
    FILE_DISPOSITION_INFO_CLASS = 4
    SE_FILE_OBJECT = 1
    OWNER_SECURITY_INFORMATION = 0x00000001
    TOKEN_QUERY = 0x0008
    TOKEN_USER = 1

    def __init__(self):
        self.kernel = ct.WinDLL("kernel32", use_last_error=True)
        self.advapi = ct.WinDLL("advapi32", use_last_error=True)
        self.ntdll = ct.WinDLL("ntdll")
        self.kernel.CreateFileW.argtypes = [ct.c_wchar_p, ct.c_ulong, ct.c_ulong,
                                            ct.c_void_p, ct.c_ulong, ct.c_ulong,
                                            ct.c_void_p]
        self.kernel.CreateFileW.restype = ct.c_void_p
        self.kernel.CloseHandle.argtypes = [ct.c_void_p]
        self.kernel.CloseHandle.restype = ct.c_int
        self.kernel.GetFileInformationByHandleEx.argtypes = [ct.c_void_p, ct.c_int,
                                                             ct.c_void_p, ct.c_ulong]
        self.kernel.GetFileInformationByHandleEx.restype = ct.c_int
        self.kernel.ReadFile.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_ulong,
                                         ct.POINTER(ct.c_ulong), ct.c_void_p]
        self.kernel.ReadFile.restype = ct.c_int
        self.kernel.GetFileSizeEx.argtypes = [ct.c_void_p, ct.POINTER(ct.c_longlong)]
        self.kernel.GetFileSizeEx.restype = ct.c_int
        self.kernel.WriteFile.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_ulong,
                                          ct.POINTER(ct.c_ulong), ct.c_void_p]
        self.kernel.WriteFile.restype = ct.c_int
        self.kernel.FlushFileBuffers.argtypes = [ct.c_void_p]
        self.kernel.FlushFileBuffers.restype = ct.c_int
        self.kernel.SetFileInformationByHandle.argtypes = [ct.c_void_p, ct.c_int,
                                                           ct.c_void_p, ct.c_ulong]
        self.kernel.SetFileInformationByHandle.restype = ct.c_int
        self.kernel.GetCurrentProcess.restype = ct.c_void_p
        self.kernel.LocalFree.argtypes = [ct.c_void_p]
        self.kernel.LocalFree.restype = ct.c_void_p
        self.advapi.OpenProcessToken.argtypes = [ct.c_void_p, ct.c_ulong,
                                                 ct.POINTER(ct.c_void_p)]
        self.advapi.OpenProcessToken.restype = ct.c_int
        self.advapi.GetTokenInformation.argtypes = [ct.c_void_p, ct.c_int, ct.c_void_p,
                                                    ct.c_ulong, ct.POINTER(ct.c_ulong)]
        self.advapi.GetTokenInformation.restype = ct.c_int
        self.advapi.GetLengthSid.argtypes = [ct.c_void_p]
        self.advapi.GetLengthSid.restype = ct.c_ulong
        self.advapi.GetSecurityInfo.argtypes = [ct.c_void_p, ct.c_int, ct.c_ulong,
                                                ct.POINTER(ct.c_void_p), ct.c_void_p,
                                                ct.c_void_p, ct.c_void_p,
                                                ct.POINTER(ct.c_void_p)]
        self.advapi.GetSecurityInfo.restype = ct.c_ulong
        self.ntdll.NtCreateFile.argtypes = [ct.POINTER(ct.c_void_p), ct.c_ulong,
                                            ct.POINTER(_ObjectAttributes),
                                            ct.POINTER(_IoStatusBlock), ct.c_void_p,
                                            ct.c_ulong, ct.c_ulong, ct.c_ulong,
                                            ct.c_ulong, ct.c_void_p, ct.c_ulong]
        self.ntdll.NtCreateFile.restype = ct.c_long
        self.ntdll.NtSetInformationFile.argtypes = [
            ct.c_void_p, ct.POINTER(_IoStatusBlock), ct.c_void_p, ct.c_ulong, ct.c_int,
        ]
        self.ntdll.NtSetInformationFile.restype = ct.c_long
        self.ntdll.RtlNtStatusToDosError.argtypes = [ct.c_long]
        self.ntdll.RtlNtStatusToDosError.restype = ct.c_ulong
        self.current_sid = self._current_sid()

    @staticmethod
    def _last_error() -> OSError:
        return ct.WinError(ct.get_last_error())

    def _nt_error(self, status: int, name: str) -> OSError:
        code = self.ntdll.RtlNtStatusToDosError(status)
        if code in {2, 3}:
            return FileNotFoundError(errno.ENOENT, ct.FormatError(code), name, code)
        if code in {80, 183}:
            return FileExistsError(errno.EEXIST, ct.FormatError(code), name, code)
        return ct.WinError(code)

    def _current_sid(self) -> bytes:
        token = ct.c_void_p()
        if not self.advapi.OpenProcessToken(self.kernel.GetCurrentProcess(), self.TOKEN_QUERY,
                                            ct.byref(token)):
            raise self._last_error()
        try:
            size = ct.c_ulong()
            self.advapi.GetTokenInformation(token, self.TOKEN_USER, None, 0, ct.byref(size))
            buffer = ct.create_string_buffer(size.value)
            if not self.advapi.GetTokenInformation(token, self.TOKEN_USER, buffer, size,
                                                    ct.byref(size)):
                raise self._last_error()
            sid = ct.cast(buffer, ct.POINTER(_TokenUser)).contents.User.Sid
            return ct.string_at(sid, self.advapi.GetLengthSid(sid))
        finally:
            self.close(token.value)

    def close(self, handle: int) -> None:
        if handle:
            self.kernel.CloseHandle(ct.c_void_p(handle))

    def open_anchor(self, path: str) -> int:
        handle = self.kernel.CreateFileW(
            path,
            self.FILE_READ_ATTRIBUTES | self.READ_CONTROL | self.SYNCHRONIZE,
            self.FILE_SHARE_ALL,
            None,
            self.OPEN_EXISTING,
            self.FILE_FLAG_BACKUP_SEMANTICS | self.FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if handle == ct.c_void_p(-1).value:
            raise self._last_error()
        return handle

    def open_relative(self, root: int, name: str, access: int, disposition: int,
                      options: int, attributes: int = 0) -> int:
        encoded = name.encode("utf-16-le")
        buffer = ct.create_unicode_buffer(name)
        unicode_name = _UnicodeString(len(encoded), len(encoded) + 2,
                                      ct.cast(buffer, ct.c_void_p))
        object_attributes = _ObjectAttributes(
            ct.sizeof(_ObjectAttributes),
            ct.c_void_p(root),
            ct.pointer(unicode_name),
            self.OBJ_CASE_INSENSITIVE | self.OBJ_DONT_REPARSE,
            None,
            None,
        )
        result = ct.c_void_p()
        status_block = _IoStatusBlock()
        status = self.ntdll.NtCreateFile(
            ct.byref(result),
            access,
            ct.byref(object_attributes),
            ct.byref(status_block),
            None,
            attributes,
            self.FILE_SHARE_ALL,
            disposition,
            options,
            None,
            0,
        )
        if status < 0:
            raise self._nt_error(status, name)
        return result.value

    def validate(self, handle: int, path: Path, *, directory: bool, owner: bool) -> None:
        information = _FileAttributeTagInfo()
        if not self.kernel.GetFileInformationByHandleEx(
                ct.c_void_p(handle), self.FILE_ATTRIBUTE_TAG_INFO_CLASS,
                ct.byref(information), ct.sizeof(information)):
            raise self._last_error()
        if information.FileAttributes & self.FILE_ATTRIBUTE_REPARSE_POINT:
            raise _profile_error("Profile paths must not contain reparse points.", path)
        is_directory = bool(information.FileAttributes & self.FILE_ATTRIBUTE_DIRECTORY)
        if is_directory != directory:
            kind = "directory" if directory else "regular file"
            raise _profile_error(f"Profile entry must be a {kind}.", path)
        if owner:
            owner_sid = ct.c_void_p()
            security = ct.c_void_p()
            error = self.advapi.GetSecurityInfo(
                ct.c_void_p(handle), self.SE_FILE_OBJECT, self.OWNER_SECURITY_INFORMATION,
                ct.byref(owner_sid), None, None, None, ct.byref(security),
            )
            if error:
                raise ct.WinError(error)
            try:
                actual = ct.string_at(owner_sid, self.advapi.GetLengthSid(owner_sid))
            finally:
                self.kernel.LocalFree(security)
            if actual != self.current_sid:
                raise _profile_error("Profile entries must be owned by the current user.", path)

    def read(self, handle: int, maximum: int) -> bytes:
        size = ct.c_longlong()
        if not self.kernel.GetFileSizeEx(handle, ct.byref(size)):
            raise self._last_error()
        if size.value > maximum:
            raise ValueError("Profile file exceeds its byte limit.")
        chunks = []
        remaining = maximum
        buffer = ct.create_string_buffer(min(64 * 1024, size.value + 1))
        while True:
            count = ct.c_ulong()
            if not self.kernel.ReadFile(handle, buffer, min(len(buffer), remaining + 1), ct.byref(count), None):
                raise self._last_error()
            if count.value == 0:
                return b"".join(chunks)
            remaining -= count.value
            if remaining < 0:
                raise ValueError("Profile file exceeds its byte limit.")
            chunks.append(buffer.raw[:count.value])

    def write(self, handle: int, data: bytes) -> None:
        for offset in range(0, len(data), 1024 * 1024):
            chunk = data[offset:offset + 1024 * 1024]
            buffer = ct.create_string_buffer(chunk)
            count = ct.c_ulong()
            if not self.kernel.WriteFile(handle, buffer, len(chunk), ct.byref(count), None):
                raise self._last_error()
            if count.value != len(chunk):
                raise OSError(errno.EIO, "Incomplete profile write.")
        if not self.kernel.FlushFileBuffers(handle):
            raise self._last_error()

    def rename_in_place(self, handle: int, name: str) -> None:
        encoded = name.encode("utf-16-le")
        offset = _RenameInfo.FileName.offset
        buffer = ct.create_string_buffer(ct.sizeof(_RenameInfo) + len(encoded))
        information = ct.cast(buffer, ct.POINTER(_RenameInfo)).contents
        information.ReplaceIfExists = 1
        information.FileNameLength = len(encoded)
        ct.memmove(ct.addressof(buffer) + offset, encoded, len(encoded))
        # Both entries are siblings in the directory of the already opened source.
        status = self.ntdll.NtSetInformationFile(
            handle, ct.byref(_IoStatusBlock()), buffer, len(buffer), self.FILE_RENAME_INFORMATION_CLASS,
        )
        if status < 0:
            raise self._nt_error(status, name)

    def delete(self, handle: int) -> None:
        information = _DispositionInfo(1)
        if not self.kernel.SetFileInformationByHandle(
                ct.c_void_p(handle), self.FILE_DISPOSITION_INFO_CLASS,
                ct.byref(information), ct.sizeof(information)):
            raise self._last_error()


class _WindowsDirectory:
    _DIRECTORY_OPTIONS = (_WindowsAPI.FILE_DIRECTORY_FILE
                          | _WindowsAPI.FILE_SYNCHRONOUS_IO_NONALERT
                          | _WindowsAPI.FILE_OPEN_FOR_BACKUP_INTENT
                          | _WindowsAPI.FILE_OPEN_REPARSE_POINT)
    _FILE_OPTIONS = (_WindowsAPI.FILE_NON_DIRECTORY_FILE
                     | _WindowsAPI.FILE_SYNCHRONOUS_IO_NONALERT
                     | _WindowsAPI.FILE_OPEN_REPARSE_POINT)
    _DIRECTORY_ACCESS = (_WindowsAPI.GENERIC_READ | _WindowsAPI.GENERIC_WRITE
                         | _WindowsAPI.DELETE | _WindowsAPI.SYNCHRONIZE
                         | _WindowsAPI.READ_CONTROL)

    def __init__(self, api: _WindowsAPI, handle: int, path: Path):
        self.api = api
        self.handle = handle
        self.path = path

    @staticmethod
    def _error_code(error: OSError) -> int | None:
        return getattr(error, "winerror", error.errno)

    @classmethod
    def _open_or_create_directory(cls, api: _WindowsAPI, root: int, name: str,
                                  access: int) -> int:
        try:
            return api.open_relative(root, name, access, api.FILE_OPEN,
                                     cls._DIRECTORY_OPTIONS)
        except OSError as error:
            if cls._error_code(error) not in {2, 3}:
                raise
        try:
            return api.open_relative(root, name, cls._DIRECTORY_ACCESS,
                                     api.FILE_CREATE, cls._DIRECTORY_OPTIONS)
        except OSError as error:
            if cls._error_code(error) not in {80, 183}:
                raise
            return api.open_relative(root, name, access, api.FILE_OPEN,
                                     cls._DIRECTORY_OPTIONS)

    @classmethod
    def open(cls, path: Path) -> _WindowsDirectory:
        api = _WindowsAPI()
        parts = path.parts
        handle = api.open_anchor(parts[0])
        try:
            api.validate(handle, Path(parts[0]), directory=True, owner=False)
            for index, component in enumerate(parts[1:]):
                final = index == len(parts) - 2
                access = cls._DIRECTORY_ACCESS if final else (
                    api.GENERIC_READ | api.SYNCHRONIZE | api.READ_CONTROL)
                child = cls._open_or_create_directory(api, handle, component, access)
                api.close(handle)
                handle = child
                api.validate(handle, Path(*parts[:index + 2]), directory=True,
                             owner=final)
            if len(parts) == 1:
                api.validate(handle, path, directory=True, owner=True)
            return cls(api, handle, path)
        except BaseException:
            api.close(handle)
            raise

    def child(self, name: str) -> _WindowsDirectory:
        name = _entry_name(name)
        handle = self._open_or_create_directory(
            self.api, self.handle, name, self._DIRECTORY_ACCESS,
        )
        try:
            path = self.path / name
            self.api.validate(handle, path, directory=True, owner=True)
            return _WindowsDirectory(self.api, handle, path)
        except BaseException:
            self.api.close(handle)
            raise

    @staticmethod
    def _missing(error: OSError) -> bool:
        return _WindowsDirectory._error_code(error) in {2, 3}

    def _open_regular(self, name: str, access: int) -> int:
        name = _entry_name(name)
        handle = self.api.open_relative(
            self.handle, name, access | self.api.FILE_READ_ATTRIBUTES
            | self.api.READ_CONTROL | self.api.SYNCHRONIZE,
            self.api.FILE_OPEN, self._FILE_OPTIONS,
        )
        try:
            self.api.validate(handle, self.path / name, directory=False, owner=True)
            return handle
        except BaseException:
            self.api.close(handle)
            raise

    def _inspect_optional(self, name: str) -> bool:
        try:
            handle = self._open_regular(name, self.api.FILE_READ_ATTRIBUTES)
        except OSError as error:
            if self._missing(error):
                return False
            raise
        self.api.close(handle)
        return True

    def read_bytes(self, name: str, maximum: int) -> bytes:
        handle = self._open_regular(name, self.api.GENERIC_READ)
        try:
            return self.api.read(handle, maximum)
        finally:
            self.api.close(handle)

    def open_lock(self, name: str):
        import msvcrt

        handle = self.api.open_relative(
            self.handle, name, self.api.GENERIC_READ | self.api.GENERIC_WRITE | self.api.SYNCHRONIZE,
            self.api.FILE_OPEN_IF, self._FILE_OPTIONS, self.api.FILE_ATTRIBUTE_NORMAL,
        )
        try:
            self.api.validate(handle, self.path / name, directory=False, owner=True)
            descriptor = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        except BaseException:
            self.api.close(handle)
            raise
        return os.fdopen(descriptor, "r+b")

    def atomic_write(self, name: str, data: bytes) -> None:
        name = _entry_name(name)
        self._inspect_optional(name)
        handle = 0
        renamed = False
        try:
            for _ in range(128):
                temporary = f".{name}.{secrets.token_hex(12)}.tmp"
                try:
                    handle = self.api.open_relative(
                        self.handle,
                        temporary,
                        self.api.GENERIC_WRITE | self.api.DELETE
                        | self.api.FILE_READ_ATTRIBUTES | self.api.READ_CONTROL
                        | self.api.SYNCHRONIZE,
                        self.api.FILE_CREATE,
                        self._FILE_OPTIONS,
                        self.api.FILE_ATTRIBUTE_NORMAL,
                    )
                    break
                except OSError as error:
                    if getattr(error, "winerror", error.errno) in {80, 183}:
                        continue
                    raise
            else:
                raise FileExistsError("Could not allocate a profile temporary file.")
            self.api.validate(handle, self.path / temporary, directory=False, owner=True)
            self.api.write(handle, data)
            self.api.rename_in_place(handle, name)
            renamed = True
        finally:
            if handle:
                if not renamed:
                    try:
                        self.api.delete(handle)
                    except OSError:
                        pass
                self.api.close(handle)

    def replace(self, source: str, target: str) -> None:
        source = _entry_name(source)
        target = _entry_name(target)
        self._inspect_optional(target)
        handle = self._open_regular(source, self.api.DELETE)
        try:
            self.api.rename_in_place(handle, target)
        finally:
            self.api.close(handle)

    def unlink(self, name: str, *, missing_ok: bool = False) -> None:
        try:
            handle = self._open_regular(name, self.api.DELETE)
        except OSError as error:
            if missing_ok and self._missing(error):
                return
            raise
        try:
            self.api.delete(handle)
        finally:
            self.api.close(handle)

    def close(self) -> None:
        if self.handle:
            self.api.close(self.handle)
            self.handle = 0


class ProfileDirectory:
    """A current-user-owned directory held open for no-follow profile I/O."""

    def __init__(self, path: Path, *, _backend=None):
        self.path = Path(os.path.abspath(os.path.expanduser(os.fspath(path))))
        if _backend is not None:
            self._backend = _backend
        elif os.name == "nt":
            self._backend = _WindowsDirectory.open(self.path)
        else:
            self._backend = _PosixDirectory.open(self.path)

    def child(self, name: str) -> ProfileDirectory:
        name = _entry_name(name)
        return ProfileDirectory(self.path / name, _backend=self._backend.child(name))

    def read_bytes(self, name: str, maximum: int) -> bytes:
        return self._backend.read_bytes(_entry_name(name), maximum)

    def open_lock(self, name: str):
        return self._backend.open_lock(_entry_name(name))

    def atomic_write(self, name: str, data: bytes) -> None:
        self._backend.atomic_write(_entry_name(name), data)

    def replace(self, source: str, target: str) -> None:
        self._backend.replace(_entry_name(source), _entry_name(target))

    def quarantine(self, name: str) -> None:
        stem, suffix = os.path.splitext(_entry_name(name))
        self.replace(name, f"{stem}.invalid-{secrets.token_hex(16)}{suffix}")

    def unlink(self, name: str, *, missing_ok: bool = False) -> None:
        self._backend.unlink(_entry_name(name), missing_ok=missing_ok)

    def close(self) -> None:
        backend = getattr(self, "_backend", None)
        if backend is not None:
            backend.close()

    def __del__(self):
        try:
            self.close()
        except OSError:
            pass
