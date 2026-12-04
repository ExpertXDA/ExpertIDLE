"""Ahead-of-time native setup host. No C#/.NET/WPF on the end user's PC.

Cross-compilation validates code generation and resources, not native execution.
Uses the bundled documented Win32 ABI subset and LLVM or MSVC; no third-party
runtime, fonts, SDK redistribution or executable compression/obfuscation.
"""
from __future__ import annotations
from pathlib import Path
import hashlib,json,re,subprocess,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.build_windows_launchers import entry,libraries
from tools.version_resource import version_info
from expertidle import __version__
from tools.native_toolchain import compile_c,link_executable,toolchain

EXPORTS={
'gdiplus':['GdiplusStartup','GdiplusShutdown','GdipCreateFromHDC','GdipDeleteGraphics','GdipSetSmoothingMode','GdipSetPixelOffsetMode','GdipCreatePath','GdipDeletePath','GdipAddPathArc','GdipClosePathFigure','GdipCreateSolidFill','GdipDeleteBrush','GdipCreateLineBrush','GdipFillPath','GdipDrawPath','GdipCreatePen1','GdipDeletePen','GdipDrawLine','GdipFillEllipse'],
'kernel32': ['GetModuleHandleW','GetModuleFileNameW','GetCommandLineW','LocalFree','GetProcessHeap','HeapAlloc','HeapFree','LoadLibraryExW','GetProcAddress','FreeLibrary','GetLastError','GetEnvironmentVariableW','SetEnvironmentVariableW','GetTempPathW','GetSystemDirectoryW','GetFileAttributesW','CreateDirectoryW','RemoveDirectoryW','DeleteFileW','CopyFileW','CreateFileW','ReadFile','WriteFile','GetFileSizeEx','SetFilePointerEx','FlushFileBuffers','CloseHandle','GetPrivateProfileStringW','GetPrivateProfileIntW','WritePrivateProfileStringW','MultiByteToWideChar','WideCharToMultiByte','CreateProcessW','WaitForSingleObject','GetExitCodeProcess','TerminateProcess','ExitProcess','GetTickCount64','GetCurrentProcessId','Sleep','FindResourceW','LoadResource','LockResource','SizeofResource','FindFirstFileW','FindNextFileW','FindClose','GlobalAlloc','GlobalLock','GlobalUnlock','GlobalFree'],
'user32': ['CallWindowProcW','RedrawWindow','RegisterClassExW','CreateWindowExW','DestroyWindow','DefWindowProcW','ShowWindow','UpdateWindow','InvalidateRect','GetClientRect','GetWindowRect','SetWindowPos','MoveWindow','EnableWindow','IsWindowEnabled','IsWindowVisible','SetWindowTextW','GetWindowTextW','SendMessageW','PostMessageW','GetMessageW','TranslateMessage','DispatchMessageW','IsDialogMessageW','PostQuitMessage','SetTimer','KillTimer','BeginPaint','EndPaint','FillRect','DrawTextW','DrawIconEx','LoadImageW','LoadCursorW','GetDC','ReleaseDC','SetFocus','GetWindowThreadProcessId','GetFocus','GetParent','SetForegroundWindow','ClientToScreen','ScreenToClient','TrackMouseEvent','SetLayeredWindowAttributes','SetWindowLongPtrW','GetWindowLongPtrW','SystemParametersInfoW','GetDpiForWindow','SetProcessDpiAwarenessContext','MonitorFromWindow','GetMonitorInfoW','PrintWindow','OpenClipboard','CloseClipboard','EmptyClipboard','SetClipboardData','MessageBoxW'],
'gdi32':['IntersectClipRect','SaveDC','RestoreDC','CreateSolidBrush','CreatePen','CreateFontW','SelectObject','DeleteObject','SetTextColor','SetBkColor','SetBkMode','RoundRect','MoveToEx','LineTo','CreateCompatibleDC','DeleteDC','CreateCompatibleBitmap','BitBlt','GetDIBits'],
'shell32':['SetCurrentProcessExplicitAppUserModelID','CommandLineToArgvW'],
'bcrypt':['BCryptGenRandom','BCryptOpenAlgorithmProvider','BCryptHash','BCryptCloseAlgorithmProvider'],
'comdlg32':['GetOpenFileNameW','GetSaveFileNameW'],
'dwmapi':['DwmSetWindowAttribute']}


def icon_resources():
    import struct
    ico=(ROOT/'assets/ExpertIDLE.ico').read_bytes();count=struct.unpack_from('<H',ico,4)[0]
    data=entry(0,0,b'');group=struct.pack('<HHH',0,1,count)
    for i in range(count):
        w,h,c,u,planes,bits,n,off=struct.unpack_from('<BBBBHHII',ico,6+16*i)
        data+=entry(3,i+1,ico[off:off+n]);group+=struct.pack('<BBBBHHIH',w,h,c,0,planes,bits,n,i+1)
    return data+entry(14,1,group)+entry(24,1,(ROOT/'windows/host.manifest').read_bytes())


def build():
    folder=ROOT/'windows/build-native';folder.mkdir(exist_ok=True)
    target=ROOT/'windows/ExpertIDLE.SetupHost.exe';obj=folder/'host.obj'
    (folder/'host.res').write_bytes(icon_resources()+entry(16,1,version_info(__version__,target.name,'ExpertIDLE Installer')))
    libs=libraries(folder,EXPORTS)
    compile_c(ROOT/'windows/native/setup_host.c',obj,[f'EID_VERSION=L"{__version__}"'])
    link_executable(target,[obj,*libs,folder/'host.res'])
    result={'version':__version__,'path':str(target),'bytes':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'compiler_warnings_as_errors':True,'compiler_kind':toolchain()['kind'],'build':'PASS','windows_execution':'NOT_RUN','clr_dependency':False}
    print(json.dumps(result,indent=2));return result
if __name__=='__main__':build()
