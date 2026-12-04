"""Embedded terminal: PTY/ConPTY transport and bounded ANSI/VT screen.
Implements common cursor/erase/SGR/alternate-screen operations, not every xterm extension.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
from itertools import chain, islice
import re
import unicodedata
from .processes import ProcessSession

ANSI=['#303747','#FF99C8','#AFE3CE','#EBC7A3','#79B8FF','#C8B6FF','#79DFFF','#D5D9E5',
      '#7C879F','#FFBCD9','#C7F5E4','#FFE2BB','#AED4FF','#E0D3FF','#B3EEFF','#F3F5FF']

@dataclass(frozen=True)
class Cell:
    char: str=' '
    fg: str='fg'
    bg: str='bg'
    bold: bool=False

class Screen:
    def __init__(self,cols=100,rows=25):
        self.cols,self.rows=max(20,cols),max(5,rows)
        self.history=deque(maxlen=1500);self.alternate=None
        self.reset()

    def blank(self):return [Cell() for _ in range(self.cols)]
    def iter_rows(self,start,stop):
        """Yield the requested scrollback/grid interval without cloning history."""
        past=len(self.history)
        history=islice(self.history,min(start,past),min(stop,past))
        live=islice(self.grid,max(0,start-past),max(0,stop-past))
        return chain(history,live)
    def reset(self):
        self.grid=[self.blank() for _ in range(self.rows)]
        self.row=self.col=0;self.saved=(0,0);self.top=0;self.bottom=self.rows-1
        self.fg,self.bg,self.bold='fg','bg',False
        self.pending_wrap=False;self.state='normal';self.buffer='';self.cursor_visible=True;self.bracketed_paste=False

    def resize(self,cols,rows):
        cols,rows=max(20,int(cols)),max(5,int(rows))
        if (cols,rows)==(self.cols,self.rows):return
        self.grid=[(row[:cols]+[Cell()]*(cols-len(row))) for row in self.grid]
        if rows<len(self.grid):self.grid=self.grid[:rows]
        else:self.grid += [[Cell() for _ in range(cols)] for _ in range(rows-len(self.grid))]
        self.cols,self.rows=cols,rows;self.row=min(self.row,rows-1);self.col=min(self.col,cols-1)
        self.top,self.bottom=0,rows-1;self.pending_wrap=False

    def scroll(self,count=1):
        for _ in range(min(self.rows,abs(count))):
            if count>0:
                removed=self.grid.pop(self.top)
                if self.top==0 and self.alternate is None:self.history.append(removed)
                self.grid.insert(self.bottom,self.blank())
            else:self.grid.pop(self.bottom);self.grid.insert(self.top,self.blank())

    def newline(self):
        self.pending_wrap=False
        if self.row==self.bottom:self.scroll(1)
        else:self.row=min(self.rows-1,self.row+1)

    def put(self,ch):
        if unicodedata.combining(ch):
            if self.col>0:
                cell=self.grid[self.row][self.col-1];self.grid[self.row][self.col-1]=Cell(cell.char+ch,cell.fg,cell.bg,cell.bold)
            return
        width=2 if unicodedata.east_asian_width(ch) in ('W','F') else 1
        if self.pending_wrap or self.col+width>self.cols:self.col=0;self.newline()
        self.grid[self.row][self.col]=Cell(ch,self.fg,self.bg,self.bold)
        if width==2 and self.col+1<self.cols:self.grid[self.row][self.col+1]=Cell('',self.fg,self.bg,self.bold)
        self.col+=width
        if self.col>=self.cols:self.col=self.cols-1;self.pending_wrap=True

    def feed(self,text):
        for ch in text:
            if self.state=='osc':
                if ch=='\x07':self.state='normal'
                elif ch=='\x1b':self.state='osc_end'
                continue
            if self.state=='osc_end':self.state='normal' if ch=='\\' else 'osc';continue
            if self.state=='escape':
                if ch=='[':self.state='csi';self.buffer=''
                elif ch==']':self.state='osc'
                elif ch in '()':self.state='charset'
                else:
                    self.state='normal'
                    if ch=='7':self.saved=(self.row,self.col)
                    elif ch=='8':self.row,self.col=self.saved
                    elif ch=='D':self.newline()
                    elif ch=='E':self.col=0;self.newline()
                    elif ch=='M':
                        if self.row==self.top:self.scroll(-1)
                        else:self.row=max(0,self.row-1)
                    elif ch=='c':self.reset()
                continue
            if self.state=='charset':self.state='normal';continue
            if self.state=='csi':
                if '@'<=ch<='~':self.csi(ch,self.buffer);self.state='normal';self.buffer=''
                elif len(self.buffer)<128:self.buffer+=ch
                else:self.state='normal';self.buffer=''
                continue
            if ch=='\x1b':self.state='escape'
            elif ch=='\r':self.col=0;self.pending_wrap=False
            elif ch=='\n':self.newline()
            elif ch=='\b':self.col=max(0,self.col-1);self.pending_wrap=False
            elif ch=='\t':self.col=min(self.cols-1,(self.col//8+1)*8);self.pending_wrap=False
            elif ch>=' ' and ch!='\x7f':self.put(ch)

    def csi(self,final,raw):
        private=raw.startswith('?');raw=raw.lstrip('?=>')
        try:args=[int(v) if v else 0 for v in raw.split(';')]
        except ValueError:return
        n=args[0] or 1
        self.pending_wrap=False
        if final in ('H','f'):
            self.row=max(0,min(self.rows-1,(args[0] or 1)-1));self.col=max(0,min(self.cols-1,(args[1] if len(args)>1 and args[1] else 1)-1))
        elif final=='A':self.row=max(0,self.row-n)
        elif final=='B':self.row=min(self.rows-1,self.row+n)
        elif final=='C':self.col=min(self.cols-1,self.col+n)
        elif final=='D':self.col=max(0,self.col-n)
        elif final=='E':self.row=min(self.rows-1,self.row+n);self.col=0
        elif final=='F':self.row=max(0,self.row-n);self.col=0
        elif final in ('G','`'):self.col=max(0,min(self.cols-1,n-1))
        elif final=='d':self.row=max(0,min(self.rows-1,n-1))
        elif final=='J':
            mode=args[0]
            if mode in (2,3):self.grid=[self.blank() for _ in range(self.rows)]
            elif mode==0:
                self.grid[self.row][self.col:]=[Cell()]*(self.cols-self.col)
                for row in range(self.row+1,self.rows):self.grid[row]=self.blank()
            elif mode==1:
                self.grid[self.row][:self.col+1]=[Cell()]*(self.col+1)
                for row in range(self.row):self.grid[row]=self.blank()
            if mode==3:self.history.clear()
        elif final=='K':
            start,end=(0,self.cols) if args[0]==2 else (0,self.col+1) if args[0]==1 else (self.col,self.cols)
            self.grid[self.row][start:end]=[Cell()]*(end-start)
        elif final=='m':self.sgr(args)
        elif final=='s':self.saved=(self.row,self.col)
        elif final=='u':self.row,self.col=self.saved
        elif final=='r':
            top=(args[0] or 1)-1;bottom=(args[1] if len(args)>1 and args[1] else self.rows)-1
            if 0<=top<bottom<self.rows:self.top,self.bottom=top,bottom
            self.row=self.col=0
        elif final in ('S','T'):self.scroll(n if final=='S' else -n)
        elif final=='P':self.grid[self.row]=self.grid[self.row][:self.col]+self.grid[self.row][self.col+n:]+[Cell()]*min(n,self.cols-self.col)
        elif final=='@':self.grid[self.row]=(self.grid[self.row][:self.col]+[Cell()]*min(n,self.cols)+self.grid[self.row][self.col:])[:self.cols]
        elif final=='X':
            for col in range(self.col,min(self.cols,self.col+n)):self.grid[self.row][col]=Cell()
        elif final in ('L','M') and self.top<=self.row<=self.bottom:
            for _ in range(min(n,self.bottom-self.row+1)):
                if final=='L':self.grid.pop(self.bottom);self.grid.insert(self.row,self.blank())
                else:self.grid.pop(self.row);self.grid.insert(self.bottom,self.blank())
        elif final in ('h','l') and private:
            enabled=final=='h'
            for mode in args:
                if mode==25:self.cursor_visible=enabled
                elif mode==2004:self.bracketed_paste=enabled
                elif mode in (1049,1047,47):
                    if enabled and self.alternate is None:
                        self.alternate=(self.grid,self.row,self.col);self.grid=[self.blank() for _ in range(self.rows)];self.row=self.col=0
                    elif not enabled and self.alternate is not None:
                        self.grid,self.row,self.col=self.alternate;self.alternate=None
                        self.resize(self.cols,self.rows)

    @staticmethod
    def palette(index):
        if index<16:return ANSI[max(0,index)]
        if index>=232:
            v=min(255,8+(index-232)*10);return f'#{v:02x}{v:02x}{v:02x}'
        values=[0,95,135,175,215,255];n=max(0,index-16)
        return '#'+''.join(f'{values[i]:02x}' for i in (n//36,(n//6)%6,n%6))

    def sgr(self,args):
        i=0
        while i<len(args):
            a=args[i];i+=1
            if a==0:self.fg,self.bg,self.bold='fg','bg',False
            elif a==1:self.bold=True
            elif a==22:self.bold=False
            elif 30<=a<=37:self.fg=ANSI[a-30]
            elif 90<=a<=97:self.fg=ANSI[a-90+8]
            elif 40<=a<=47:self.bg=ANSI[a-40]
            elif 100<=a<=107:self.bg=ANSI[a-100+8]
            elif a==39:self.fg='fg'
            elif a==49:self.bg='bg'
            elif a==7:self.fg,self.bg=self.bg,self.fg
            elif a in (38,48):
                value=None
                if i<len(args) and args[i]==5 and i+1<len(args):value=self.palette(min(255,args[i+1]));i+=2
                elif i<len(args) and args[i]==2 and i+3<len(args):value='#'+''.join(f'{max(0,min(255,v)):02x}' for v in args[i+1:i+4]);i+=4
                if value:
                    if a==38:self.fg=value
                    else:self.bg=value

    def lines(self):return [''.join(c.char for c in line).rstrip() for line in self.grid]


