/* Single-file launcher around a PREBUILT GUI host and verified update payload.
 * It never compiles anything and does not launch PowerShell. The native GUI host
 * owns all normal UI, and starts hidden extraction/installation workers itself.
 */
#include "native/common.h"
#include "build-single/expected_hashes.h"
static WCHAR root[CAP],host[CAP],script[CAP],payload[CAP],cmd[CAP],launch_cmd[CAP],logpath[CAP],evidence[CAP];
static int self_test;
static void self_test_failure(DWORD error){
 if(!self_test)return;
 static WCHAR number[40],report[256],path[CAP];static char utf8[1024];
 CreateDirectoryW(evidence,0);decimal(number,40,error);
 wcopy(report,256,L"{\"status\":\"FAIL\",\"installation_performed\":false,\"launcher_error\":");wcat(report,256,number);wcat(report,256,L"}");
 int size=WideCharToMultiByte(65001,0,report,-1,utf8,1024,0,0);
 if(size>0&&join(path,CAP,evidence,L"launcher-report.json"))write_bytes(path,utf8,(DWORD)size-1,2);
}
static void emergency(CW message){
 DWORD error=GetLastError();
 DWORD n=GetEnvironmentVariableW(L"LOCALAPPDATA",logpath,CAP);
 if(n&&n<CAP-100){wcat(logpath,CAP,L"\\ExpertIDLE");CreateDirectoryW(logpath,0);wcat(logpath,CAP,L"\\setup-launcher-error.log");
  WCHAR code[40];decimal(code,40,error);static WCHAR full[4096];wcopy(full,4096,message);wcat(full,4096,L"\r\nWin32 error: ");wcat(full,4096,code);wcat(full,4096,L"\r\n");char *utf=HeapAlloc(GetProcessHeap(),0,(wl(full)+1)*4);
  if(utf){int size=WideCharToMultiByte(65001,0,full,-1,utf,(int)((wl(full)+1)*4),0,0);if(size>0)write_bytes(logpath,utf,(DWORD)size-1,2);HeapFree(GetProcessHeap(),0,utf);}
 }
 MessageBoxW(0,message,L"ExpertIDLE · ошибка запуска установщика",16);ExitProcess(1);
}
static void extract_verified(WORD id,CW path,const BYTE expected[32]){
 HANDLE res=FindResourceW(0,PTR_RES(id),PTR_RES(10));if(!res)emergency(L"В установщике отсутствует компонент. Скачайте новый EXE.");
 DWORD n=SizeofResource(0,res);BYTE *data=LockResource(LoadResource(0,res));BYTE digest[32];
 if(!data||!n||n>314572800||!sha256(data,n,digest)||!byte_equal(digest,expected,32))emergency(L"Нарушена целостность встроенного компонента. Запуск остановлен.");
 if(!write_bytes(path,data,n,1))emergency(L"Не удалось записать установщик во временную папку. Проверьте права и свободное место.");
 // Verify the actual bytes on disk before executing the extracted GUI host.
 HANDLE f=CreateFileW(path,0x80000000,1,0,3,0x80,0);if(f==INVALID_HANDLE)emergency(L"Не удалось проверить записанный компонент.");
 IPTR size=0;if(!GetFileSizeEx(f,&size)||size!=(IPTR)n){CloseHandle(f);emergency(L"Размер записанного компонента не совпал.");}
 BYTE *read=HeapAlloc(GetProcessHeap(),0,n);if(!read){CloseHandle(f);emergency(L"Недостаточно памяти для проверки установщика.");}
 DWORD got=0;BOOL ok=ReadFile(f,read,n,&got,0);CloseHandle(f);
 int valid=ok&&got==n&&sha256(read,n,digest)&&byte_equal(digest,expected,32);HeapFree(GetProcessHeap(),0,read);
 if(!valid)emergency(L"Повреждён записанный компонент. Запуск остановлен.");
}
static void cleanup(PW path,unsigned depth){
 if(depth>64)return;DWORD flags=GetFileAttributesW(path);if(flags==0xffffffffu)return;
 if(flags&0x400){RemoveDirectoryW(path);return;}
 unsigned base=wl(path);if(base>CAP-300)return;wcat(path,CAP,L"\\*");FIND_DATA found;HANDLE search=FindFirstFileW(path,&found);path[base]=0;
 if(search!=INVALID_HANDLE){do{if(found.name[0]=='.'&&(!found.name[1]||(found.name[1]=='.'&&!found.name[2])))continue;
   wcat(path,CAP,L"\\");wcat(path,CAP,found.name);if(found.attributes&0x10){if(found.attributes&0x400)RemoveDirectoryW(path);else cleanup(path,depth+1);}else DeleteFileW(path);path[base]=0;
  }while(FindNextFileW(search,&found));FindClose(search);}
 RemoveDirectoryW(path);
}
void start(void){
 SetCurrentProcessExplicitAppUserModelID(L"ExpertXDA.ExpertIDLE.Setup");
 DWORD n=GetTempPathW(CAP,root);if(!n||n>CAP-100)emergency(L"Не найдена временная папка Windows.");
 BYTE random[16];if(BCryptGenRandom(0,random,16,2)<0)emergency(L"Не удалось создать безопасную временную папку.");
 wcat(root,CAP,L"ExpertIDLE-Setup-");for(unsigned i=0;i<16;i++){WCHAR hex[3]={L"0123456789abcdef"[random[i]>>4],L"0123456789abcdef"[random[i]&15],0};wcat(root,CAP,hex);}
 if(!CreateDirectoryW(root,0))emergency(L"Не удалось создать временную папку установки.");
 join(host,CAP,root,L"ExpertIDLE.SetupHost.exe");join(script,CAP,root,L"bootstrap.ps1");join(payload,CAP,root,L"update.eidupdate");
 extract_verified(202,host,EID_HOST_HASH);extract_verified(201,script,EID_SCRIPT_HASH);extract_verified(200,payload,EID_PAYLOAD_HASH);
 cmd[0]=0;if(!quote(cmd,CAP,host)||!wcat(cmd,CAP,L"--bootstrap ")||!quote(cmd,CAP,root))emergency(L"Слишком длинный путь установщика.");
 int argc=0;PW *argv=CommandLineToArgvW(GetCommandLineW(),&argc);
 if(!argv)emergency(L"Не удалось прочитать параметры установщика.");
 // Explicit non-destructive evidence mode. Never forward arbitrary commands.
 if(argc>1){if(argc!=3||!weq(argv[1],L"--self-test")||!argv[2][0])emergency(L"Допустимый параметр: --self-test <папка проверки>.");
  self_test=1;wcopy(evidence,CAP,argv[2]);
  if(!wcat(cmd,CAP,L"--self-test ")||!quote(cmd,CAP,argv[2]))emergency(L"Слишком длинный путь проверки.");}
 LocalFree(argv);
 wcopy(launch_cmd,CAP,cmd);
 STARTUPINFOW si;PROCESS_INFORMATION pi;zero(&si,sizeof(si));zero(&pi,sizeof(pi));si.cb=sizeof(si);
 DWORD launch_error=0;BOOL started=0;
 for(unsigned attempt=0;attempt<51;attempt++){
  wcopy(cmd,CAP,launch_cmd);started=CreateProcessW(host,cmd,0,0,0,0,0,0,&si,&pi);if(started)break;
  launch_error=GetLastError();if((launch_error!=5&&launch_error!=32&&launch_error!=33)||attempt==50)break;Sleep(100);
 }
 if(!started){self_test_failure(launch_error);if(self_test)ExitProcess(launch_error?launch_error:1);emergency(L"Windows не запустила готовый GUI-host ExpertIDLE. Проверьте журнал защиты Windows.");}
 CloseHandle(pi.hThread);WaitForSingleObject(pi.hProcess,0xffffffff);DWORD code=1;GetExitCodeProcess(pi.hProcess,&code);CloseHandle(pi.hProcess);
 // Failure keeps only this isolated temp tree for investigation; never erase logs.
 if(code==0||code==1223)cleanup(root,0);ExitProcess(code);
}
