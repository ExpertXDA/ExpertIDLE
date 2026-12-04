/* ExpertIDLE native GUI host.
 * CPython is loaded into THIS process through its public Py_Main entry point.
 * No Python-owned GUI and no copied/rebranded python.exe. A one-time legacy
 * metadata migration may use a hidden Python helper before DLL loading.
 * Only a user-code kernel / language services use separate interpreters.
 */
typedef unsigned long DWORD;
typedef int BOOL;
typedef unsigned short WCHAR;
typedef unsigned short WORD;
typedef struct {DWORD cb; WCHAR *lpReserved,*lpDesktop,*lpTitle; DWORD dwX,dwY,dwXSize,dwYSize,dwXCountChars,dwYCountChars,dwFillAttribute,dwFlags; WORD wShowWindow,cbReserved2; unsigned char *lpReserved2; void *hStdInput,*hStdOutput,*hStdError;} STARTUPINFOW;
typedef struct {void *hProcess,*hThread;DWORD dwProcessId,dwThreadId;} PROCESS_INFORMATION;
typedef void *HANDLE;
typedef const WCHAR *LPCWSTR;
typedef WCHAR *LPWSTR;
#define DLL __declspec(dllimport)
DLL BOOL __stdcall CreateProcessW(LPCWSTR,LPWSTR,void*,void*,BOOL,DWORD,void*,LPCWSTR,STARTUPINFOW*,PROCESS_INFORMATION*);
DLL DWORD __stdcall WaitForSingleObject(HANDLE,DWORD);
DLL BOOL __stdcall GetExitCodeProcess(HANDLE,DWORD*);
DLL BOOL __stdcall CloseHandle(HANDLE);
DLL DWORD __stdcall GetModuleFileNameW(HANDLE,LPWSTR,DWORD);
DLL DWORD __stdcall GetPrivateProfileStringW(LPCWSTR,LPCWSTR,LPCWSTR,LPWSTR,DWORD,LPCWSTR);
DLL LPWSTR __stdcall GetCommandLineW(void);
DLL LPWSTR *__stdcall CommandLineToArgvW(LPCWSTR,int *);
DLL HANDLE __stdcall LocalFree(HANDLE);
DLL HANDLE __stdcall LoadLibraryExW(LPCWSTR,HANDLE,DWORD);
DLL void *__stdcall GetProcAddress(HANDLE,const char *);
DLL BOOL __stdcall SetEnvironmentVariableW(LPCWSTR,LPCWSTR);
DLL BOOL __stdcall SetCurrentDirectoryW(LPCWSTR);
DLL DWORD __stdcall GetFileAttributesW(LPCWSTR);
DLL int __stdcall MessageBoxW(HANDLE,LPCWSTR,LPCWSTR,unsigned int);
DLL void __stdcall ExitProcess(unsigned int);
DLL long __stdcall SetCurrentProcessExplicitAppUserModelID(LPCWSTR);
static WCHAR root[32768],python[32768],dllpath[32768],ini[32768],script[32768];
static LPWSTR args[2048];
static WCHAR migration_command[32768];
static STARTUPINFOW migration_si;
static PROCESS_INFORMATION migration_pi;
static void fail(LPCWSTR text){MessageBoxW(0,text,L"ExpertIDLE",16);ExitProcess(1);}
static unsigned int length(LPCWSTR s){unsigned int n=0;while(s[n])n++;return n;}
static void append(LPWSTR dest,LPCWSTR src){unsigned int n=length(dest),i=0;while(src[i]){if(n+i>=32766)fail(L"Слишком длинный путь установки ExpertIDLE.");dest[n+i]=src[i];i++;}dest[n+i]=0;}
static BOOL absolute(LPCWSTR s){return (s[0] && s[1]==':' && (s[2]=='\\' || s[2]=='/')) || (s[0]=='\\' && s[1]=='\\');}
static void read_path(LPCWSTR key,LPWSTR out){
 DWORD n=GetPrivateProfileStringW(L"ExpertIDLE",key,L"",out,32768,ini);
 if(!n||n>=32767||!absolute(out)||GetFileAttributesW(out)==0xffffffff)
   fail(L"Не найдены компоненты запуска ExpertIDLE. Запустите новый установщик для восстановления. Настройки и проекты сохранятся.");
}
static void migrate_legacy_launcher(void){
 /* Only used after a pre-qt.14 installer copied its legacy launcher.ini.
    The private helper writes exact DLL metadata, never opens a GUI. */
 append(migration_command,L"\"");append(migration_command,python);append(migration_command,L"\" -I -S -X utf8 \"");
 append(migration_command,script);append(migration_command,L"\" --prepare-native-host");
 migration_si.cb=sizeof(migration_si);
 if(!CreateProcessW(python,migration_command,0,0,0,0x08000000,0,root,&migration_si,&migration_pi))
   fail(L"Не удалось обновить компоненты запуска. Используйте новый Setup.exe.");
 CloseHandle(migration_pi.hThread);
 DWORD waited=WaitForSingleObject(migration_pi.hProcess,45000),code=1;
 if(waited==0)GetExitCodeProcess(migration_pi.hProcess,&code);
 CloseHandle(migration_pi.hProcess);
 if(waited!=0||code!=0)fail(L"Переход на собственный процесс не завершён. Используйте новый установщик ExpertIDLE; пользовательские данные сохранятся.");
}
void start(void){
 typedef int (__cdecl *PythonMain)(int,LPWSTR *);
 SetCurrentProcessExplicitAppUserModelID(L"ExpertXDA.ExpertIDLE");
 DWORD n=GetModuleFileNameW(0,root,32768);if(!n||n>=32767)fail(L"Не удалось определить папку ExpertIDLE.");
 while(n&&root[n-1]!='\\')n--;if(!n)fail(L"Неверный путь ExpertIDLE.");root[n-1]=0;
 append(ini,root);append(ini,L"\\launcher.ini");
 read_path(L"Python",python);
 append(script,root);append(script,L"\\launch.pyw");
 if(GetFileAttributesW(script)==0xffffffff)fail(L"Отсутствует launch.pyw. Восстановите ExpertIDLE установщиком.");
 if(!GetPrivateProfileStringW(L"ExpertIDLE",L"PythonDLL",L"",dllpath,32768,ini))migrate_legacy_launcher();
 read_path(L"Python",python);read_path(L"PythonDLL",dllpath);
 /* Restrict dependent DLL loading: explicit DLL directory + safe defaults.
    Never search a project directory or accept a bare DLL name via PATH. */
 HANDLE module=LoadLibraryExW(dllpath,0,0x00000100|0x00001000);
 if(!module)fail(L"Не удалось загрузить библиотеку Python в ExpertIDLE.exe. Запустите установщик для проверки компонентов.");
 PythonMain py_main=(PythonMain)GetProcAddress(module,"Py_Main");
 if(!py_main)fail(L"У выбранного Python отсутствует Py_Main. Требуется обычный CPython x64.");
 int count=0;LPWSTR *original=CommandLineToArgvW(GetCommandLineW(),&count);
 if(!original||count<1||count>2040)fail(L"Не удалось прочитать параметры запуска ExpertIDLE.");
 /* argv[0] is the actual base interpreter path, so stdlib discovery uses the
    installed CPython. Py_Main is public Stable ABI; no copied PyConfig layout. */
 args[0]=python;args[1]=L"-I";args[2]=L"-S";args[3]=L"-X";args[4]=L"utf8";args[5]=script;
 for(int i=1;i<count;i++)args[5+i]=original[i];
 if(!SetEnvironmentVariableW(L"EXPERTIDLE_NATIVE_HOST",L"1")||!SetCurrentDirectoryW(root))
   fail(L"Не удалось подготовить запуск ExpertIDLE.");
 int result=py_main(count+5,args);
 LocalFree(original);
 ExitProcess((unsigned int)result);
}
