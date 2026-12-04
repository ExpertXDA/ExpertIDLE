/* Prebuilt, dependency-independent ExpertIDLE installer UI.
 * No CLR, WPF, C# compiler or interpreter is required to show this window.
 * Only hidden, bounded workers use PowerShell (ZIP/discovery) and Python (install).
 * Owner-drawn surfaces use the approved icon, named native controls, keyboard focus,
 * PerMonitorV2 layout and double-buffered painting. User projects are never opened.
 */
#include "common.h"
#ifdef EID_SINGLE_INSTALLER
#include "../build-single/expected_hashes.h"
static int embedded_temporary;
static void embedded_fail(CW message){MessageBoxW(0,message,L"ExpertIDLE · ошибка запуска установщика",16);ExitProcess(1);}
static void embedded_extract(WORD id,CW path,const BYTE expected[32]){
 HANDLE res=FindResourceW(0,PTR_RES(id),PTR_RES(10));if(!res)embedded_fail(L"В установщике отсутствует компонент. Скачайте новый EXE.");
 DWORD n=SizeofResource(0,res);BYTE *data=LockResource(LoadResource(0,res));BYTE digest[32];
 if(!data||!n||n>314572800||!sha256(data,n,digest)||!byte_equal(digest,expected,32))embedded_fail(L"Нарушена целостность встроенного компонента.");
 if(!write_bytes(path,data,n,1))embedded_fail(L"Не удалось записать временные данные установщика.");
 HANDLE f=CreateFileW(path,0x80000000,1,0,3,0x80,0);if(f==INVALID_HANDLE)embedded_fail(L"Не удалось проверить временные данные установщика.");
 IPTR size=0;if(!GetFileSizeEx(f,&size)||size!=(IPTR)n){CloseHandle(f);embedded_fail(L"Размер временного компонента не совпал.");}
 const DWORD chunk=64*1024;
 BYTE *read=HeapAlloc(GetProcessHeap(),0,chunk);if(!read){CloseHandle(f);embedded_fail(L"Недостаточно памяти для проверки установщика.");}
 int valid=1;
 for(DWORD offset=0;offset<n;){
  DWORD wanted=n-offset<chunk?n-offset:chunk,got=0;
  if(!ReadFile(f,read,wanted,&got,0)||got!=wanted||!byte_equal(read,data+offset,got)){valid=0;break;}
  offset+=got;
 }
 CloseHandle(f);HeapFree(GetProcessHeap(),0,read);
 if(!valid)embedded_fail(L"Повреждён записанный компонент установщика.");
}
static void embedded_cleanup(PW path,unsigned depth){
 if(depth>64)return;DWORD flags=GetFileAttributesW(path);if(flags==0xffffffffu)return;if(flags&0x400){RemoveDirectoryW(path);return;}
 unsigned base=wl(path);if(base>CAP-300)return;wcat(path,CAP,L"\\*");FIND_DATA found;HANDLE search=FindFirstFileW(path,&found);path[base]=0;
 if(search!=INVALID_HANDLE){do{if(found.name[0]=='.'&&(!found.name[1]||(found.name[1]=='.'&&!found.name[2])))continue;
  wcat(path,CAP,L"\\");wcat(path,CAP,found.name);if(found.attributes&0x10){if(found.attributes&0x400)RemoveDirectoryW(path);else embedded_cleanup(path,depth+1);}else DeleteFileW(path);path[base]=0;
 }while(FindNextFileW(search,&found));FindClose(search);}RemoveDirectoryW(path);
}
#endif
#ifndef EID_VERSION
#define EID_VERSION L"0.4.0-preview.14"
#endif
#ifndef EID_RUNTIME_MODE
#define EID_RUNTIME_MODE 0
#endif
static const int runtime_mode=EID_RUNTIME_MODE;
#define BG RGB(9,11,18)
#define PANEL RGB(19,21,33)
#define LINE RGB(48,53,75)
#define TEXT RGB(243,245,255)
#define MUTED RGB(172,178,205)
#define CYAN RGB(121,223,255)
#define PINK RGB(255,153,200)
#define WM_CREATE 1
#define WM_DESTROY 2
#define WM_SIZE 5
#define WM_CLOSE 16
#define WM_PAINT 15
#define WM_ERASEBKGND 20
#define WM_COMMAND 273
#define WM_TIMER 275
#define WM_NCCALCSIZE 131
#define WM_NCHITTEST 132
#define WM_CTLCOLORSTATIC 312
#define WM_CTLCOLOREDIT 307
#define WM_CTLCOLORLISTBOX 308
#define WM_DRAWITEM 43
#define WM_KEYDOWN 256
#define WM_MOUSEWHEEL 522
#define WS_CHILD 0x40000000u
#define WS_VISIBLE 0x10000000u
#define WS_TABSTOP 0x00010000u
#define WM_SETFONT 48
#define WM_GETFONT 49
#define BM_SETCHECK 241
#define BM_GETCHECK 240
#define GWLP_HINSTANCE -6
#define SWP_NOSIZE 1
#define SWP_NOMOVE 2
#define SWP_NOZORDER 4
#define SWP_NOACTIVATE 16
#define ID_LOG 10
#define ID_CANCEL 11
#define ID_INSTALL 12
#define ID_BROWSE 13
#define ID_PROBE 14
#define ID_DEST 15
#define ID_PYTHON 16
#define ID_INSTANCES 17
#define ID_DESKTOP 18
#define ID_QYES 30
#define ID_QNO 31
#define ID_SEARCH 40
#define ID_FIND 41
#define ID_COPY 42
#define ID_SAVE 43
#define ID_PAUSE 44
#define ID_LOGCLOSE 45
#define ID_MINIMIZE 46
#define ID_EXIT 47
static HWND main_window,content,log_window,question;
static HWND dest_edit,python_edit,instances,desktop,install_button,cancel_button,log_button,browse_button,probe_button;
static HWND query_edit,log_find,log_copy,log_save,log_pause,log_close,question_yes,question_no,min_button,exit_button;
static HANDLE module,process;
static HFONT body_font,title_font,small_font,mono_font;
static HBRUSH bg_brush,panel_brush,field_brush;
static HICON brand_icon;
static WCHAR temporary[CAP],source[CAP],powershell[CAP],destination[CAP],python_path[CAP];
static WCHAR status_file[CAP],discover_file[CAP],bootstrap_file[CAP],cancel_file[CAP],log_path[CAP],worker_log[CAP];
static WCHAR command[CAP],workpath[CAP],buffer[CAP],label[CAP],user_message[4096],detail[4096],incoming[256];
static WCHAR install_roots[16][4096],install_versions[16][256],install_modes[16][32];
static WCHAR log_text[262146],query[256],log_line[2048];static DWORD line_starts[32770];
static unsigned log_chars,line_count,scroll_line,hit_line=0xffffffffu;
static int dpi=96,content_scroll=0,install_count=0,selected=-1,phase=0,completed=0,attempted=0,can_cancel=1,paused=0,closing=0,reduced=0;
static int animation=0,opacity=255,log_follow=1,self_test=0;
static DWORD final_code=0;static unsigned long long process_start,animation_start;
static WCHAR evidence[CAP];
static LRESULT WIN main_proc(HWND,UINT,WPARAM,LPARAM);
static LRESULT WIN content_proc(HWND,UINT,WPARAM,LPARAM);
static LRESULT WIN log_proc(HWND,UINT,WPARAM,LPARAM);
static LRESULT WIN question_proc(HWND,UINT,WPARAM,LPARAM);
static void run_self_test(void);static void layout_all(void);static void start_discovery(CW,CW);static void start_install(void);static void show_log(void);static void poll_process(void);
static int px(int x){return (x*dpi+48)/96;}
static void invalidate(HWND w){if(w)InvalidateRect(w,0,0);}
static void brush_rect(HDC dc,RECT r,DWORD color){HBRUSH b=CreateSolidBrush(color);FillRect(dc,&r,b);DeleteObject(b);}
static RECT rect(int x,int y,int w,int h){RECT r={px(x),px(y),px(x+w),px(y+h)};return r;}
static void round_box(HDC dc,RECT r,DWORD fill,DWORD border,int radius){
 HBRUSH b=CreateSolidBrush(fill);HPEN p=CreatePen(0,px(1),border);HANDLE ob=SelectObject(dc,b),op=SelectObject(dc,p);
 RoundRect(dc,r.left,r.top,r.right,r.bottom,px(radius),px(radius));SelectObject(dc,ob);SelectObject(dc,op);DeleteObject(b);DeleteObject(p);
}
static void text(HDC dc,CW s,RECT r,HFONT f,DWORD color,UINT flags){
 SelectObject(dc,f);SetTextColor(dc,color);SetBkMode(dc,1);DrawTextW(dc,s,-1,&r,flags|0x800); /* DT_NOPREFIX */
}
#include "visual_style.h"
static void fonts(void){
 if(body_font)DeleteObject(body_font);if(title_font)DeleteObject(title_font);if(small_font)DeleteObject(small_font);if(mono_font)DeleteObject(mono_font);
 body_font=CreateFontW(-px(15),0,0,0,400,0,0,0,1,0,0,5,0,L"Segoe UI");
 title_font=CreateFontW(-px(26),0,0,0,600,0,0,0,1,0,0,5,0,L"Segoe UI");
 small_font=CreateFontW(-px(12),0,0,0,400,0,0,0,1,0,0,5,0,L"Segoe UI");
 mono_font=CreateFontW(-px(13),0,0,0,400,0,0,0,1,0,0,5,0,L"Consolas");
 HWND all[]={dest_edit,python_edit,instances,desktop,install_button,cancel_button,log_button,browse_button,probe_button,query_edit,log_find,log_copy,log_save,log_pause,log_close,question_yes,question_no,min_button,exit_button};
 for(unsigned i=0;i<sizeof(all)/sizeof(all[0]);i++)if(all[i])SendMessageW(all[i],WM_SETFONT,(WPARAM)body_font,1);
}
static HWND control(HWND parent,CW cls,CW title,DWORD style,int id){
 HWND w=CreateWindowExW(0,cls,title,WS_CHILD|WS_VISIBLE|WS_TABSTOP|style,0,0,10,10,parent,(HMENU)(UPTR)id,module,0);
 SendMessageW(w,WM_SETFONT,(WPARAM)body_font,1);return w;
}
static HWND button(HWND parent,CW title,int id){HWND w=control(parent,L"BUTTON",title,0xB,id);visual_attach(w,id,0);return w;}
static void move(HWND w,int x,int y,int width,int height){MoveWindow(w,px(x),px(y),px(width),px(height),0);invalidate(w);}
static void button_paint(DRAWITEMSTRUCT *draw){draw_visual_button(draw->hwnd,draw->dc,draw->rect,draw->state);}
static void set_message(CW s){wcopy(user_message,4096,s);invalidate(main_window);}
static void draw_main(HDC dc,RECT bounds){
 brush_rect(dc,bounds,BG);int w=bounds.right*96/dpi,h=bounds.bottom*96/dpi;
 text(dc,L"EXPERTIDLE",rect(26,12,500,24),small_font,MUTED,32|4);
 smooth_line(dc,px(26),px(43),px(w-26),px(43),RGB(31,39,57),1.f);
 DrawIconEx(dc,px(28),px(70),brand_icon,px(68),px(68),0,0,3);
 text(dc,completed?L"Всё готово":L"Установка ExpertIDLE",rect(115,71,w-144,35),title_font,TEXT,32|0x8000);
 WCHAR version[512];wcopy(version,512,L"Версия ");wcat(version,512,incoming[0]?incoming:EID_VERSION);wcat(version,512,L"  ·  ExpertX_DA");
 text(dc,version,rect(115,113,w-144,26),body_font,MUTED,32|0x8000);
 smooth_box(dc,rect(24,162,w-48,h-337),PANEL,RGB(17,24,37),LINE,14);
 RECT status=rect(24,h-157,w-48,66);smooth_box(dc,status,RGB(14,23,34),RGB(16,20,32),RGB(35,46,64),10);
 smooth_box(dc,rect(40,h-132,8,8),final_code?PINK:CYAN,final_code?PINK:CYAN,final_code?PINK:CYAN,4);
 text(dc,user_message,rect(60,h-144,w-101,45),body_font,final_code?PINK:TEXT,16|4);
 RECT track=rect(26,h-80,w-52,4);smooth_box(dc,track,RGB(30,39,58),RGB(30,39,58),RGB(30,39,58),2);
 if(phase){int segment=px(110);int span=track.right-track.left-segment;if(span>0){int x=(int)((GetTickCount64()/7)%(unsigned long long)(span*2));if(x>span)x=span*2-x;track.left+=x;track.right=track.left+segment;smooth_box(dc,track,CYAN,RGB(200,182,255),CYAN,2);}}
 else if(completed)smooth_box(dc,track,CYAN,RGB(200,182,255),CYAN,2);
 text(dc,L"Настройки, проекты и черновики сохраняются при обновлении.",rect(26,h-24,w-52,18),small_font,MUTED,32|0x8000);
}
static void draw_content(HDC dc,RECT bounds){
 brush_rect(dc,bounds,PANEL);int w=bounds.right*96/dpi,y=-content_scroll;
 text(dc,L"Папка установки",rect(16,y+8,w-38,24),body_font,MUTED,32);
 field_border(dc,rect(16,y+41,w-38,42),dest_edit);
 text(dc,install_count>1?L"Несколько копий ExpertIDLE. Выберите нужную.":(install_count==1?L"Обновление установленной версии. Ваши настройки сохранятся.":L"Для текущего пользователя, без прав администратора."),rect(16,y+94,w-38,40),small_font,MUTED,16);
 text(dc,L"Интерпретатор Python",rect(16,y+145,w-38,24),body_font,MUTED,32);
 field_border(dc,rect(16,y+178,w-294,42),python_edit);
 text(dc,runtime_mode==2?L"Offline · Python и зависимости уже внутри установщика.":
  runtime_mode==1?L"Online · недостающие компоненты будут загружены автоматически.":
  L"CPython x64 3.11–3.15. Python и Qt не встроены целиком.",rect(16,y+232,w-38,22),small_font,MUTED,32|0x8000);
 text(dc,L"Для загрузки недостающих компонентов нужен интернет.",rect(16,y+254,w-38,22),small_font,MUTED,32|0x8000);
 int visible=bounds.bottom*96/dpi;if(visible<338){int thumb=visible*visible/338;if(thumb<22)thumb=22;
 int ty=(visible-thumb)*content_scroll/(338-visible);smooth_box(dc,rect(w-8,ty,4,thumb),RGB(67,80,108),RGB(96,123,151),LINE,2);}
}
static void paint(HWND win,void (*draw)(HDC,RECT)){
 PAINTSTRUCT ps;HDC dc=BeginPaint(win,&ps);RECT r;GetClientRect(win,&r);
 if(r.right>0&&r.bottom>0){HDC mem=CreateCompatibleDC(dc);HBITMAP bmp=CreateCompatibleBitmap(dc,r.right,r.bottom);HANDLE old=SelectObject(mem,bmp);
 int saved=SaveDC(mem);IntersectClipRect(mem,ps.rect.left,ps.rect.top,ps.rect.right,ps.rect.bottom);draw(mem,r);RestoreDC(mem,saved);BitBlt(dc,ps.rect.left,ps.rect.top,ps.rect.right-ps.rect.left,ps.rect.bottom-ps.rect.top,mem,ps.rect.left,ps.rect.top,0x00CC0020);SelectObject(mem,old);DeleteObject(bmp);DeleteDC(mem);}
 EndPaint(win,&ps);
}
static void child_layout(void){
 if(!content)return;RECT r;GetClientRect(content,&r);int w=r.right*96/dpi,h=r.bottom*96/dpi;
 int max=338-h;if(max<0)max=0;if(content_scroll>max)content_scroll=max;if(content_scroll<0)content_scroll=0;int y=-content_scroll;
 move(dest_edit,28,y+52,w-62,23);move(instances,16,y+41,w-38,180);
 ShowWindow(instances,install_count>1?5:0);ShowWindow(dest_edit,install_count>1?0:5);
 move(python_edit,28,y+189,w-318,23);move(browse_button,w-268,y+178,120,42);move(probe_button,w-140,y+178,118,42);
 move(desktop,16,y+295,w-38,32);invalidate(content);
}
static void layout_all(void){
 if(!main_window)return;RECT r;GetClientRect(main_window,&r);int w=r.right*96/dpi,h=r.bottom*96/dpi;
 move(min_button,w-100,6,34,30);move(exit_button,w-54,6,34,30);
 move(content,34,173,w-68,h-359);move(log_button,26,h-68,122,40);
 move(cancel_button,w-300,h-68,122,40);move(install_button,w-166,h-68,140,40);
 child_layout();invalidate(main_window);
}
static void begin_close(void){
 if(phase==3){if(can_cancel){write_bytes(cancel_file,"cancel",6,2);set_message(L"Запрошена отмена. Ожидаю безопасного завершения текущего шага…");EnableWindow(cancel_button,0);}else set_message(L"Завершается переключение версии. Дождитесь завершения.");return;}
 if(!completed&&!attempted)final_code=1223;
 if(process){TerminateProcess(process,1223);WaitForSingleObject(process,3000);CloseHandle(process);process=0;phase=0;}
 if(reduced){DestroyWindow(main_window);return;}
 closing=1;animation=1;animation_start=GetTickCount64();SetWindowLongPtrW(main_window,-20,GetWindowLongPtrW(main_window,-20)|0x80000);if(!SetTimer(main_window,2,16,0))DestroyWindow(main_window);
}
static BOOL launch(CW exe,PW arguments,CW cwd,BOOL output){
 STARTUPINFOW si;PROCESS_INFORMATION pi;zero(&si,sizeof(si));zero(&pi,sizeof(pi));si.cb=sizeof(si);
 SECURITY security={sizeof(SECURITY),0,1};HANDLE file=0,nul=0;
 if(output){file=CreateFileW(log_path,4,3,&security,4,0x80,0);nul=CreateFileW(L"NUL",0x80000000,3,&security,3,0x80,0);
  if(file==INVALID_HANDLE||nul==INVALID_HANDLE){if(file!=INVALID_HANDLE)CloseHandle(file);if(nul!=INVALID_HANDLE)CloseHandle(nul);return 0;}
  si.dwFlags=0x100;si.hStdOutput=file;si.hStdError=file;si.hStdInput=nul;
 }
 BOOL ok=CreateProcessW(exe,arguments,0,0,output,0x08000000,0,cwd,&si,&pi);
 if(output){CloseHandle(file);CloseHandle(nul);}if(!ok)return 0;
 CloseHandle(pi.hThread);process=pi.hProcess;process_start=GetTickCount64();SetTimer(main_window,1,120,0);return 1;
}
static int addarg(CW value){return quote(command,CAP,value);}
static int ps_args(CW path){command[0]=0;return addarg(powershell)&&wcat(command,CAP,L"-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File ")&&addarg(path);}
static void bootstrap_note(CW message){
 static WCHAR line[4608];wcopy(line,4608,L"[ExpertIDLE ");wcat(line,4608,EID_VERSION);wcat(line,4608,L"] ");wcat(line,4608,message);wcat(line,4608,L"\r\n");
 static char utf8[18432];int n=WideCharToMultiByte(65001,0,line,-1,utf8,18432,0,0);
 if(n>0){HANDLE f=CreateFileW(log_path,4,3,0,4,0x80,0);if(f!=INVALID_HANDLE){DWORD count=0;WriteFile(f,utf8,(DWORD)n-1,&count,0);CloseHandle(f);}}
}
static void failure(CW message){bootstrap_note(message);final_code=1;phase=0;set_message(message);EnableWindow(install_button,0);EnableWindow(cancel_button,1);SetWindowTextW(cancel_button,L"Закрыть");EnableWindow(browse_button,!runtime_mode);EnableWindow(probe_button,1);KillTimer(main_window,1);}
static void start_discovery(CW explicit_python,CW explicit_destination){
 worker_log[0]=0;
 join(workpath,CAP,source,L"windows\\setup_discover.ps1");DeleteFileW(discover_file);
 if(!ps_args(workpath)||!wcat(command,CAP,L"-Output ")||!addarg(discover_file)){failure(L"Слишком длинные параметры установки.");return;}
 if(runtime_mode&&!wcat(command,CAP,L"-Managed ")){failure(L"Слишком длинные параметры установки.");return;}
 if(explicit_python&&explicit_python[0]){if(!wcat(command,CAP,L"-Python ")||!addarg(explicit_python)){failure(L"Слишком длинный путь Python.");return;}}
 if(explicit_destination&&explicit_destination[0]){if(!wcat(command,CAP,L"-Destination ")||!addarg(explicit_destination)){failure(L"Слишком длинный путь установки.");return;}}
 phase=2;EnableWindow(install_button,0);EnableWindow(browse_button,0);EnableWindow(probe_button,0);set_message(L"Проверка Python и установленного ExpertIDLE…");
 if(!launch(powershell,command,source,1))failure(L"Не удалось запустить проверку. Откройте журнал установки.");
}
static void select_installation(int index){
 selected=index;int blocked=0;
 if(index>=0&&index<install_count){wcopy(destination,CAP,install_roots[index]);SetWindowTextW(dest_edit,destination);blocked=weq(install_modes[index],L"downgrade");
  SetWindowTextW(install_button,weq(install_modes[index],L"repair")?L"Восстановить":L"Обновить");
 }else if(install_count<=1)SetWindowTextW(install_button,L"Установить");
 EnableWindow(install_button,!phase&&(runtime_mode||python_path[0])&&!blocked&&(install_count<=1||index>=0));
 if(blocked)set_message(L"Уже установлена более новая версия. Понижение версии запрещено.");
 else if(runtime_mode||python_path[0])set_message(install_count>1&&index<0?L"Выберите копию ExpertIDLE для обновления.":L"Готово к установке. Код и настройки не будут удалены.");
}
static void discovery_done(DWORD code){
 phase=0;EnableWindow(browse_button,!runtime_mode);EnableWindow(probe_button,1);EnableWindow(dest_edit,1);EnableWindow(instances,1);
 GetPrivateProfileStringW(L"Discovery",L"status",L"",buffer,CAP,discover_file);
 if(code||!weq(buffer,L"ready")){GetPrivateProfileStringW(L"Discovery",L"message",L"Не удалось выполнить проверку. Подробности в журнале.",detail,4096,discover_file);failure(detail);return;}
 final_code=0;GetPrivateProfileStringW(L"Discovery",L"version",EID_VERSION,incoming,256,discover_file);
 install_count=(int)GetPrivateProfileIntW(L"Discovery",L"count",0,discover_file);if(install_count<0||install_count>16){failure(L"Найдено слишком много установок. Укажите нужный путь вручную.");return;}
 SendMessageW(instances,331,0,0); /* CB_RESETCONTENT */
 for(int i=0;i<install_count;i++){
  WCHAR num[24],section[40];decimal(num,24,(unsigned)i);wcopy(section,40,L"Install");wcat(section,40,num);
  GetPrivateProfileStringW(section,L"root",L"",install_roots[i],4096,discover_file);GetPrivateProfileStringW(section,L"version",L"",install_versions[i],256,discover_file);GetPrivateProfileStringW(section,L"mode",L"update",install_modes[i],32,discover_file);
  wcopy(label,CAP,install_versions[i]);wcat(label,CAP,L"  ·  ");wcat(label,CAP,install_roots[i]);SendMessageW(instances,323,0,(LPARAM)label); /* CB_ADDSTRING */
 }
 if(install_count==1){wcopy(destination,CAP,install_roots[0]);SendMessageW(desktop,BM_SETCHECK,GetPrivateProfileIntW(L"Install0",L"desktop",1,discover_file),0);}
 else if(!destination[0])GetPrivateProfileStringW(L"Discovery",L"default",L"",destination,CAP,discover_file);
 SetWindowTextW(dest_edit,destination);GetPrivateProfileStringW(L"Python",L"path",L"",python_path,CAP,discover_file);
 SetWindowTextW(python_edit,runtime_mode?L"Собственный CPython 3.13 x64":python_path);
 select_installation(install_count==1?0:-1);if(!runtime_mode&&!python_path[0]){GetPrivateProfileStringW(L"Python",L"message",L"Выберите установленный python.exe.",detail,4096,discover_file);set_message(detail);}
 layout_all();KillTimer(main_window,1);
}
static void browse_python(void){
 if(runtime_mode)return;
 zero(&buffer,sizeof(buffer));OPENFILENAMEW ofn;zero(&ofn,sizeof(ofn));ofn.size=sizeof(ofn);ofn.owner=main_window;
 ofn.filter=L"Python (python.exe)\0python.exe\0Исполняемые файлы\0*.exe\0\0";ofn.file=buffer;ofn.maxFile=CAP;ofn.title=L"Выбрать Python";ofn.flags=0x80000|0x1000|0x800;
 if(GetOpenFileNameW(&ofn)){wcopy(python_path,CAP,buffer);SetWindowTextW(python_edit,python_path);GetWindowTextW(dest_edit,destination,CAP);start_discovery(python_path,destination);}
}
static void start_install(void){
 if((!runtime_mode&&!python_path[0])||phase)return;
 if(completed){join(workpath,CAP,destination,L"ExpertIDLE.exe");command[0]=0;addarg(workpath);STARTUPINFOW si;PROCESS_INFORMATION pi;zero(&si,sizeof(si));zero(&pi,sizeof(pi));si.cb=sizeof(si);
  if(CreateProcessW(workpath,command,0,0,0,0,0,destination,&si,&pi)){CloseHandle(pi.hThread);CloseHandle(pi.hProcess);begin_close();}else failure(L"Не удалось запустить ExpertIDLE.exe. Откройте журнал и восстановите установку.");return;}
 if(install_count>1&&selected<0)return;
 GetWindowTextW(dest_edit,destination,CAP);
 if(!runtime_mode)GetWindowTextW(python_edit,python_path,CAP);
 if(!destination[0]||(!runtime_mode&&!python_path[0])){failure(L"Укажите папку установки и путь Python.");return;}
#if defined(EID_SINGLE_INSTALLER) && EID_RUNTIME_MODE == 2
 join(workpath,CAP,temporary,L"bundled-runtime.zip");
 if(!exists(workpath))embedded_extract(205,workpath,EID_RUNTIME_HASH);
#endif
 DeleteFileW(status_file);DeleteFileW(cancel_file);
 int ok;
 join(buffer,CAP,temporary,L"worker.json");
 if(runtime_mode){
  join(workpath,CAP,source,L"windows\\setup_provision.ps1");
  ok=ps_args(workpath)&&wcat(command,CAP,L"-Package ")&&addarg(source)&&wcat(command,CAP,L"-Destination ")&&addarg(destination)
   &&wcat(command,CAP,L"-Status ")&&addarg(buffer)&&wcat(command,CAP,L"-NativeStatus ")&&addarg(status_file)&&wcat(command,CAP,L"-CancelFile ")&&addarg(cancel_file);
  ok=ok&&wcat(command,CAP,runtime_mode==2?L"-Mode Offline ":L"-Mode Online ");
  if(runtime_mode==2){join(workpath,CAP,temporary,L"bundled-runtime.zip");ok=ok&&wcat(command,CAP,L"-Bundle ")&&addarg(workpath);}
 }else{
  join(workpath,CAP,source,L"windows\\install_worker.py");command[0]=0;
  ok=addarg(python_path)&&wcat(command,CAP,L"-I -X utf8 ")&&addarg(workpath)&&wcat(command,CAP,L"--package ")&&addarg(source)&&wcat(command,CAP,L"--destination ")&&addarg(destination)
   &&wcat(command,CAP,L"--status ")&&addarg(buffer)&&wcat(command,CAP,L"--native-status ")&&addarg(status_file)&&wcat(command,CAP,L"--cancel-file ")&&addarg(cancel_file);
 }
 if(SendMessageW(desktop,BM_GETCHECK,0,0)==1)ok=ok&&wcat(command,CAP,runtime_mode?L"-Desktop ":L"--desktop ");
 if(!ok){failure(L"Слишком длинные параметры установки.");return;}
 attempted=1;can_cancel=1;phase=3;final_code=0;
 EnableWindow(install_button,0);EnableWindow(browse_button,0);EnableWindow(probe_button,0);EnableWindow(dest_edit,0);EnableWindow(python_edit,0);EnableWindow(instances,0);EnableWindow(desktop,0);
 SetWindowTextW(cancel_button,L"Отменить");set_message(L"Подготовка новой версии. Текущая установка пока не изменяется.");
 if(!launch(runtime_mode?powershell:python_path,command,source,1))failure(L"Не удалось запустить подготовку окружения ExpertIDLE.");
}
typedef struct {HWND hwnd;int closing;unsigned long long start;} AuxFade;
static AuxFade aux_fades[2];
static void present_aux(HWND hwnd){
 DWORD dark=1,caption=BG,foreground=TEXT,corner=2;
 DwmSetWindowAttribute(hwnd,20,&dark,4);DwmSetWindowAttribute(hwnd,35,&caption,4);DwmSetWindowAttribute(hwnd,36,&foreground,4);DwmSetWindowAttribute(hwnd,33,&corner,4);
 SetWindowLongPtrW(hwnd,-20,GetWindowLongPtrW(hwnd,-20)|0x80000);
 SetLayeredWindowAttributes(hwnd,0,0,2);
 RedrawWindow(hwnd,0,0,0x1|0x80|0x100);ShowWindow(hwnd,5);RedrawWindow(hwnd,0,0,0x1|0x80|0x100);
 if(reduced){SetLayeredWindowAttributes(hwnd,0,255,2);return;}
 for(unsigned i=0;i<2;i++)if(!aux_fades[i].hwnd){aux_fades[i].hwnd=hwnd;aux_fades[i].closing=0;aux_fades[i].start=GetTickCount64();if(!SetTimer(hwnd,85,16,0)){zero(&aux_fades[i],sizeof(AuxFade));SetLayeredWindowAttributes(hwnd,0,255,2);}break;}
}
static void close_aux(HWND hwnd){
 if(reduced){DestroyWindow(hwnd);return;}
 for(unsigned i=0;i<2;i++)if(aux_fades[i].hwnd==hwnd||!aux_fades[i].hwnd){
  if(aux_fades[i].hwnd==hwnd&&aux_fades[i].closing)return;
  aux_fades[i].hwnd=hwnd;aux_fades[i].closing=1;aux_fades[i].start=GetTickCount64();EnableWindow(hwnd,0);
  if(hwnd==question)EnableWindow(main_window,1);
  if(!SetTimer(hwnd,85,16,0)){zero(&aux_fades[i],sizeof(AuxFade));DestroyWindow(hwnd);}return;
 }
 DestroyWindow(hwnd);
}
static void aux_tick(HWND hwnd){
 for(unsigned i=0;i<2;i++)if(aux_fades[i].hwnd==hwnd){
  AuxFade *f=&aux_fades[i];unsigned long long elapsed=GetTickCount64()-f->start;unsigned ms=f->closing?120:180;
  float t=elapsed>=ms?1.f:(float)elapsed/ms;t=1.f-(1.f-t)*(1.f-t)*(1.f-t);
  SetLayeredWindowAttributes(hwnd,0,(BYTE)(255*(f->closing?1.f-t:t)),2);
  if(elapsed>=ms){int close=f->closing;KillTimer(hwnd,85);zero(f,sizeof(*f));if(close)DestroyWindow(hwnd);}return;
 }
}
static void aux_forget(HWND hwnd){KillTimer(hwnd,85);for(unsigned i=0;i<2;i++)if(aux_fades[i].hwnd==hwnd)zero(&aux_fades[i],sizeof(AuxFade));}
static void ask_install(void){
 if(completed||install_count==0){start_install();return;}if(question)return;
 question=CreateWindowExW(0,L"ExpertSetupQuestion",L"Обновление ExpertIDLE",0x00C80000|0x00080000,0,0,px(520),px(260),main_window,0,module,0);
 RECT r;GetWindowRect(main_window,&r);SetWindowPos(question,0,r.left+(r.right-r.left-px(520))/2,r.top+(r.bottom-r.top-px(260))/2,0,0,SWP_NOSIZE|SWP_NOZORDER);
 EnableWindow(main_window,0);present_aux(question);SetFocus(question_no);
}
static void worker_done(DWORD code){
 phase=0;can_cancel=1;EnableWindow(cancel_button,1);SetWindowTextW(cancel_button,L"Закрыть");
 GetPrivateProfileStringW(L"Worker",L"status",L"",buffer,CAP,status_file);
 if(code==0&&weq(buffer,L"done")){completed=1;final_code=0;SetWindowTextW(install_button,L"Открыть");EnableWindow(install_button,1);set_message(L"ExpertIDLE установлен. Настройки и проекты сохранены.");}
 else{final_code=weq(buffer,L"cancelled")?1223:1;GetPrivateProfileStringW(L"Worker",L"message",L"Установка не завершена. Подробности в журнале.",detail,4096,status_file);
  set_message(detail);EnableWindow(install_button,1);SetWindowTextW(install_button,L"Повторить");EnableWindow(browse_button,!runtime_mode);EnableWindow(probe_button,1);EnableWindow(desktop,1);EnableWindow(python_edit,1);EnableWindow(dest_edit,1);EnableWindow(instances,1);
 }
 KillTimer(main_window,1);invalidate(main_window);
}
static void poll_process(void){
 if(!process)return;
 if(phase==3){GetPrivateProfileStringW(L"Worker",L"message",L"",detail,4096,status_file);if(detail[0]&&!weq(detail,user_message))set_message(detail);
  can_cancel=(int)GetPrivateProfileIntW(L"Worker",L"cancellable",1,status_file);EnableWindow(cancel_button,can_cancel&&!exists(cancel_file));
  GetPrivateProfileStringW(L"Worker",L"log",L"",worker_log,CAP,status_file);
 }
 if(phase!=3&&GetTickCount64()-process_start>150000){TerminateProcess(process,1460);WaitForSingleObject(process,3000);CloseHandle(process);process=0;failure(L"Проверка не завершилась. Откройте журнал; рабочая версия не изменялась.");return;}
 if(WaitForSingleObject(process,0)!=0){RECT r;GetClientRect(main_window,&r);RECT band=rect(26,r.bottom*96/dpi-82,r.right*96/dpi-52,8);InvalidateRect(main_window,&band,0);return;}
 DWORD code=1;GetExitCodeProcess(process,&code);CloseHandle(process);process=0;
 if(phase==1){GetPrivateProfileStringW(L"Bootstrap",L"status",L"",buffer,CAP,bootstrap_file);
  if(code||!weq(buffer,L"ready")){GetPrivateProfileStringW(L"Bootstrap",L"message",L"Не удалось распаковать установщик. Откройте журнал.",detail,4096,bootstrap_file);failure(detail);return;}
  start_discovery(0,0);
 }else if(phase==2)discovery_done(code);else if(phase==3)worker_done(code);
}
static void read_log(void){
 CW path=worker_log[0]&&exists(worker_log)?worker_log:log_path;
 HANDLE f=CreateFileW(path,0x80000000,7,0,3,0x80,0);if(f==INVALID_HANDLE)return;
 IPTR size=0;if(!GetFileSizeEx(f,&size)||size<0){CloseHandle(f);return;}DWORD count=(DWORD)(size>262144?262144:size);
 char *raw=HeapAlloc(GetProcessHeap(),0,(SIZE_T)count+4);if(!raw){CloseHandle(f);return;}
 if(size>(IPTR)count)SetFilePointerEx(f,size-count,0,0);DWORD got=0;
 if(ReadFile(f,raw,count,&got,0)){raw[got]=0;int n=MultiByteToWideChar(65001,0,raw,(int)got,log_text,262144);if(n<0)n=0;log_chars=(unsigned)n;log_text[n]=0;
  line_count=0;line_starts[line_count++]=0;for(unsigned i=0;i<log_chars&&line_count<32769;i++)if(log_text[i]=='\n')line_starts[line_count++]=i+1;
  if(log_follow)scroll_line=line_count>20?line_count-20:0;if(scroll_line>=line_count)scroll_line=line_count?line_count-1:0;
 }CloseHandle(f);HeapFree(GetProcessHeap(),0,raw);
}
static void draw_log(HDC dc,RECT r){
 brush_rect(dc,r,BG);int w=r.right*96/dpi,h=r.bottom*96/dpi;
 text(dc,L"Журнал установки",rect(22,18,w-44,34),title_font,TEXT,32);field_border(dc,rect(22,91,w-150,36),query_edit);
 text(dc,L"Только чтение · последние 256 КиБ · копия может содержать локальные пути",rect(22,58,w-44,22),small_font,MUTED,32);
 RECT area=rect(22,133,w-44,h-205);smooth_box(dc,area,PANEL,PANEL,LINE,10);
 unsigned visible=(unsigned)((h-225)/19);if(visible<1)visible=1;
 for(unsigned i=0;i<visible&&scroll_line+i<line_count;i++){
  unsigned row=scroll_line+i,from=line_starts[row],to=row+1<line_count?line_starts[row+1]:log_chars;
  if(to>from&&log_text[to-1]=='\n')to--;if(to>from&&log_text[to-1]=='\r')to--;
  unsigned n=to-from;if(n>2047)n=2047;for(unsigned j=0;j<n;j++)log_line[j]=log_text[from+j];log_line[n]=0;
  RECT line=rect(34,143+(int)i*19,w-80,19);if(row==hit_line)brush_rect(dc,line,RGB(40,59,75));text(dc,log_line,line,mono_font,TEXT,32|0x8000);
 }
 if(!log_chars)text(dc,L"Журнал появится после начала проверки или установки.",rect(36,149,w-80,30),body_font,MUTED,16);
 if(line_count>visible){int full=h-225,thumb=(int)(visible*(unsigned)full/line_count);if(thumb<20)thumb=20;int y=143+(int)(scroll_line*(unsigned)(full-thumb)/(line_count-visible));round_box(dc,rect(w-36,y,5,thumb),LINE,LINE,4);}
}
static void find_log(void){GetWindowTextW(query_edit,query,256);unsigned n=wl(query);if(!n)return;
 unsigned start=hit_line<line_count?hit_line+1:0;
 for(unsigned step=0;step<line_count;step++){unsigned line=(start+step)%line_count,from=line_starts[line],end=line+1<line_count?line_starts[line+1]:log_chars;
  for(unsigned p=from;p+n<=end;p++){unsigned j=0;while(j<n&&log_text[p+j]==query[j])j++;if(j==n){hit_line=line;scroll_line=line;log_follow=0;invalidate(log_window);return;}}
 }
}
static void copy_log(void){
 if(!OpenClipboard(log_window))return;HANDLE mem=GlobalAlloc(2,(log_chars+1)*2);if(!mem){CloseClipboard();return;}
 WCHAR *out=GlobalLock(mem);if(!out){GlobalFree(mem);CloseClipboard();return;}for(unsigned i=0;i<=log_chars;i++)out[i]=log_text[i];GlobalUnlock(mem);EmptyClipboard();if(!SetClipboardData(13,mem))GlobalFree(mem);CloseClipboard();
}
static void save_log(void){
 wcopy(buffer,CAP,L"ExpertIDLE-install.log");OPENFILENAMEW ofn;zero(&ofn,sizeof(ofn));ofn.size=sizeof(ofn);ofn.owner=log_window;
 ofn.filter=L"Журнал (*.log)\0*.log\0Все файлы\0*.*\0\0";ofn.file=buffer;ofn.maxFile=CAP;ofn.title=L"Сохранить копию журнала";ofn.flags=0x80000|2;ofn.defExt=L"log";
 if(GetSaveFileNameW(&ofn)){int bytes=WideCharToMultiByte(65001,0,log_text,(int)log_chars,0,0,0,0);char *raw=HeapAlloc(GetProcessHeap(),0,(SIZE_T)bytes+1);
  if(raw){WideCharToMultiByte(65001,0,log_text,(int)log_chars,raw,bytes,0,0);if(!write_bytes(buffer,raw,(DWORD)bytes,2))set_message(L"Не удалось сохранить копию журнала.");HeapFree(GetProcessHeap(),0,raw);}}
}
static void log_layout(void){RECT r;GetClientRect(log_window,&r);int w=r.right*96/dpi,h=r.bottom*96/dpi;
 move(query_edit,33,99,w-172,22);move(log_find,w-117,91,95,33);
 move(log_copy,22,h-55,135,34);move(log_save,168,h-55,155,34);move(log_pause,334,h-55,110,34);move(log_close,w-124,h-55,102,34);invalidate(log_window);}
static void show_log(void){
 if(log_window){SetForegroundWindow(log_window);return;}
 log_window=CreateWindowExW(0,L"ExpertSetupLog",L"Журнал · ExpertIDLE",0x00CF0000,0,0,px(850),px(610),main_window,0,module,0);
 RECT r;GetWindowRect(main_window,&r);SetWindowPos(log_window,0,r.left+px(20),r.top+px(30),0,0,SWP_NOSIZE|SWP_NOZORDER);
 read_log();log_layout();present_aux(log_window);SetTimer(log_window,1,600,0);SetFocus(query_edit);
}
static LRESULT colors(WPARAM w){HDC dc=(HDC)w;SetTextColor(dc,TEXT);SetBkColor(dc,FIELD);return (LRESULT)field_brush;}
static LRESULT WIN content_proc(HWND hwnd,UINT msg,WPARAM w,LPARAM l){
 if(msg==792){RECT r;GetClientRect(hwnd,&r);draw_content((HDC)w,r);return 0;}if(msg==WM_ERASEBKGND)return 1;if(msg==WM_PAINT){paint(hwnd,draw_content);return 0;}
 if(msg==WM_DRAWITEM){button_paint((DRAWITEMSTRUCT*)l);return 1;}
 if(msg==WM_CTLCOLORSTATIC||msg==WM_CTLCOLOREDIT||msg==WM_CTLCOLORLISTBOX)return colors(w);
 if(msg==WM_MOUSEWHEEL){content_scroll-=(short)HIWORD(w)/120*40;child_layout();return 0;}
 if(msg==WM_COMMAND){SendMessageW(main_window,msg,w,l);return 0;}
 return DefWindowProcW(hwnd,msg,w,l);
}
static void draw_question(HDC dc,RECT r){brush_rect(dc,r,BG);int w=r.right*96/dpi;text(dc,L"Обновление ExpertIDLE",rect(25,24,w-50,40),title_font,TEXT,32);
 text(dc,L"Сохраните код и закройте ExpertIDLE перед обновлением. Настройки, проекты и черновики останутся на месте. Продолжить?",rect(25,83,w-50,92),body_font,TEXT,16);}
static LRESULT owned_hit_test(HWND hwnd,LPARAM l,int resize){
 POINT p={(short)LOWORD(l),(short)HIWORD(l)};ScreenToClient(hwnd,&p);RECT r;GetClientRect(hwnd,&r);int edge=px(6);
 if(resize){if(p.y<edge){if(p.x<edge)return 13;if(p.x>r.right-edge)return 14;return 12;}if(p.y>r.bottom-edge){if(p.x<edge)return 16;if(p.x>r.right-edge)return 17;return 15;}if(p.x<edge)return 10;if(p.x>r.right-edge)return 11;}
 return p.y<px(80)?2:1;
}
static LRESULT WIN question_proc(HWND hwnd,UINT msg,WPARAM w,LPARAM l){
 if(msg==WM_NCCALCSIZE&&w)return 0;
 if(msg==WM_NCHITTEST)return owned_hit_test(hwnd,l,0);
 if(msg==WM_CREATE){question=hwnd;question_yes=button(hwnd,L"Продолжить",ID_QYES);question_no=button(hwnd,L"Отмена",ID_QNO);move(question_no,220,185,120,36);move(question_yes,352,185,140,36);SendMessageW(hwnd,128,1,(LPARAM)brand_icon);return 0;}
 if(msg==792){RECT r;GetClientRect(hwnd,&r);draw_question((HDC)w,r);return 0;}if(msg==WM_ERASEBKGND)return 1;if(msg==WM_PAINT){paint(hwnd,draw_question);return 0;}
 if(msg==WM_DRAWITEM){button_paint((DRAWITEMSTRUCT*)l);return 1;}
 if(msg==WM_COMMAND){if(LOWORD(w)==ID_QYES){close_aux(hwnd);start_install();return 0;}if(LOWORD(w)==ID_QNO){close_aux(hwnd);return 0;}}
 if(msg==WM_TIMER&&w==85){aux_tick(hwnd);return 0;}
 if(msg==WM_CLOSE){close_aux(hwnd);return 0;}if(msg==WM_DESTROY){aux_forget(hwnd);question=0;question_yes=question_no=0;EnableWindow(main_window,1);SetForegroundWindow(main_window);SetFocus(install_button);return 0;}
 return DefWindowProcW(hwnd,msg,w,l);
}
static LRESULT WIN log_proc(HWND hwnd,UINT msg,WPARAM w,LPARAM l){
 if(msg==WM_NCCALCSIZE&&w)return 0;
 if(msg==WM_NCHITTEST)return owned_hit_test(hwnd,l,1);
 if(msg==0x24){MINMAXINFO *m=(MINMAXINFO*)l;m->minTrack.x=px(760);m->minTrack.y=px(380);return 0;}
 if(msg==WM_CREATE){log_window=hwnd;query_edit=control(hwnd,L"EDIT",L"",0x80,ID_SEARCH);field_attach(query_edit);log_find=button(hwnd,L"Найти",ID_FIND);log_copy=button(hwnd,L"Копировать",ID_COPY);log_save=button(hwnd,L"Сохранить копию",ID_SAVE);log_pause=button(hwnd,L"Пауза",ID_PAUSE);log_close=button(hwnd,L"Закрыть",ID_LOGCLOSE);SendMessageW(hwnd,128,1,(LPARAM)brand_icon);return 0;}
 if(msg==WM_SIZE){log_layout();return 0;}if(msg==792){RECT r;GetClientRect(hwnd,&r);draw_log((HDC)w,r);return 0;}if(msg==WM_ERASEBKGND)return 1;if(msg==WM_PAINT){paint(hwnd,draw_log);return 0;}
 if(msg==WM_CTLCOLORSTATIC||msg==WM_CTLCOLOREDIT)return colors(w);
 if(msg==WM_DRAWITEM){button_paint((DRAWITEMSTRUCT*)l);return 1;}
 if(msg==WM_MOUSEWHEEL){int next=(int)scroll_line-(short)HIWORD(w)/120*4;if(next<0)next=0;if((unsigned)next>=line_count)next=line_count?(int)line_count-1:0;scroll_line=(unsigned)next;log_follow=0;invalidate(hwnd);return 0;}
 if(msg==WM_TIMER){if(w==85){aux_tick(hwnd);return 0;}if(!paused){read_log();invalidate(hwnd);}return 0;}
 if(msg==WM_COMMAND){switch(LOWORD(w)){case ID_FIND:find_log();break;case ID_COPY:copy_log();break;case ID_SAVE:save_log();break;case ID_PAUSE:paused=!paused;SetWindowTextW(log_pause,paused?L"Продолжить":L"Пауза");break;case ID_LOGCLOSE:close_aux(hwnd);break;}return 0;}
 if(msg==WM_CLOSE){close_aux(hwnd);return 0;}
 if(msg==WM_DESTROY){aux_forget(hwnd);KillTimer(hwnd,1);log_window=0;query_edit=log_find=log_copy=log_save=log_pause=log_close=0;return 0;}
 return DefWindowProcW(hwnd,msg,w,l);
}
static LRESULT WIN main_proc(HWND hwnd,UINT msg,WPARAM w,LPARAM l){
 if(msg==WM_CREATE){main_window=hwnd;content=CreateWindowExW(0x00010000,L"ExpertSetupContent",L"Параметры установки",WS_CHILD|WS_VISIBLE|0x02000000,0,0,10,10,hwnd,0,module,0);
  dest_edit=control(content,L"EDIT",L"",0x80,ID_DEST);python_edit=control(content,L"EDIT",L"",0x80|(runtime_mode?0x800:0),ID_PYTHON);instances=control(content,L"COMBOBOX",L"Установленные копии",3|0x00200000,ID_INSTANCES);
  desktop=control(content,L"BUTTON",L"Создать ярлык на рабочем столе",3,ID_DESKTOP);visual_attach(desktop,ID_DESKTOP,1);SendMessageW(desktop,BM_SETCHECK,1,0);field_attach(dest_edit);field_attach(python_edit);
  browse_button=button(content,L"Выбрать…",ID_BROWSE);probe_button=button(content,L"Проверить",ID_PROBE);
  log_button=button(hwnd,L"Журнал",ID_LOG);cancel_button=button(hwnd,L"Отмена",ID_CANCEL);install_button=button(hwnd,L"Установить",ID_INSTALL);EnableWindow(install_button,0);
  min_button=button(hwnd,L"−",ID_MINIMIZE);exit_button=button(hwnd,L"×",ID_EXIT);SendMessageW(hwnd,128,1,(LPARAM)brand_icon);SendMessageW(hwnd,128,0,(LPARAM)brand_icon);return 0;}
 if(msg==WM_NCCALCSIZE&&w)return 0;
 if(msg==WM_NCHITTEST){POINT p={(short)LOWORD(l),(short)HIWORD(l)};ScreenToClient(hwnd,&p);RECT r;GetClientRect(hwnd,&r);int edge=px(6);
  if(p.y<edge){if(p.x<edge)return 13;if(p.x>r.right-edge)return 14;return 12;}if(p.y>r.bottom-edge){if(p.x<edge)return 16;if(p.x>r.right-edge)return 17;return 15;}if(p.x<edge)return 10;if(p.x>r.right-edge)return 11;
  if(p.y<px(43)&&p.x<r.right-px(98))return 2;return 1;}
 if(msg==0x24){MINMAXINFO *m=(MINMAXINFO*)l;m->minTrack.x=px(620);m->minTrack.y=px(420);return 0;}
 if(msg==0x2e0){dpi=LOWORD(w);fonts();RECT *r=(RECT*)l;SetWindowPos(hwnd,0,r->left,r->top,r->right-r->left,r->bottom-r->top,SWP_NOZORDER|SWP_NOACTIVATE);layout_all();return 0;}
 if(msg==WM_SIZE){layout_all();return 0;}if(msg==792){RECT r;GetClientRect(hwnd,&r);draw_main((HDC)w,r);return 0;}if(msg==WM_ERASEBKGND)return 1;if(msg==WM_PAINT){paint(hwnd,draw_main);return 0;}
 if(msg==WM_CTLCOLORSTATIC||msg==WM_CTLCOLOREDIT||msg==WM_CTLCOLORLISTBOX)return colors(w);
 if(msg==WM_DRAWITEM){button_paint((DRAWITEMSTRUCT*)l);return 1;}
 if(msg==WM_COMMAND){switch(LOWORD(w)){
  case ID_CANCEL:case ID_EXIT:begin_close();break;case ID_MINIMIZE:ShowWindow(hwnd,6);break;case ID_LOG:show_log();break;
  case ID_BROWSE:browse_python();break;case ID_PROBE:if(!runtime_mode)GetWindowTextW(python_edit,python_path,CAP);GetWindowTextW(dest_edit,destination,CAP);start_discovery(python_path,destination);break;
  case ID_INSTALL:ask_install();break;case ID_INSTANCES:if(HIWORD(w)==1)select_installation((int)SendMessageW(instances,327,0,0));break;
  case ID_PYTHON:if(!runtime_mode&&HIWORD(w)==768&&!phase){EnableWindow(install_button,0);set_message(L"Путь изменён. Нажмите «Проверить» перед установкой.");}break;
 }return 0;}
 if(msg==WM_MOUSEWHEEL){SendMessageW(content,msg,w,l);return 0;}
 if(msg==WM_TIMER){if(w==3){KillTimer(hwnd,3);run_self_test();return 0;}if(w==1)poll_process();else if(w==2){unsigned long long elapsed=GetTickCount64()-animation_start;unsigned duration=closing?130:170;opacity=elapsed>=duration?(closing?0:255):(int)(elapsed*255/duration);if(closing&&elapsed<duration)opacity=255-opacity;
   SetLayeredWindowAttributes(hwnd,0,(BYTE)opacity,2);if(elapsed>=duration){KillTimer(hwnd,2);animation=0;if(closing){DestroyWindow(hwnd);return 0;}/* Keep the prepared compositing mode: toggling it after a fade causes a black flash. */}
  }return 0;}
 if(msg==WM_CLOSE){begin_close();return 0;}if(msg==WM_DESTROY){if(log_window)DestroyWindow(log_window);if(question)DestroyWindow(question);PostQuitMessage((int)final_code);return 0;}
 return DefWindowProcW(hwnd,msg,w,l);
}

/* Explicit test mode captures only windows owned by this process. A synthetic
 * DPI layout is labelled as such; it is not a physical-monitor/DWM test. */
static void le32(BYTE *p,DWORD n){p[0]=(BYTE)n;p[1]=(BYTE)(n>>8);p[2]=(BYTE)(n>>16);p[3]=(BYTE)(n>>24);}
static int capture_window(HWND hwnd,CW path){
 RECT r;GetWindowRect(hwnd,&r);int w=r.right-r.left,h=r.bottom-r.top;if(w<1||h<1||w>6000||h>6000)return 0;
 DWORD pixels=(DWORD)w*(DWORD)h*4;if(pixels>64*1024*1024)return 0;
 BYTE *raw=HeapAlloc(GetProcessHeap(),8,(SIZE_T)pixels+54);if(!raw)return 0;
 HDC dc=GetDC(hwnd),mem=CreateCompatibleDC(dc);HBITMAP bm=CreateCompatibleBitmap(dc,w,h);HANDLE old=SelectObject(mem,bm);
 BOOL drawn=PrintWindow(hwnd,mem,2);SelectObject(mem,old);
 raw[0]='B';raw[1]='M';le32(raw+2,pixels+54);le32(raw+10,54);le32(raw+14,40);le32(raw+18,(DWORD)w);le32(raw+22,(DWORD)(-h));raw[26]=1;raw[28]=32;le32(raw+34,pixels);
 int rows=GetDIBits(dc,bm,0,(UINT)h,raw+54,raw+14,0);
 int ok=drawn&&rows==h&&write_bytes(path,raw,pixels+54,2);
 DeleteObject(bm);DeleteDC(mem);ReleaseDC(hwnd,dc);HeapFree(GetProcessHeap(),0,raw);return ok;
}
static void run_self_test(void){
 CreateDirectoryW(evidence,0);join(log_path,CAP,evidence,L"fixture-install.log");worker_log[0]=0;
 const char *fixture="TEST FIXTURE: no actual installation.\nPackage validation: fixture\nRuntime preparation: fixture\nRollback: not executed\n";
 unsigned n=0;while(fixture[n])n++;write_bytes(log_path,fixture,n,2);
 install_count=1;selected=0;wcopy(install_roots[0],4096,L"C:\\ExpertIDLE native visual fixture");wcopy(install_modes[0],32,L"update");
 SetWindowTextW(dest_edit,L"C:\\ExpertIDLE native visual fixture");SetWindowTextW(python_edit,L"C:\\Python313\\python.exe");
 SetWindowTextW(install_button,L"Обновить");EnableWindow(install_button,1);SetWindowTextW(main_window,L"ExpertIDLE · автоматическая проверка");
 UINT native_dpi=GetDpiForWindow(main_window);int factors[]={96,120,144,168,192,240};unsigned captured=0;
 reduced=1;KillTimer(main_window,2);SetLayeredWindowAttributes(main_window,0,255,2);/* Capture uses the same compositing mode as a regular shown window. */
 for(unsigned i=0;i<6;i++){
  dpi=factors[i];fonts();SetWindowPos(main_window,0,0,0,px(840),px(720),SWP_NOMOVE|SWP_NOZORDER);layout_all();UpdateWindow(main_window);UpdateWindow(content);
  WCHAR num[24],name[80];decimal(num,24,(unsigned)dpi*100/96);wcopy(name,80,L"native-main-");wcat(name,80,num);wcat(name,80,L".bmp");join(workpath,CAP,evidence,name);captured+=capture_window(main_window,workpath);
  show_log();SetWindowPos(log_window,0,0,0,px(850),px(610),SWP_NOMOVE|SWP_NOZORDER);log_layout();UpdateWindow(log_window);
  wcopy(name,80,L"native-log-");wcat(name,80,num);wcat(name,80,L".bmp");join(workpath,CAP,evidence,name);captured+=capture_window(log_window,workpath);DestroyWindow(log_window);
  ask_install();UpdateWindow(question);wcopy(name,80,L"native-question-");wcat(name,80,num);wcat(name,80,L".bmp");join(workpath,CAP,evidence,name);captured+=capture_window(question,workpath);DestroyWindow(question);
 }
 static WCHAR report[2048];WCHAR num[24];wcopy(report,2048,L"{\"status\":\"");wcat(report,2048,captured==18?L"CAPTURED":L"FAIL");wcat(report,2048,L"\",\"captures\":");decimal(num,24,captured);wcat(report,2048,num);
 wcat(report,2048,L",\"native_dpi\":");decimal(num,24,native_dpi);wcat(report,2048,num);wcat(report,2048,L",\"pid\":");decimal(num,24,GetCurrentProcessId());wcat(report,2048,num);
 DWORD owner=0;GetWindowThreadProcessId(main_window,&owner);
 wcat(report,2048,L",\"window_pid\":");decimal(num,24,owner);wcat(report,2048,num);
 GetModuleFileNameW(0,buffer,CAP);CW image=buffer;for(unsigned j=0;buffer[j];j++)if(buffer[j]=='\\'||buffer[j]=='/')image=buffer+j+1;
 wcat(report,2048,L",\"process_image_name\":\"");for(unsigned j=0;image[j];j++){WCHAR safe[2]={image[j],0};if(image[j]=='\"'||image[j]=='\\')wcat(report,2048,L"\\");wcat(report,2048,safe);}wcat(report,2048,L"\"");
 wcat(report,2048,L",\"synthetic_layout_scales\":true,\"installation_performed\":false,\"physical_mixed_dpi\":\"NOT_RUN\",\"presented_fps\":\"NOT_RUN\",\"compiler_required\":false,\"fixture_log\":true}");
 static char utf8[8192];int bytes=WideCharToMultiByte(65001,0,report,-1,utf8,8192,0,0);join(workpath,CAP,evidence,L"native-ui-report.json");if(bytes>0)write_bytes(workpath,utf8,(DWORD)bytes-1,2);
 final_code=captured==18?0:1;DestroyWindow(main_window);
}
static int register_window(CW name,WNDPROC proc){WNDCLASSEXW wc;zero(&wc,sizeof(wc));wc.cbSize=sizeof(wc);wc.proc=proc;wc.instance=module;wc.icon=brand_icon;wc.iconSmall=brand_icon;wc.cursor=LoadCursorW(0,PTR_RES(32512));wc.background=bg_brush;wc.className=name;return RegisterClassExW(&wc)!=0;}
void start(void){
 module=GetModuleHandleW(0);SetCurrentProcessExplicitAppUserModelID(L"ExpertXDA.ExpertIDLE.Setup");SetProcessDpiAwarenessContext((HANDLE)(IPTR)-4);
 int argc=0;PW *argv=CommandLineToArgvW(GetCommandLineW(),&argc);int local=0,base_given=0;
 if(!argv)ExitProcess(1);
 for(int i=1;i<argc;i++){
  if(i+1<argc&&weq(argv[i],L"--bootstrap")&&!base_given){base_given=1;wcopy(temporary,CAP,argv[++i]);join(source,CAP,temporary,L"app");}
  else if(i+1<argc&&weq(argv[i],L"--package")&&!base_given){base_given=1;local=1;wcopy(source,CAP,argv[++i]);}
  else if(i+1<argc&&weq(argv[i],L"--self-test")&&!self_test){self_test=1;wcopy(evidence,CAP,argv[++i]);}
  else {MessageBoxW(0,L"Неизвестные параметры установщика.",L"ExpertIDLE",16);ExitProcess(1);}
 }
#ifdef EID_SINGLE_INSTALLER
 if(!base_given&&!self_test){
  DWORD n=GetTempPathW(CAP,temporary);if(!n||n>=CAP-100)embedded_fail(L"Не найдена временная папка Windows.");
  BYTE random[16];if(BCryptGenRandom(0,random,16,2)<0)embedded_fail(L"Не удалось создать безопасную временную папку.");
  wcat(temporary,CAP,L"ExpertIDLE-Setup-");for(unsigned i=0;i<16;i++){WCHAR hex[3]={L"0123456789abcdef"[random[i]>>4],L"0123456789abcdef"[random[i]&15],0};wcat(temporary,CAP,hex);}
  if(!CreateDirectoryW(temporary,0))embedded_fail(L"Не удалось создать временную папку установки.");
  join(workpath,CAP,temporary,L"bootstrap.ps1");embedded_extract(201,workpath,EID_SCRIPT_HASH);
  join(workpath,CAP,temporary,L"update.eidupdate");embedded_extract(200,workpath,EID_PAYLOAD_HASH);
  join(source,CAP,temporary,L"app");base_given=1;embedded_temporary=1;
 }
#endif
 if(!base_given){local=1;GetModuleFileNameW(0,source,CAP);unsigned n=wl(source);while(n&&source[n-1]!='\\')n--;if(n)source[n-1]=0;join(workpath,CAP,source,L"release.json");if(!exists(workpath)){n=wl(source);while(n&&source[n-1]!='\\')n--;if(n)source[n-1]=0;}}

 if(local){DWORD n=GetTempPathW(CAP,temporary);if(!n||n>=CAP-100)ExitProcess(1);BYTE random[8];if(BCryptGenRandom(0,random,8,2)<0)ExitProcess(1);wcat(temporary,CAP,L"ExpertIDLE-UI-");for(unsigned i=0;i<8;i++){WCHAR c[3]={L"0123456789abcdef"[random[i]>>4],L"0123456789abcdef"[random[i]&15],0};wcat(temporary,CAP,c);}if(!CreateDirectoryW(temporary,0))ExitProcess(1);}
 LocalFree(argv);
 join(status_file,CAP,temporary,L"worker.ini");join(discover_file,CAP,temporary,L"discovery.ini");join(bootstrap_file,CAP,temporary,L"bootstrap.ini");join(cancel_file,CAP,temporary,L"cancel.request");
 GetEnvironmentVariableW(L"LOCALAPPDATA",log_path,CAP);wcat(log_path,CAP,L"\\ExpertIDLE");CreateDirectoryW(log_path,0);wcat(log_path,CAP,L"\\setup-bootstrap.log");
 if(!self_test)bootstrap_note(L"Native precompiled GUI started; C# compiler and WPF are not used.");
 GetSystemDirectoryW(powershell,CAP);wcat(powershell,CAP,L"\\WindowsPowerShell\\v1.0\\powershell.exe");
 GPSTART gp={1,0,0,0};if(GdiplusStartup(&gp_token,&gp,0)!=0)gp_token=0;bg_brush=CreateSolidBrush(BG);panel_brush=CreateSolidBrush(PANEL);field_brush=CreateSolidBrush(FIELD);brand_icon=LoadImageW(module,PTR_RES(1),1,256,256,0);BOOL client_animation=1;SystemParametersInfoW(0x1042,0,&client_animation,0);reduced=!client_animation;
 fonts();if(!register_window(L"ExpertSetupWindow",main_proc)||!register_window(L"ExpertSetupContent",content_proc)||!register_window(L"ExpertSetupLog",log_proc)||!register_window(L"ExpertSetupQuestion",question_proc))ExitProcess(1);
 wcopy(incoming,256,EID_VERSION);wcopy(user_message,4096,L"Подготовка установщика…");
 main_window=CreateWindowExW(0x00080000|0x00040000,L"ExpertSetupWindow",L"Установка · ExpertIDLE",0x00CF0000|0x02000000,120,80,840,720,0,0,module,0);
 if(!main_window){MessageBoxW(0,L"Не удалось создать окно ExpertIDLE. Код ошибки сохраните из журнала Windows.",L"ExpertIDLE",16);ExitProcess(1);}
 dpi=(int)GetDpiForWindow(main_window);if(dpi<=0)dpi=96;fonts();MONITORINFO monitor;zero(&monitor,sizeof(monitor));monitor.cbSize=sizeof(monitor);
 if(GetMonitorInfoW(MonitorFromWindow(main_window,2),&monitor)){int w=px(840),h=px(720),maxw=monitor.work.right-monitor.work.left-px(32),maxh=monitor.work.bottom-monitor.work.top-px(32);if(w>maxw)w=maxw;if(h>maxh)h=maxh;SetWindowPos(main_window,0,monitor.work.left+(maxw-w)/2+px(16),monitor.work.top+(maxh-h)/2+px(16),w,h,SWP_NOZORDER);}
 DWORD dark=1,corner=2;DwmSetWindowAttribute(main_window,20,&dark,4);DwmSetWindowAttribute(main_window,33,&corner,4);layout_all();
 SetLayeredWindowAttributes(main_window,0,0,2);layout_all();RedrawWindow(main_window,0,0,0x1|0x80|0x100);ShowWindow(main_window,5);RedrawWindow(main_window,0,0,0x1|0x80|0x100);
 if(!reduced){animation=1;animation_start=GetTickCount64();if(!SetTimer(main_window,2,16,0)){animation=0;SetLayeredWindowAttributes(main_window,0,255,2);}}else SetLayeredWindowAttributes(main_window,0,255,2);
 if(self_test){set_message(L"Автоматическая проверка окна. Установка не выполняется.");SetTimer(main_window,3,600,0);}
 else if(local)start_discovery(0,0);
 else {join(workpath,CAP,temporary,L"bootstrap.ps1");if(!ps_args(workpath))failure(L"Слишком длинный путь установщика.");else{phase=1;if(!launch(powershell,command,temporary,1))failure(L"Не удалось открыть встроенный пакет. Откройте журнал.");}}
 SetFocus(cancel_button);MSG message;while(GetMessageW(&message,0,0,0)>0){
  if(message.message==WM_KEYDOWN&&message.wParam==27){if(question){close_aux(question);continue;}if(log_window&&(message.hwnd==log_window||GetParent(message.hwnd)==log_window)){close_aux(log_window);continue;}begin_close();continue; }
  if(message.message==WM_KEYDOWN&&message.wParam==13){
   HWND focus=GetFocus();if(log_window&&focus==query_edit){find_log();continue;}
   HWND buttons[]={install_button,cancel_button,log_button,browse_button,probe_button,question_yes,question_no,log_find,log_copy,log_save,log_pause,log_close};
   int handled=0;for(unsigned i=0;i<sizeof(buttons)/sizeof(buttons[0]);i++)if(focus&&focus==buttons[i]&&IsWindowEnabled(focus)){SendMessageW(focus,245,0,0);handled=1;break;}if(handled)continue;
  }
  if(question&&IsDialogMessageW(question,&message))continue;
  if(log_window&&IsDialogMessageW(log_window,&message))continue;
  if(IsDialogMessageW(main_window,&message))continue;TranslateMessage(&message);DispatchMessageW(&message);
 }
 if(process)CloseHandle(process);if(gp_token)GdiplusShutdown(gp_token);
#ifdef EID_SINGLE_INSTALLER
 if(embedded_temporary)embedded_cleanup(temporary,0);
#endif
 ExitProcess((UINT)message.wParam);
}
