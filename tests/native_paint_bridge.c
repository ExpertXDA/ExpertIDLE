/* Render-only test adapter. Executes the SAME C draw/layout functions.
 * WinAPI/GDI+ raster calls go to a Qt painter test double. This is NOT Windows,
 * NOT its compositor/fonts/input, and NOT an installation. Never ship this .so.
 */
#include "../windows/native/setup_host.c"
#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif
typedef long long (*PaintCB)(int,const double*,CW);
static PaintCB cb;
static UPTR paint_window;
static UINT test_state;
static long long emit(int op,double a,double b,double c,double d,double e,double f,double g,double h,CW str){double v[8]={a,b,c,d,e,f,g,h};return cb(op,v,str);}
EXPORT void eid_paint_callback(PaintCB callback){cb=callback;}
/* RGB returned directly by opaque brush handles. */
HBRUSH CreateSolidBrush(DWORD c){return (void*)(UPTR)(c+1);}
int FillRect(HDC dc,const RECT *r,HBRUSH b){(void)dc;emit(1,r->left,r->top,r->right-r->left,r->bottom-r->top,(DWORD)(double)(UPTR)b-1,0,0,0,0);return 1;}
BOOL DeleteObject(HANDLE p){(void)p;return 1;}
HANDLE SelectObject(HDC dc,HANDLE p){(void)dc;emit(2,(double)(UPTR)p,0,0,0,0,0,0,0,0);return 0;}
DWORD SetTextColor(HDC dc,DWORD c){(void)dc;emit(3,c,0,0,0,0,0,0,0,0);return 0;}
int SetBkMode(HDC dc,int m){(void)dc;(void)m;return 1;}
int DrawTextW(HDC dc,CW str,int n,RECT *r,UINT flags){(void)dc;(void)n;emit(4,r->left,r->top,r->right-r->left,r->bottom-r->top,flags,0,0,0,str);return 1;}
BOOL DrawIconEx(HDC dc,int x,int y,HICON icon,int w,int h,UINT a,HBRUSH b,UINT f){(void)dc;(void)icon;(void)a;(void)b;(void)f;emit(5,x,y,w,h,0,0,0,0,0);return 1;}
int SaveDC(HDC dc){(void)dc;emit(6,0,0,0,0,0,0,0,0,0);return 1;}
BOOL RestoreDC(HDC dc,int n){(void)dc;(void)n;emit(7,0,0,0,0,0,0,0,0,0);return 1;}
BOOL GetClientRect(HWND w,RECT *r){r->left=r->top=0;r->right=(int)emit(8,(double)(UPTR)w,0,0,0,0,0,0,0,0);r->bottom=(int)emit(9,(double)(UPTR)w,0,0,0,0,0,0,0,0);return 1;}
BOOL MoveWindow(HWND w,int x,int y,int width,int height,BOOL repaint){(void)repaint;emit(10,(double)(UPTR)w,x,y,width,height,0,0,0,0);return 1;}
BOOL InvalidateRect(HWND w,const RECT *r,BOOL erase){(void)w;(void)r;(void)erase;return 1;}
BOOL ShowWindow(HWND w,int show){emit(11,(double)(UPTR)w,show,0,0,0,0,0,0,0);return 1;}
HWND GetParent(HWND w){int id=(int)(UPTR)w-100;return id==ID_BROWSE||id==ID_PROBE||id==ID_DESKTOP?(HWND)2:(HWND)1;}
HWND GetFocus(void){return (test_state&16)?(HWND)paint_window:0;}
BOOL IsWindowEnabled(HWND w){(void)w;return !(test_state&4);}
LRESULT SendMessageW(HWND w,UINT msg,WPARAM wp,LPARAM lp){(void)w;(void)wp;(void)lp;if(msg==BM_GETCHECK)return !(test_state&32);if(msg==0xf2)return test_state&1?4:0;if(msg==WM_QUERYUISTATE)return test_state&16?0:1;return 0;}
int GetWindowTextW(HWND w,PW out,int cap){int id=(int)(UPTR)w-100;CW title=L"Обновить";
 switch(id){case ID_LOG:title=L"Журнал";break;case ID_CANCEL:title=L"Отмена";break;case ID_BROWSE:title=L"Выбрать…";break;case ID_PROBE:title=L"Проверить";break;case ID_DESKTOP:title=L"Создать ярлык на рабочем столе";break;case ID_QYES:title=L"Продолжить";break;case ID_QNO:title=L"Отмена";break;}
 wcopy(out,(unsigned)cap,title);return (int)wl(out);
}
unsigned long long GetTickCount64(void){return 2300;}
HPEN CreatePen(int a,int b,DWORD c){(void)a;(void)b;return (void*)(UPTR)c;}
BOOL RoundRect(HDC d,int a,int b,int c,int e,int f,int g){(void)d;(void)a;(void)b;(void)c;(void)e;(void)f;(void)g;return 1;}
BOOL MoveToEx(HDC d,int x,int y,POINT *p){(void)d;(void)x;(void)y;(void)p;return 1;}
BOOL LineTo(HDC d,int x,int y){(void)d;(void)x;(void)y;return 1;}
int GdipCreateFromHDC(HDC dc,GP **g){(void)dc;*g=(GP*)1;return 0;}int GdipDeleteGraphics(GP *g){(void)g;return 0;}
int GdipSetSmoothingMode(GP *g,int v){(void)g;(void)v;return 0;}int GdipSetPixelOffsetMode(GP *g,int v){(void)g;(void)v;return 0;}
int GdipCreatePath(int fill,GP **p){(void)fill;*p=(GP*)emit(20,0,0,0,0,0,0,0,0,0);return 0;}
int GdipDeletePath(GP *p){emit(29,(double)(UPTR)p,0,0,0,0,0,0,0,0);return 0;}
int GdipAddPathArc(GP *p,float x,float y,float w,float h,float a,float sweep){emit(21,(double)(UPTR)p,x,y,w,h,a,sweep,0,0);return 0;}
int GdipClosePathFigure(GP *p){emit(22,(double)(UPTR)p,0,0,0,0,0,0,0,0);return 0;}
int GdipCreateLineBrush(const GPOINT *a,const GPOINT *b,UINT ca,UINT cb1,int wrap,GP **p){(void)wrap;*p=(GP*)emit(23,a->x,a->y,b->x,b->y,ca,cb1,0,0,0);return 0;}
int GdipFillPath(GP *g,GP *b,GP *path){(void)g;emit(24,(double)(UPTR)b,(double)(UPTR)path,0,0,0,0,0,0,0);return 0;}
int GdipDrawPath(GP *g,GP *pen,GP *path){(void)g;emit(25,(double)(UPTR)pen,(double)(UPTR)path,0,0,0,0,0,0,0);return 0;}
int GdipCreatePen1(UINT color,float width,int units,GP **p){(void)units;*p=(GP*)emit(26,color,width,0,0,0,0,0,0,0);return 0;}
int GdipDeletePen(GP *p){emit(29,(double)(UPTR)p,0,0,0,0,0,0,0,0);return 0;}
int GdipDeleteBrush(GP *p){emit(29,(double)(UPTR)p,0,0,0,0,0,0,0,0);return 0;}
int GdipDrawLine(GP *g,GP *p,float x,float y,float x1,float y1){(void)g;emit(27,(double)(UPTR)p,x,y,x1,y1,0,0,0,0);return 0;}
EXPORT void eid_layout(int scale){
 dpi=scale;main_window=(HWND)1;content=(HWND)2;gp_token=1;
 body_font=(HFONT)15;title_font=(HFONT)26;small_font=(HFONT)12;mono_font=(HFONT)13;brand_icon=(HICON)1;
 dest_edit=(HWND)115;python_edit=(HWND)116;instances=(HWND)117;desktop=(HWND)118;
 install_button=(HWND)112;cancel_button=(HWND)111;log_button=(HWND)110;browse_button=(HWND)113;probe_button=(HWND)114;min_button=(HWND)146;exit_button=(HWND)147;
 install_count=1;wcopy(incoming,256,L"0.4.0-preview.2");wcopy(user_message,4096,L"Готово к обновлению. Код и настройки останутся на месте.");layout_all();
}
EXPORT void eid_render(int which,int state){
 paint_window=(UPTR)which;test_state=(UINT)state;RECT r;GetClientRect((HWND)paint_window,&r);
 if(which==1)draw_main((HDC)1,r);
 else if(which==2)draw_content((HDC)1,r);
 else{zero(&visuals[0],sizeof(visuals[0]));visuals[0].hwnd=(HWND)paint_window;visuals[0].id=which-100;visuals[0].checkbox=which==118;visuals[0].level=state&2?1.f:0.f;draw_visual_button((HWND)paint_window,(HDC)1,r,state);}
}
