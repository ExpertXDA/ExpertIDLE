/* First-party minimal Windows x64 ABI declarations for the build without an SDK.
 * All imported APIs are documented Win32 APIs. No private/undocumented entrypoints.
 */
#ifndef EXPERT_WIN32_MIN_H
#define EXPERT_WIN32_MIN_H
#ifdef _WIN32
#define WIN __stdcall
#ifdef EID_TEST_NO_IMPORT
#define DLL
#else
#define DLL __declspec(dllimport)
#endif
typedef unsigned long DWORD; typedef long LONG;
#else
#include <stdint.h>
#define WIN
#define DLL
typedef uint32_t DWORD; typedef int32_t LONG;
#endif
typedef int BOOL; typedef unsigned short WORD,WCHAR; typedef unsigned char BYTE;
typedef unsigned int UINT; typedef unsigned long long UPTR,SIZE_T,WPARAM;
typedef long long IPTR,LPARAM,LRESULT; typedef void *HANDLE,*HWND,*HDC,*HBRUSH,*HPEN,*HFONT,*HICON,*HBITMAP,*HMENU;
typedef const WCHAR *CW; typedef WCHAR *PW;
typedef struct {LONG left,top,right,bottom;} RECT;
typedef struct {LONG x,y;} POINT;
typedef struct {DWORD low,high;} FILETIME;
typedef struct {DWORD length;void *descriptor;BOOL inherit;} SECURITY;
typedef struct {DWORD cb;PW lpReserved,lpDesktop,lpTitle;DWORD dwX,dwY,dwXSize,dwYSize,dwXCountChars,dwYCountChars,dwFillAttribute,dwFlags;WORD wShowWindow,cbReserved2;BYTE *lpReserved2;HANDLE hStdInput,hStdOutput,hStdError;} STARTUPINFOW;
typedef struct {HANDLE hProcess,hThread;DWORD dwProcessId,dwThreadId;} PROCESS_INFORMATION;
typedef LRESULT(WIN *WNDPROC)(HWND,UINT,WPARAM,LPARAM);
typedef struct {UINT cbSize,style;WNDPROC proc;int cbClsExtra,cbWndExtra;HANDLE instance;HICON icon;HANDLE cursor;HBRUSH background;CW menuName,className;HICON iconSmall;} WNDCLASSEXW;
typedef struct {HWND hwnd;UINT message;WPARAM wParam;LPARAM lParam;DWORD time;POINT pt;DWORD private;} MSG;
typedef struct {HDC hdc;BOOL erase;RECT rect;BOOL restore,incUpdate;BYTE reserved[32];} PAINTSTRUCT;
typedef struct {UINT type,id,item,action,state;HWND hwnd;HDC dc;RECT rect;UPTR data;} DRAWITEMSTRUCT;
typedef struct {DWORD size;HWND owner;HANDLE instance;CW filter;PW customFilter;DWORD maxCustom,index;PW file;DWORD maxFile;PW fileTitle;DWORD maxTitle;CW initialDir,title;DWORD flags;WORD fileOffset,extension;CW defExt;LPARAM custom;void *hook;CW templateName;void *reserved;DWORD reserved2,flagsEx;} OPENFILENAMEW;
typedef struct {DWORD size,flags;HWND track;DWORD hover;} TRACKMOUSEEVENT;
typedef struct {DWORD size;POINT reserved,maxSize,maxPosition,minTrack,maxTrack;} UNUSED_MINMAX;
typedef struct {POINT reserved,maxSize,maxPosition,minTrack,maxTrack;} MINMAXINFO;
typedef struct {UINT cbSize;RECT monitor,work;DWORD flags;} MONITORINFO;
typedef struct {DWORD attributes;FILETIME creation,access,write;DWORD sizeHigh,sizeLow,reserved0,reserved1;WCHAR name[260],alternate[14];} FIND_DATA;
#define INVALID_HANDLE ((HANDLE)(IPTR)-1)
#define RGB(r,g,b) ((DWORD)((r)|((g)<<8)|((b)<<16)))
#define LOWORD(v) ((WORD)((UPTR)(v)&0xffff))
#define HIWORD(v) ((WORD)(((UPTR)(v)>>16)&0xffff))
#define PTR_RES(id) ((CW)(UPTR)(id))
DLL HANDLE WIN GetModuleHandleW(CW); DLL DWORD WIN GetModuleFileNameW(HANDLE,PW,DWORD);
DLL void WIN Sleep(DWORD);
DLL PW WIN GetCommandLineW(void); DLL PW *WIN CommandLineToArgvW(CW,int*);
DLL HANDLE WIN LocalFree(HANDLE); DLL HANDLE WIN GetProcessHeap(void);
DLL void *WIN HeapAlloc(HANDLE,DWORD,SIZE_T); DLL BOOL WIN HeapFree(HANDLE,DWORD,void*);
DLL HANDLE WIN LoadLibraryExW(CW,HANDLE,DWORD); DLL void *WIN GetProcAddress(HANDLE,const char*);
DLL BOOL WIN FreeLibrary(HANDLE); DLL DWORD WIN GetLastError(void);
DLL DWORD WIN GetEnvironmentVariableW(CW,PW,DWORD); DLL BOOL WIN SetEnvironmentVariableW(CW,CW);
DLL DWORD WIN GetTempPathW(DWORD,PW); DLL DWORD WIN GetSystemDirectoryW(PW,UINT);
DLL DWORD WIN GetFileAttributesW(CW); DLL BOOL WIN CreateDirectoryW(CW,void*);
DLL BOOL WIN RemoveDirectoryW(CW); DLL BOOL WIN DeleteFileW(CW); DLL BOOL WIN CopyFileW(CW,CW,BOOL);
DLL HANDLE WIN CreateFileW(CW,DWORD,DWORD,void*,DWORD,DWORD,HANDLE);
DLL BOOL WIN ReadFile(HANDLE,void*,DWORD,DWORD*,void*); DLL BOOL WIN WriteFile(HANDLE,const void*,DWORD,DWORD*,void*);
DLL BOOL WIN GetFileSizeEx(HANDLE,IPTR*); DLL BOOL WIN SetFilePointerEx(HANDLE,IPTR,IPTR*,DWORD);
DLL BOOL WIN FlushFileBuffers(HANDLE); DLL BOOL WIN CloseHandle(HANDLE);
DLL DWORD WIN GetPrivateProfileStringW(CW,CW,CW,PW,DWORD,CW);
DLL UINT WIN GetPrivateProfileIntW(CW,CW,int,CW);
DLL BOOL WIN WritePrivateProfileStringW(CW,CW,CW,CW);
DLL int WIN MultiByteToWideChar(UINT,DWORD,const char*,int,PW,int);
DLL int WIN WideCharToMultiByte(UINT,DWORD,CW,int,char*,int,const char*,BOOL*);
DLL BOOL WIN CreateProcessW(CW,PW,void*,void*,BOOL,DWORD,void*,CW,STARTUPINFOW*,PROCESS_INFORMATION*);
DLL DWORD WIN WaitForSingleObject(HANDLE,DWORD); DLL BOOL WIN GetExitCodeProcess(HANDLE,DWORD*);
DLL BOOL WIN TerminateProcess(HANDLE,UINT); DLL void WIN ExitProcess(UINT);
DLL unsigned long long WIN GetTickCount64(void); DLL DWORD WIN GetCurrentProcessId(void);
DLL HANDLE WIN FindResourceW(HANDLE,CW,CW); DLL HANDLE WIN LoadResource(HANDLE,HANDLE);
DLL void *WIN LockResource(HANDLE); DLL DWORD WIN SizeofResource(HANDLE,HANDLE);
DLL HANDLE WIN FindFirstFileW(CW,FIND_DATA*); DLL BOOL WIN FindNextFileW(HANDLE,FIND_DATA*); DLL BOOL WIN FindClose(HANDLE);
DLL LONG WIN BCryptGenRandom(HANDLE,BYTE*,DWORD,DWORD);
DLL LONG WIN BCryptOpenAlgorithmProvider(HANDLE*,CW,CW,DWORD);
DLL LONG WIN BCryptHash(HANDLE,BYTE*,DWORD,BYTE*,DWORD,BYTE*,DWORD);
DLL LONG WIN BCryptCloseAlgorithmProvider(HANDLE,DWORD);
DLL LONG WIN SetCurrentProcessExplicitAppUserModelID(CW);
DLL WORD WIN RegisterClassExW(const WNDCLASSEXW*);
DLL HWND WIN CreateWindowExW(DWORD,CW,CW,DWORD,int,int,int,int,HWND,HMENU,HANDLE,void*);
DLL BOOL WIN DestroyWindow(HWND); DLL LRESULT WIN DefWindowProcW(HWND,UINT,WPARAM,LPARAM);
DLL BOOL WIN ShowWindow(HWND,int); DLL BOOL WIN UpdateWindow(HWND); DLL BOOL WIN InvalidateRect(HWND,const RECT*,BOOL);
DLL BOOL WIN GetClientRect(HWND,RECT*); DLL BOOL WIN GetWindowRect(HWND,RECT*);
DLL BOOL WIN SetWindowPos(HWND,HWND,int,int,int,int,UINT); DLL BOOL WIN MoveWindow(HWND,int,int,int,int,BOOL);
DLL BOOL WIN EnableWindow(HWND,BOOL); DLL BOOL WIN IsWindowEnabled(HWND); DLL BOOL WIN IsWindowVisible(HWND);
DLL BOOL WIN SetWindowTextW(HWND,CW); DLL int WIN GetWindowTextW(HWND,PW,int);
DLL LRESULT WIN SendMessageW(HWND,UINT,WPARAM,LPARAM); DLL BOOL WIN PostMessageW(HWND,UINT,WPARAM,LPARAM);
DLL BOOL WIN GetMessageW(MSG*,HWND,UINT,UINT); DLL BOOL WIN TranslateMessage(const MSG*); DLL LRESULT WIN DispatchMessageW(const MSG*);
DLL BOOL WIN IsDialogMessageW(HWND,MSG*); DLL void WIN PostQuitMessage(int);
DLL UPTR WIN SetTimer(HWND,UPTR,UINT,void*); DLL BOOL WIN KillTimer(HWND,UPTR);
DLL HDC WIN BeginPaint(HWND,PAINTSTRUCT*); DLL BOOL WIN EndPaint(HWND,const PAINTSTRUCT*);
DLL int WIN FillRect(HDC,const RECT*,HBRUSH); DLL int WIN DrawTextW(HDC,CW,int,RECT*,UINT);
DLL BOOL WIN DrawIconEx(HDC,int,int,HICON,int,int,UINT,HBRUSH,UINT);
DLL HANDLE WIN LoadImageW(HANDLE,CW,UINT,int,int,UINT); DLL HANDLE WIN LoadCursorW(HANDLE,CW);
DLL HDC WIN GetDC(HWND); DLL int WIN ReleaseDC(HWND,HDC);
DLL DWORD WIN GetWindowThreadProcessId(HWND,DWORD*);
DLL HWND WIN SetFocus(HWND); DLL HWND WIN GetFocus(void); DLL HWND WIN GetParent(HWND);
DLL BOOL WIN SetForegroundWindow(HWND); DLL BOOL WIN ClientToScreen(HWND,POINT*); DLL BOOL WIN ScreenToClient(HWND,POINT*);
DLL BOOL WIN TrackMouseEvent(TRACKMOUSEEVENT*); DLL BOOL WIN SetLayeredWindowAttributes(HWND,DWORD,BYTE,DWORD);
DLL IPTR WIN SetWindowLongPtrW(HWND,int,IPTR); DLL IPTR WIN GetWindowLongPtrW(HWND,int);
DLL BOOL WIN SystemParametersInfoW(UINT,UINT,void*,UINT); DLL UINT WIN GetDpiForWindow(HWND);
DLL BOOL WIN SetProcessDpiAwarenessContext(HANDLE); DLL HANDLE WIN MonitorFromWindow(HWND,DWORD);
DLL BOOL WIN GetMonitorInfoW(HANDLE,MONITORINFO*); DLL BOOL WIN PrintWindow(HWND,HDC,UINT);
DLL BOOL WIN OpenClipboard(HWND); DLL BOOL WIN CloseClipboard(void); DLL BOOL WIN EmptyClipboard(void);
DLL HANDLE WIN SetClipboardData(UINT,HANDLE); DLL HANDLE WIN GlobalAlloc(UINT,SIZE_T); DLL void *WIN GlobalLock(HANDLE); DLL BOOL WIN GlobalUnlock(HANDLE); DLL HANDLE WIN GlobalFree(HANDLE);
DLL BOOL WIN GetOpenFileNameW(OPENFILENAMEW*); DLL BOOL WIN GetSaveFileNameW(OPENFILENAMEW*);
DLL int WIN MessageBoxW(HWND,CW,CW,UINT);
DLL HBRUSH WIN CreateSolidBrush(DWORD); DLL HPEN WIN CreatePen(int,int,DWORD);
DLL HFONT WIN CreateFontW(int,int,int,int,int,DWORD,DWORD,DWORD,DWORD,DWORD,DWORD,DWORD,DWORD,CW);
DLL HANDLE WIN SelectObject(HDC,HANDLE); DLL BOOL WIN DeleteObject(HANDLE);
DLL DWORD WIN SetTextColor(HDC,DWORD); DLL DWORD WIN SetBkColor(HDC,DWORD); DLL int WIN SetBkMode(HDC,int);
DLL BOOL WIN RoundRect(HDC,int,int,int,int,int,int); DLL BOOL WIN MoveToEx(HDC,int,int,POINT*); DLL BOOL WIN LineTo(HDC,int,int);
DLL HDC WIN CreateCompatibleDC(HDC); DLL BOOL WIN DeleteDC(HDC); DLL HBITMAP WIN CreateCompatibleBitmap(HDC,int,int);
DLL BOOL WIN BitBlt(HDC,int,int,int,int,HDC,int,int,DWORD);
DLL int WIN GetDIBits(HDC,HBITMAP,UINT,UINT,void*,void*,UINT);
DLL LONG WIN DwmSetWindowAttribute(HWND,DWORD,const void*,DWORD);
#endif
