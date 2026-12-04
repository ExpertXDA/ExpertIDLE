/* Expert Night, ahead-of-time GDI+ painting. No Qt/.NET/WPF dependency.
 * Native BUTTON/EDIT HWNDs retain keyboard, automation and input behaviour.
 * Every paint clears the complete invalidated rectangle, including corners.
 */
#ifndef EXPERT_SETUP_VISUAL_H
#define EXPERT_SETUP_VISUAL_H
/* Documented GDI+ flat API, using Windows' system gdiplus.dll. */
typedef void GP;
typedef struct {UINT version;void *debug;BOOL suppressThread,suppressCodecs;} GPSTART;
DLL int WIN GdiplusStartup(UPTR*,const GPSTART*,void*);
DLL void WIN GdiplusShutdown(UPTR);
DLL int WIN GdipCreateFromHDC(HDC,GP**);DLL int WIN GdipDeleteGraphics(GP*);
DLL int WIN GdipSetSmoothingMode(GP*,int);DLL int WIN GdipSetPixelOffsetMode(GP*,int);
DLL int WIN GdipCreatePath(int,GP**);DLL int WIN GdipDeletePath(GP*);
DLL int WIN GdipAddPathArc(GP*,float,float,float,float,float,float);
DLL int WIN GdipClosePathFigure(GP*);
DLL int WIN GdipCreateSolidFill(UINT,GP**);DLL int WIN GdipDeleteBrush(GP*);
typedef struct {float x,y;} GPOINT;
DLL int WIN GdipCreateLineBrush(const GPOINT*,const GPOINT*,UINT,UINT,int,GP**);
DLL int WIN GdipFillPath(GP*,GP*,GP*);DLL int WIN GdipDrawPath(GP*,GP*,GP*);
DLL int WIN GdipCreatePen1(UINT,float,int,GP**);DLL int WIN GdipDeletePen(GP*);
DLL int WIN GdipDrawLine(GP*,GP*,float,float,float,float);
DLL int WIN GdipFillEllipse(GP*,GP*,float,float,float,float);
DLL LRESULT WIN CallWindowProcW(WNDPROC,HWND,UINT,WPARAM,LPARAM);
DLL BOOL WIN RedrawWindow(HWND,const RECT*,HANDLE,UINT);
DLL int WIN IntersectClipRect(HDC,int,int,int,int);DLL int WIN SaveDC(HDC);DLL BOOL WIN RestoreDC(HDC,int);
static UPTR gp_token;
/* Required by freestanding MSVC ABI when using float, not a CRT dependency. */
int _fltused=0;
static UINT argb(DWORD c){return 0xff000000u|((c&255u)<<16)|(c&0xff00u)|((c>>16)&255u);}
static DWORD mix_color(DWORD a,DWORD b,float t){
 if(t<0)t=0;if(t>1)t=1;
 UINT r=(UINT)((a&255)+((int)(b&255)-(int)(a&255))*t);
 UINT g=(UINT)(((a>>8)&255)+((int)((b>>8)&255)-(int)((a>>8)&255))*t);
 UINT bl=(UINT)(((a>>16)&255)+((int)((b>>16)&255)-(int)((a>>16)&255))*t);
 return RGB(r,g,bl);
}
static GP *gp_context(HDC dc){GP *g=0;if(gp_token&&GdipCreateFromHDC(dc,&g)==0){GdipSetSmoothingMode(g,4);GdipSetPixelOffsetMode(g,4);}return g;}
static GP *gp_round(float x,float y,float w,float h,float r){
 GP *p=0;if(GdipCreatePath(0,&p)!=0)return 0;
 if(r*2>w)r=w/2;if(r*2>h)r=h/2;
 GdipAddPathArc(p,x,y,r*2,r*2,180,90);GdipAddPathArc(p,x+w-r*2,y,r*2,r*2,270,90);
 GdipAddPathArc(p,x+w-r*2,y+h-r*2,r*2,r*2,0,90);GdipAddPathArc(p,x,y+h-r*2,r*2,r*2,90,90);
 GdipClosePathFigure(p);return p;
}
static void smooth_box(HDC dc,RECT r,DWORD start,DWORD end,DWORD edge,int radius){
 GP *g=gp_context(dc);if(!g){round_box(dc,r,start,edge,radius*2);return;}
 float inset=(float)dpi/192.f;
 GP *path=gp_round(r.left+inset,r.top+inset,r.right-r.left-inset*2,r.bottom-r.top-inset*2,(float)px(radius));
 if(path){GP *brush=0,*pen=0;GPOINT a={(float)r.left,(float)r.top},b={(float)r.right,(float)r.bottom};
  GdipCreateLineBrush(&a,&b,argb(start),argb(end),0,&brush);
  if(brush){GdipFillPath(g,brush,path);GdipDeleteBrush(brush);}
  GdipCreatePen1(argb(edge),(float)dpi/96.f,2,&pen);
  if(pen){GdipDrawPath(g,pen,path);GdipDeletePen(pen);}GdipDeletePath(path);
 }GdipDeleteGraphics(g);
}
static void smooth_line(HDC dc,int x1,int y1,int x2,int y2,DWORD color,float width){
 GP *g=gp_context(dc);if(!g){HPEN p=CreatePen(0,px(1),color);HANDLE old=SelectObject(dc,p);MoveToEx(dc,x1,y1,0);LineTo(dc,x2,y2);SelectObject(dc,old);DeleteObject(p);return;}
 GP *pen=0;GdipCreatePen1(argb(color),width*(float)dpi/96.f,2,&pen);
 if(pen){GdipDrawLine(g,pen,(float)x1,(float)y1,(float)x2,(float)y2);GdipDeletePen(pen);}GdipDeleteGraphics(g);
}
#define BTN_TIMER 73
#define WM_QUERYUISTATE 0x129
#define BM_SETSTYLE 0xf4
#define WM_MOUSEMOVE 0x200
#define WM_MOUSELEAVE 0x2a3
#define FIELD RGB(13,18,29)
typedef struct {HWND hwnd;WNDPROC original;int id,checkbox,hover,tracking;float level,target,from;unsigned long long started;} VisualControl;
static VisualControl visuals[48];
static VisualControl *visual_find(HWND w){for(unsigned i=0;i<48;i++)if(visuals[i].hwnd==w)return &visuals[i];return 0;}
static void visual_target(VisualControl *v,int hot){
 float target=(hot&&IsWindowEnabled(v->hwnd))?1.f:0.f;v->hover=hot;
 if(v->target==target)return;v->target=target;v->from=v->level;v->started=GetTickCount64();
 if(reduced){v->level=target;invalidate(v->hwnd);}else SetTimer(v->hwnd,BTN_TIMER,16,0);
}
static void draw_visual_button(HWND w,HDC dc,RECT r,UINT state){
 VisualControl *v=visual_find(w);int id=v?v->id:0,disabled=!IsWindowEnabled(w),pressed=(state&1)!=0;
 if((SendMessageW(w,0xf2,0,0)&4)!=0)pressed=1; /* BM_GETSTATE / BST_PUSHED */
 float hot=v?v->level:0.f;DWORD parent=GetParent(w)==content?PANEL:BG;
 int save=SaveDC(dc);brush_rect(dc,r,parent); /* MUST clear square corners first. */
 RECT face=r;face.left+=px(1);face.top+=px(1);face.right-=px(1);face.bottom-=px(1);
 int primary=id==ID_INSTALL||id==ID_QYES,caption=id==ID_MINIMIZE||id==ID_EXIT;
 DWORD a=mix_color(RGB(26,33,49),RGB(38,54,72),hot),b=mix_color(RGB(20,25,39),RGB(33,40,62),hot),edge=mix_color(RGB(62,74,96),RGB(121,180,211),hot),ink=TEXT;
 if(primary){a=mix_color(CYAN,RGB(179,236,255),hot);b=mix_color(RGB(168,194,255),RGB(201,193,255),hot);edge=RGB(187,230,255);ink=RGB(14,26,39);}
 if(caption){a=b=mix_color(parent,id==ID_EXIT?RGB(87,35,58):RGB(32,47,64),hot);edge=a;}
 if(pressed){a=mix_color(a,BG,.16f);b=mix_color(b,BG,.16f);}
 if(disabled){a=mix_color(parent,a,.28f);b=mix_color(parent,b,.28f);edge=mix_color(parent,edge,.3f);ink=RGB(110,123,146);}
 if(v&&v->checkbox){
  /* Keep BS_AUTOCHECKBOX and BM_GETCHECK, only replace its pixels. */
  RECT track={r.left+px(2),r.top+(r.bottom-r.top-px(22))/2,r.left+px(42),r.top+(r.bottom-r.top+px(22))/2};
  int checked=SendMessageW(w,BM_GETCHECK,0,0)==1;
  smooth_box(dc,track,checked?CYAN:RGB(37,44,63),checked?RGB(177,175,245):RGB(42,50,71),checked?CYAN:LINE,11);
  RECT dot=track;int x=checked?track.right-px(19):track.left+px(3);dot.left=x;dot.right=x+px(16);dot.top+=px(3);dot.bottom-=px(3);
  smooth_box(dc,dot,checked?RGB(17,31,43):MUTED,checked?RGB(17,31,43):MUTED,checked?RGB(17,31,43):MUTED,8);
  RECT tr=r;tr.left+=px(55);GetWindowTextW(w,label,1024);text(dc,label,tr,body_font,disabled?RGB(110,123,146):TEXT,4|32|0x8000);
 }else{
  smooth_box(dc,face,a,b,edge,caption?8:10);
  if(caption){int cx=(face.left+face.right)/2,cy=(face.top+face.bottom)/2;
   if(id==ID_EXIT){smooth_line(dc,cx-px(4),cy-px(4),cx+px(4),cy+px(4),ink,1.4f);smooth_line(dc,cx+px(4),cy-px(4),cx-px(4),cy+px(4),ink,1.4f);}
   else smooth_line(dc,cx-px(5),cy,cx+px(5),cy,ink,1.4f);
  }else{GetWindowTextW(w,label,1024);RECT tr=face;tr.left+=px(10);tr.right-=px(10);text(dc,label,tr,body_font,ink,1|4|32|0x8000);}
 }
 /* Focus cues are rounded, inset, keyboard-driven; no stock dotted rectangle. */
 if(GetFocus()==w&&!(SendMessageW(w,WM_QUERYUISTATE,0,0)&1)){
  RECT ring=face;ring.left+=px(3);ring.top+=px(3);ring.right-=px(3);ring.bottom-=px(3);
  GP *g=gp_context(dc);if(g){GP *path=gp_round((float)ring.left,(float)ring.top,(float)(ring.right-ring.left),(float)(ring.bottom-ring.top),(float)px(7)),*pen=0;
   GdipCreatePen1(argb(primary?BG:CYAN),1.2f*dpi/96.f,2,&pen);if(pen&&path)GdipDrawPath(g,pen,path);if(pen)GdipDeletePen(pen);if(path)GdipDeletePath(path);GdipDeleteGraphics(g);}
 }
 RestoreDC(dc,save);
}
static LRESULT WIN visual_proc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
 VisualControl *v=visual_find(w);if(!v)return DefWindowProcW(w,msg,wp,lp);
 WNDPROC original=v->original;
 if(msg==WM_ERASEBKGND)return 1;
 if(msg==WM_MOUSEMOVE){if(!v->tracking){TRACKMOUSEEVENT t={sizeof(t),2,w,0};TrackMouseEvent(&t);v->tracking=1;}visual_target(v,1);}
 if(msg==WM_MOUSELEAVE){v->tracking=0;visual_target(v,0);}
 if(msg==BM_SETSTYLE&&!v->checkbox){wp=(wp&~15u)|0xBu;} /* never become a system pushbutton */
 if(msg==WM_TIMER&&wp==BTN_TIMER){
  float t=(float)(GetTickCount64()-v->started)/140.f;if(t>1.f)t=1.f;float e=1.f-(1.f-t)*(1.f-t)*(1.f-t);v->level=v->from+(v->target-v->from)*e;
  invalidate(w);if(t>=1.f)KillTimer(w,BTN_TIMER);return 0;
 }
 if(msg==WM_PAINT&&v->checkbox){PAINTSTRUCT ps;HDC dc=BeginPaint(w,&ps);RECT r;GetClientRect(w,&r);draw_visual_button(w,dc,r,0);EndPaint(w,&ps);return 0;}
 if(msg==792){RECT r;GetClientRect(w,&r);draw_visual_button(w,(HDC)wp,r,0);return 0;}
 if(msg==0x82){KillTimer(w,BTN_TIMER);zero(v,sizeof(*v));return CallWindowProcW(original,w,msg,wp,lp);}
 LRESULT value=CallWindowProcW(original,w,msg,wp,lp);
 if(msg==7||msg==8||msg==10||msg==0x128||msg==BM_SETCHECK)invalidate(w);
 return value;
}
static void visual_attach(HWND w,int id,int checkbox){
 if(!w||visual_find(w))return;
 for(unsigned i=0;i<48;i++)if(!visuals[i].hwnd){VisualControl *v=&visuals[i];zero(v,sizeof(*v));v->hwnd=w;v->id=id;v->checkbox=checkbox;v->original=(WNDPROC)SetWindowLongPtrW(w,-4,(IPTR)visual_proc);break;}
}
static LRESULT WIN field_proc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
 WNDPROC original=(WNDPROC)GetWindowLongPtrW(w,-21);
 LRESULT r=CallWindowProcW(original,w,msg,wp,lp);
 if(msg==7||msg==8){HWND parent=GetParent(w);RECT a;GetWindowRect(w,&a);POINT p={a.left,a.top};ScreenToClient(parent,&p);a.right=p.x+a.right-a.left+px(11);a.bottom=p.y+a.bottom-a.top+px(11);a.left=p.x-px(11);a.top=p.y-px(11);InvalidateRect(parent,&a,0);}
 return r;
}
static void field_attach(HWND w){WNDPROC original=(WNDPROC)SetWindowLongPtrW(w,-4,(IPTR)field_proc);SetWindowLongPtrW(w,-21,(IPTR)original);}
static void field_border(HDC dc,RECT r,HWND field){smooth_box(dc,r,FIELD,FIELD,GetFocus()==field?CYAN:RGB(45,56,78),9);}
#endif
