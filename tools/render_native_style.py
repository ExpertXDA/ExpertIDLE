"""Run shared native C draw/layout functions against a Qt raster test adapter.

This is a renderer test, NOT a Windows screenshot. Windows font rasterization,
GDI+, input, HWND composition and installation remain NOT_RUN. The .so is built
only in a temporary test directory; it is never installed or shipped.
"""
from __future__ import annotations
import argparse,ctypes,json,os,subprocess,sys,tempfile
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QImage,QPainter,QPainterPath,QColor,QLinearGradient,QPen,QFont,QPixmap
from PySide6.QtWidgets import QApplication
ROOT=Path(__file__).resolve().parents[1]
CALLBACK=ctypes.CFUNCTYPE(ctypes.c_longlong,ctypes.c_int,ctypes.POINTER(ctypes.c_double),ctypes.c_void_p)

def bgr(value):
    v=int(value);return QColor(v&255,(v>>8)&255,(v>>16)&255)

def utf16(address):
    if not address:return ''
    data=ctypes.cast(address,ctypes.POINTER(ctypes.c_uint16));n=0
    while data[n] and n<32768:n+=1
    return ctypes.string_at(address,n*2).decode('utf-16-le')

class RenderAdapter:
    def __init__(self,lib,dpi):
        self.lib=lib;self.dpi=dpi;self.factor=dpi/96;self.geometry={1:(0,0,round(840*self.factor),round(720*self.factor))};self.hidden=set();self.objects={};self.counter=10;self.errors=[];self.font=15;self.color=QColor('white');self.commands=0
        self.callback=CALLBACK(self.dispatch);lib.eid_paint_callback(self.callback)
        lib.eid_layout(dpi)
        self.image=QImage(self.geometry[1][2],self.geometry[1][3],QImage.Format.Format_ARGB32_Premultiplied);self.image.fill(QColor('magenta'))
        self.painter=QPainter(self.image);self.painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.icon=QPixmap(str(ROOT/'assets/approved-icon.png'))
    def obj(self,value):return self.objects[int(value)]
    def store(self,obj):self.counter+=1;self.objects[self.counter]=obj;return self.counter
    def dispatch(self,op,values,address):
        try:return self._dispatch(op,[values[i] for i in range(8)],address)
        except BaseException as e:self.errors.append(repr(e));return 0
    def _dispatch(self,op,v,address):
        self.commands+=1
        if op==8:return self.geometry.get(int(v[0]),(0,0,0,0))[2]
        if op==9:return self.geometry.get(int(v[0]),(0,0,0,0))[3]
        if op==10:self.geometry[int(v[0])]=tuple(round(x) for x in v[1:5]);return 1
        if op==11:
            if v[1]==0:self.hidden.add(int(v[0]))
            else:self.hidden.discard(int(v[0]))
            return 1
        p=self.painter
        if op==1:p.fillRect(QRectF(*v[:4]),bgr(v[4]))
        elif op==2:self.font=int(v[0])
        elif op==3:self.color=bgr(v[0])
        elif op==4:
            f=QFont('DejaVu Sans');f.setPixelSize(round(self.font*self.factor));f.setBold(self.font==26)
            p.setFont(f);p.setPen(self.color);r=QRectF(*v[:4]);bits=int(v[4]);align=Qt.AlignmentFlag.AlignLeft
            if bits&1:align=Qt.AlignmentFlag.AlignHCenter
            if bits&4 and bits&32:align|=Qt.AlignmentFlag.AlignVCenter
            else:align|=Qt.AlignmentFlag.AlignTop
            if bits&16:align|=Qt.TextFlag.TextWordWrap
            text=utf16(address)
            if bits&0x8000 and bits&32:text=p.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,int(r.width()))
            p.drawText(r,align,text)
        elif op==5:p.drawPixmap(QRectF(*v[:4]),self.icon,QRectF(self.icon.rect()))
        elif op==6:p.save()
        elif op==7:p.restore()
        elif op==20:return self.store(QPainterPath())
        elif op==21:
            path=self.obj(v[0]);r=QRectF(*v[1:5]);a=-v[5];sweep=-v[6]
            if path.isEmpty():path.arcMoveTo(r,a)
            path.arcTo(r,a,sweep)
        elif op==22:self.obj(v[0]).closeSubpath()
        elif op==23:
            g=QLinearGradient(*v[:4]);g.setColorAt(0,QColor.fromRgba(int(v[4])));g.setColorAt(1,QColor.fromRgba(int(v[5])));return self.store(g)
        elif op==24:p.fillPath(self.obj(v[1]),self.obj(v[0]))
        elif op==25:p.strokePath(self.obj(v[1]),self.obj(v[0]))
        elif op==26:return self.store(QPen(QColor.fromRgba(int(v[0])),v[1]))
        elif op==27:p.setPen(self.obj(v[0]));p.drawLine(QPointF(v[1],v[2]),QPointF(v[3],v[4]))
        elif op==29:self.objects.pop(int(v[0]),None)
        return 1
    def render(self):
        self.lib.eid_render(1,0)
        for key in (2,115,116,113,114,118,110,111,112,146,147):
            if key in self.hidden:continue
            x,y,w,h=self.geometry[key]
            if key in (115,116,113,114,118):cx,cy,_,_=self.geometry[2];x+=cx;y+=cy
            self.painter.save();self.painter.translate(x,y);self.painter.setClipRect(QRectF(0,0,w,h))
            if key in (115,116):
                f=QFont('DejaVu Sans');f.setPixelSize(round(15*self.factor));self.painter.setFont(f);self.painter.setPen(QColor('#F3F5FF'))
                text=r'C:\Users\User\AppData\Local\Programs\ExpertIDLE' if key==115 else r'C:\Python313\python.exe'
                text=self.painter.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,w)
                self.painter.drawText(QRectF(0,0,w,h),Qt.AlignmentFlag.AlignVCenter,text)
            else:self.lib.eid_render(key,0)
            self.painter.restore()
        self.painter.end();return self.image

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    app=QApplication.instance() or QApplication([]);records=[]
    with tempfile.TemporaryDirectory() as tmp:
        so=Path(tmp)/'native-paint.so'
        subprocess.run(['clang','-O2','-shared','-fPIC','-fshort-wchar','-fvisibility=hidden','-ffunction-sections','-fdata-sections','-Wl,--gc-sections',str(ROOT/'tests/native_paint_bridge.c'),'-o',str(so)],check=True)
        lib=ctypes.CDLL(str(so));lib.eid_paint_callback.argtypes=[CALLBACK]
        for dpi in (96,120,144,168,192,240):
            renderer=RenderAdapter(lib,dpi);image=renderer.render();name=f'installer-render-{dpi*100//96}.png';image.save(str(a.out/name))
            if renderer.errors:raise RuntimeError(renderer.errors)
            assert image.pixelColor(0,0).name()=='#090b12'
            records.append({'dpi':dpi,'path':name,'size':[image.width(),image.height()],'draw_commands':renderer.commands,'status':'PASS','kind':'C renderer + Qt raster adapter'})
    (a.out/'report.json').write_text(json.dumps({'scope':'Same C layout/paint functions. Qt raster substitute. NOT native Windows UI or GDI+ visual acceptance.','windows_execution':'NOT_RUN','frames':records},indent=2))
    print(json.dumps(records,indent=2))
if __name__=='__main__':main()
